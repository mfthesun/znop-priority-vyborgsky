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


def main():
    command = sys.argv[1] if len(sys.argv) > 1 else "self-check"
    config = json.loads((ROOT / "config/base.json").read_text(encoding="utf-8"))
    if command == "self-check":
        self_check(config)
        spatial_self_check()
        crs_self_check()
        verification_self_check(config)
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
