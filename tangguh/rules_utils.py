"""Utility normalizers used by TANGGUH.AI expert-system fact extraction."""

from __future__ import annotations

import re


def clean_digits(value) -> str:
    if value is None:
        return ""
    text = str(value).strip()
    if text.lower() in ("nan", "none", "-"):
        return ""
    text = text.lstrip("'’").replace(chr(96), "").replace(" ", "").replace("-", "")
    return text[:-2] if re.fullmatch(r"\d+\.0", text) else text


def is_blank(value) -> bool:
    return value is None or str(value).strip().lower() in ("", "nan", "none")


def norm_text(value) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9 ]", " ", str(value or "").lower())).strip()


_COORD = re.compile(r"(-?\d+(?:[.,]\d+)?)\s*°?\s*([NSEW])?", re.I)


def parse_coordinate(text):
    if is_blank(text):
        return None
    parts = _COORD.findall(str(text).replace("\n", " "))
    if len(parts) < 2:
        return None
    values = []
    for number, hemisphere in parts[:2]:
        value = float(number.replace(",", "."))
        if hemisphere.upper() in ("S", "W"):
            value = -abs(value)
        values.append(value)
    latitude, longitude = values
    if abs(latitude) > 90 and abs(longitude) <= 90:
        latitude, longitude = longitude, latitude
    return latitude, longitude


KERUSAKAN_ALIAS = {
    "rusak ringan": "ringan", "rr": "ringan", "ringan": "ringan",
    "rusak sedang": "sedang", "rs": "sedang", "sedang": "sedang",
    "rusak berat": "berat", "rb": "berat", "berat": "berat",
    "hanyut": "hanyut", "hanyut hilang": "hanyut", "hilang": "hanyut",
}


def normalize_kerusakan(value) -> str:
    return KERUSAKAN_ALIAS.get(norm_text(value), "")
