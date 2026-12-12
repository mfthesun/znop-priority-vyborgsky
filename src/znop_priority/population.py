import re

import geopandas as gpd
from pyrosm import OSM
from shapely.geometry import Point

from .registry import read_csv, write_csv

RESIDENTIAL_TYPES = {
    "apartments", "residential", "house", "detached", "semidetached_house",
    "terrace", "dormitory", "bungalow",
}


def parse_levels(value):
    if not value:
        return 1.0
    match = re.search(r"\d+(?:[.,]\d+)?", str(value))
    return float(match.group(0).replace(",", ".")) if match else 1.0


def fetch_mo_buildings(mo, root):
    south, west, north, east = mo.geometry.bounds
    pad = 0.006
    osm = OSM(str(root / "data/raw/osm/northwestern-fed-district.osm.pbf"), bounding_box=[south - pad, west - pad, north + pad, east + pad])
    elements = osm.get_data_by_custom_criteria(
        osm_keys_to_keep=["building"],
        custom_filter={"building": list(RESIDENTIAL_TYPES)},
        keep_nodes=False,
        keep_relations=False,
        keep_other_tags=False,
        tags_as_columns=["building", "building:levels", "name", "addr:street", "addr:housenumber"],
    )
    rows = []
    for _, element in elements.iterrows():
        building_type = element["building"].lower()
        if building_type not in RESIDENTIAL_TYPES:
            continue
        rows.append({
            "osm_type": element["osm_type"],
            "osm_id": element["id"],
            "building": building_type,
            "levels": parse_levels(element["building:levels"]),
            "name": element["name"] if isinstance(element["name"], str) else "",
            "addr_street": element["addr:street"] if isinstance(element["addr:street"], str) else "",
            "addr_housenumber": element["addr:housenumber"] if isinstance(element["addr:housenumber"], str) else "",
            "geometry": element.geometry.centroid,
        })
    return rows


def allocate_population(buildings, official):
    buildings = buildings.copy()
    buildings["population_building_count"] = 0.0
    buildings["population_levels_scenario"] = 0.0
    buildings["population_estimate"] = "true"
    buildings["population_model"] = "rostat_2024_mo_building_count"
    model = []
    for mo, population in official.items():
        indices = buildings.index[buildings["mo"] == mo]
        count = len(indices)
        if not count:
            raise ValueError(f"No residential buildings for {mo}")
        level_weight = buildings.loc[indices, "levels"].sum()
        buildings.loc[indices, "population_building_count"] = population / count
        buildings.loc[indices, "population_levels_scenario"] = population * buildings.loc[indices, "levels"] / level_weight
        model.append({
            "mo": mo,
            "population": population,
            "reference_date": "2024-01-01",
            "building_count": count,
            "level_weight_sum": level_weight,
        })
    return buildings, model


def run_population(config, root):
    mo = gpd.read_file(root / "data/processed/mo_boundaries.gpkg")
    official = {row["mo"]: int(row["population"]) for row in read_csv(root / "config/population_mo.csv")}
    rows = []
    for _, boundary in mo.iterrows():
        rows.extend(fetch_mo_buildings(boundary, root))
    buildings = gpd.GeoDataFrame(rows, geometry="geometry", crs="EPSG:4326")
    buildings = buildings.drop_duplicates(subset=["osm_type", "osm_id"]).reset_index(drop=True)
    buildings = gpd.sjoin(buildings, mo, how="left", predicate="within").drop(columns=["index_right"])
    buildings["mo"] = buildings["mo"].fillna("")
    buildings, model = allocate_population(buildings, official)
    write_csv(root / "data/processed/residential_buildings.csv", buildings.drop(columns="geometry").to_dict(orient="records"))
    write_csv(root / "data/processed/population_mo_model.csv", model)
    buildings.to_file(root / "data/processed/residential_buildings.gpkg", layer="residential_buildings", driver="GPKG")
    return {"residential_buildings": len(buildings), "mo_models": model}
