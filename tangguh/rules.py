"""Public compatibility facade for the TANGGUH.AI expert system.

Domain decisions live in knowledge_base.py. The generic inference mechanism is
in inference_engine.py, and user-facing explanations are produced by
explanation_engine.py. This module preserves the historical import path used
by Flask routes, batch processing, and tests.
"""

from .expert_system import (
    DEFAULT_REQUIRED,
    clean_digits,
    find_duplicates,
    get_knowledge_base,
    issue,
    is_blank,
    norm_text,
    normalize_kerusakan,
    parse_coordinate,
    status_from_issues,
    validate_completeness,
    validate_consistency,
    validate_coordinate,
    validate_kk,
    validate_nik,
    validate_record,
)
from .rules_utils import KERUSAKAN_ALIAS

__all__ = [
    "DEFAULT_REQUIRED", "KERUSAKAN_ALIAS", "clean_digits", "find_duplicates",
    "get_knowledge_base", "issue", "is_blank", "norm_text",
    "normalize_kerusakan", "parse_coordinate", "status_from_issues",
    "validate_completeness", "validate_consistency", "validate_coordinate",
    "validate_kk", "validate_nik", "validate_record",
]
