"""Normalize Fuku six-section report values to readable plain text for HTML display."""

from __future__ import annotations

import json
from typing import Any


def _extract_balanced_json(s: str, start: int) -> str | None:
    """从 start 起截取与首个 [ 或 { 配平的 JSON 子串（忽略字符串内的括号）。"""
    if start < 0 or start >= len(s):
        return None
    o = s[start]
    if o not in "[{":
        return None
    stack: list[str] = []
    in_string = False
    escaped = False
    i = start
    while i < len(s):
        c = s[i]
        if in_string:
            if escaped:
                escaped = False
            elif c == "\\":
                escaped = True
            elif c == '"':
                in_string = False
            i += 1
            continue
        if c == '"':
            in_string = True
            i += 1
            continue
        if c == "[":
            stack.append("]")
        elif c == "{":
            stack.append("}")
        elif c in "]}":
            if not stack or c != stack[-1]:
                return None
            stack.pop()
            if not stack:
                return s[start : i + 1]
        i += 1
    return None


def _parse_json_fragment_with_prefix(t: str) -> tuple[Any, str] | None:
    """解析整段或首个配平 JSON；返回 (parsed, 前缀叙述)。"""
    t = t.strip()
    if not t:
        return None
    try:
        return json.loads(t), ""
    except json.JSONDecodeError:
        pass
    i_obj = t.find("{")
    i_arr = t.find("[")
    candidates = [x for x in (i_obj, i_arr) if x >= 0]
    if not candidates:
        return None
    start = min(candidates)
    frag = _extract_balanced_json(t, start)
    if not frag:
        return None
    try:
        return json.loads(frag), t[:start].strip()
    except json.JSONDecodeError:
        return None


def format_fuku_section_value(v: Any) -> str:
    """Turn LLM output (str / dict / list / JSON-in-string) into readable multi-line text."""
    if v is None:
        return ""
    if isinstance(v, str):
        t = v.strip()
        if not t:
            return ""
        if (t.startswith("{") and t.endswith("}")) or (t.startswith("[") and t.endswith("]")):
            try:
                return format_fuku_section_value(json.loads(t))
            except (json.JSONDecodeError, TypeError, ValueError):
                pass
        parsed = _parse_json_fragment_with_prefix(t)
        if parsed is not None:
            obj, prefix = parsed
            body = format_fuku_section_value(obj)
            if prefix:
                return f"{prefix}\n\n{body}".strip()
            return body
        return t
    if isinstance(v, bool):
        return "Yes" if v else "No"
    if isinstance(v, (int, float)):
        return str(v)
    if isinstance(v, list):
        parts: list[str] = []
        for item in v:
            if isinstance(item, dict):
                parts.append(_dict_to_readable_block(item))
            else:
                s = str(item).strip()
                if s:
                    parts.append(s)
        return "\n\n".join(parts).strip()
    if isinstance(v, dict):
        return _dict_to_readable_block(v)
    return str(v).strip()


def _dict_to_readable_block(d: dict[str, Any], indent: int = 0) -> str:
    pad = "  " * indent
    lines: list[str] = []
    for k, val in d.items():
        label = str(k).replace("_", " ").strip()
        if not label:
            label = str(k)
        if val is None or val == "":
            continue
        if isinstance(val, dict):
            lines.append(f"{pad}{label}:")
            inner = _dict_to_readable_block(val, indent + 1)
            if inner:
                lines.append(inner)
        elif isinstance(val, list):
            if not val:
                continue
            if all(isinstance(x, dict) for x in val):
                lines.append(f"{pad}{label}:")
                for idx, sub in enumerate(val, start=1):
                    blk = _dict_to_readable_block(sub, indent + 1)
                    if blk:
                        lines.append(f"{pad}  ({idx})")
                        lines.append(blk)
            else:
                flat = ", ".join(str(x).strip() for x in val if str(x).strip())
                if flat:
                    lines.append(f"{pad}{label}: {flat}")
        else:
            lines.append(f"{pad}{label}: {val}")
    return "\n".join(lines).strip()
