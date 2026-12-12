import geopandas as gpd
import pandas as pd

from .crs import RGIS_MSK64_PROJ4
from .legal import read_law_city_znop, read_law_local_znop
from .osm_inputs import fetch_mo_boundaries
from .registry import parse_area, read_csv, write_csv

PILOT_MO = {"Шувалово-Озерки", "Светлановское", "Сампсониевское"}
VERIFIED_OKN_CLEAR = {"3214", "3022", "3023", "3092", "36-13-8"}
VERIFIED_OKN_GRID = {"3092", "36-13-8"}


def normalize_text(value):
    return " ".join(str(value).lower().replace("ё", "е").split())


def assign_city_mo(city, mo):
    city = city.copy()
    mo = mo.to_crs(city.crs)
    assignments = []
    for geometry in city.geometry:
        best_mo = ""
        best_area = 0.0
        for _, boundary in mo.iterrows():
            area = geometry.intersection(boundary.geometry).area
            if area > best_area:
                best_mo = boundary["mo"]
                best_area = area
        assignments.append((best_mo, best_area / geometry.area if geometry.area else 0.0, best_mo in PILOT_MO))
    city["mo"] = [value[0] for value in assignments]
    city["mo_intersection_share"] = [value[1] for value in assignments]
    city["in_pilot_scope"] = [str(value[2]).lower() for value in assignments]
    city["mo_assignment_rule"] = "max_intersection_area"
    return city


def load_mapinfo_registry(root, mo):
    frames = []
    for layer in ("znop_city", "znop_local"):
        frame = gpd.read_file(root / "data/interim/mapinfo.gpkg", layer=layer)
        frame = frame.set_crs(RGIS_MSK64_PROJ4, allow_override=True)
        frame["mapinfo_layer"] = layer
        frames.append(frame)
    city = assign_city_mo(frames[0], mo)
    local = frames[1].copy()
    local["mo"] = local["Муниципальное_образование"].fillna("").str.replace("муниципальный округ ", "", regex=False)
    local["mo_intersection_share"] = None
    local["in_pilot_scope"] = local["mo"].isin(PILOT_MO).map(str).str.lower()
    local["mo_assignment_rule"] = "mapinfo_attribute"
    return pd.concat([city, local], ignore_index=True)


def law_lookup(root, config):
    city = read_law_city_znop(root / config["law_430_85_docx"], ids=None)
    local = read_law_local_znop(root / config["law_430_85_docx"], ids=None)
    return {**city, **local}


def run_district(config, root):
    mo = fetch_mo_boundaries(root)
    registry = load_mapinfo_registry(root, mo)
    laws = law_lookup(root, config)
    passports = read_csv(root / "data/processed/passport_registry.csv")
    passport_by_id = {row["znop_id"]: row for row in passports if row["znop_id"]}
    passport_by_name = {normalize_text(row["name_location"]): row for row in passports if row["name_location"]}
    approval = {row["znop_id"]: row for row in read_csv(root / "outputs/registry_approval.csv")}

    rows = []
    for _, feature in registry.iterrows():
        znop_id = str(feature["Номер_ЗНОП"]).strip()
        name = feature["Наименование_местоположение"]
        passport = passport_by_id.get(znop_id) or passport_by_name.get(normalize_text(name))
        legal = laws.get(znop_id)
        accepted = approval.get(znop_id)
        category = passport["category"] if passport else "ЗНОП"
        if legal:
            area = legal["area_ha"]
            area_source = "law_430_85"
        elif passport:
            area = parse_area(passport["area_m2"]) / 10000
            area_source = "passport"
        else:
            area = parse_area(feature["Площадь_га_ориентировочная"])
            area_source = "mapinfo"
        okn_status = "not_okn_in_rgis" if znop_id in VERIFIED_OKN_CLEAR else "pending_official_check"
        if accepted:
            okn_status = "confirmed_okn" if znop_id == "3093" else "not_okn_in_rgis"
        candidate_status = "candidate" if okn_status == "not_okn_in_rgis" else "pending_okn"
        if accepted:
            candidate_status = accepted["candidate_status"]
        if "БУЛЬВАРЫ" in category:
            candidate_status = "excluded_boulevard"
        elif "УО" in category:
            candidate_status = "excluded_street_greening"
        elif znop_id == "3214":
            candidate_status = "excluded_scope_whole_udelny_park_primorsky"
        elif area < 2:
            candidate_status = "excluded_area"
        elif feature["in_pilot_scope"] != "true":
            candidate_status = "excluded_outside_pilot"
        rows.append({
            "znop_id": znop_id,
            "name_location": name,
            "mo": feature["mo"],
            "mo_intersection_share": feature["mo_intersection_share"],
            "mo_assignment_rule": feature["mo_assignment_rule"],
            "in_pilot_scope": feature["in_pilot_scope"],
            "verified_area_ha": area,
            "area_source": area_source,
            "mapinfo_area_ha": parse_area(feature["Площадь_га_ориентировочная"]),
            "mapinfo_scheme": feature["Номер_схемы"],
            "mapinfo_basis": feature["Основание"],
            "mapinfo_layer": feature["mapinfo_layer"],
            "law_match_status": "match" if legal else "missing",
            "passport_match_status": "match" if passport else "missing",
            "passport_category": category,
            "balance_holder": passport["balance_holder"] if passport else "",
            "okn_status": okn_status,
            "candidate_status": candidate_status,
            "verification_status": accepted["verification_status"] if accepted else ("rgis_okn_spatial_grid_verified" if znop_id in VERIFIED_OKN_GRID else "preliminary_pending_okn"),
            "geometry_status": accepted["geometry_status"] if accepted else "source_geometry_pending_official_check",
            "geometry": feature.geometry,
        })
    registry = gpd.GeoDataFrame(rows, geometry="geometry", crs=RGIS_MSK64_PROJ4)
    candidates = registry[registry["candidate_status"].isin(["candidate", "candidate_parent_scenario", "pending_okn"])].copy()
    excluded = registry[registry["candidate_status"].str.startswith("excluded_")].copy()
    write_csv(root / "data/processed/registry_all.csv", registry.drop(columns="geometry").to_dict(orient="records"))
    write_csv(root / "data/processed/registry_candidates.csv", candidates.drop(columns="geometry").to_dict(orient="records"))
    write_csv(root / "outputs/excluded_district.csv", excluded.drop(columns="geometry").to_dict(orient="records"))
    registry.to_file(root / "data/processed/registry_verified.gpkg", layer="registry_all", driver="GPKG")
    candidates.to_file(root / "data/processed/registry_verified.gpkg", layer="registry_candidates", driver="GPKG")
    excluded.to_file(root / "data/processed/registry_verified.gpkg", layer="registry_excluded", driver="GPKG")
    return {
        "district_objects": len(registry),
        "candidates": len(candidates),
        "excluded": len(excluded),
        "pending_okn": int((registry["okn_status"] == "pending_official_check").sum()),
    }
