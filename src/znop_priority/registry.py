import csv
import hashlib
import json
import os
import re
import sqlite3
import subprocess
from datetime import datetime
from io import BytesIO
from pathlib import Path
from xml.etree import ElementTree as ET
from zipfile import ZipFile

W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
LOCATION_LABEL = "Наименование, местоположение территории зеленых насаждений"
AREA_LABEL = "Общая площадь, кв. м"
HOLDER_LABEL = "Юридическое лицо, индивидуальный предприниматель, физическое лицо, в пользовании или владении которого находится территория зеленых насаждений"
OKN_LABEL = "Наличие статуса объекта культурного наследия федерального или регионального значения, наличие охранного обязательства"
CONTROL_IDS = ["3003", "3076", "3077", "3078", "3081", "3093", "3097", "3103", "3105", "3107", "3129", "3171", "3267"]
MAPINFO_LAYERS = {
    "ЗНОП_гор_значения.tab": "znop_city",
    "ЗНОП_местн_значения.tab": "znop_local",
    "Уличное_озеленение.tab": "street_greening",
    "Vyborgsk.TAB": "district_boundary",
    "ПЗЗ_Выборгский.TAB": "pzz_vyborgsky",
    "ПЗЗ_приложение_2.tab": "pzz_appendix_2",
}


def after_label(texts, label):
    try:
        index = texts.index(label)
    except ValueError:
        return ""
    return texts[index + 1] if index + 1 < len(texts) else ""


def parse_area(value):
    if value is None:
        return None
    normalized = str(value).replace("\xa0", " ").strip()
    if not normalized or normalized == "-":
        return None
    normalized = re.sub(r"\s+", "", normalized).replace(",", ".")
    match = re.fullmatch(r"-?\d+(?:\.\d+)?", normalized)
    return float(normalized) if match else None


def read_csv(path):
    with Path(path).open(encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


def write_csv(path, rows, fieldnames=None):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    if fieldnames is None:
        fieldnames = list(rows[0]) if rows else []
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames, extrasaction="ignore", lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def passport_texts(document):
    with ZipFile(BytesIO(document)) as docx:
        root = ET.fromstring(docx.read("word/document.xml"))
    texts = ["".join(t.text or "" for t in p.iter(W + "t")).strip() for p in root.iter(W + "p")]
    return [text for text in texts if text]


def parse_passport(name, document):
    texts = passport_texts(document)
    location = after_label(texts, LOCATION_LABEL)
    znop_id = after_label(texts, "Номер территории зеленых насаждений")
    if not re.fullmatch(r"\d+", znop_id):
        match = re.search(r"ЗНОП\s+№?\s*(\d+)", name, re.IGNORECASE)
        znop_id = match.group(1) if match else ""
    okn = after_label(texts, OKN_LABEL)
    if okn == "Общие сведения":
        okn = ""
    cadastral = after_label(texts, "Кадастровый номер")
    category = Path(name).parts[1] if len(Path(name).parts) > 1 else ""
    warnings = []
    if not location:
        warnings.append("location_missing")
    if parse_area(after_label(texts, AREA_LABEL)) is None:
        warnings.append("area_missing_or_unparsed")
    return {
        "znop_id": znop_id,
        "category": category,
        "name_location": location,
        "area_m2": parse_area(after_label(texts, AREA_LABEL)),
        "cadastral_number": cadastral,
        "okn_passport": okn,
        "balance_holder": after_label(texts, HOLDER_LABEL),
        "district": after_label(texts, "Наименование района Санкт-Петербурга"),
        "source_passport": name,
        "parse_status": "ok" if not warnings else "warning",
        "parse_warnings": ";".join(warnings),
    }


def load_passports(path):
    rows = []
    with ZipFile(path) as archive:
        for name in sorted(archive.namelist()):
            if not name.lower().endswith(".docx"):
                continue
            try:
                rows.append(parse_passport(name, archive.read(name)))
            except Exception as error:
                rows.append({
                    "znop_id": "",
                    "category": Path(name).parts[1] if len(Path(name).parts) > 1 else "",
                    "name_location": "",
                    "area_m2": None,
                    "cadastral_number": "",
                    "okn_passport": "",
                    "balance_holder": "",
                    "district": "",
                    "source_passport": name,
                    "parse_status": "error",
                    "parse_warnings": f"{type(error).__name__}: {error}",
                })
    return rows


def build_control_rows(passports, observations):
    by_id = {}
    for passport in passports:
        if passport["znop_id"] in CONTROL_IDS:
            if passport["znop_id"] in by_id:
                raise ValueError(f"Duplicate control passport: {passport['znop_id']}")
            by_id[passport["znop_id"]] = passport
    rows = []
    for observation in observations:
        passport = by_id.get(observation["znop_id"])
        if passport is None:
            raise ValueError(f"Control passport not found: {observation['znop_id']}")
        reasons = []
        if passport["area_m2"] is not None and passport["area_m2"] < 20000:
            reasons.append("area_below_2ha__pending_official_verification")
        if passport["okn_passport"]:
            reasons.append("okn_in_passport__pending_official_verification")
        rows.append({
            **observation,
            "passport_name_location": passport["name_location"],
            "passport_category": passport["category"],
            "passport_area_m2": passport["area_m2"],
            "passport_area_ha": passport["area_m2"] / 10000 if passport["area_m2"] is not None else None,
            "cadastral_number": passport["cadastral_number"],
            "okn_passport": passport["okn_passport"],
            "balance_holder": passport["balance_holder"],
            "source_passport": passport["source_passport"],
            "source_pilot": "Ренгач_НИР_ИТМО.docx — НИР-3, таблица натурных обследований",
            "verification_status": "passport_extracted__pending_rgis_law",
            "geometry_status": "split_pending" if observation["parent_znop_id"] else "source_geometry_pending_rgis",
            "control_exclusion_reason": ";".join(reasons),
        })
    return rows


def preliminary_exclusions(passports, control):
    rows = []
    for passport in passports:
        reason = ""
        if "БУЛЬВАРЫ" in passport["category"]:
            reason = "category_boulevard"
        elif "УО" in passport["category"]:
            reason = "category_uo_pending_user_confirmation"
        if reason:
            rows.append({
                "znop_id": passport["znop_id"],
                "name_location": passport["name_location"],
                "category": passport["category"],
                "reason": reason,
                "status": "preliminary__pending_official_verification",
                "source_passport": passport["source_passport"],
            })
    for row in control:
        if row["control_exclusion_reason"]:
            rows.append({
                "znop_id": row["znop_id"],
                "name_location": row["passport_name_location"],
                "category": row["passport_category"],
                "reason": row["control_exclusion_reason"],
                "status": "preliminary__pending_rgis_law",
                "source_passport": row["source_passport"],
            })
    return rows


def sha256(path):
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def write_manifest(config, root):
    timestamp = datetime.now().astimezone().isoformat(timespec="seconds")
    rows = []
    for key in ("source_docx", "passports_zip", "mapinfo_rar", "law_430_85_docx", "gtfs_path", "osm_pbf_path"):
        if key not in config:
            continue
        path = Path(config[key])
        if not path.is_absolute():
            path = root / path
        rows.append({
            "path": str(path),
            "source_url": "",
            "retrieved_at": timestamp,
            "license_or_terms": "not_checked",
            "sha256": sha256(path),
            "included_in_repo": "false",
            "notes": "local_user_file; original_not_modified",
        })
    write_csv(root / "data/manifest.csv", rows)


def run_registry(config, root):
    passports = load_passports(config["passports_zip"])
    control = build_control_rows(passports, read_csv(root / config["pilot_observations"]))
    write_csv(root / "data/processed/passport_registry.csv", passports)
    write_csv(root / "data/processed/registry_control.csv", control)
    write_csv(root / "outputs/excluded.csv", preliminary_exclusions(passports, control))
    write_manifest(config, root)
    return {"passports": len(passports), "control": len(control)}


def enrich_control_with_mapinfo(control, control_gpkg):
    attributes = {}
    with sqlite3.connect(control_gpkg) as connection:
        for layer in ("control_znop_city", "control_znop_local"):
            query = f'SELECT "Номер_ЗНОП", "Наименование_местоположение", "Площадь_га_ориентировочная", "Номер_схемы", "Основание" FROM "{layer}"'
            for znop_id, name, area, scheme, basis in connection.execute(query):
                attributes[str(znop_id).strip()] = {
                    "mapinfo_layer": layer,
                    "mapinfo_name_location": name,
                    "mapinfo_area_ha": parse_area(area),
                    "mapinfo_scheme": scheme,
                    "mapinfo_basis": basis,
                    "source_crs_status": "unknown_nonearth",
                }
    enriched = []
    for row in control:
        row = dict(row)
        spatial = attributes[row["znop_id"]]
        passport_area = float(row["passport_area_ha"])
        mapinfo_area = spatial["mapinfo_area_ha"]
        area_comparison = "missing" if mapinfo_area is None else ("match" if abs(passport_area - mapinfo_area) < 1e-9 else "differs")
        normalize = lambda value: " ".join(value.lower().replace("ё", "е").split())
        name_comparison = "match" if normalize(row["passport_name_location"]) == normalize(spatial["mapinfo_name_location"]) else "text_differs"
        row.update(spatial)
        row["area_comparison"] = area_comparison
        row["name_comparison"] = name_comparison
        enriched.append(row)
    return enriched


def run_command(args, cwd=None, c_locale=True):
    env = dict(os.environ)
    if c_locale:
        env["LC_ALL"] = "C"
    else:
        env.pop("LC_ALL", None)
    result = subprocess.run(args, cwd=cwd, env=env, capture_output=True, text=True)
    if result.returncode:
        raise RuntimeError(f"Command failed: {' '.join(map(str, args))}\n{result.stdout}\n{result.stderr}")
    return result


def prepare_mapinfo(config, root):
    raw_dir = root / "data/raw/mapinfo"
    interim_dir = root / "data/interim"
    processed_dir = root / "data/processed"
    for directory in (raw_dir, interim_dir, processed_dir):
        directory.mkdir(parents=True, exist_ok=True)
    run_command(["unrar", "x", "-o+", config["mapinfo_rar"], str(raw_dir) + "/"], c_locale=False)
    mapinfo_gpkg = interim_dir / "mapinfo.gpkg"
    for source_name, layer in MAPINFO_LAYERS.items():
        source = next(path for path in raw_dir.iterdir() if path.name.lower() == source_name.lower())
        args = ["ogr2ogr", "-f", "GPKG"]
        if mapinfo_gpkg.exists():
            args.extend(["-update", "-overwrite"])
        args.extend([str(mapinfo_gpkg), str(source), "-nln", layer])
        run_command(args)

    control_gpkg = processed_dir / "registry_control.gpkg"
    id_list = ", ".join(f"'{value}'" for value in CONTROL_IDS)
    for layer in ("znop_city", "znop_local"):
        sql = f'SELECT * FROM "{layer}" WHERE TRIM("Номер_ЗНОП") IN ({id_list})'
        args = ["ogr2ogr", "-f", "GPKG"]
        if control_gpkg.exists():
            args.extend(["-update", "-overwrite"])
        args.extend([str(control_gpkg), str(mapinfo_gpkg), "-dialect", "SQLITE", "-sql", sql, "-nln", f"control_{layer}"])
        run_command(args)
    control_path = root / "data/processed/registry_control.csv"
    enriched = enrich_control_with_mapinfo(read_csv(control_path), control_gpkg)
    write_csv(control_path, enriched)
    discrepancies = [row for row in enriched if row["area_comparison"] == "differs" or row["name_comparison"] == "text_differs"]
    write_csv(root / "data/processed/source_discrepancies.csv", discrepancies)
    return {"mapinfo_layers": len(MAPINFO_LAYERS), "control_ids": len(CONTROL_IDS)}


def load_config(root):
    return json.loads((root / "config/base.json").read_text(encoding="utf-8"))
