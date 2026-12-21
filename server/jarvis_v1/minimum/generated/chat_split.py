"""Suddivisione dei messaggi di chat — written by agent-b (code sha cac1db50e0b1), reviewed by agent-a; acceptance tests + independent oracle passed in AppContainer.
Mission MA-011, attempt 2, impl MSG-523e9a870890, review MSG-71a1f4c20830, receipt mac 4378e33ec789fda0. CANDIDATE: not loaded by services until qualified."""
import typing

def split_message(text: str, max_len: int) -> list[str]:
    """
    Divide a string into a list of strings based on a maximum length.
    """
    if not isinstance(text, str):
        raise TypeError
    if not isinstance(max_len, (int, bool)) or (isinstance(max_len, bool) and max_len) or max_len < 1:
        raise ValueError

    rest = text.strip()
    parts = []

    while rest:
        if len(rest) <= max_len:
            parts.append(rest)
            break

        cut = -1
        for i in range(min(max_len, len(rest) - 1), 0, -1):
            if rest[i].isspace():
                cut = i
                break

        if cut > 0:
            parts.append(rest[:cut].rstrip())
            rest = rest[cut:].lstrip()
        else:
            parts.append(rest[:max_len])
            rest = rest[max_len:].lstrip()

    return parts
