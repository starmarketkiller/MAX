"""Parser dei manifest SHA256 — written by agent-a (code sha d8bb13f84d20), reviewed by agent-b; acceptance tests + independent oracle passed in AppContainer.
Mission MA-006, attempt 3, impl MSG-a0ad5538834c, review MSG-09db4f75f2cf, receipt mac 4a5c6d36e929801d. CANDIDATE: not loaded by services until qualified."""
import re

def parse_sha256_manifest(text: str) -> dict:
    """
    Parses a SHA256 manifest string into a dictionary.

    Args:
        text: The manifest string.

    Returns:
        A dictionary where keys are paths and values are lowercase SHA256 hashes.

    Raises:
        TypeError: If the input is not a string.
        ValueError: If the manifest is malformed.
    """
    if not isinstance(text, str):
        raise TypeError
    out = {}
    for line in text.splitlines():
        s = line.strip()
        if not s or s.startswith('#'):
            continue
        m = re.fullmatch(r'([0-9a-fA-F]{64}) +\*?(.+)', s)
        if m is None:
            raise ValueError
        path = m.group(2).rstrip()
        if not path or path in out:
            raise ValueError
        out[path] = m.group(1).lower()
    return out
