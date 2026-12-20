"""Guardia delle finestre holdout sigillate — written by agent-a (code sha 697413d0b5b9), reviewed by agent-b; acceptance tests + independent oracle passed in AppContainer.
Mission MA-007, attempt 1, impl MSG-706ff3dda32d, review MSG-f027c2ad068e, receipt mac 96e48e7188afe8da. CANDIDATE: not loaded by services until qualified."""
import re
from datetime import date

def sealed_window(day: str) -> str | None:
    """
    Determines the window name that contains a given date.

    Args:
        day: A string representing a date in YYYY-MM-DD format.

    Returns:
        The name of the window containing the date, or None if the date is outside all windows.
    """
    if not isinstance(day, str):
        raise TypeError
    if not re.fullmatch(r'\d{4}-\d{2}-\d{2}', day):
        raise ValueError
    try:
        d = date.fromisoformat(day)
    except ValueError:
        raise ValueError

    WINDOWS = [
        ('development_internal_validation', date(2024, 8, 4), date(2025, 5, 3)),
        ('locked_validation', date(2025, 5, 4), date(2026, 2, 3)),
        ('final_holdout', date(2026, 2, 4), date(2026, 9, 16))
    ]

    for name, a, b in WINDOWS:
        if a <= d <= b:
            return name

    return None
