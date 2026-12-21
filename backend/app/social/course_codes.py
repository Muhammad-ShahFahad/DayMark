"""Course codes compared loosely, so "CS-101" and "cs 101" match."""

import re

from sqlalchemy import func


def normalize_course_code(code: str | None) -> str | None:
    if not code:
        return None
    normalized = re.sub(r"[\s\-_.]", "", code).upper()
    return normalized or None


def normalized_code_column(column):
    """SQL version of normalize_course_code, for SQLite and PostgreSQL."""
    expression = func.upper(column)
    for character in (" ", "-", "_", "."):
        expression = func.replace(expression, character, "")
    return expression
