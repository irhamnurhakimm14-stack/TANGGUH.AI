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
    assert r["source"] == "template" and "57" not in r["text"] and "2 rumah" in r["text"]


def test_jawaban_benar_diterima():
    f = llm.build_facts(REPORTS)
    r = llm.summarize(f, caller=lambda p: '{"order": [0]}')
    assert r["source"] == "gemini" and "2 rumah" in r["text"]


def test_llm_error_fallback():
    def boom(p):
        raise TimeoutError()
    assert llm.summarize(llm.build_facts(REPORTS), caller=boom)["source"] == "template"


class _FakeResponse:
    def __init__(self, status_code, payload=None):
        self.status_code = status_code
        self._payload = payload or {}

    def raise_for_status(self):
        if self.status_code >= 400:
            import requests
            error = requests.HTTPError(f"HTTP {self.status_code}")
            error.response = self
            raise error

    def json(self):
        return self._payload


def test_gemini_retry_503_then_success(monkeypatch):
    import requests

    facts = llm.build_facts(REPORTS)
    monkeypatch.setattr(llm.config, "GEMINI_API_KEY", "test-key")
    responses = [
        _FakeResponse(503),
        _FakeResponse(503),
        _FakeResponse(200, {
            "candidates": [{"content": {"parts": [{"text": '{"order": [0]}'}]}}]
        }),
    ]
    calls = []
    delays = []

    def fake_post(*args, **kwargs):
        calls.append((args, kwargs))
        return responses.pop(0)

    monkeypatch.setattr(llm.requests, "post", fake_post)
    monkeypatch.setattr(llm.time, "sleep", delays.append)

    result = llm.summarize(facts)

    assert result["source"] == "gemini"
    assert len(calls) == 3
    assert delays == [1.0, 2.0]
    assert [call[1]["timeout"] for call in calls] == [15, 5, 5]


def test_gemini_retry_exhausted_uses_friendly_template_fallback(monkeypatch):
    facts = llm.build_facts(REPORTS)
    monkeypatch.setattr(llm.config, "GEMINI_API_KEY", "test-key")
    calls = []
    delays = []

    def fake_post(*args, **kwargs):
        calls.append((args, kwargs))
        return _FakeResponse(503)

    monkeypatch.setattr(llm.requests, "post", fake_post)
    monkeypatch.setattr(llm.time, "sleep", delays.append)

    result = llm.summarize(facts)

    assert result["source"] == "template"
    assert len(calls) == 3
    assert delays == [1.0, 2.0]
    assert "HTTP 503" in result["note"]
    assert "beberapa percobaan" in result["note"]
    assert "ringkasan template digunakan" in result["note"]


def test_non_retryable_http_error_falls_back_without_retry(monkeypatch):
    facts = llm.build_facts(REPORTS)
    monkeypatch.setattr(llm.config, "GEMINI_API_KEY", "test-key")
    calls = []
    delays = []

    def fake_post(*args, **kwargs):
        calls.append((args, kwargs))
        return _FakeResponse(400)

    monkeypatch.setattr(llm.requests, "post", fake_post)
    monkeypatch.setattr(llm.time, "sleep", delays.append)

    result = llm.summarize(facts)

    assert result["source"] == "template"
    assert len(calls) == 1
    assert delays == []
    assert "HTTP 400" in result["note"]


def test_gemini_connection_error_is_retried(monkeypatch):
    import requests

    facts = llm.build_facts(REPORTS)
    monkeypatch.setattr(llm.config, "GEMINI_API_KEY", "test-key")
    calls = []
    delays = []

    def fake_post(*args, **kwargs):
        calls.append((args, kwargs))
        if len(calls) < 3:
            raise requests.ConnectionError("temporary network error")
        return _FakeResponse(200, {
            "candidates": [{"content": {"parts": [{"text": '{"order": [0]}'}]}}]
        })

    monkeypatch.setattr(llm.requests, "post", fake_post)
    monkeypatch.setattr(llm.time, "sleep", delays.append)

    result = llm.summarize(facts)

    assert result["source"] == "gemini"
    assert len(calls) == 3
    assert delays == [1.0, 2.0]
