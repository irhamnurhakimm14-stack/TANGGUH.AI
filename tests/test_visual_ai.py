import pytest

from tangguh.llm import normalise_medic_severity, _parse_model_json


def test_medic_severe_maps_to_berat():
    result = normalise_medic_severity({
        "damage_severity": "severe",
        "relevant_structure_visible": True,
        "confidence": 0.91,
        "visual_evidence": ["Atap dan dinding runtuh"],
        "note": "Kerusakan berat terlihat",
    })
    assert result["status"] == "ok"
    assert result["label"] == "berat"
    assert result["model_name"].startswith("Gemini Vision")
    assert "standar penilaian resmi" in result["note"]


def test_medic_mild_maps_to_sedang():
    result = normalise_medic_severity({
        "damage_severity": "mild",
        "relevant_structure_visible": True,
        "confidence": 0.84,
        "visual_evidence": [],
    })
    assert result["label"] == "sedang"
    assert result["status"] == "ok"


def test_low_confidence_keeps_recommendation_but_requires_manual_review():
    result = normalise_medic_severity({
        "damage_severity": "mild",
        "relevant_structure_visible": True,
        "confidence": 0.42,
    })
    assert result["label"] == "sedang"
    assert result["status"] == "tidak_yakin"
    assert "wajib diperiksa manual" in result["note"]


def test_little_or_none_is_not_mislabelled_as_rusak_ringan():
    result = normalise_medic_severity({
        "damage_severity": "little_or_none",
        "relevant_structure_visible": True,
        "confidence": 0.93,
        "visual_evidence": ["Tidak tampak kerusakan jelas"],
    })
    assert result["label"] is None
    assert result["status"] == "tidak_yakin"
    assert "tidak otomatis disamakan" in result["note"].lower()


def test_irrelevant_photo_does_not_force_a_damage_class():
    result = normalise_medic_severity({
        "damage_severity": "not_applicable",
        "relevant_structure_visible": False,
        "confidence": 0.88,
        "visual_evidence": ["Foto hanya menampilkan orang"],
    })
    assert result["label"] is None
    assert result["status"] == "tidak_yakin"


def test_unknown_severity_is_rejected():
    with pytest.raises(ValueError):
        normalise_medic_severity({
            "damage_severity": "medium",
            "relevant_structure_visible": True,
            "confidence": 0.8,
        })


def test_parser_accepts_json_code_fence():
    raw = "```json\n{\"damage_severity\":\"mild\",\"relevant_structure_visible\":true,\"confidence\":0.8}\n```"
    payload = _parse_model_json(raw)
    assert payload["damage_severity"] == "mild"
