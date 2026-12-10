from tangguh import rules


def test_findings_include_rule_trace_and_human_explanation():
    findings = rules.validate_nik("1302139913500001")
    assert len(findings) == 1
    finding = findings[0]
    assert finding["rule_id"] == "NIK_BIRTH_DATE"
    assert "tanggal lahir" in finding["explanation"].lower()
    assert finding["recommendation"]
    assert "Alasan:" in finding["message"]


def test_duplicate_rules_apply_priority_per_candidate():
    old = {
        "id": "TG-001",
        "nama": "Budi Santoso",
        "nik": "1302131409500001",
        "no_kk": "1302130111100006",
        "jorong": "Guci IV",
    }
    current = {
        "nama": "Budi Santoso",
        "nik": "1302131409500001",
        "no_kk": "1302130111100006",
        "jorong": "Guci IV",
    }
    findings = rules.find_duplicates(current, [old])
    assert len(findings) == 1
    assert findings[0]["code"] == "DUP_NIK"
    assert findings[0]["rule_id"] == "DUPLICATE_NIK"
    assert findings[0]["ref_id"] == "TG-001"


def test_knowledge_base_is_declarative_and_auditable():
    catalog = rules.get_knowledge_base()
    ids = {rule["id"] for rule in catalog}
    assert "NIK_LENGTH" in ids
    assert "GPS_OUTSIDE_INDONESIA" in ids
    assert "DUPLICATE_NIK" in ids
    assert all("if" in rule and "then" in rule for rule in catalog)


def test_custom_required_fields_use_inference_engine():
    findings = rules.validate_completeness(
        {"nama": "Pelapor"},
        required={"nama": "Nama", "lokasi": "Lokasi kejadian"},
    )
    assert len(findings) == 1
    assert findings[0]["code"] == "KOSONG"
    assert findings[0]["field"] == "lokasi"
    assert findings[0]["rule_id"] == "REQUIRED_LOKASI"
