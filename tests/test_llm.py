from tangguh import llm

REPORTS = [
    {"status": "terverifikasi", "kecamatan": "Kubung", "nagari": "Selayo", "kerusakan_final": "berat", "penanganan": "Relokasi"},
    {"status": "terverifikasi", "kecamatan": "Kubung", "nagari": "Selayo", "kerusakan_final": "ringan", "penanganan": "Rehabilitasi"},
    {"status": "menunggu", "kecamatan": "Kubung", "nagari": "Selayo", "kerusakan_final": "ringan", "penanganan": ""},
]


def test_facts_hanya_terverifikasi():
    f = llm.build_facts(REPORTS)
    assert f["total_terverifikasi"] == 2 and f["per_kategori"]["berat"] == 1
    assert f["wilayah_terbanyak"]["jumlah"] == 2


def test_template_tanpa_api_key():
    r = llm.summarize(llm.build_facts(REPORTS))
    assert r["source"] == "template" and "2 rumah" in r["text"]


def test_angka_halusinasi_dibuang():
    f = llm.build_facts(REPORTS)
    r = llm.summarize(f, caller=lambda p: "Ada 2 rumah terdampak dan 57 korban jiwa.")
    assert r["source"] == "template" and "57" in r["note"]


def test_jawaban_benar_diterima():
    f = llm.build_facts(REPORTS)
    r = llm.summarize(f, caller=lambda p: "RINGKASAN UMUM: 2 rumah terverifikasi, 1 rusak berat dan 1 rusak ringan.")
    assert r["source"] == "gemini"


def test_llm_error_fallback():
    def boom(p):
        raise TimeoutError()
    assert llm.summarize(llm.build_facts(REPORTS), caller=boom)["source"] == "template"


def test_visual_json_rejects_duplicate_keys():
    import pytest
    with pytest.raises(ValueError):
        llm._parse_model_json('{"damage_severity":"mild","damage_severity":"severe"}')


def test_visual_json_rejects_non_finite_confidence():
    import pytest
    payload = {
        "damage_severity": "mild",
        "relevant_structure_visible": True,
        "confidence": float("nan"),
    }
    with pytest.raises(ValueError):
        llm.normalise_medic_severity(payload)


def test_visual_json_requires_exact_json_object():
    import pytest
    with pytest.raises(Exception):
        llm._parse_model_json('Hasil analisis: {"damage_severity":"mild"}')


def test_gateway_403_payment_verification_message_is_actionable():
    class FakeResponse:
        status_code = 403
        def json(self):
            return {"error": {"code": "customer_verification_required",
                              "message": "Add a credit card to use free AI Gateway credit."}}

    note = llm._safe_ai_http_error_note(FakeResponse(), service="Vercel AI Gateway")
    assert "metode pembayaran" in note.lower()
    assert "AI Gateway" in note
    assert "credit card" not in note.lower()


def test_gateway_403_generic_message_does_not_leak_upstream_body():
    class FakeResponse:
        status_code = 403
        def json(self):
            return {"error": {"message": "private upstream details and token=secret"}}

    note = llm._safe_ai_http_error_note(FakeResponse(), service="Vercel AI Gateway")
    assert "HTTP 403" in note
    assert "secret" not in note
