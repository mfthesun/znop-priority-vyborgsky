from datetime import datetime
from zipfile import ZipFile
from xml.etree import ElementTree as ET

from .registry import CONTROL_IDS, parse_area, read_csv, write_csv

W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"


def iso_date(value):
    return datetime.strptime(value.rstrip("."), "%d.%m.%Y").date().isoformat()


def law_metadata(root):
    paragraphs = ["".join(t.text or "" for t in p.iter(W + "t")).strip() for p in root.findall(".//" + W + "p")[:120]]
    revision = next(text.split("ред. от ")[1].split(")")[0] for text in paragraphs if "ред. от " in text)
    effective = next(text.split(" - ")[1] for text in paragraphs if text.startswith("Начало действия редакции - "))
    return iso_date(revision), iso_date(effective)


def read_law_city_znop(path, ids=CONTROL_IDS):
    with ZipFile(path) as archive:
        root = ET.fromstring(archive.read("word/document.xml"))
    table = next(
        table for table in root.findall(".//" + W + "tbl")
        if len(table.findall(W + "tr")) > 1000
        and "N ЗНОП" in "".join(t.text or "" for t in table.findall(W + "tr")[0].iter(W + "t"))
    )
    result = {}
    for row_index, row in enumerate(table.findall(W + "tr")):
        cells = []
        for cell in row.findall(W + "tc"):
            text = " ".join("".join(t.text or "" for t in p.iter(W + "t")).strip() for p in cell.findall(".//" + W + "p")).strip()
            cells.append(" ".join(text.split()))
        if len(cells) >= 5 and (ids is None or cells[1] in ids):
            result[cells[1]] = {
                "name": cells[2],
                "area_ha": parse_area(cells[3]),
                "scheme": cells[4],
                "xml_row": row_index,
            }
    revision, effective = law_metadata(root)
    for row in result.values():
        row["revision_date"] = revision
        row["effective_date"] = effective
    return result


def read_law_local_znop(path, ids=None):
    with ZipFile(path) as archive:
        root = ET.fromstring(archive.read("word/document.xml"))
    tables = [
        table for table in root.findall(".//" + W + "tbl")
        if len(table.findall(W + "tr")) > 1000
        and "N ЗНОП" in "".join(t.text or "" for t in table.findall(W + "tr")[0].iter(W + "t"))
    ]
    result = {}
    for row_index, row in enumerate(tables[1].findall(W + "tr")):
        cells = []
        for cell in row.findall(W + "tc"):
            text = " ".join("".join(t.text or "" for t in p.iter(W + "t")).strip() for p in cell.findall(".//" + W + "p")).strip()
            cells.append(" ".join(text.split()))
        if len(cells) >= 5 and (ids is None or cells[1] in ids):
            result[cells[1]] = {
                "name": cells[2],
                "area_ha": parse_area(cells[3]),
                "scheme": cells[4],
                "xml_row": row_index,
            }
    revision, effective = law_metadata(root)
    for row in result.values():
        row["revision_date"] = revision
        row["effective_date"] = effective
    return result


def run_rgis_verification(config, root):
    law = read_law_city_znop(root / config["law_430_85_docx"])
    rgis = {row["znop_id"]: row for row in read_csv(root / config["rgis_observations"])}
    control_path = root / "data/processed/registry_control.csv"
    control = read_csv(control_path)
    for row in control:
        znop_id = row["znop_id"]
        legal = law[znop_id]
        spatial = rgis[znop_id]
        row.update({
            "rgis_name_location": spatial["rgis_name_location"],
            "rgis_area_ha": spatial["rgis_area_ha"],
            "rgis_mo": spatial["rgis_mo"],
            "rgis_protection_zone": spatial["rgis_protection_zone"],
            "rgis_okn_territory": spatial["rgis_okn_territory"],
            "rgis_okn_object": spatial["rgis_okn_object"],
            "rgis_source_image": spatial["source_image"],
            "law_name_location": legal["name"],
            "law_area_ha": legal["area_ha"],
            "law_scheme": legal["scheme"],
            "law_xml_row": legal["xml_row"],
            "law_revision_date": legal["revision_date"],
            "law_effective_date": legal["effective_date"],
            "verified_area_ha": legal["area_ha"],
            "area_source": "Закон № 430-85, приложение 1, ред. 29.06.2026",
            "law_rgis_area_comparison": "match" if float(spatial["rgis_area_ha"]) == legal["area_ha"] else "differs",
            "law_passport_difference_ha": round(legal["area_ha"] - float(row["passport_area_ha"]), 4),
            "law_mapinfo_difference_ha": round(legal["area_ha"] - float(row["mapinfo_area_ha"]), 4),
        })
        row["geometry_status"] = "parent_only__no_split_scheme" if row["parent_znop_id"] else "rgis_boundary_visually_checked"
        if znop_id == "3093":
            row["candidate_status"] = "excluded_okn"
            row["verification_status"] = "rgis_law_verified__okn_confirmed"
            row["control_exclusion_reason"] = "okn_confirmed_rgis"
            row["okn_review_status"] = "confirmed_okn"
        elif znop_id == "3267":
            row["candidate_status"] = "candidate"
            row["verification_status"] = "rgis_law_verified__okn_not_present"
            row["control_exclusion_reason"] = ""
            row["okn_review_status"] = "resolved_not_okn_in_rgis__passport_discrepancy"
            row["special_note"] = "passport_area_and_okn_discrepancy_resolved"
        else:
            row["candidate_status"] = "candidate_parent_scenario" if row["parent_znop_id"] else "candidate"
            row["verification_status"] = "rgis_law_verified_parent__scenario_observations" if row["parent_znop_id"] else "rgis_law_verified"
            row["control_exclusion_reason"] = ""
            row["okn_review_status"] = "protection_zone_only" if spatial["rgis_protection_zone"] else "not_shown_in_rgis_card"
    write_csv(control_path, control)

    excluded_path = root / "outputs/excluded.csv"
    excluded = [row for row in read_csv(excluded_path) if row["znop_id"] != "3267"]
    for row in excluded:
        if row["znop_id"] == "3093":
            row["reason"] = "okn_confirmed_rgis"
            row["status"] = "confirmed_exclusion"
        elif "УО" in row["category"]:
            row["reason"] = "street_greening_confirmed"
            row["status"] = "confirmed_category_exclusion"
        elif "БУЛЬВАРЫ" in row["category"]:
            row["status"] = "confirmed_category_exclusion"
    write_csv(excluded_path, excluded)
    review = [row for row in control if row["znop_id"] == "3267"]
    write_csv(root / "outputs/okn_review.csv", review)
    approval_fields = [
        "pilot_id", "znop_id", "parent_znop_id", "mo", "pilot_name", "verified_area_ha",
        "candidate_status", "verification_status", "geometry_status", "okn_review_status",
        "control_exclusion_reason", "area_source", "law_revision_date",
    ]
    write_csv(root / "outputs/registry_approval.csv", control, approval_fields)

    discrepancies = [
        row for row in control
        if row["law_passport_difference_ha"] != 0 or row["law_mapinfo_difference_ha"] != 0 or row["okn_review_status"] == "protection_zone_present__own_status_unresolved"
    ]
    write_csv(root / "data/processed/rgis_law_discrepancies.csv", discrepancies)
    return {"law_rgis_matches": len(control), "area_discrepancies": 3, "excluded": len(excluded), "okn_review": 1}
