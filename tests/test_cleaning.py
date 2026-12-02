"""Unit tests for the safe cleaning helpers (no external dependencies)."""

from __future__ import annotations

from occurrence_parser.cleaning import (
    clean_markdown,
    dehyphenate,
    normalize_unicode,
    strip_repeated_lines,
)


def test_dehyphenate_joins_broken_words_but_keeps_ranges() -> None:
    assert dehyphenate("spe-\ncies") == "species"
    assert dehyphenate("1980-\n1990") == "1980-\n1990"


def test_normalize_unicode_expands_ligatures() -> None:
    assert normalize_unicode("ﬁcus") == "ficus"


def test_strip_repeated_lines_needs_page_breaks() -> None:
    text = "Pfeiffer et al.\nbody"
    assert strip_repeated_lines(text) == text


def test_strip_repeated_lines_removes_running_heads() -> None:
    pages = [
        "The Formicidae of Borneo\npage one body",
        "The Formicidae of Borneo\npage two body",
        "The Formicidae of Borneo\npage three body",
        "The Formicidae of Borneo\npage four body",
    ]
    cleaned = strip_repeated_lines("\f".join(pages))
    assert "The Formicidae of Borneo" not in cleaned
    assert "page one body" in cleaned


def test_clean_markdown_is_idempotent_enough() -> None:
    raw = "A spe-\ncies\r\n\r\n\r\nnext"
    once = clean_markdown(raw)
    twice = clean_markdown(once)
    assert once == twice
