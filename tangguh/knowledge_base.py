"""Knowledge Base TANGGUH.AI.

Aturan disimpan sebagai deklarasi (IF conditions -> THEN conclusion), bukan
sebagai rangkaian keputusan yang tersebar di fungsi validasi. Fakta dihitung
dari laporan, lalu dievaluasi oleh inference_engine.
"""

from __future__ import annotations


def _condition(fact: str, op: str, value=True) -> dict:
    return {"fact": fact, "op": op, "value": value}


def _rule(rule_id: str, conditions: list[dict], code: str, level: str,
          field: str, explanation_key: str, *, priority: int = 100,
          exclusive_group: str | None = None, params: dict | None = None) -> dict:
    return {
        "id": rule_id,
        "if": conditions,
        "then": {
            "code": code,
            "level": level,
            "field": field,
            "explanation_key": explanation_key,
            "params": params or {},
        },
        "priority": priority,
        "exclusive_group": exclusive_group,
    }


# Aturan wajib dinamis dibuat dari daftar field pada form / proses batch.
# Setiap field menjadi satu aturan IF missing[field] THEN temuan KOSONG.
def required_field_rules(required: dict[str, str]) -> list[dict]:
    return [
        _rule(
            f"REQUIRED_{field.upper()}",
            [_condition(f"required.{field}.missing", "eq", True)],
            "KOSONG", "error", field, "missing_required",
            params={"label": {"fact": f"required.{field}.label"}},
        )
        for field, _label in required.items()
    ]


NIK_RULES = [
    _rule("NIK_NON_NUMERIC",
          [_condition("nik.present", "eq", True),
           _condition("nik.numeric", "eq", False)],
          "NIK_BUKAN_ANGKA", "error", "nik", "nik_non_numeric", priority=10),
    _rule("NIK_LENGTH",
          [_condition("nik.present", "eq", True),
           _condition("nik.numeric", "eq", True),
           _condition("nik.length_valid", "eq", False)],
          "NIK_PANJANG", "error", "nik", "nik_length", priority=20,
          params={"actual_length": {"fact": "nik.length"}}),
    _rule("NIK_PROVINCE",
          [_condition("nik.present", "eq", True),
           _condition("nik.numeric", "eq", True),
           _condition("nik.length_valid", "eq", True),
           _condition("nik.province_allowed", "eq", False)],
          "NIK_LUAR_WILAYAH", "warning", "nik", "nik_province", priority=30,
          params={"province": {"fact": "nik.province"},
                  "allowed_description": {"fact": "nik.allowed_description"}}),
    _rule("NIK_BIRTH_DATE",
          [_condition("nik.present", "eq", True),
           _condition("nik.numeric", "eq", True),
           _condition("nik.length_valid", "eq", True),
           _condition("nik.birth_valid", "eq", False)],
          "NIK_TGL_LAHIR", "error", "nik", "nik_birth_date", priority=40),
    _rule("NIK_SEQUENCE",
          [_condition("nik.present", "eq", True),
           _condition("nik.numeric", "eq", True),
           _condition("nik.length_valid", "eq", True),
           _condition("nik.sequence_valid", "eq", False)],
          "NIK_URUT_NOL", "error", "nik", "nik_sequence", priority=50),
]


KK_RULES = [
    _rule("KK_FORMAT",
          [_condition("kk.present", "eq", True),
           _condition("kk.valid", "eq", False)],
          "KK_FORMAT", "error", "no_kk", "kk_format"),
]


GPS_RULES = [
    _rule("GPS_FORMAT",
          [_condition("gps.present", "eq", True),
           _condition("gps.parsed", "eq", False)],
          "GPS_FORMAT", "error", "koordinat", "gps_format", priority=10),
    _rule("GPS_OUTSIDE_INDONESIA",
          [_condition("gps.present", "eq", True),
           _condition("gps.parsed", "eq", True),
           _condition("gps.in_indonesia", "eq", False)],
          "GPS_LUAR_INDONESIA", "error", "koordinat", "gps_outside_indonesia",
          priority=20,
          params={"lat": {"fact": "gps.lat"}, "lon": {"fact": "gps.lon"}}),
    _rule("GPS_OUTSIDE_SUMBAR",
          [_condition("gps.present", "eq", True),
           _condition("gps.parsed", "eq", True),
           _condition("gps.in_indonesia", "eq", True),
           _condition("gps.check_sumbar", "eq", True),
           _condition("gps.in_sumbar", "eq", False)],
          "GPS_LUAR_SUMBAR", "warning", "koordinat", "gps_outside_sumbar",
          priority=30,
          params={"lat": {"fact": "gps.lat"}, "lon": {"fact": "gps.lon"}}),
]


CONSISTENCY_RULES = [
    _rule("UNKNOWN_DAMAGE_CATEGORY",
          [_condition("damage.present", "eq", True),
           _condition("damage.known", "eq", False)],
          "KERUSAKAN_TAK_DIKENAL", "error", "kerusakan", "unknown_damage",
          priority=10,
          params={"category_raw": {"fact": "damage.raw"}}),
    _rule("SEVERE_REHABILITATION_MISMATCH",
          [_condition("damage.requires_relocation", "eq", True),
           _condition("handling.is_rehabilitation", "eq", True)],
          "KONSISTENSI_PENANGANAN", "warning", "penanganan",
          "handling_mismatch", priority=20,
          params={"category_raw": {"fact": "damage.raw"}}),
    _rule("NIK_EQUALS_KK",
          [_condition("identity.nik_present", "eq", True),
           _condition("identity.kk_present", "eq", True),
           _condition("identity.same_nik_kk", "eq", True)],
          "NIK_SAMA_KK", "error", "no_kk", "nik_equals_kk", priority=30),
]


# Aturan duplikasi bersifat eksklusif per laporan pembanding.
# Hanya aturan dengan prioritas tertinggi yang dipakai untuk satu pembanding.
DUPLICATE_RULES = [
    _rule("DUPLICATE_NIK",
          [_condition("duplicate.nik_match", "eq", True)],
          "DUP_NIK", "warning", "nik", "duplicate_nik", priority=10,
          exclusive_group="duplicate_candidate",
          params={"ref_id": {"fact": "duplicate.id"}}),
    _rule("DUPLICATE_KK",
          [_condition("duplicate.kk_match", "eq", True)],
          "DUP_KK", "warning", "nik", "duplicate_kk", priority=20,
          exclusive_group="duplicate_candidate",
          params={"ref_id": {"fact": "duplicate.id"}}),
    _rule("DUPLICATE_NAME_LOCATION",
          [_condition("duplicate.name_location_match", "eq", True)],
          "DUP_NAMA", "warning", "nik", "duplicate_name_location", priority=30,
          exclusive_group="duplicate_candidate",
          params={"ref_id": {"fact": "duplicate.id"}}),
    _rule("DUPLICATE_LOCATION_DESCRIPTION",
          [_condition("duplicate.location_description_match", "eq", True)],
          "DUP_LOKASI", "warning", "nik", "duplicate_location_description",
          priority=40, exclusive_group="duplicate_candidate",
          params={"ref_id": {"fact": "duplicate.id"}}),
    _rule("DUPLICATE_PHOTO",
          [_condition("duplicate.photo_match", "eq", True)],
          "DUP_FOTO", "warning", "nik", "duplicate_photo", priority=50,
          exclusive_group="duplicate_candidate",
          params={"ref_id": {"fact": "duplicate.id"}}),
]


def all_rules(required: dict[str, str] | None = None) -> list[dict]:
    """Mengembalikan salinan deklarasi aturan untuk audit / dokumentasi."""
    rules = []
    if required:
        rules.extend(required_field_rules(required))
    rules.extend(NIK_RULES)
    rules.extend(KK_RULES)
    rules.extend(GPS_RULES)
    rules.extend(CONSISTENCY_RULES)
    rules.extend(DUPLICATE_RULES)
    return [dict(rule) for rule in rules]
