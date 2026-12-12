import json
import math
import statistics

import geopandas as gpd
import pandas as pd
from shapely import union_all

from .crs import RGIS_MSK64_PROJ4
from .registry import read_csv, write_csv


def valid_minutes(value):
    if value is None:
        return None
    try:
        minutes = float(value)
    except (TypeError, ValueError):
        return None
    return minutes if math.isfinite(minutes) and minutes >= 0 else None


def k2_piecewise(travel_minutes, anchors):
    minutes = valid_minutes(travel_minutes)
    if minutes is None:
        return None
    points = [(float(time), float(value)) for time, value in anchors]
    if minutes <= points[0][0]:
        return points[0][1]
    for (left_time, left_value), (right_time, right_value) in zip(points, points[1:]):
        if minutes <= right_time:
            share = (minutes - left_time) / (right_time - left_time)
            return left_value + share * (right_value - left_value)
    return points[-1][1]


def k2_interval(travel_minutes):
    minutes = valid_minutes(travel_minutes)
    if minutes is None:
        return None
    if minutes <= 15:
        return 1.0
    if minutes <= 60:
        return 0.9
    if minutes <= 90:
        return 0.75
    return 0.6


def run_k2(config, root):
    settings = json.loads((root / "config/indicators.json").read_text(encoding="utf-8"))
    anchors = settings["k2_piecewise_anchors"]
    rows = []
    for source in read_csv(root / "data/processed/accessibility_times.csv"):
        status = source["travel_time_status"]
        minutes = valid_minutes(source["travel_minutes"]) if status == "ok" else None
        k2 = k2_piecewise(minutes, anchors)
        original = k2_interval(minutes)
        missing_reason = ""
        if status != "ok":
            missing_reason = f"travel_time_status={status}"
        elif minutes is None:
            missing_reason = "invalid_travel_minutes"
        rows.append({
            "znop_id": source["znop_id"],
            "travel_minutes": source["travel_minutes"],
            "k2": k2 if k2 is not None else "",
            "k2_original": original if original is not None else "",
            "k2_status": "ok" if k2 is not None else "missing",
            "missing_reason": missing_reason,
        })
    write_csv(root / "data/processed/k2_values.csv", rows)
    return {
        "rows": len(rows),
        "ok": sum(row["k2_status"] == "ok" for row in rows),
        "missing": sum(row["k2_status"] == "missing" for row in rows),
    }


def f_score(row):
    scores = {"нет": 0, "неуд": 0, "есть": 1, "удовл": 1, "хор": 2}
    return sum(scores[row[key].strip().lower()] for key in ("lighting", "coverage", "zones", "maf", "greenery"))


def v_from_f(value):
    value = float(value)
    if not 0 <= value <= 9:
        raise ValueError("F must be between 0 and 9")
    normalized = value / 9
    return 4 * normalized * (1 - normalized)


def k1_from_area(area):
    area = float(area)
    if area < 0 or not math.isfinite(area):
        raise ValueError("Area must be finite and non-negative")
    if area < 2:
        return 0.4
    if area < 10:
        return 0.6
    if area < 20:
        return 0.9
    if area < 40:
        return 1.0
    if area < 60:
        return 0.9
    if area < 100:
        return 0.6
    return 0.4


def g_from_values(green_area_m2, population):
    if population is None or not math.isfinite(float(population)) or population <= 0:
        return None, None
    provision = float(green_area_m2) / float(population)
    return provision, 1.0 if provision < 12 else 0.5


def p_index(v, g, k1, k2, alpha=0.8):
    if any(value is None for value in (v, g, k1, k2)):
        return None
    return (alpha * float(v) + (1 - alpha) * float(g)) * float(k1) * float(k2)


def green_union_area(geometries, buffer_geometry):
    parts = [geometry.intersection(buffer_geometry) for geometry in geometries if geometry and not geometry.is_empty]
    parts = [geometry for geometry in parts if not geometry.is_empty]
    return union_all(parts).area if parts else 0.0


def rank_rows(rows, value_field="p", rank_field="rank_all"):
    ranked_indices = sorted(
        (index for index, row in enumerate(rows) if row[value_field] is not None),
        key=lambda index: (-rows[index][value_field], rows[index]["record_id"]),
    )
    for rank, index in enumerate(ranked_indices, 1):
        rows[index][rank_field] = rank


def run_indicators(config, root):
    settings = json.loads((root / "config/indicators.json").read_text(encoding="utf-8"))
    candidates = gpd.read_file(root / "data/processed/registry_verified.gpkg", layer="registry_candidates")
    registry = gpd.read_file(root / "data/processed/registry_verified.gpkg", layer="registry_all")
    green = registry[~registry["candidate_status"].isin(["excluded_street_greening", "excluded_boulevard"])].copy()
    green["geometry"] = green.geometry.make_valid()
    buildings = gpd.read_file(root / "data/processed/residential_buildings.gpkg").to_crs(candidates.crs)
    district = gpd.read_file(root / "data/interim/mapinfo.gpkg", layer="district_boundary").set_crs(RGIS_MSK64_PROJ4, allow_override=True)
    district_geometry = union_all(district.geometry)
    k2_rows = {row["znop_id"]: row for row in read_csv(root / "data/processed/k2_values.csv")}
    observations = [row for row in read_csv(root / config["pilot_observations"]) if row["znop_id"] != "3093"]
    observed_f = [f_score(row) for row in observations]
    synthetic_f = statistics.median(observed_f)
    synthetic_ids = set(settings["synthetic_znop_ids"])

    rows = []
    for _, feature in candidates.iterrows():
        znop_id = str(feature["znop_id"])
        buffer_geometry = feature.geometry.buffer(settings["buffer_m"])
        union_area = green_union_area(green.geometry, buffer_geometry)
        accounted_green = union_area * settings["green_area_factor"]
        inside = buildings[buildings.geometry.covered_by(buffer_geometry)]
        population = pd.to_numeric(inside["population_building_count"], errors="coerce").fillna(0).sum()
        population_levels = pd.to_numeric(inside["population_levels_scenario"], errors="coerce").fillna(0).sum()
        provision, g = g_from_values(accounted_green, population)
        provision_levels, g_levels = g_from_values(accounted_green, population_levels)
        k1 = k1_from_area(feature["verified_area_ha"])
        k2 = float(k2_rows[znop_id]["k2"])
        shared = {
            "znop_id": znop_id,
            "name_location": feature["name_location"],
            "mo": feature["mo"],
            "verified_area_ha": feature["verified_area_ha"],
            "okn_status": feature["okn_status"],
            "candidate_status": feature["candidate_status"],
            "buffer_m": settings["buffer_m"],
            "green_union_area_m2": union_area,
            "green_area_m2": accounted_green,
            "population_count": population,
            "population_levels": population_levels,
            "provision_m2_per_person": provision,
            "g": g,
            "provision_levels_m2_per_person": provision_levels,
            "g_levels_population": g_levels,
            "population_outside_pilot_buildings": int((inside["mo"].fillna("") == "").sum()),
            "buffer_outside_district_share": 1 - buffer_geometry.intersection(district_geometry).area / buffer_geometry.area,
            "green_area_scope": "vyborgsky_district_only",
            "population_scope": "three_pilot_mo_only",
            "population_estimate": "true",
            "k1": k1,
            "k2": k2,
            "travel_minutes": k2_rows[znop_id]["travel_minutes"],
        }
        feature_observations = [row for row in observations if row["znop_id"] == znop_id]
        scenarios = feature_observations or [None]
        for observation in scenarios:
            synthetic = observation is None
            if synthetic != (znop_id in synthetic_ids):
                raise ValueError(f"Observation/synthetic mismatch for {znop_id}")
            f = synthetic_f if synthetic else f_score(observation)
            v = v_from_f(f)
            row = dict(shared)
            row.update({
                "record_id": znop_id if synthetic else observation["pilot_id"],
                "f": f,
                "f_normalized": f / 9,
                "v": v,
                "p": p_index(v, g, k1, k2, settings["alpha"]),
                "p_levels_population": p_index(v, g_levels, k1, k2, settings["alpha"]),
                "synthetic_flag": str(synthetic).lower(),
                "synthetic_method": settings["synthetic_method"] if synthetic else "",
                "survey_date": "" if synthetic else observation["survey_date"],
                "survey_date_precision": "" if synthetic else observation["survey_date_precision"],
                "missing_reason": "no_field_survey__synthetic_scenario" if synthetic else "",
            })
            rows.append(row)
    rank_rows(rows)
    rank_rows([row for row in rows if row["synthetic_flag"] == "false"], rank_field="rank_observed")
    write_csv(root / "data/processed/final_indicators.csv", rows)
    return {
        "rows": len(rows),
        "physical_znop": len(candidates),
        "synthetic": sum(row["synthetic_flag"] == "true" for row in rows),
        "observed": sum(row["synthetic_flag"] == "false" for row in rows),
    }
