import numpy as np
import pandas as pd
from scipy.optimize import linprog

from data_io import GROUPS, GROUP_NAMES

TOL = 1e-6


def nutrients(ration: dict, feeds: pd.DataFrame) -> dict:
    f = feeds.set_index("feed_name")
    kg = pd.Series(ration, dtype=float).reindex(f.index).fillna(0.0)
    dm = float((kg * f["dm_kg"]).sum())
    conc_dm = float((kg * f["dm_kg"] * f["is_concentrate"]).sum())
    return {
        "cost": round(float((kg * f["price_rub_kg"]).sum()), 2),
        "energy": round(float((kg * f["energy_mj"]).sum()), 2),
        "protein": round(float((kg * f["protein_g"]).sum()), 1),
        "dm": round(dm, 2),
        "conc_share": round(conc_dm / dm, 3) if dm > 0 else 0.0,
        "concentrates_kg": round(float((kg * f["is_concentrate"]).sum()), 2),
    }


def check_norms(nutr: dict, norm: dict) -> list:
    problems = []
    if nutr["energy"] < norm["energy_min"] * 0.998:
        problems.append(f"энергия {nutr['energy']} МДж < нормы {norm['energy_min']}")
    if nutr["protein"] < norm["protein_min"] * 0.998:
        problems.append(f"протеин {nutr['protein']} г < нормы {norm['protein_min']}")
    if nutr["dm"] < norm["dm_min"] - 0.01:
        problems.append(f"сухое вещество {nutr['dm']} кг < нормы {norm['dm_min']}")
    if nutr["dm"] > norm["dm_max"] + 0.01:
        problems.append(f"сухое вещество {nutr['dm']} кг > максимума {norm['dm_max']}")
    if nutr["conc_share"] > norm["conc_share_max"] + 0.001:
        problems.append(f"доля концентратов {nutr['conc_share']:.0%} > {norm['conc_share_max']:.0%}")
    return problems


def optimize_ration(feeds: pd.DataFrame, norm: dict):
    price = feeds["price_rub_kg"].to_numpy(float)
    energy = feeds["energy_mj"].to_numpy(float)
    protein = feeds["protein_g"].to_numpy(float)
    dm = feeds["dm_kg"].to_numpy(float)
    conc = feeds["is_concentrate"].to_numpy(float)
    A_ub = [
        -energy,
        -protein,
        -dm,
        dm,
        dm * conc - norm["conc_share_max"] * dm,
    ]
    b_ub = [-norm["energy_min"], -norm["protein_min"], -norm["dm_min"], norm["dm_max"], 0.0]
    bounds = list(zip(feeds["min_kg"], feeds["max_kg"]))

    res = linprog(price, A_ub=np.array(A_ub), b_ub=np.array(b_ub), bounds=bounds, method="highs")
    if res.status == 2:
        return None, "ограничения несовместимы: при заданных кормах и лимитах нельзя выполнить все нормы"
    if not res.success:
        return None, f"решатель не нашёл решение ({res.message})"

    ration = {name: round(float(v), 3) for name, v in zip(feeds["feed_name"], res.x) if v > TOL}
    return ration, None


def calculate(cows: pd.DataFrame, feeds: pd.DataFrame, norms: pd.DataFrame,
              base: pd.DataFrame, days: int = 30, red_cost_per_kg: float = 15.0) -> dict:
    alerts = []
    groups = []
    norms_by_group = norms.set_index("group").to_dict("index")

    for g in GROUPS:
        herd = cows[cows["group"] == g]
        count = int(len(herd))
        norm = norms_by_group[g]
        avg_milk = round(float(herd["milk_kg_day"].mean()), 2) if count else 0.0

        base_ration = dict(base[base["group"] == g][["feed_name", "kg"]].values)
        unknown = [name for name in base_ration if name not in set(feeds["feed_name"])]
        if unknown:
            alerts.append({"level": "warning", "group": g,
                           "text": f"{GROUP_NAMES[g]}: в исходном рационе корма, которых нет в справочнике: {', '.join(unknown)}"})
        base_n = nutrients(base_ration, feeds)
        base_problems = check_norms(base_n, norm)

        opt_ration, reason = optimize_ration(feeds, norm)
        item = {
            "group": g,
            "name": GROUP_NAMES[g],
            "count": count,
            "avg_milk": avg_milk,
            "avg_fat": round(float(herd["fat_pct"].mean()), 2) if count else 0.0,
            "avg_protein": round(float(herd["protein_pct"].mean()), 2) if count else 0.0,
            "norm": {k: float(v) for k, v in norm.items()},
            "base": {"ration": base_ration, **base_n, "problems": base_problems},
            "feasible": opt_ration is not None,
            "reason": reason,
        }

        if count == 0:
            alerts.append({"level": "warning", "group": g,
                           "text": f"{GROUP_NAMES[g]}: в группе нет ни одной коровы"})
        if base_problems:
            alerts.append({"level": "warning", "group": g,
                           "text": f"{GROUP_NAMES[g]}: исходный рацион не соответствует нормам - " + "; ".join(base_problems)})

        if opt_ration is None:
            alerts.append({"level": "danger", "group": g,
                           "text": f"{GROUP_NAMES[g]}: допустимый рацион составить невозможно - {reason}"})
            item["opt"] = None
            item["saving_head_day"] = 0.0
            item["saving_pct"] = 0.0
        else:
            opt_n = nutrients(opt_ration, feeds)
            opt_problems = check_norms(opt_n, norm)
            if opt_problems:
                alerts.append({"level": "danger", "group": g,
                               "text": f"{GROUP_NAMES[g]}: результат нарушает нормы - " + "; ".join(opt_problems)})
            item["opt"] = {"ration": opt_ration, **opt_n, "problems": opt_problems}
            saving = base_n["cost"] - opt_n["cost"]
            item["saving_head_day"] = round(saving, 2)
            item["saving_pct"] = round(saving / base_n["cost"] * 100, 2) if base_n["cost"] else 0.0
            if saving < 0:
                alerts.append({"level": "info", "group": g,
                               "text": f"{GROUP_NAMES[g]}: полноценный рацион дороже исходного на {-saving:.2f} руб./гол. — "
                                       "исходный рацион недокармливает животных"})

        cost_now = item["opt"]["cost"] if item["opt"] else base_n["cost"]
        item["cost_per_kg_milk_base"] = round(base_n["cost"] / avg_milk, 2) if avg_milk else 0.0
        item["cost_per_kg_milk_opt"] = round(cost_now / avg_milk, 2) if avg_milk else 0.0
        item["base_total_day"] = round(base_n["cost"] * count, 2)
        item["opt_total_day"] = round(cost_now * count, 2)
        if count and item["cost_per_kg_milk_opt"] > red_cost_per_kg:
            alerts.append({"level": "danger", "group": g,
                           "text": f"{GROUP_NAMES[g]}: красная зона — корма на 1 кг молока {item['cost_per_kg_milk_opt']} руб. "
                                   f"(порог {red_cost_per_kg} руб.)"})
        groups.append(item)

    base_day = sum(x["base_total_day"] for x in groups)
    opt_day = sum(x["opt_total_day"] for x in groups)
    milk_day = float(cows["milk_kg_day"].sum())
    summary = {
        "herd": int(len(cows)),
        "days": days,
        "base_day": round(base_day, 2),
        "opt_day": round(opt_day, 2),
        "base_period": round(base_day * days, 2),
        "opt_period": round(opt_day * days, 2),
        "saving_day": round(base_day - opt_day, 2),
        "saving_period": round((base_day - opt_day) * days, 2),
        "saving_year": round((base_day - opt_day) * 365, 2),
        "saving_pct": round((base_day - opt_day) / base_day * 100, 2) if base_day else 0.0,
        "cost_per_kg_milk_base": round(base_day / milk_day, 2) if milk_day else 0.0,
        "cost_per_kg_milk_opt": round(opt_day / milk_day, 2) if milk_day else 0.0,
        "all_feasible": all(x["feasible"] for x in groups),
    }
    return {"summary": summary, "groups": groups, "alerts": alerts}
