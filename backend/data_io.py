import io
import json
from datetime import datetime
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "data"
UPLOAD_DIR = DATA_DIR / "uploads"

COWS_FILE = DATA_DIR / "cows.csv"
FEEDS_FILE = DATA_DIR / "feeds.csv"
NORMS_FILE = DATA_DIR / "norms.csv"
BASE_FILE = DATA_DIR / "base_rations.csv"
HISTORY_FILE = DATA_DIR / "history.json"

GROUPS = ["low", "mid", "high"]
GROUP_NAMES = {"low": "Низкая продуктивность", "mid": "Средняя продуктивность", "high": "Высокая продуктивность"}
LOW_LIMIT = 33.0
HIGH_LIMIT = 34.0

COW_COLUMNS = ["cow_id", "milk_kg_day", "fat_pct", "protein_pct"]
FEED_COLUMNS = ["feed_name", "price_rub_kg", "dm_kg", "energy_mj", "protein_g",
                "min_kg", "max_kg", "is_concentrate"]
NORM_COLUMNS = ["group", "energy_min", "protein_min", "dm_min", "dm_max", "conc_share_max"]

COW_RANGES = {
    "milk_kg_day": (5, 60),
    "fat_pct": (2.5, 6.0),
    "protein_pct": (2.5, 4.5),
}


class DataError(Exception):
    pass


class DataErrorWithReport(DataError):
    def __init__(self, message, report):
        super().__init__(message)
        self.report = report


def init_data():
    UPLOAD_DIR.mkdir(parents=True, exist_ok=True)


REQUIRED = {"cows": "данные о стаде", "feeds": "справочник кормов",
            "norms": "нормы по группам", "base": "исходные рационы"}


def missing_files() -> list:
    files = {"cows": COWS_FILE, "feeds": FEEDS_FILE, "norms": NORMS_FILE, "base": BASE_FILE}
    return [key for key, path in files.items() if not path.exists()]


def _require(path: Path, what: str):
    if not path.exists():
        raise DataError(f"Не загружены {what}")


def save_csv(df: pd.DataFrame, path: Path):
    df.to_csv(path, index=False, sep=";", decimal=",", encoding="utf-8-sig")


def read_csv_file(path: Path) -> pd.DataFrame:
    return read_csv_bytes(path.read_bytes())


def read_csv_bytes(raw: bytes) -> pd.DataFrame:
    if not raw.strip():
        raise DataError("Файл пустой")
    for enc in ("utf-8-sig", "cp1251"):
        try:
            text = raw.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    else:
        raise DataError("Не удалось прочитать кодировку файла (нужна UTF-8 или Windows-1251)")
    sep = ";" if text.splitlines()[0].count(";") > text.splitlines()[0].count(",") else ","
    try:
        df = pd.read_csv(io.StringIO(text), sep=sep, dtype=str, skipinitialspace=True)
    except Exception as e:
        raise DataError(f"Файл не похож на CSV: {e}")
    df.columns = [c.strip().lower().lstrip("﻿") for c in df.columns]
    return df


def _to_number(series: pd.Series) -> pd.Series:
    return pd.to_numeric(series.str.strip().str.replace(",", ".", regex=False), errors="coerce")


def validate_cows(df: pd.DataFrame):
    missing = [c for c in COW_COLUMNS if c not in df.columns]
    if missing:
        raise DataError("Нет обязательных столбцов: " + ", ".join(missing)
                        + ". Ожидается: " + ", ".join(COW_COLUMNS))
    if len(df) == 0:
        raise DataError("В файле нет ни одной строки с данными")

    df = df.copy()
    errors, warnings = [], []
    bad_rows = set()

    df["cow_id"] = df["cow_id"].fillna("").str.strip()
    for col in COW_COLUMNS[1:]:
        raw = df[col].fillna("")
        df[col] = _to_number(raw.astype(str))
        for i in df.index[df[col].isna()]:
            line = i + 2
            if raw[i].strip() == "":
                errors.append({"row": line, "column": col, "message": "пропущено значение"})
            else:
                errors.append({"row": line, "column": col, "message": f"не число: «{raw[i]}»"})
            bad_rows.add(i)

    for i in df.index[df["cow_id"] == ""]:
        errors.append({"row": i + 2, "column": "cow_id", "message": "нет идентификатора коровы"})
        bad_rows.add(i)

    key = ["cow_id", "date"] if "date" in df.columns else ["cow_id"]
    dup = df[df["cow_id"] != ""].duplicated(subset=key, keep="first")
    for i in dup[dup].index:
        errors.append({"row": i + 2, "column": "cow_id", "message": f"повтор идентификатора {df.at[i, 'cow_id']}"})
        bad_rows.add(i)

    for col, (lo, hi) in COW_RANGES.items():
        out = df[col].notna() & ((df[col] < lo) | (df[col] > hi))
        for i in df.index[out]:
            msg = f"аномальное значение {df.at[i, col]} (допустимо {lo}–{hi})"
            if df.at[i, col] <= 0:
                errors.append({"row": i + 2, "column": col, "message": msg})
                bad_rows.add(i)
            else:
                warnings.append({"row": i + 2, "column": col, "message": msg + ", строка исключена"})
                bad_rows.add(i)

    if "date" in df.columns:
        dates = pd.to_datetime(df["date"], errors="coerce")
        for i in df.index[dates.isna()]:
            errors.append({"row": i + 2, "column": "date", "message": "неверная дата (нужно ГГГГ-ММ-ДД)"})
            bad_rows.add(i)
        df["date"] = dates.dt.strftime("%Y-%m-%d")

    clean = df.drop(index=list(bad_rows)).reset_index(drop=True)
    report = {
        "total_rows": int(len(df)),
        "valid_rows": int(len(clean)),
        "rejected_rows": int(len(bad_rows)),
        "errors": sorted(errors, key=lambda e: e["row"]),
        "warnings": sorted(warnings, key=lambda e: e["row"]),
    }
    if len(clean) == 0:
        raise DataErrorWithReport("После проверки не осталось ни одной корректной строки", report)
    return clean, report

def assign_group(milk: float) -> str:
    if milk < LOW_LIMIT:
        return "low"
    if milk < HIGH_LIMIT:
        return "mid"
    return "high"


def add_groups(cows: pd.DataFrame) -> pd.DataFrame:
    cows = cows.copy()
    cows["group"] = cows["milk_kg_day"].apply(assign_group)
    return cows


def latest_period(cows: pd.DataFrame) -> pd.DataFrame:
    if "date" in cows.columns and cows["date"].notna().any():
        return cows[cows["date"] == cows["date"].max()]
    return cows


def validate_feeds(df: pd.DataFrame) -> pd.DataFrame:
    missing = [c for c in FEED_COLUMNS if c not in df.columns]
    if missing:
        raise DataError("В справочнике кормов нет столбцов: " + ", ".join(missing))
    df = df.copy()
    df["feed_name"] = df["feed_name"].astype(str).str.strip()
    for col in FEED_COLUMNS[1:]:
        df[col] = _to_number(df[col].astype(str))
        if df[col].isna().any():
            names = ", ".join(df.loc[df[col].isna(), "feed_name"])
            raise DataError(f"Корма: пустое или нечисловое значение «{col}» у: {names}")
    if (df["price_rub_kg"] <= 0).any():
        raise DataError("Цена корма должна быть больше нуля")
    if (df["min_kg"] > df["max_kg"]).any():
        names = ", ".join(df.loc[df["min_kg"] > df["max_kg"], "feed_name"])
        raise DataError(f"Минимум больше максимума у кормов: {names}")
    if df["feed_name"].duplicated().any():
        raise DataError("В справочнике кормов есть повторяющиеся названия")
    return df


def validate_norms(df: pd.DataFrame) -> pd.DataFrame:
    missing = [c for c in NORM_COLUMNS if c not in df.columns]
    if missing:
        raise DataError("В нормах нет столбцов: " + ", ".join(missing))
    df = df.copy()
    for col in NORM_COLUMNS[1:]:
        df[col] = _to_number(df[col].astype(str))
    if df[NORM_COLUMNS[1:]].isna().any().any():
        raise DataError("В нормах есть пустые или нечисловые значения")
    df["group"] = df["group"].astype(str).str.strip().str.lower()
    if sorted(df["group"]) != sorted(GROUPS):
        raise DataError("Нормы должны быть заданы ровно для трёх групп: low, mid, high")
    return df

def load_cows() -> pd.DataFrame:
    _require(COWS_FILE, REQUIRED["cows"])
    clean, _ = validate_cows(read_csv_file(COWS_FILE))
    return add_groups(clean)


def load_feeds() -> pd.DataFrame:
    _require(FEEDS_FILE, REQUIRED["feeds"])
    return validate_feeds(read_csv_file(FEEDS_FILE))


def load_norms() -> pd.DataFrame:
    _require(NORMS_FILE, REQUIRED["norms"])
    return validate_norms(read_csv_file(NORMS_FILE))


def load_base_rations() -> pd.DataFrame:
    _require(BASE_FILE, REQUIRED["base"])
    return validate_base(read_csv_file(BASE_FILE))


def validate_base(df: pd.DataFrame) -> pd.DataFrame:
    missing = [c for c in ["group", "feed_name", "kg"] if c not in df.columns]
    if missing:
        raise DataError("В исходных рационах нет столбцов: " + ", ".join(missing))
    df = df.copy()
    df["group"] = df["group"].astype(str).str.strip().str.lower()
    df["feed_name"] = df["feed_name"].astype(str).str.strip()
    df["kg"] = _to_number(df["kg"].astype(str))
    if df["kg"].isna().any() or (df["kg"] < 0).any():
        raise DataError("В исходных рационах пустое, нечисловое или отрицательное количество корма")
    unknown = set(df["group"]) - set(GROUPS)
    if unknown:
        raise DataError("В исходных рационах неизвестные группы: " + ", ".join(sorted(unknown)))
    return df


def save_feeds(df: pd.DataFrame):
    out = df[FEED_COLUMNS].copy()
    out["is_concentrate"] = out["is_concentrate"].astype(int)
    save_csv(out, FEEDS_FILE)


def save_norms(df: pd.DataFrame):
    save_csv(df[NORM_COLUMNS], NORMS_FILE)


def save_base_rations(df: pd.DataFrame):
    save_csv(df[["group", "feed_name", "kg"]], BASE_FILE)


def save_uploaded_cows(raw: bytes, filename: str, clean: pd.DataFrame):
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    safe = "".join(ch for ch in Path(filename or "cows.csv").name if ch.isalnum() or ch in "._-") or "cows.csv"
    (UPLOAD_DIR / f"{stamp}_{safe}").write_bytes(raw)
    cols = COW_COLUMNS + (["date"] if "date" in clean.columns else [])
    save_csv(clean[cols], COWS_FILE)


def load_history() -> list:
    if not HISTORY_FILE.exists():
        return []
    return json.loads(HISTORY_FILE.read_text(encoding="utf-8"))


def append_history(entry: dict):
    history = load_history()
    history.append(entry)
    HISTORY_FILE.write_text(json.dumps(history[-50:], ensure_ascii=False, indent=1), encoding="utf-8")


def clear_history():
    if HISTORY_FILE.exists():
        HISTORY_FILE.unlink()


def list_uploads() -> list:
    return [f for f in UPLOAD_DIR.iterdir() if f.is_file()] if UPLOAD_DIR.exists() else []


def clear_uploads() -> int:
    files = list_uploads()
    for f in files:
        f.unlink()
    return len(files)
