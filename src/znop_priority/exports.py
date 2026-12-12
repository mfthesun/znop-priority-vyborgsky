import json
import math
from io import BytesIO
from zipfile import ZIP_DEFLATED, ZipFile
from xml.etree import ElementTree as ET

import geopandas as gpd
import matplotlib.pyplot as plt
import pandas as pd
import requests
from PIL import Image
from matplotlib.colors import Normalize
from matplotlib.cm import ScalarMappable
from matplotlib.patches import Patch
from openpyxl import Workbook
from openpyxl.comments import Comment
from openpyxl.styles import Alignment, Font, PatternFill

from .registry import read_csv, write_csv

BLUE = "0000FF"
HEADER = "1F4E78"


def field_checklist(candidates, final, root):
    synthetic_ids = set(final.loc[final["synthetic_flag"], "znop_id"])
    rows = []
    for _, feature in candidates[candidates["znop_id"].isin(synthetic_ids)].iterrows():
        point = candidates.to_crs("EPSG:4326").loc[feature.name].geometry.representative_point()
        rows.append({
            "znop_id": feature["znop_id"],
            "name_location": feature["name_location"],
            "mo": feature["mo"],
            "street_landmarks": feature["name_location"],
            "centroid_lat": point.y,
            "centroid_lon": point.x,
            "coordinate_method": "representative_point_wgs84",
            "osm_url": f"https://www.openstreetmap.org/?mlat={point.y:.7f}&mlon={point.x:.7f}#map=18/{point.y:.7f}/{point.x:.7f}",
            "survey_reason": "no_field_survey__synthetic_scenario",
        })
    rows.sort(key=lambda row: row["znop_id"])
    write_csv(root / "outputs/field_survey_checklist.csv", rows)
    lines = [
        "# Объекты для натурной проверки",
        "",
        f"У этих {len(rows)} ЗНОП значения F, V и P являются синтетическим сценарием. Координаты — representative point в WGS 84.",
        "",
        "| ЗНОП | Наименование и уличные ориентиры | МО | Широта | Долгота |",
        "|---|---|---|---:|---:|",
    ]
    for row in rows:
        lines.append(f"| {row['znop_id']} | {row['street_landmarks']} | {row['mo']} | {row['centroid_lat']:.7f} | {row['centroid_lon']:.7f} |")
    (root / "outputs/field_survey_checklist.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    return rows


def style_sheet(sheet, widths=None):
    sheet.freeze_panes = "A2"
    sheet.auto_filter.ref = sheet.dimensions
    for cell in sheet[1]:
        cell.font = Font(name="Arial", bold=True, color="FFFFFF")
        cell.fill = PatternFill("solid", fgColor=HEADER)
        cell.alignment = Alignment(wrap_text=True, vertical="top")
    for row in sheet.iter_rows(min_row=2):
        for cell in row:
            cell.font = Font(name="Arial", size=10)
            cell.alignment = Alignment(wrap_text=True, vertical="top")
    if widths:
        for column, width in widths.items():
            sheet.column_dimensions[column].width = width


def write_workbook(final, sensitivity, checklist, root):
    workbook = Workbook()
    assumptions = workbook.active
    assumptions.title = "Assumptions"
    assumptions_rows = [
        ("Параметр", "Значение", "Источник/пояснение"),
        ("alpha", 0.8, "НИР-3; предварительный экспертный вес"),
        ("beta", 0.2, "НИР-3; 1-alpha"),
        ("buffer_m", 500, "НИР-3; локальная зона влияния"),
        ("green_area_factor", 0.75, "Допущение НИР-3"),
        ("green_norm_m2_per_person", 12, "НИР-3 для Выборгского района; не локальный норматив буфера"),
        ("synthetic_method", "median_F_of_13_observed_scenarios", "F=5; разрешено пользователем; не натурное обследование"),
        ("population", "Rosstat 2024 / OSM buildings", "Модель по МО; не официальная поадресная численность"),
        ("K2 anchors", "0/15/60/90 min", "1.00/0.90/0.75/0.60; утверждено пользователем"),
        ("green_scope", "Vyborgsky district only", "Площади вне района не учитываются"),
        ("population_scope", "Three pilot MO only", "Здания вне трех МО имеют нулевой модельный вес"),
    ]
    for row in assumptions_rows:
        assumptions.append(row)
    for row in range(2, 12):
        assumptions.cell(row, 1).font = Font(name="Arial", color=BLUE)
        assumptions.cell(row, 2).fill = PatternFill("solid", fgColor="FFF2CC")
    assumptions.column_dimensions["A"].width = 28
    assumptions.column_dimensions["B"].width = 38
    assumptions.column_dimensions["C"].width = 75
    style_sheet(assumptions)

    sheet = workbook.create_sheet("Ranking")
    headers = [
        "record_id", "znop_id", "name_location", "mo", "synthetic_flag", "synthetic_method",
        "f", "f_normalized", "v", "provision_m2_per_person", "g", "verified_area_ha", "k1",
        "travel_minutes", "k2", "p", "rank_all", "rank_observed", "g_levels_population",
        "p_levels_population", "green_area_m2", "population_count", "buffer_outside_district_share",
        "population_outside_pilot_buildings", "missing_reason",
    ]
    sheet.append(headers)
    last_row = len(final) + 1
    for row_number, source in enumerate(final.to_dict(orient="records"), 2):
        synthetic = bool(source["synthetic_flag"])
        sheet.append([
            source["record_id"], source["znop_id"], source["name_location"], source["mo"], synthetic,
            source["synthetic_method"], source["f"], f"=G{row_number}/9", f"=4*H{row_number}*(1-H{row_number})",
            source["provision_m2_per_person"], source["g"], source["verified_area_ha"], source["k1"],
            source["travel_minutes"], source["k2"],
            f"=(Assumptions!$B$2*I{row_number}+Assumptions!$B$3*K{row_number})*M{row_number}*O{row_number}",
            f"=SUMPRODUCT(--($P$2:$P${last_row}>P{row_number}))+COUNTIF($P$2:P{row_number},P{row_number})",
            f'=IF(E{row_number}=TRUE,"",SUMPRODUCT(--($E$2:$E${last_row}=FALSE),--($P$2:$P${last_row}>P{row_number}))+SUMPRODUCT(--($E$2:E{row_number}=FALSE),--($P$2:P{row_number}=P{row_number})))',
            source["g_levels_population"],
            f"=(Assumptions!$B$2*I{row_number}+Assumptions!$B$3*S{row_number})*M{row_number}*O{row_number}",
            source["green_area_m2"], source["population_count"], source["buffer_outside_district_share"],
            source["population_outside_pilot_buildings"], source["missing_reason"],
        ])
        if synthetic:
            sheet.cell(row_number, 7).comment = Comment("Синтетический F=5: медиана 13 натурных сценариев, не полевое наблюдение.", "Methodology")
        for column in (1, 2, 3, 4, 5, 6, 7, 10, 11, 12, 13, 14, 15, 19, 21, 22, 23, 24, 25):
            sheet.cell(row_number, column).font = Font(name="Arial", size=10, color=BLUE)
        for column in range(1, 26):
            sheet.cell(row_number, column).number_format = "0.000000"
    style_sheet(sheet, {"A": 14, "B": 12, "C": 55, "D": 22, "E": 14, "F": 38, "J": 18, "N": 16, "W": 20, "Y": 34})
    sheet.column_dimensions["G"].width = 10

    sensitivity_sheet = workbook.create_sheet("Sensitivity")
    sensitivity_frame = pd.read_csv(root / "outputs/sensitivity_summary.csv")
    sensitivity_sheet.append(list(sensitivity_frame.columns))
    for row in sensitivity_frame.itertuples(index=False, name=None):
        sensitivity_sheet.append(list(row))
    style_sheet(sensitivity_sheet, {"A": 26, "B": 20, "H": 55, "I": 75})

    synthetic_sheet = workbook.create_sheet("Synthetic")
    synthetic_sheet.append(list(checklist[0]))
    for row in checklist:
        synthetic_sheet.append([row[column] for column in checklist[0]])
    style_sheet(synthetic_sheet, {"A": 14, "B": 65, "C": 22, "D": 65, "E": 18, "F": 18, "G": 30, "H": 60, "I": 38})
    workbook.calculation.fullCalcOnLoad = True
    workbook.calculation.forceFullCalc = True
    workbook.calculation.calcMode = "auto"
    workbook.save(root / "outputs/final_ranking.xlsx")


def lonlat_to_tile(lon, lat, zoom):
    lat = max(-85.05112878, min(85.05112878, float(lat)))
    count = 2 ** int(zoom)
    x = int((float(lon) + 180) / 360 * count)
    y = int((1 - math.asinh(math.tan(math.radians(lat))) / math.pi) / 2 * count)
    return x, y


def tile_bounds(x, y, zoom):
    radius = 6378137.0
    count = 2 ** int(zoom)
    west = int(x) / count * 2 * math.pi * radius - math.pi * radius
    east = (int(x) + 1) / count * 2 * math.pi * radius - math.pi * radius
    north = math.pi * radius - int(y) / count * 2 * math.pi * radius
    south = math.pi * radius - (int(y) + 1) / count * 2 * math.pi * radius
    return west, south, east, north


def add_osm_basemap(ax, mapped, root, zoom=14):
    projected = mapped.to_crs("EPSG:3857")
    west, south, east, north = projected.total_bounds
    radius = 6378137.0
    count = 2 ** zoom
    x_start = math.floor((west + math.pi * radius) / (2 * math.pi * radius) * count)
    x_end = math.floor((east + math.pi * radius) / (2 * math.pi * radius) * count)
    y_start = math.floor((math.pi * radius - north) / (2 * math.pi * radius) * count)
    y_end = math.floor((math.pi * radius - south) / (2 * math.pi * radius) * count)
    cache = root / "data/interim/osm_tiles"
    cache.mkdir(parents=True, exist_ok=True)
    session = requests.Session()
    session.headers["User-Agent"] = "znop-priority-academic-research/1.0 (single static map)"
    tiles = 0
    with Image.new("RGB", ((x_end - x_start + 1) * 256, (y_end - y_start + 1) * 256)) as mosaic:
        for x in range(x_start, x_end + 1):
            for y in range(y_start, y_end + 1):
                path = cache / f"{zoom}_{x}_{y}.png"
                if not path.exists():
                    response = session.get(f"https://tile.openstreetmap.org/{zoom}/{x}/{y}.png", timeout=30)
                    response.raise_for_status()
                    path.write_bytes(response.content)
                with Image.open(path) as tile:
                    mosaic.paste(tile.convert("RGB"), ((x - x_start) * 256, (y - y_start) * 256))
                tiles += 1
        left, bottom, _, _ = tile_bounds(x_start, y_end, zoom)
        _, _, right, top = tile_bounds(x_end, y_start, zoom)
        ax.imshow(mosaic, extent=[left, right, bottom, top], zorder=0, alpha=0.65)
    return tiles


def write_map(candidates, final, root):
    aggregated = final.groupby("znop_id", as_index=False).agg(p=("p", "max"), synthetic_flag=("synthetic_flag", "max"))
    mapped = candidates.merge(aggregated, on="znop_id", validate="one_to_one")
    mapped = mapped.to_crs("EPSG:3857")
    mo = gpd.read_file(root / "data/processed/mo_boundaries.gpkg").to_crs(mapped.crs)
    fig, ax = plt.subplots(figsize=(12, 14), dpi=200)
    tiles = add_osm_basemap(ax, mapped, root)
    mo.plot(ax=ax, facecolor="none", edgecolor="#666666", linewidth=0.8, linestyle="--", zorder=1)
    mapped.plot(ax=ax, column="p", cmap="viridis", edgecolor="#222222", linewidth=0.7, alpha=0.8, zorder=2)
    mapped[mapped["synthetic_flag"]].plot(ax=ax, facecolor="none", edgecolor="#222222", hatch="///", linewidth=0.4, zorder=3)
    offsets = {"3022": (0, 180), "3023": (-350, -220), "3105": (450, 120), "3092": (350, -120), "3077": (500, 250), "3078": (-500, -250)}
    for _, row in mapped.iterrows():
        point = row.geometry.representative_point()
        dx, dy = offsets.get(row["znop_id"], (0, 0))
        label = "3076-N/S" if row["znop_id"] == "3076" else row["znop_id"]
        if row["synthetic_flag"]:
            label += "*"
        ax.text(point.x + dx, point.y + dy, label, fontsize=8, ha="center", va="center", zorder=4, bbox={"facecolor": "white", "alpha": 0.75, "edgecolor": "none", "pad": 1})
    minx, miny, maxx, maxy = mapped.total_bounds
    ax.set_xlim(minx - 900, maxx + 900)
    ax.set_ylim(miny - 900, maxy + 900)
    ax.set_aspect("equal", anchor="W")
    ax.set_axis_off()
    norm = Normalize(vmin=mapped["p"].min(), vmax=mapped["p"].max())
    colorbar = fig.colorbar(ScalarMappable(norm=norm, cmap="viridis"), ax=ax, fraction=0.035, pad=0.02)
    colorbar.set_label("Итоговый индекс P")
    synthetic_count = int(mapped["synthetic_flag"].sum())
    ax.legend(handles=[Patch(facecolor="white", edgecolor="#222222", hatch="///", label=f"* синтетический F ({synthetic_count} объекта)")], loc="lower right", frameon=True, framealpha=1, facecolor="white")
    ax.annotate("N", xy=(0.96, 0.96), xytext=(0.96, 0.88), xycoords="axes fraction", textcoords="axes fraction", ha="center", va="center", fontsize=13, arrowprops={"arrowstyle": "->", "lw": 1.4})
    scale_x, scale_y = minx - 500, miny - 500
    ax.plot([scale_x, scale_x + 1000], [scale_y, scale_y], color="black", linewidth=3)
    ax.text(scale_x + 500, scale_y + 100, "1 км", ha="center", fontsize=10)
    fig.suptitle("Предварительная приоритетность благоустройства ЗНОП", fontsize=18, y=0.97)
    fig.text(0.5, 0.055, "3076: max(P_N, P_S); * F=5 — синтетический сценарий, не натурное обследование", ha="center", fontsize=11)
    fig.text(0.5, 0.025, "Источники: закон № 430-85; РГИС; Росстат 2024; GTFS. Подложка © OpenStreetMap contributors", ha="center", fontsize=9, color="#444444")
    fig.subplots_adjust(top=0.91, bottom=0.11)
    fig.savefig(root / "outputs/final_map.png", facecolor="white")
    plt.close(fig)
    return tiles


def write_notebook(root):
    cells = [
        {"cell_type": "markdown", "metadata": {}, "source": ["# Приоритизация ЗНОП — НИР-3\n", "Воспроизведение из корня репозитория. Синтетические строки помечены `synthetic_flag`; они не являются натурными обследованиями."]},
        {"cell_type": "code", "execution_count": None, "metadata": {}, "outputs": [], "source": ["from pathlib import Path\n", "ROOT = Path.cwd()\n", "assert (ROOT / 'run_pipeline.py').exists(), 'Запустите ноутбук из корня репозитория'"]},
        {"cell_type": "code", "execution_count": None, "metadata": {}, "outputs": [], "source": ["!python run_pipeline.py indicators\n", "!python run_pipeline.py sensitivity\n", "!python run_pipeline.py exports\n", "!python run_pipeline.py cache-xlsx"]},
        {"cell_type": "code", "execution_count": None, "metadata": {}, "outputs": [], "source": ["import pandas as pd\n", "ranking = pd.read_csv('outputs/final_ranking.csv')\n", "ranking[['record_id', 'p', 'rank_all', 'rank_observed', 'synthetic_flag']].sort_values('rank_all')"]},
        {"cell_type": "code", "execution_count": None, "metadata": {}, "outputs": [], "source": ["from IPython.display import Image, display\n", "display(Image('outputs/final_map.png'))"]},
    ]
    notebook = {"cells": cells, "metadata": {"kernelspec": {"display_name": "Python 3", "language": "python", "name": "python3"}, "language_info": {"name": "python", "version": "3"}}, "nbformat": 4, "nbformat_minor": 5}
    path = root / "notebooks/final_analysis.ipynb"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(notebook, ensure_ascii=False, indent=2), encoding="utf-8")


def cache_xlsx(config, root):
    path = root / "outputs/final_ranking.xlsx"
    temporary = root / "data/interim/final_ranking_cached.xlsx"
    rows = pd.read_csv(root / "data/processed/final_indicators.csv").sort_values("rank_all").to_dict(orient="records")
    values = {}
    for index, row in enumerate(rows, 2):
        values[f"H{index}"] = row["f_normalized"]
        values[f"I{index}"] = row["v"]
        values[f"P{index}"] = row["p"]
        values[f"Q{index}"] = row["rank_all"]
        values[f"R{index}"] = "" if row["synthetic_flag"] else row["rank_observed"]
        values[f"T{index}"] = row["p_levels_population"]
    namespace = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
    ET.register_namespace("", namespace)
    with ZipFile(path) as source, ZipFile(temporary, "w", ZIP_DEFLATED) as target:
        for item in source.infolist():
            data = source.read(item.filename)
            if item.filename == "xl/worksheets/sheet2.xml":
                document = ET.fromstring(data)
                count = 0
                for cell in document.findall(f".//{{{namespace}}}c"):
                    coordinate = cell.attrib["r"]
                    if coordinate not in values:
                        continue
                    formula = cell.find(f"{{{namespace}}}f")
                    assert formula is not None and formula.text, coordinate
                    cached = cell.find(f"{{{namespace}}}v")
                    if cached is None:
                        cached = ET.SubElement(cell, f"{{{namespace}}}v")
                    value = values[coordinate]
                    cached.text = str(value)
                    if value == "":
                        cell.set("t", "str")
                    count += 1
                assert count == len(rows) * 6, count
                data = ET.tostring(document, encoding="utf-8", xml_declaration=True)
            target.writestr(item, data)
    temporary.replace(path)
    return {"cached_formulas": len(values), "method": "deterministic_python_evaluation"}


def run_exports(config, root):
    final = pd.read_csv(root / "data/processed/final_indicators.csv").sort_values("rank_all")
    final.to_csv(root / "outputs/final_ranking.csv", index=False)
    candidates = gpd.read_file(root / "data/processed/registry_verified.gpkg", layer="registry_candidates")
    geo_final = final.groupby("znop_id", as_index=False).agg(
        record_id=("record_id", lambda values: ";".join(values)),
        p=("p", "max"),
        rank_all=("rank_all", "min"),
        rank_observed=("rank_observed", "min"),
        synthetic_flag=("synthetic_flag", "max"),
        p_levels_population=("p_levels_population", "max"),
        f_min=("f", "min"),
        f_max=("f", "max"),
        v_min=("v", "min"),
        v_max=("v", "max"),
    )
    merged = candidates.merge(geo_final, on="znop_id", validate="one_to_one").sort_values("rank_all")
    merged.to_file(root / "outputs/final_ranking.gpkg", layer="final_ranking", driver="GPKG")
    merged.to_crs("EPSG:4326").to_file(root / "outputs/final_ranking.geojson", driver="GeoJSON")
    checklist = field_checklist(candidates, final, root)
    write_workbook(final, None, checklist, root)
    tiles = write_map(candidates, final, root)
    write_notebook(root)
    return {"ranking_rows": len(final), "geojson_features": len(merged), "field_targets": len(checklist), "basemap_tiles": tiles}
