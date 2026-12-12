import json

import pandas as pd
from scipy.stats import kendalltau, spearmanr

from .indicators import k1_from_area, k2_interval, k2_piecewise, p_index, rank_rows
from .registry import read_csv, write_csv


def calculate_scenario(base, scenario_id, scenario_type, anchors, alpha=0.8, k1_factor=1.0, k2_shift=0, k2_original=False, population_levels=False):
    rows = []
    shifted_anchors = [[time + (k2_shift if index else 0), value] for index, (time, value) in enumerate(anchors)]
    for source in base.to_dict(orient="records"):
        g = source["g_levels_population"] if population_levels else source["g"]
        k1 = k1_from_area(source["verified_area_ha"] / k1_factor)
        k2 = k2_interval(source["travel_minutes"]) if k2_original else k2_piecewise(source["travel_minutes"], shifted_anchors)
        p = p_index(source["v"], g, k1, k2, alpha)
        rows.append({
            "scenario_id": scenario_id,
            "scenario_type": scenario_type,
            "record_id": source["record_id"],
            "znop_id": source["znop_id"],
            "synthetic_flag": source["synthetic_flag"],
            "alpha": alpha,
            "v": source["v"],
            "g": g,
            "k1": k1,
            "k2": k2,
            "p": p,
        })
    rank_rows(rows)
    return rows


def summarize_scenario(rows, base_ranks):
    scenario_ranks = {row["record_id"]: row["rank_all"] for row in rows}
    ids = sorted(base_ranks)
    base = [base_ranks[record_id] for record_id in ids]
    scenario = [scenario_ranks[record_id] for record_id in ids]
    top3 = {record_id for record_id, rank in scenario_ranks.items() if rank <= 3}
    top5 = {record_id for record_id, rank in scenario_ranks.items() if rank <= 5}
    base_top3 = {record_id for record_id, rank in base_ranks.items() if rank <= 3}
    base_top5 = {record_id for record_id, rank in base_ranks.items() if rank <= 5}
    return {
        "scenario_id": rows[0]["scenario_id"],
        "scenario_type": rows[0]["scenario_type"],
        "spearman": spearmanr(base, scenario).statistic,
        "kendall": kendalltau(base, scenario).statistic,
        "top3_overlap": len(top3 & base_top3),
        "top5_overlap": len(top5 & base_top5),
        "top3_ids": ";".join(sorted(top3)),
        "top5_ids": ";".join(sorted(top5)),
        "max_abs_rank_change": max(abs(base_ranks[record_id] - scenario_ranks[record_id]) for record_id in ids),
    }


def run_sensitivity(config, root):
    settings = json.loads((root / "config/indicators.json").read_text(encoding="utf-8"))
    anchors = settings["k2_piecewise_anchors"]
    base = pd.read_csv(root / "data/processed/final_indicators.csv")
    base_ranks = {row["record_id"]: int(row["rank_all"]) for row in read_csv(root / "data/processed/final_indicators.csv")}
    scenarios = []
    for step in range(21):
        alpha = step / 20
        scenarios.append((f"alpha_{alpha:.2f}", "alpha", {"alpha": alpha}))
    for factor in (0.9, 1.1):
        scenarios.append((f"k1_thresholds_{factor:.2f}", "k1_thresholds", {"k1_factor": factor}))
    for shift in (-10, -5, 5, 10):
        scenarios.append((f"k2_shift_{shift:+d}", "k2_scale", {"k2_shift": shift}))
    scenarios.append(("k2_original_intervals", "k2_scale", {"k2_original": True}))
    scenarios.append(("population_levels", "population", {"population_levels": True}))

    values = []
    summary = []
    for scenario_id, scenario_type, parameters in scenarios:
        rows = calculate_scenario(base, scenario_id, scenario_type, anchors, **parameters)
        values.extend(rows)
        summary.append(summarize_scenario(rows, base_ranks))
    write_csv(root / "data/processed/sensitivity_values.csv", values)
    write_csv(root / "outputs/sensitivity_summary.csv", summary)
    return {"scenarios": len(scenarios), "rows": len(values)}
