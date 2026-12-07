"""TANGGUH.AI forward-chaining expert system: facts -> rules -> explanations."""

from __future__ import annotations

import calendar
from difflib import SequenceMatcher
from typing import Iterable

from . import config, explanation_engine, inference_engine, knowledge_base
from .rules_utils import clean_digits, is_blank, norm_text, parse_coordinate, normalize_kerusakan

DEFAULT_REQUIRED = {
    "nama": "Nama pemilik/pelapor",
    "provinsi": "Provinsi",
    "kabupaten": "Kabupaten/Kota",
    "kecamatan": "Kecamatan",
    "desa": "Desa/Kelurahan",
}


def issue(code: str, level: str, field: str, message: str, ref_id=None) -> dict:
    item = {"code": code, "level": level, "field": field, "message": message}
    if ref_id is not None:
        item["ref_id"] = ref_id
    return item


def _infer(facts: dict, rule_set: list[dict]) -> list[dict]:
    return explanation_engine.explain_findings(inference_engine.infer(facts, rule_set))


def _required_value(rec: dict, field: str):
    value = rec.get(field)
    fallback = {"desa": "nagari", "nagari": "desa",
                "dusun": "jorong", "jorong": "dusun"}.get(field)
    if is_blank(value) and fallback:
        value = rec.get(fallback)
    legacy_solok = bool(rec.get("nagari") or rec.get("jorong")
                        or str(rec.get("nik") or "").startswith("13"))
    inferred = {"provinsi": "Sumatera Barat", "kabupaten": "Kabupaten Solok"}
    if is_blank(value) and legacy_solok and field in inferred:
        value = inferred[field]
    return value


def validate_completeness(rec: dict, required: dict | None = None) -> list[dict]:
    required = required or DEFAULT_REQUIRED
    facts = {"required": {
        field: {"missing": is_blank(_required_value(rec, field)), "label": label}
        for field, label in required.items()
    }}
    return _infer(facts, knowledge_base.required_field_rules(required))


def _nik_facts(nik, allowed_province=None) -> dict:
    allowed = allowed_province or config.ALLOWED_NIK_PROVINCE
    value = clean_digits(nik)
    present, numeric = bool(value), bool(value) and value.isdigit()
    valid_length = len(value) == 16
    province = value[:2] if numeric and len(value) >= 2 else ""
    birth_valid = False
    if numeric and valid_length:
        day, month, year = int(value[6:8]), int(value[8:10]), int(value[10:12])
        day = day - 40 if day > 40 else day
        valid_date = 1 <= month <= 12 and day >= 1
        if valid_date:
            valid_date = any(day <= calendar.monthrange(y, month)[1]
                             for y in (1900 + year, 2000 + year))
        birth_valid = valid_date
    return {"nik": {
        "present": present, "numeric": numeric, "length": len(value),
        "length_valid": valid_length, "province": province,
        "province_allowed": allowed == "all" or province in allowed,
        "allowed_description": "seluruh Indonesia" if allowed == "all" else ", ".join(allowed),
        "birth_valid": birth_valid,
        "sequence_valid": value[12:] != "0000" if valid_length else False,
    }}


def validate_nik(nik, allowed_province=None, field: str = "nik") -> list[dict]:
    rules = []
    for source in knowledge_base.NIK_RULES:
        rule = {**source, "then": {**source["then"], "field": field}}
        rules.append(rule)
    return _infer(_nik_facts(nik, allowed_province), rules)


def validate_kk(kk, field: str = "no_kk") -> list[dict]:
    value = clean_digits(kk)
    facts = {"kk": {"present": bool(value),
                    "valid": value.isdigit() and len(value) == 16}}
    rules = [{**source, "then": {**source["then"], "field": field}}
             for source in knowledge_base.KK_RULES]
    return _infer(facts, rules)


def _inside(point, bounds) -> bool:
    lat_min, lat_max, lon_min, lon_max = bounds
    lat, lon = point
    return lat_min <= lat <= lat_max and lon_min <= lon <= lon_max


def validate_coordinate(text, field: str = "koordinat",
                         check_sumbar: bool = True) -> list[dict]:
    point = parse_coordinate(text)
    parsed = point is not None
    facts = {"gps": {
        "present": not is_blank(text), "parsed": parsed,
        "lat": point[0] if parsed else None, "lon": point[1] if parsed else None,
        "in_indonesia": _inside(point, config.BBOX_INDONESIA) if parsed else False,
        "in_sumbar": _inside(point, config.BBOX_SUMBAR) if parsed else False,
        "check_sumbar": bool(check_sumbar),
    }}
    rules = [{**source, "then": {**source["then"], "field": field}}
             for source in knowledge_base.GPS_RULES]
    return _infer(facts, rules)


def _consistency_facts(rec: dict) -> dict:
    raw = rec.get("kerusakan")
    category = normalize_kerusakan(raw)
    nik, kk = clean_digits(rec.get("nik")), clean_digits(rec.get("no_kk"))
    return {
        "damage": {"raw": raw, "present": not is_blank(raw), "known": bool(category),
                   "requires_relocation": category in ("hanyut", "berat")},
        "handling": {"is_rehabilitation": "rehab" in norm_text(rec.get("penanganan"))},
        "identity": {"nik_present": bool(nik), "kk_present": bool(kk),
                     "same_nik_kk": bool(nik and kk and nik == kk)},
    }


def validate_consistency(rec: dict) -> list[dict]:
    return _infer(_consistency_facts(rec), knowledge_base.CONSISTENCY_RULES)


def _duplicate_facts(rec: dict, old: dict, threshold: float) -> dict:
    nik, kk = clean_digits(rec.get("nik")), clean_digits(rec.get("no_kk"))
    name, desc = norm_text(rec.get("nama")), norm_text(rec.get("deskripsi"))
    loc = norm_text(rec.get("desa") or rec.get("nagari") or rec.get("jorong") or rec.get("dusun"))
    old_loc = norm_text(old.get("desa") or old.get("nagari") or old.get("jorong") or old.get("dusun"))
    old_name, old_desc = norm_text(old.get("nama")), norm_text(old.get("deskripsi"))
    old_photo = (old.get("foto") or "").strip()
    photo = (rec.get("foto") or "").strip()
    old_nik, old_kk = clean_digits(old.get("nik")), clean_digits(old.get("no_kk"))
    return {"duplicate": {
        "id": old.get("id", old.get("no")),
        "nik_match": bool(nik and len(nik) == 16 and nik == old_nik),
        "kk_match": bool(kk and len(kk) == 16 and kk == old_kk),
        "name_location_match": bool(name and loc and loc == old_loc
                                    and SequenceMatcher(None, name, old_name).ratio() >= threshold),
        "location_description_match": bool(loc and old_loc and loc == old_loc and desc and old_desc
                                            and SequenceMatcher(None, desc, old_desc).ratio() >= .85),
        "photo_match": bool(photo and old_photo and photo == old_photo),
    }}


def find_duplicates(rec: dict, existing: Iterable[dict],
                    name_threshold: float = .88) -> list[dict]:
    findings, seen = [], set()
    for old in existing:
        old_id = old.get("id", old.get("no"))
        if rec.get("id") is not None and old_id == rec.get("id"):
            continue
        inferred = _infer(_duplicate_facts(rec, old, name_threshold),
                          knowledge_base.DUPLICATE_RULES)
        if inferred and old_id not in seen:
            seen.add(old_id)
            findings.append(inferred[0])
    return findings


def validate_record(rec: dict, existing: Iterable[dict] | None = None,
                    required: dict | None = None, allowed_province=None) -> list[dict]:
    findings = validate_completeness(rec, required)
    province = (rec.get("provinsi") or "").strip().lower()
    non_sumbar = province not in ("", "sumatera barat", "sumbar", "-")
    allowed = allowed_province or ("all" if non_sumbar else config.ALLOWED_NIK_PROVINCE)
    findings.extend(validate_nik(rec.get("nik"), allowed_province=allowed))
    findings.extend(validate_kk(rec.get("no_kk")))
    findings.extend(validate_coordinate(rec.get("koordinat"), check_sumbar=not non_sumbar))
    findings.extend(validate_consistency(rec))
    if existing is not None:
        findings.extend(find_duplicates(rec, existing))
    return findings


def status_from_issues(issues: list[dict]) -> str:
    levels = {item["level"] for item in issues}
    if "error" in levels:
        return "perlu_perbaikan"
    if "warning" in levels:
        return "perlu_cek"
    return "lolos"


def get_knowledge_base(required: dict | None = None) -> list[dict]:
    return knowledge_base.all_rules(required or DEFAULT_REQUIRED)
