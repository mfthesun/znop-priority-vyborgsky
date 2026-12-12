import time

import geopandas as gpd
import requests
from shapely.geometry import shape

MO_RELATIONS = {
    "Сампсониевское": 1138534,
    "Светлановское": 1180979,
    "Шувалово-Озерки": 1181032,
}
NOMINATIM_LOOKUP_URL = "https://nominatim.openstreetmap.org/lookup"


def fetch_mo_boundaries(root):
    rows = []
    for index, (mo, relation_id) in enumerate(MO_RELATIONS.items()):
        response = requests.get(
            NOMINATIM_LOOKUP_URL,
            params={"osm_ids": f"R{relation_id}", "format": "jsonv2", "polygon_geojson": 1},
            headers={"User-Agent": "znop-priority-academic-research/1.0"},
            timeout=30,
        )
        response.raise_for_status()
        item = response.json()[0]
        rows.append({"mo": mo, "osm_relation": relation_id, "geometry": shape(item["geojson"])})
        if index + 1 < len(MO_RELATIONS):
            time.sleep(1.1)
    boundaries = gpd.GeoDataFrame(rows, geometry="geometry", crs="EPSG:4326")
    if not boundaries.geometry.is_valid.all():
        raise ValueError("Invalid MO boundary geometry")
    output_dir = root / "data/processed"
    output_dir.mkdir(parents=True, exist_ok=True)
    boundaries.to_file(output_dir / "mo_boundaries.gpkg", layer="mo_boundaries", driver="GPKG")
    raw_dir = root / "data/raw/osm"
    raw_dir.mkdir(parents=True, exist_ok=True)
    boundaries.to_file(raw_dir / "mo_boundaries.geojson", driver="GeoJSON")
    return boundaries
