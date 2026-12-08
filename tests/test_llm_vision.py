import json

import pytest
import requests

from tangguh import config, llm


def _vision_payload(severity="mild", confidence=0.87, relevant=True):
    return {
        "index": 0,
        "damage_severity": severity,
        "relevant_structure_visible": relevant,
        "confidence": confidence,
        "visual_evidence": ["Bagian dinding terlihat retak."],
        "note": "Bukti visual terbatas pada bagian yang tampak.",
    }


def test_medic_mild_maps_to_rusak_sedang():
    result = llm._normalise_vision_result(_vision_payload("mild"))
    assert result["status"] == "ok"
    assert result["label"] == "sedang"
    assert result["model_name"] == llm.MEDIC_MODEL_LABEL
    assert "bukan standar penilaian resmi" in result["note"]


def test_medic_severe_maps_to_rusak_berat():
    result = llm._normalise_vision_result(_vision_payload("severe"))
    assert result["status"] == "ok"
    assert result["label"] == "berat"


def test_medic_little_or_none_is_not_automatically_light_damage():
    result = llm._normalise_vision_result(_vision_payload("little_or_none"))
    assert result["status"] == "tidak_yakin"
    assert result["label"] is None
    assert "tidak otomatis disamakan" in result["note"]


def test_invalid_confidence_is_rejected():
    for value in (True, float("nan"), -0.1, 1.1, "0.9"):
        with pytest.raises(ValueError):
            llm._normalise_vision_result(_vision_payload(confidence=value))


def test_vision_posts_photo_bytes_without_report_identity(monkeypatch):
    monkeypatch.setattr(config, "GEMINI_API_KEY", "test-key")
    monkeypatch.setattr(config, "GEMINI_MODEL", "gemini-test")

    payload = {"results": [_vision_payload()]}
    response = type("Response", (), {
        "status_code": 200,
        "json": lambda self: {"candidates": [{"content": {"parts": [{"text": json.dumps(payload)}]}}]},
        "raise_for_status": lambda self: None,
    })()
    captured = {}

    def fake_post(url, headers, json, timeout):
        captured.update(url=url, headers=headers, body=json, timeout=timeout)
        return response

    monkeypatch.setattr(llm.requests, "post", fake_post)
    result = llm.analyze_damage_images([b"fake-jpeg-bytes"])

    assert len(result) == 1 and result[0]["label"] == "sedang"
    assert captured["url"].endswith("/models/gemini-test:generateContent")
    assert captured["headers"]["x-goog-api-key"] == "test-key"
    serialized_parts = json.dumps(captured["body"]["contents"][0]["parts"])
    assert "inline_data" in serialized_parts
    assert "NIK" not in serialized_parts and "nama" not in serialized_parts
    assert captured["timeout"] <= 30


def test_vision_retries_temporary_503_and_returns_safe_note(monkeypatch):
    monkeypatch.setattr(config, "GEMINI_API_KEY", "test-key")
    monkeypatch.setattr(config, "GEMINI_MODEL", "gemini-test")
    monkeypatch.setattr(llm.time, "sleep", lambda _seconds: None)
    calls = {"count": 0}

    class UnavailableResponse:
        status_code = 503

        def raise_for_status(self):
            raise requests.HTTPError(response=self)

    def fake_post(*_args, **_kwargs):
        calls["count"] += 1
        return UnavailableResponse()

    monkeypatch.setattr(llm.requests, "post", fake_post)
    result = llm.analyze_damage_images([b"fake-jpeg-bytes"])

    assert calls["count"] == 3
    assert result[0]["status"] == "error"
    assert "HTTP 503" in result[0]["note"]
    assert "test-key" not in result[0]["note"]
