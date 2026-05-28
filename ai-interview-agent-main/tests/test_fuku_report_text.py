"""Tests for fuku_report_text.format_fuku_section_value (standalone load — avoids app.services llm import)."""

from __future__ import annotations

import importlib.util
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[1]
_SPEC = importlib.util.spec_from_file_location(
    "fuku_report_text",
    _ROOT / "app" / "services" / "fuku_report_text.py",
)
assert _SPEC and _SPEC.loader
_mod = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(_mod)
format_fuku_section_value = _mod.format_fuku_section_value


def test_plain_string_unchanged():
    assert format_fuku_section_value("  hello  ") == "hello"


def test_json_string_parsed_to_readable():
    s = '{"currency": "SGD", "note": "Discuss later"}'
    out = format_fuku_section_value(s)
    assert "currency" in out.lower() or "SGD" in out
    assert "Discuss later" in out


def test_dict_to_block():
    out = format_fuku_section_value(
        {"languages": ["English"], "programming": ["Python", "SQL"]}
    )
    assert "languages" in out.lower()
    assert "English" in out
    assert "Python" in out


def test_list_of_dicts_numbered():
    out = format_fuku_section_value(
        [
            {"school": "NTU", "degree": "MSc"},
            {"school": "Other", "degree": "BSc"},
        ]
    )
    assert "NTU" in out
    assert "(1)" in out or "school" in out.lower()


def test_name_prefix_plus_json_array_in_string():
    """姓名叙述 + 配平 JSON 数组（] 后可有其它文字时由 extract 截断）。"""
    s = (
        'DIAO Shengjia [{"school": "Nanyang Technological University", '
        '"location": "Singapore", "degree": "MSc"}]'
    )
    out = format_fuku_section_value(s)
    assert "DIAO Shengjia" in out
    assert "Nanyang" in out or "Singapore" in out
