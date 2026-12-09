"""Isolated knowledge pilot. It does not import or call the desktop gateway."""
from __future__ import annotations

from .extract import extract
from .query import acceptance_questions, ask
from .sources import validate_all

__all__ = ["acceptance_questions", "ask", "build_index", "validate_all"]


def build_index() -> dict:
    sources = validate_all()
    return extract(sources)
