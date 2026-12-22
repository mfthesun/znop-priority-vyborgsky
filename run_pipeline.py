import json
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def self_check(config):
    from src.znop_priority import registry

    assert registry.after_label(["a", "label", "value"], "label") == "value"
    assert registry.parse_area("25 000") == 25000.0
    assert registry.parse_area("34 169,5") == 34169.5
    assert registry.parse_area("-") is None

    passports = registry.load_passports(Path(config["passports_zip"]))
    assert len(passports) == 300, len(passports)
    by_id = {row["znop_id"]: row for row in passports if row["znop_id"]}
    assert by_id["3129"]["area_m2"] == 25000.0
    assert by_id["3267"]["area_m2"] == 16530.0
    assert "ОКН" in by_id["3093"]["okn_passport"]
    assert by_id["3076"]["balance_holder"] == "АО «СПП «Выборгское»"

    control = registry.build_control_rows(
        passports,
        registry.read_csv(ROOT / config["pilot_observations"]),
    )
    assert len(control) == 14
    assert {row["survey_date"] for row in control} == {"2026-09"}
    assert {row["survey_date_precision"] for row in control} == {"month"}
    assert next(row for row in control if row["pilot_id"] == "3076-N")["parent_znop_id"] == "3076"
    assert next(row for row in control if row["pilot_id"] == "3076-S")["parent_znop_id"] == "3076"
    print("PASS: 300 passports, 14 pilot rows, September 2026, control values")


def spatial_self_check():
    path = ROOT / "data/processed/registry_control.gpkg"
    assert path.exists(), f"Missing {path}"
    ids = set()
    with sqlite3.connect(path) as connection:
        layers = [row[0] for row in connection.execute(
            "SELECT table_name FROM gpkg_contents WHERE table_name LIKE 'control_znop_%'"
        )]
        assert layers, "No control layers"
        for layer in layers:
            for (value,) in connection.execute(f'SELECT "Номер_ЗНОП" FROM "{layer}"'):
                ids.add(str(value).strip())
    expected = {"3003", "3076", "3077", "3078", "3081", "3093", "3097", "3103", "3105", "3107", "3129", "3171", "3267"}
    assert ids == expected, (sorted(ids), sorted(expected - ids))
    from src.znop_priority.registry import read_csv
    control = read_csv(ROOT / "data/processed/registry_control.csv")
    row_3078 = next(row for row in control if row["znop_id"] == "3078")
    assert float(row_3078["mapinfo_area_ha"]) == 2.4698
    assert row_3078["area_comparison"] == "differs"
    assert {row["source_crs_status"] for row in control} == {"unknown_nonearth"}
    print("PASS: 13 control geometries and MapInfo discrepancies in GeoPackage/CSV")


def crs_self_check():
    from src.znop_priority.registry import read_csv

    for name in ("registry_control_msk64.gpkg", "registry_control_wgs84.gpkg"):
        assert (ROOT / "data/processed" / name).exists(), f"Missing {name}"
    with sqlite3.connect(ROOT / "data/processed/registry_control_wgs84.gpkg") as connection:
        assert connection.execute("SELECT srs_id FROM gpkg_contents WHERE table_name='control_znop_city'").fetchone()[0] == 4326
        assert connection.execute("SELECT COUNT(*) FROM control_znop_city").fetchone()[0] == 13
    geojson = json.loads((ROOT / "outputs/registry_control_wgs84.geojson").read_text(encoding="utf-8"))
    assert len(geojson["features"]) == 13
    report = read_csv(ROOT / "data/processed/crs_validation_report.csv")
    assert len(report) == 3
    assert all(row["centroid_inside_osm_bbox"] == "true" for row in report)
    assert all(float(row["distance_to_osm_point_m"]) <= 100 for row in report)
    control = read_csv(ROOT / "data/processed/registry_control.csv")
    assert {row["assigned_crs"] for row in control} == {"RGIS EPSG:99781"}
    row_3107 = next(row for row in control if row["znop_id"] == "3107")
    assert abs(float(row_3107["wgs84_centroid_lon"]) - 30.346014718) < 1e-8
    assert abs(float(row_3107["wgs84_centroid_lat"]) - 59.962994482) < 1e-8
    print("PASS: RGIS MSK-64 assigned, WGS 84 and three OSM controls verified")


def verification_self_check(config):
    from src.znop_priority.legal import read_law_city_znop
    from src.znop_priority.registry import read_csv

    law = read_law_city_znop(ROOT / config["law_430_85_docx"])
    assert len(law) == 13
    assert law["3267"]["area_ha"] == 2.0270
    assert law["3078"]["area_ha"] == 2.4698
    assert law["3171"]["area_ha"] == 9.4043
    control = read_csv(ROOT / "data/processed/registry_control.csv")
    assert len(control) == 14
    assert all(float(row["law_area_ha"]) == float(row["rgis_area_ha"]) for row in control)
    assert {row["law_revision_date"] for row in control} == {"2026-06-29"}
    assert {row["law_effective_date"] for row in control} == {"2026-07-12"}
    row_3267 = next(row for row in control if row["znop_id"] == "3267")
    assert row_3267["candidate_status"] == "candidate"
    assert row_3267["okn_review_status"] == "resolved_not_okn_in_rgis__passport_discrepancy"
    assert "area_below_2ha" not in row_3267["control_exclusion_reason"]
    row_3093 = next(row for row in control if row["znop_id"] == "3093")
    assert row_3093["candidate_status"] == "excluded_okn"
    parts_3076 = [row for row in control if row["znop_id"] == "3076"]
    assert len(parts_3076) == 2
    assert {row["candidate_status"] for row in parts_3076} == {"candidate_parent_scenario"}
    assert {row["geometry_status"] for row in parts_3076} == {"parent_only__no_split_scheme"}
    excluded = read_csv(ROOT / "outputs/excluded.csv")
    assert len(excluded) == 123
    assert all("pending" not in row["reason"] for row in excluded)
    approval = read_csv(ROOT / "outputs/registry_approval.csv")
    assert len(approval) == 14
    print("PASS: final candidates, 3267 eligible, 3076 parent scenarios, 123 exclusions")


def inputs_self_check():
    import geopandas as gpd
    from src.znop_priority.registry import read_csv

    mo = gpd.read_file(ROOT / "data/processed/mo_boundaries.gpkg")
    assert len(mo) == 3
    assert mo.geometry.is_valid.all()
    assert set(mo["mo"]) == {"Шувалово-Озерки", "Светлановское", "Сампсониевское"}
    registry = read_csv(ROOT / "data/processed/registry_all.csv")
    assert len(registry) == 584
    candidates = read_csv(ROOT / "data/processed/registry_candidates.csv")
    assert len(candidates) == 16
    assert all(row["in_pilot_scope"] == "true" for row in candidates)
    assert all(float(row["verified_area_ha"]) >= 2 for row in candidates)
    assert all("P" not in row for row in candidates)
    assert next(row for row in registry if row["znop_id"] == "3093")["candidate_status"] == "excluded_okn"
    excluded_udelny = next(row for row in registry if row["znop_id"] == "3214")
    assert excluded_udelny["candidate_status"] == "excluded_scope_whole_udelny_park_primorsky"
    for clear_id in ("3022", "3023"):
        assert next(row for row in registry if row["znop_id"] == clear_id)["candidate_status"] == "candidate"
    for verified_id in ("3092", "36-13-8"):
        verified = next(row for row in registry if row["znop_id"] == verified_id)
        assert verified["candidate_status"] == "candidate"
        assert verified["okn_status"] == "not_okn_in_rgis"
        assert verified["verification_status"] == "rgis_okn_spatial_grid_verified"
    parts = [row for row in registry if row["znop_id"] == "3076"]
    assert len(parts) == 1
    assert parts[0]["candidate_status"] == "candidate_parent_scenario"
    print("PASS: 3 MO boundaries, 584 district objects, candidate filters")


def population_self_check():
    from src.znop_priority.population import allocate_population
    from src.znop_priority.registry import read_csv

    official = {row["mo"]: int(row["population"]) for row in read_csv(ROOT / "config/population_mo.csv")}
    assert official == {"Шувалово-Озерки": 116146, "Светлановское": 89796, "Сампсониевское": 39068}
    buildings = read_csv(ROOT / "data/processed/residential_buildings.csv")
    assert buildings
    assert all(row["population_estimate"] == "true" for row in buildings)
    model = read_csv(ROOT / "data/processed/population_mo_model.csv")
    for row in model:
        allocated = sum(float(building["population_building_count"]) for building in buildings if building["mo"] == row["mo"])
        assert abs(allocated - int(row["population"])) < 0.01, (row["mo"], allocated, row["population"])
    print("PASS: Rosstat 2024 MO totals preserved by building allocation")


def accessibility_self_check():
    from src.znop_priority.accessibility import earliest_arrival

    graph = {
        "A": [("B", "transit", 43200, 44400, 600, "trip1")],
        "B": [("C", "transit", 44700, 45300, 600, "trip1")],
    }
    best = earliest_arrival(graph, "A", 43200)
    assert best["C"] == 45300
    graph["A"].append(("D", "walk", None, None, 72, "walk1"))
    graph.setdefault("D", []).append(("C", "walk", None, None, 72, "walk2"))
    best = earliest_arrival(graph, "A", 43200)
    assert best["C"] == 43344
    print("PASS: scheduled wait, transit and walking graph")


def indicators_self_check():
    import math
    import tempfile
    from src.znop_priority.indicators import k2_interval, k2_piecewise, run_k2
    from src.znop_priority.registry import read_csv

    expected_anchors = [[0, 1.0], [15, 0.9], [60, 0.75], [90, 0.6]]
    anchors = json.loads((ROOT / "config/indicators.json").read_text(encoding="utf-8"))["k2_piecewise_anchors"]
    assert anchors == expected_anchors, anchors
    expected = {0: 1.0, 7.5: 0.95, 15: 0.9, 37.5: 0.825, 60: 0.75, 75: 0.675, 90: 0.6, 120: 0.6}
    for minutes, value in expected.items():
        assert math.isclose(k2_piecewise(minutes, anchors), value, abs_tol=1e-12), minutes
    for boundary in (15, 60, 90):
        epsilon = 1e-8
        assert math.isclose(
            k2_piecewise(boundary - epsilon, anchors),
            k2_piecewise(boundary + epsilon, anchors),
            abs_tol=1e-9,
        ), boundary
    values = [k2_piecewise(minutes / 2, anchors) for minutes in range(241)]
    assert all(left >= right for left, right in zip(values, values[1:]))
    for invalid in (None, float("nan"), float("inf"), -0.1):
        assert k2_piecewise(invalid, anchors) is None
        assert k2_interval(invalid) is None
    assert k2_interval(15) == 1.0
    assert k2_interval(60) == 0.9
    assert k2_interval(90) == 0.75
    assert k2_interval(90.0001) == 0.6
    print("PASS: K2 anchors, continuity, monotonicity, missing values and original scenario")

    rows = read_csv(ROOT / "data/processed/k2_values.csv")
    source_rows = read_csv(ROOT / "data/processed/accessibility_times.csv")
    assert len(rows) == 17
    assert {row["znop_id"] for row in rows} == {row["znop_id"] for row in source_rows}
    values = [float(row["k2"]) for row in rows]
    assert len(set(values)) == 17
    assert math.isclose(min(values), 0.7720048490701293, abs_tol=1e-12)
    assert math.isclose(max(values), 0.8880300119993776, abs_tol=1e-12)
    assert {row["k2_original"] for row in rows} == {"0.9"}
    assert all(row["k2_status"] == "ok" and not row["missing_reason"] for row in rows)

    with tempfile.TemporaryDirectory() as directory:
        temporary_root = Path(directory)
        (temporary_root / "config").mkdir()
        (temporary_root / "data/processed").mkdir(parents=True)
        (temporary_root / "config/indicators.json").write_text(
            json.dumps({"k2_piecewise_anchors": anchors}), encoding="utf-8"
        )
        (temporary_root / "data/processed/accessibility_times.csv").write_text(
            "znop_id,travel_minutes,travel_time_status\ntest,20,no_data\n", encoding="utf-8"
        )
        run_k2({}, temporary_root)
        missing = read_csv(temporary_root / "data/processed/k2_values.csv")[0]
        assert missing["znop_id"] == "test"
        assert missing["k2"] == "" and missing["k2_original"] == ""
        assert missing["k2_status"] == "missing" and missing["missing_reason"]
    print("PASS: 17 K2 pilot rows, exact range, source IDs and missing travel status")


def final_indicators_self_check():
    import math
    import statistics
    from shapely.geometry import box
    from src.znop_priority.indicators import (
        f_score, g_from_values, green_union_area, k1_from_area, p_index, v_from_f,
    )
    from src.znop_priority.registry import read_csv

    assert f_score({"lighting": "есть", "coverage": "хор", "zones": "нет", "maf": "удовл", "greenery": "хор"}) == 6
    assert math.isclose(v_from_f(4.5), 1.0)
    assert math.isclose(v_from_f(2), 4 * (2 / 9) * (1 - 2 / 9))
    observations = read_csv(ROOT / "config/pilot_observations.csv")
    observed_f = [f_score(row) for row in observations if row["znop_id"] != "3093"]
    assert statistics.median(observed_f) == 5
    expected_k1 = [(1.999, 0.4), (2, 0.6), (9.999, 0.6), (10, 0.9), (20, 1.0), (40, 0.9), (60, 0.6), (100, 0.4)]
    for area, expected in expected_k1:
        assert k1_from_area(area) == expected, area
    assert g_from_values(1199.99, 100) == (11.9999, 1.0)
    assert g_from_values(1200, 100) == (12.0, 0.5)
    assert g_from_values(1200, 0) == (None, None)
    assert g_from_values(1200, None) == (None, None)
    assert math.isclose(p_index(1, 1, 1, 0.8), 0.8)
    assert math.isclose(green_union_area([box(0, 0, 2, 2), box(1, 1, 3, 3)], box(0, 0, 4, 4)), 7.0)

    rows = read_csv(ROOT / "data/processed/final_indicators.csv")
    assert len(rows) == 17
    assert len({row["znop_id"] for row in rows}) == 16
    assert "3214" not in {row["znop_id"] for row in rows}
    synthetic = [row for row in rows if row["synthetic_flag"] == "true"]
    assert {row["znop_id"] for row in synthetic} == {"3022", "3023", "3092", "36-13-8"}
    assert all(float(row["f"]) == 5 for row in synthetic)
    assert all(math.isclose(float(row["v"]), 80 / 81) for row in synthetic)
    assert all(row["synthetic_method"] == "median_F_of_13_observed_scenarios" for row in synthetic)
    assert all(row["rank_observed"] == "" for row in synthetic)
    observed = [row for row in rows if row["synthetic_flag"] == "false"]
    assert len(observed) == 13
    assert all(row["g"] and row["p"] for row in rows)
    assert sorted(int(row["rank_all"]) for row in rows) == list(range(1, 18))
    assert sorted(int(row["rank_observed"]) for row in observed) == list(range(1, 14))
    parts = [row for row in rows if row["znop_id"] == "3076"]
    assert len(parts) == 2
    assert len({(row["g"], row["k1"], row["k2"]) for row in parts}) == 1
    assert len({row["f"] for row in parts}) == 2
    assert len({row["v"] for row in parts}) == 1
    assert math.isclose(float(parts[0]["v"]), v_from_f(2))
    print("PASS: analytic F/V/G/K1/P, union areas, 17 rankings and four synthetic scenarios")


def sensitivity_self_check():
    import math
    from src.znop_priority.registry import read_csv
    from src.znop_priority.sensitivity import run_sensitivity

    assert callable(run_sensitivity)
    values = read_csv(ROOT / "data/processed/sensitivity_values.csv")
    summary = read_csv(ROOT / "outputs/sensitivity_summary.csv")
    assert len(values) == 29 * 17
    assert len(summary) == 29
    assert {row["scenario_type"] for row in summary} == {"alpha", "k1_thresholds", "k2_scale", "population"}
    assert sum(row["scenario_type"] == "alpha" for row in summary) == 21
    assert sum(row["scenario_type"] == "k1_thresholds" for row in summary) == 2
    assert sum(row["scenario_type"] == "k2_scale" for row in summary) == 5
    assert sum(row["scenario_type"] == "population" for row in summary) == 1
    expected_ids = {row["record_id"] for row in read_csv(ROOT / "data/processed/final_indicators.csv")}
    for scenario in {row["scenario_id"] for row in values}:
        assert {row["record_id"] for row in values if row["scenario_id"] == scenario} == expected_ids
    baseline = next(row for row in summary if row["scenario_id"] == "alpha_0.80")
    assert math.isclose(float(baseline["spearman"]), 1.0, abs_tol=1e-12)
    assert math.isclose(float(baseline["kendall"]), 1.0, abs_tol=1e-12)
    assert baseline["top3_overlap"] == "3" and baseline["top5_overlap"] == "5"
    assert all(-1 <= float(row["spearman"]) <= 1 for row in summary)
    assert all(-1 <= float(row["kendall"]) <= 1 for row in summary)
    assert any(row["scenario_id"] == "k2_original_intervals" for row in summary)
    print("PASS: 29 sensitivity scenarios, 493 values, rank correlations and top-3/top-5")


def exports_self_check():
    import math
    from openpyxl import load_workbook
    from PIL import Image
    from src.znop_priority.exports import cache_xlsx, lonlat_to_tile, run_exports, tile_bounds
    from src.znop_priority.registry import read_csv

    assert callable(run_exports)
    assert callable(cache_xlsx)
    assert lonlat_to_tile(0, 0, 0) == (0, 0)
    assert lonlat_to_tile(0, 0, 1) == (1, 1)
    west, south, east, north = tile_bounds(0, 0, 0)
    assert west == -20037508.342789244 and east == 20037508.342789244
    assert south == -20037508.342789244 and north == 20037508.342789244
    checklist = read_csv(ROOT / "outputs/field_survey_checklist.csv")
    assert len(checklist) == 4
    assert {row["znop_id"] for row in checklist} == {"3022", "3023", "3092", "36-13-8"}
    assert all(row["name_location"] and row["street_landmarks"] for row in checklist)
    assert all(59 < float(row["centroid_lat"]) < 61 and 29 < float(row["centroid_lon"]) < 31 for row in checklist)
    geojson = json.loads((ROOT / "outputs/final_ranking.geojson").read_text(encoding="utf-8"))
    assert len(geojson["features"]) == 16
    assert len({feature["properties"]["znop_id"] for feature in geojson["features"]}) == 16
    assert "3214" not in {feature["properties"]["znop_id"] for feature in geojson["features"]}
    workbook = load_workbook(ROOT / "outputs/final_ranking.xlsx", data_only=False)
    assert workbook["Assumptions"]["B2"].value == 0.8
    assert workbook["Assumptions"]["B3"].value == 0.2
    sheet = workbook["Ranking"]
    assert sheet["H2"].value == "=G2/9"
    assert sheet["P2"].value == "=(Assumptions!$B$2*I2+Assumptions!$B$3*K2)*M2*O2"
    assert sheet["P2"].data_type == "f" and sheet["Q2"].data_type == "f"
    assert "Synthetic" in workbook.sheetnames and "Sensitivity" in workbook.sheetnames
    cached = load_workbook(ROOT / "outputs/final_ranking.xlsx", data_only=True)["Ranking"]
    source = read_csv(ROOT / "data/processed/final_indicators.csv")
    by_record = {row["record_id"]: row for row in source}
    for row_index in range(2, 19):
        record_id = cached.cell(row_index, 1).value
        expected = float(by_record[record_id]["p"])
        assert math.isclose(cached.cell(row_index, 16).value, expected, rel_tol=0, abs_tol=1e-12)
        assert cached.cell(row_index, 17).value == int(by_record[record_id]["rank_all"])
    with Image.open(ROOT / "outputs/final_map.png") as image:
        assert image.width >= 2000 and image.height >= 1500
    notebook = json.loads((ROOT / "notebooks/final_analysis.ipynb").read_text(encoding="utf-8"))
    assert notebook["cells"] and notebook["metadata"]["kernelspec"]["language"] == "python"
    print("PASS: XLSX formulas and cached P/ranks, 16 GeoJSON geometries, map, notebook and four field targets")


def ndvi_self_check():
    import math
    import numpy as np
    import rasterio
    from src.znop_priority.ndvi import calculate_ndvi, run_ndvi, scl_valid_mask, to_reflectance
    from src.znop_priority.registry import read_csv

    assert callable(run_ndvi)
    reflectance = to_reflectance(np.array([0, 1000, 2000], dtype=np.uint16))
    assert np.isnan(reflectance[0])
    assert np.isclose(reflectance[1], 0.0)
    assert np.isclose(reflectance[2], 0.1)
    assert math.isclose(calculate_ndvi(0.6, 0.8), 1 / 7)
    assert np.isnan(calculate_ndvi(np.array([0.1]), np.array([-0.1]))[0])
    assert np.isnan(calculate_ndvi(np.array([np.nan]), np.array([0.8]))[0])
    mask = scl_valid_mask(np.arange(12).reshape(3, 4))
    assert mask.sum() == 2
    assert mask[1, 0] and mask[1, 1]

    rows = read_csv(ROOT / "outputs/ndvi_by_znop.csv")
    assert len(rows) == 16
    assert len({row["znop_id"] for row in rows}) == 16
    assert "3214" not in {row["znop_id"] for row in rows}
    assert {row["acquisition_date"] for row in rows} == {"2026-09-07"}
    assert all(row["scl_mask"] == "keep_4_5" for row in rows)
    assert all(row["ndvi_status"] in {"ok", "insufficient_coverage"} for row in rows)
    valid = [row for row in rows if row["ndvi_status"] == "ok"]
    assert valid
    assert all(-1 <= float(row["ndvi_mean"]) <= 1 for row in valid)
    assert all(float(row["valid_fraction"]) >= 0.5 for row in valid)
    assert all(int(row["valid_pixels"]) >= 20 for row in valid)
    geojson = json.loads((ROOT / "outputs/ndvi_by_znop.geojson").read_text(encoding="utf-8"))
    assert len(geojson["features"]) == 16
    with rasterio.open(ROOT / "outputs/ndvi_vyborgsky.tif") as source:
        assert source.crs.to_epsg() == 32636
        assert source.nodata == -9999
        assert source.dtypes == ("float32",)
        values = source.read(1)
        selected = values[values != source.nodata]
        assert selected.size and np.all(selected >= -1) and np.all(selected <= 1)
    print("PASS: NDVI radiometry, SCL mask, 16 objects, GeoJSON and 10 m GeoTIFF")


def main():
    command = sys.argv[1] if len(sys.argv) > 1 else "self-check"
    config = json.loads((ROOT / "config/base.json").read_text(encoding="utf-8"))
    if command == "self-check":
        self_check(config)
        spatial_self_check()
        crs_self_check()
        verification_self_check(config)
        inputs_self_check()
        population_self_check()
        accessibility_self_check()
        indicators_self_check()
        final_indicators_self_check()
        sensitivity_self_check()
        exports_self_check()
        ndvi_self_check()
    elif command == "registry":
        from src.znop_priority.registry import run_registry
        print(run_registry(config, ROOT))
    elif command == "mapinfo":
        from src.znop_priority.registry import prepare_mapinfo
        print(prepare_mapinfo(config, ROOT))
    elif command == "crs":
        from src.znop_priority.crs import run_crs
        print(run_crs(ROOT))
    elif command == "verify-rgis":
        from src.znop_priority.legal import run_rgis_verification
        print(run_rgis_verification(config, ROOT))
    elif command == "district":
        from src.znop_priority.district import run_district
        print(run_district(config, ROOT))
    elif command == "population":
        from src.znop_priority.population import run_population
        print(run_population(config, ROOT))
    elif command == "accessibility":
        from src.znop_priority.accessibility import run_accessibility
        print(run_accessibility(config, ROOT))
    elif command == "k2":
        from src.znop_priority.indicators import run_k2
        print(run_k2(config, ROOT))
    elif command == "indicators":
        from src.znop_priority.indicators import run_indicators
        print(run_indicators(config, ROOT))
    elif command == "sensitivity":
        from src.znop_priority.sensitivity import run_sensitivity
        print(run_sensitivity(config, ROOT))
    elif command == "exports":
        from src.znop_priority.exports import run_exports
        print(run_exports(config, ROOT))
    elif command == "cache-xlsx":
        from src.znop_priority.exports import cache_xlsx
        print(cache_xlsx(config, ROOT))
    elif command == "ndvi":
        from src.znop_priority.ndvi import run_ndvi
        print(run_ndvi(config, ROOT))
    elif command == "stage1":
        from src.znop_priority.crs import run_crs
        from src.znop_priority.legal import run_rgis_verification
        from src.znop_priority.registry import prepare_mapinfo, run_registry
        print(run_registry(config, ROOT))
        print(prepare_mapinfo(config, ROOT))
        print(run_crs(ROOT))
        print(run_rgis_verification(config, ROOT))
    else:
        raise SystemExit(f"Unknown command: {command}")


if __name__ == "__main__":
    main()
