import io
from datetime import datetime
from pathlib import Path

import pandas as pd
from fastapi import FastAPI, File, HTTPException, UploadFile
from fastapi.responses import StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

import data_io as d
from optimizer import calculate

FRONTEND = Path(__file__).resolve().parent.parent / "frontend"

app = FastAPI(title="Оптимизация рационов КРС - Команда 5")
d.init_data()

settings = {"days": 30, "red_cost_per_kg": 15.0}
last_result = {"value": None}


def error(e: Exception, status=400):
    detail = {"message": str(e)}
    if isinstance(e, d.DataErrorWithReport):
        detail["report"] = e.report
    raise HTTPException(status_code=status, detail=detail)


def cows_overview(cows: pd.DataFrame) -> dict:
    current = d.latest_period(cows)
    groups = {}
    for g in d.GROUPS:
        part = current[current["group"] == g]
        groups[g] = {
            "count": int(len(part)),
            "avg_milk": round(float(part["milk_kg_day"].mean()), 2) if len(part) else 0.0,
        }
    dynamics = []
    if "date" in cows.columns:
        for date, part in cows.groupby("date"):
            row = {"date": date, "herd": int(len(part))}
            for g in d.GROUPS:
                gp = part[part["group"] == g]
                row[g] = round(float(gp["milk_kg_day"].mean()), 2) if len(gp) else None
                row[g + "_count"] = int(len(gp))
            dynamics.append(row)
    return {
        "herd": int(len(current)),
        "period": current["date"].iloc[0] if "date" in current.columns and len(current) else None,
        "groups": groups,
        "dynamics": dynamics,
        "limits": {"low": d.LOW_LIMIT, "high": d.HIGH_LIMIT},
    }


def try_load(loader, default):
    try:
        return loader()
    except d.DataError:
        return default


@app.get("/api/state")
def state():
    cows = try_load(d.load_cows, None)
    feeds = try_load(d.load_feeds, None)
    norms = try_load(d.load_norms, None)
    base = try_load(d.load_base_rations, None)
    return {
        "missing": [d.REQUIRED[k] for k in d.missing_files()],
        "cows": cows_overview(cows) if cows is not None else None,
        "feeds": feeds.to_dict("records") if feeds is not None else [],
        "norms": norms.to_dict("records") if norms is not None else [],
        "base": base.to_dict("records") if base is not None else [],
        "settings": settings,
        "result": last_result["value"],
        "history": d.load_history(),
        "uploads": len(d.list_uploads()),
    }


@app.get("/api/cows")
def cows_list(group: str | None = None):
    cows = try_load(d.load_cows, None)
    if cows is None:
        return []
    cows = d.latest_period(cows)
    if group:
        cows = cows[cows["group"] == group]
    return cows.sort_values("milk_kg_day", ascending=False).to_dict("records")


@app.post("/api/cows/upload")
async def upload_cows(file: UploadFile = File(...)):
    raw = await file.read()
    try:
        df = d.read_csv_bytes(raw)
        clean, report = d.validate_cows(df)
    except d.DataError as e:
        error(e)
    d.save_uploaded_cows(raw, file.filename, clean)
    last_result["value"] = None
    return {"report": report, "cows": cows_overview(d.add_groups(clean))}


@app.post("/api/feeds/upload")
async def upload_feeds(file: UploadFile = File(...)):
    try:
        feeds = d.validate_feeds(d.read_csv_bytes(await file.read()))
    except d.DataError as e:
        error(e)
    d.save_feeds(feeds)
    last_result["value"] = None
    return {"feeds": feeds.to_dict("records")}


@app.post("/api/norms/upload")
async def upload_norms(file: UploadFile = File(...)):
    try:
        norms = d.validate_norms(d.read_csv_bytes(await file.read()))
    except d.DataError as e:
        error(e)
    d.save_norms(norms)
    last_result["value"] = None
    return {"norms": norms.to_dict("records")}


@app.post("/api/base/upload")
async def upload_base(file: UploadFile = File(...)):
    try:
        base = d.validate_base(d.read_csv_bytes(await file.read()))
    except d.DataError as e:
        error(e)
    d.save_base_rations(base)
    last_result["value"] = None
    return {"base": base.to_dict("records")}


class FeedRow(BaseModel):
    feed_name: str
    price_rub_kg: float
    dm_kg: float
    energy_mj: float
    protein_g: float
    min_kg: float
    max_kg: float
    is_concentrate: int


class NormRow(BaseModel):
    group: str
    energy_min: float
    protein_min: float
    dm_min: float
    dm_max: float
    conc_share_max: float


class BaseRow(BaseModel):
    group: str
    feed_name: str
    kg: float


class Settings(BaseModel):
    days: int = 30
    red_cost_per_kg: float = 15.0


@app.put("/api/feeds")
def update_feeds(rows: list[FeedRow]):
    try:
        feeds = d.validate_feeds(pd.DataFrame([r.model_dump() for r in rows]).astype(str))
    except d.DataError as e:
        error(e)
    d.save_feeds(feeds)
    return {"ok": True}


@app.put("/api/norms")
def update_norms(rows: list[NormRow]):
    try:
        norms = d.validate_norms(pd.DataFrame([r.model_dump() for r in rows]).astype(str))
    except d.DataError as e:
        error(e)
    d.save_norms(norms)
    return {"ok": True}


@app.put("/api/base")
def update_base(rows: list[BaseRow]):
    df = pd.DataFrame([r.model_dump() for r in rows])
    if (df["kg"] < 0).any():
        error(d.DataError("Количество корма не может быть отрицательным"))
    d.save_base_rations(df[df["kg"] > 0])
    return {"ok": True}


@app.put("/api/settings")
def update_settings(s: Settings):
    if s.days < 1 or s.days > 366:
        error(d.DataError("Период расчёта от 1 до 366 дней"))
    settings.update(s.model_dump())
    return settings


@app.post("/api/calculate")
def run_calculation():
    missing = d.missing_files()
    if missing:
        error(d.DataError("Для расчёта загрузите: " + ", ".join(d.REQUIRED[k] for k in missing)))
    try:
        cows = d.latest_period(d.load_cows())
        feeds = d.load_feeds()
        result = calculate(cows, feeds, d.load_norms(), d.load_base_rations(),
                           days=settings["days"], red_cost_per_kg=settings["red_cost_per_kg"])
    except d.DataError as e:
        error(e)

    result["calculated_at"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    last_result["value"] = result

    s = result["summary"]
    d.append_history({
        "at": result["calculated_at"],
        "herd": s["herd"],
        "base_day": s["base_day"],
        "opt_day": s["opt_day"],
        "saving_pct": s["saving_pct"],
        "groups": {g["group"]: {"base": g["base"]["cost"], "opt": g["opt"]["cost"] if g["opt"] else None}
                   for g in result["groups"]},
        "prices": dict(zip(feeds["feed_name"], feeds["price_rub_kg"])),
        "alerts": len([a for a in result["alerts"] if a["level"] == "danger"]),
    })
    result["history"] = d.load_history()
    return result


@app.delete("/api/data")
def clear_data():
    history = len(d.load_history())
    d.clear_history()
    uploads = d.clear_uploads()
    last_result["value"] = None
    return {"history": history, "uploads": uploads}


@app.get("/api/export")
def export_csv():
    result = last_result["value"]
    if not result:
        error(d.DataError("Сначала выполните расчёт"))
    rows = []
    for g in result["groups"]:
        feeds = set(g["base"]["ration"]) | set((g["opt"] or {}).get("ration", {}))
        for name in sorted(feeds):
            rows.append({
                "группа": g["name"],
                "корм": name,
                "исходно_кг": g["base"]["ration"].get(name, 0),
                "оптимально_кг": (g["opt"] or {}).get("ration", {}).get(name, 0) if g["opt"] else "нет решения",
            })
        rows.append({"группа": g["name"], "корм": "ИТОГО руб./гол./сут.",
                     "исходно_кг": g["base"]["cost"], "оптимально_кг": g["opt"]["cost"] if g["opt"] else ""})
    buf = io.StringIO()
    pd.DataFrame(rows).to_csv(buf, index=False, sep=";", encoding="utf-8")
    data = io.BytesIO(("﻿" + buf.getvalue()).encode("utf-8"))
    return StreamingResponse(data, media_type="text/csv",
                             headers={"Content-Disposition": "attachment; filename=rations_comparison.csv"})


app.mount("/", StaticFiles(directory=FRONTEND, html=True), name="frontend")
