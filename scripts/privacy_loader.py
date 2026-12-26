#!/usr/bin/env python3
"""Unified privacy-pattern loader for second-brain scripts.

Design principles:
- Never hardcode personal words (names, schools, handles, IDs) in source code,
  not even base64-encoded.
- Load personal patterns from:
  1. Environment variable ``PRIVACY_PATTERNS`` (for GitHub Actions Secrets / CI)
  2. Local gitignored file ``scripts/private-patterns.txt``
- Plain lines are escaped with ``re.escape()``. Prefix a line with ``regex:``
  to opt into raw regular-expression matching.
- Set ``STRICT_PRIVACY=1`` in CI to fail closed when no personal pattern source
  is configured, instead of silently passing with generic rules only.
"""

from __future__ import annotations

import os
import re
import sys
from pathlib import Path

ENV_PATTERNS_VAR = "PRIVACY_PATTERNS"
ENV_STRICT_VAR = "STRICT_PRIVACY"
DEFAULT_PATTERNS_RELPATH = Path("scripts") / "private-patterns.txt"
REGEX_PREFIX = "regex:"

PHONE_PATTERN = r"(?<!\d)1[3-9]\d{9}(?!\d)"
EMAIL_PATTERN = r"[a-zA-Z0-9_.+-]+@[a-zA-Z0-9-]+\.[a-zA-Z0-9-.]+"
INFRA_PATTERNS: tuple[str, ...] = (
    r"C:\\Users\\\d+",
    r"192\.168\.\d+\.\d+",
    r"172\.(?:1[6-9]|2\d|3[01])\.\d+\.\d+",
    # Exclude Windows build strings (e.g. 10.0.26200.9457) and .NET Version=10.0.0.0
    r"(?<![\d.])(?<!Version=)10\.(?!0\.\d{4,}\.\d{4,})\d+\.\d+\.\d+",
)

_NEVER_MATCH = re.compile(r"(?!x)x")


def _parse_pattern_lines(raw_text: str, source: str = "unknown") -> list[str]:
    patterns: list[str] = []
    invalid_lines: list[tuple[int, str]] = []
    for line_no, line in enumerate(raw_text.splitlines(), start=1):
        entry = line.strip()
        if not entry or entry.startswith("#"):
            continue
        if entry.startswith(REGEX_PREFIX):
            expr = entry[len(REGEX_PREFIX) :].strip()
            if not expr:
                continue
            try:
                # Validate wrapped expression to catch both syntax errors and inline global flags.
                re.compile(f"(?:{expr})")
            except re.error as exc:
                invalid_lines.append((line_no, str(exc)))
                continue
            patterns.append(expr)
        else:
            patterns.append(re.escape(entry))

    if invalid_lines:
        for line_no, msg in invalid_lines:
            print(
                f"[ERROR] Invalid regex in {source} at line {line_no}: {msg} "
                "(raw pattern omitted to avoid leaking secrets; fix regex syntax "
                "or remove the 'regex:' prefix to match literally).",
                file=sys.stderr,
            )
        raise SystemExit(1)

    return patterns


def _is_truthy(value: str | None) -> bool:
    return (value or "").strip().lower() in {"1", "true", "yes", "on"}


def load_personal_patterns(root: Path | str | None = None) -> tuple[list[str], str]:
    """Return ``(patterns, source_label)`` for personal privacy rules only.

    Priority: ``PRIVACY_PATTERNS`` env var > ``scripts/private-patterns.txt``.
    """
    env_raw = os.environ.get(ENV_PATTERNS_VAR, "")
    if env_raw.strip():
        source = f"env:{ENV_PATTERNS_VAR}"
        return _parse_pattern_lines(env_raw, source), source

    base = Path(root) if root is not None else Path(__file__).resolve().parent.parent
    pats_file = base / DEFAULT_PATTERNS_RELPATH
    if pats_file.is_file():
        source = str(pats_file)
        text = pats_file.read_text(encoding="utf-8", errors="ignore")
        return _parse_pattern_lines(text, source), source

    return [], "none"


def load_privacy_patterns(
    root: Path | str | None = None,
    *,
    include_phone: bool = False,
    include_email: bool = False,
    include_infra: bool = False,
    strict: bool | None = None,
) -> list[str]:
    """Load personal patterns (from Secret/file) plus selected generic patterns."""
    personal, source = load_personal_patterns(root)
    if strict is None:
        strict = _is_truthy(os.environ.get(ENV_STRICT_VAR))

    if strict and not personal:
        print(
            f"[ERROR] {ENV_STRICT_VAR}=1 is set, but no personal privacy patterns were loaded "
            f"(source={source}). Configure GitHub Secret {ENV_PATTERNS_VAR} or create "
            f"{DEFAULT_PATTERNS_RELPATH}.",
            file=sys.stderr,
        )
        raise SystemExit(1)

    if not personal and source == "none":
        print(
            f"[WARN] No personal privacy patterns found (set {ENV_PATTERNS_VAR} or create "
            f"{DEFAULT_PATTERNS_RELPATH}); running with generic rules only.",
            file=sys.stderr,
        )

    patterns = list(personal)
    if include_infra:
        patterns.extend(INFRA_PATTERNS)
    if include_phone:
        patterns.append(PHONE_PATTERN)
    if include_email:
        patterns.append(EMAIL_PATTERN)
    return patterns


def compile_privacy_regex(patterns: list[str], *, ignore_case: bool = False) -> re.Pattern[str]:
    """Compile a list of regex strings; returns a never-matching regex when empty."""
    if not patterns:
        return _NEVER_MATCH
    flags = re.IGNORECASE if ignore_case else 0
    try:
        return re.compile("|".join(f"(?:{p})" for p in patterns), flags)
    except re.error as exc:
        print(
            f"[ERROR] Failed to compile combined privacy regex: {exc} "
            "(patterns omitted to avoid leaking secrets).",
            file=sys.stderr,
        )
        raise SystemExit(1)
