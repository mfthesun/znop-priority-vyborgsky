import json
import math

import geopandas as gpd
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import rasterio
import requests
from matplotlib.colors import Normalize
from matplotlib.cm import ScalarMappable
from matplotlib.patches import Patch
from rasterio.enums import Resampling
from rasterio.features import geometry_mask
from rasterio.transform import from_origin
from rasterio.vrt import WarpedVRT
from shapely.geometry import mapping

from .exports import add_osm_basemap
from .registry import write_csv


def to_reflectance(values, scale=0.0001, offset=-0.1):
    values = np.asarray(values)
    result = values.astype(np.float32) * scale + offset
    result[values == 0] = np.nan
    return result


def calculate_ndvi(red, nir):
    red = np.asarray(red, dtype=np.float64)
    nir = np.asarray(nir, dtype=np.float64)
    denominator = nir + red
    with np.errstate(divide="ignore", invalid="ignore"):
        result = (nir - red) / denominator
    result = np.where((denominator == 0) | ~np.isfinite(result), np.nan, result)
    if result.ndim == 0:
        return float(result)
    return result


def scl_valid_mask(scl):
    return np.isin(scl, [4, 5])


def search_scenes(config):
    response = requests.get(
        config["stac_items_url"],
        params={"bbox": ",".join(map(str, config["bbox_wgs84"])), "datetime": config["datetime"], "limit": 100},
        timeout=120,
    )
    response.raise_for_status()
    selected = {}
    for feature in response.json()["features"]:
        tile = feature["id"].split("_")[4].lstrip("T")
        if tile not in config["tiles"]:
            continue
        if tile not in selected or feature["properties"]["eo:cloud_cover"] < selected[tile]["properties"]["eo:cloud_cover"]:
            selected[tile] = feature
    if set(selected) != set(config["tiles"]):
        raise RuntimeError(f"Required Sentinel tiles not found: {selected.keys()}")
    return sorted(selected.values(), key=lambda feature: feature["properties"]["eo:cloud_cover"])


def signed_href(session, config, href):
    response = session.get(config["sas_sign_url"], params={"href": href}, timeout=60)
    response.raise_for_status()
    return response.json()["href"]


def target_grid(candidates, config):
    projected = candidates.to_crs(config["target_crs"])
    minx, miny, maxx, maxy = projected.total_bounds
    resolution = config["resolution_m"]
    minx = math.floor((minx - 2 * resolution) / resolution) * resolution
    miny = math.floor((miny - 2 * resolution) / resolution) * resolution
    maxx = math.ceil((maxx + 2 * resolution) / resolution) * resolution
    maxy = math.ceil((maxy + 2 * resolution) / resolution) * resolution
    width = int((maxx - minx) / resolution)
    height = int((maxy - miny) / resolution)
    return width, height, from_origin(minx, maxy, resolution, resolution)


def read_mosaic(session, config, features, asset_name, grid):
    width, height, transform = grid
    dtype = np.uint8 if asset_name == "SCL" else np.uint16
    output = np.zeros((height, width), dtype=dtype)
    resampling = Resampling.nearest if asset_name == "SCL" else Resampling.bilinear
    with rasterio.Env(GDAL_DISABLE_READDIR_ON_OPEN="EMPTY_DIR", GDAL_HTTP_MULTIRANGE="YES", GDAL_HTTP_MAX_RETRY=3):
        for feature in features:
            href = signed_href(session, config, feature["assets"][asset_name]["href"])
            with rasterio.open(href) as source:
                with WarpedVRT(
                    source,
                    crs=config["target_crs"],
                    transform=transform,
                    width=width,
                    height=height,
                    resampling=resampling,
                    nodata=0,
                ) as vrt:
                    values = vrt.read(1)
            fill = (output == 0) & (values != 0)
            output[fill] = values[fill]
    return output


def object_statistics(candidates, ndvi, scl, grid, config, features):
    width, height, transform = grid
    projected = candidates.to_crs(config["target_crs"])
    scene_ids = [feature["id"] for feature in features]
    rows = []
    for index, feature in candidates.iterrows():
        geometry = projected.loc[index].geometry
        inside = geometry_mask([mapping(geometry)], out_shape=(height, width), transform=transform, invert=True, all_touched=False)
        valid = inside & scl_valid_mask(scl) & np.isfinite(ndvi)
        polygon_pixels = int(inside.sum())
        valid_pixels = int(valid.sum())
        fraction = valid_pixels / polygon_pixels if polygon_pixels else 0.0
        sufficient = valid_pixels >= config["min_valid_pixels"] and fraction >= config["min_valid_fraction"]
        values = ndvi[valid].astype(np.float64)
        row = {
            "znop_id": feature["znop_id"],
            "name_location": feature["name_location"],
            "mo": feature["mo"],
            "acquisition_date": "2026-09-07",
            "scene_ids": ";".join(scene_ids),
            "eo_cloud_cover_max": max(item["properties"]["eo:cloud_cover"] for item in features),
            "polygon_pixels": polygon_pixels,
            "valid_pixels": valid_pixels,
            "valid_fraction": fraction,
            "ndvi_mean": float(values.mean()) if sufficient else None,
            "ndvi_median": float(np.median(values)) if sufficient else None,
            "ndvi_std": float(values.std()) if sufficient else None,
            "ndvi_p10": float(np.percentile(values, 10)) if sufficient else None,
            "ndvi_p90": float(np.percentile(values, 90)) if sufficient else None,
            "ndvi_status": "ok" if sufficient else "insufficient_coverage",
            "missing_reason": "" if sufficient else "valid_pixels_or_fraction_below_threshold",
            "scl_mask": "keep_4_5",
            "radiometric_scale": config["scale"],
            "radiometric_offset": config["offset"],
            "source": "Contains modified Copernicus Sentinel data 2026; accessed via Microsoft Planetary Computer",
        }
        rows.append(row)
    return rows


def write_raster(path, ndvi, scl, grid, config):
    width, height, transform = grid
    output = np.full(ndvi.shape, -9999, dtype=np.float32)
    valid = scl_valid_mask(scl) & np.isfinite(ndvi) & (ndvi >= -1) & (ndvi <= 1)
    output[valid] = ndvi[valid]
    with rasterio.open(
        path,
        "w",
        driver="GTiff",
        width=width,
        height=height,
        count=1,
        dtype="float32",
        crs=config["target_crs"],
        transform=transform,
        nodata=-9999,
        compress="lzw",
        tiled=True,
    ) as target:
        target.write(output, 1)


def write_map(path, candidates, rows):
    values = pd.DataFrame(rows)[["znop_id", "ndvi_mean", "ndvi_status"]]
    mapped = candidates.merge(values, on="znop_id", validate="one_to_one").to_crs("EPSG:3857")
    fig, ax = plt.subplots(figsize=(12, 14), dpi=200)
    add_osm_basemap(ax, mapped, path.parent.parent)
    missing = mapped["ndvi_status"] != "ok"
    mapped[~missing].plot(ax=ax, column="ndvi_mean", cmap="RdYlGn", vmin=-0.2, vmax=0.9, edgecolor="#222222", linewidth=0.7, alpha=0.85, zorder=2)
    if missing.any():
        mapped[missing].plot(ax=ax, color="#BDBDBD", edgecolor="#222222", hatch="///", linewidth=0.5, zorder=2)
    offsets = {"3077": (450, 250), "3078": (-450, -250), "3022": (300, 150), "3023": (-300, -150)}
    for _, row in mapped.iterrows():
        point = row.geometry.representative_point()
        dx, dy = offsets.get(row["znop_id"], (0, 0))
        ax.text(point.x + dx, point.y + dy, row["znop_id"], fontsize=8, ha="center", va="center", zorder=4, bbox={"facecolor": "white", "alpha": 0.75, "edgecolor": "none", "pad": 1})
    minx, miny, maxx, maxy = mapped.total_bounds
    ax.set_xlim(minx - 900, maxx + 900)
    ax.set_ylim(miny - 900, maxy + 900)
    ax.set_aspect("equal")
    ax.set_axis_off()
    colorbar = fig.colorbar(ScalarMappable(norm=Normalize(vmin=-0.2, vmax=0.9), cmap="RdYlGn"), ax=ax, fraction=0.035, pad=0.02)
    colorbar.set_label("Средний NDVI в полигоне")
    if missing.any():
        ax.legend(handles=[Patch(facecolor="#BDBDBD", edgecolor="#222222", hatch="///", label="Недостаточно валидных пикселей")], loc="lower right", frameon=True, facecolor="white")
    ax.annotate("N", xy=(0.96, 0.96), xytext=(0.96, 0.88), xycoords="axes fraction", textcoords="axes fraction", ha="center", arrowprops={"arrowstyle": "->", "lw": 1.4})
    ax.plot([minx - 500, minx + 500], [miny - 500, miny - 500], color="black", linewidth=3)
    ax.text(minx, miny - 400, "1 км", ha="center", fontsize=10)
    fig.suptitle("NDVI пилотных ЗНОП — Sentinel-2 L2A, 07.09.2026", fontsize=17, y=0.97)
    fig.text(0.5, 0.035, "SCL: только vegetation/not vegetated; Contains modified Copernicus Sentinel data 2026; Microsoft Planetary Computer; © OpenStreetMap contributors", ha="center", fontsize=8)
    fig.subplots_adjust(top=0.91, bottom=0.08)
    fig.savefig(path, facecolor="white")
    plt.close(fig)


def run_ndvi(config, root):
    settings = json.loads((root / "config/ndvi.json").read_text(encoding="utf-8"))
    candidates = gpd.read_file(root / "data/processed/registry_verified.gpkg", layer="registry_candidates")
    features = search_scenes(settings)
    grid = target_grid(candidates, settings)
    session = requests.Session()
    red = read_mosaic(session, settings, features, "B04", grid)
    nir = read_mosaic(session, settings, features, "B08", grid)
    scl = read_mosaic(session, settings, features, "SCL", grid)
    ndvi = calculate_ndvi(to_reflectance(red, settings["scale"], settings["offset"]), to_reflectance(nir, settings["scale"], settings["offset"]))
    rows = object_statistics(candidates, ndvi, scl, grid, settings, features)
    write_csv(root / "outputs/ndvi_by_znop.csv", rows)
    geometries = gpd.GeoDataFrame(rows, geometry=candidates.geometry, crs=candidates.crs)
    geometries.to_file(root / "outputs/ndvi_by_znop.gpkg", layer="ndvi_by_znop", driver="GPKG")
    geometries.to_crs("EPSG:4326").to_file(root / "outputs/ndvi_by_znop.geojson", driver="GeoJSON")
    write_raster(root / "outputs/ndvi_vyborgsky.tif", ndvi, scl, grid, settings)
    write_map(root / "outputs/ndvi_map.png", candidates, rows)
    scene_metadata = [{
        "id": feature["id"],
        "datetime": feature["properties"]["datetime"],
        "eo:cloud_cover": feature["properties"]["eo:cloud_cover"],
        "proj:epsg": feature["properties"].get("proj:epsg"),
        "s2:processing_baseline": feature["properties"].get("s2:processing_baseline"),
    } for feature in features]
    (root / "data/processed/ndvi_scenes.json").write_text(json.dumps(scene_metadata, ensure_ascii=False, indent=2), encoding="utf-8")
    return {"rows": len(rows), "ok": sum(row["ndvi_status"] == "ok" for row in rows), "scenes": len(features), "grid": grid[:2]}
