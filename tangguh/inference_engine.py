"""Generic production-rule inference engine for TANGGUH.AI rule-based expert system.

Engine menerima fakta dan deklarasi aturan dari knowledge_base, mengevaluasi
kondisi IF secara deterministik, lalu menghasilkan kesimpulan THEN beserta
jejak rule_id. Tidak ada aturan domain yang ditanam di mesin inferensi.
"""

from __future__ import annotations

from typing import Any, Iterable


def get_fact(facts: dict, path: str) -> Any:
    """Ambil fakta dengan dot-path, misalnya 'gps.in_indonesia'."""
    current: Any = facts
    for part in path.split("."):
        if not isinstance(current, dict) or part not in current:
            return None
        current = current[part]
    return current


def _resolve(value: Any, facts: dict) -> Any:
    if isinstance(value, dict) and set(value) == {"fact"}:
        return get_fact(facts, value["fact"])
    return value


def _condition_matches(condition: dict, facts: dict) -> bool:
    actual = get_fact(facts, condition["fact"])
    expected = _resolve(condition.get("value"), facts)
    op = condition.get("op", "eq")

    operations = {
        "eq": lambda: actual == expected,
        "ne": lambda: actual != expected,
        "in": lambda: actual in expected,
        "not_in": lambda: actual not in expected,
        "gt": lambda: actual is not None and actual > expected,
        "gte": lambda: actual is not None and actual >= expected,
        "lt": lambda: actual is not None and actual < expected,
        "lte": lambda: actual is not None and actual <= expected,
        "contains": lambda: expected in actual if actual is not None else False,
        "startswith": lambda: str(actual or "").startswith(str(expected)),
    }
    if op not in operations:
        raise ValueError(f"Operator kondisi tidak didukung: {op}")
    return bool(operations[op]())


def infer(facts: dict, rules: Iterable[dict]) -> list[dict]:
    """Jalankan aturan secara production-rule inference dan kembalikan kesimpulan.

    Aturan diurutkan menurut prioritas numerik terkecil. exclusive_group
    memastikan hanya satu aturan terpilih untuk satu kelompok fakta, misalnya
    satu alasan duplikasi per laporan pembanding.
    """
    ordered = sorted(rules, key=lambda item: (item.get("priority", 100), item["id"]))
    conclusions: list[dict] = []
    matched_groups: set[str] = set()

    for rule in ordered:
        group = rule.get("exclusive_group")
        if group and group in matched_groups:
            continue

        conditions = rule.get("if", [])
        if not all(_condition_matches(condition, facts) for condition in conditions):
            continue

        then = rule["then"]
        params = {
            key: _resolve(value, facts)
            for key, value in then.get("params", {}).items()
        }
        result = {
            "rule_id": rule["id"],
            "code": then["code"],
            "level": then["level"],
            "field": then["field"],
            "explanation_key": then["explanation_key"],
            "params": params,
        }
        if "ref_id" in params and params["ref_id"] is not None:
            result["ref_id"] = params["ref_id"]
        conclusions.append(result)
        if group:
            matched_groups.add(group)

    return conclusions
