"""Oscuramento dei segreti nei testi — written by agent-a (code sha fbb4eb3eb161), reviewed by agent-b; acceptance tests + independent oracle passed in AppContainer.
Mission MA-009, attempt 3, impl MSG-8dfe1e8fc0b9, review MSG-d61dc1761b11, receipt mac 965309a80090eddc. CANDIDATE: not loaded by services until qualified."""
import re

def redact_secrets(text: str) -> str:
    """
    Redacts secrets from a given text string based on predefined rules.
    """
    if not isinstance(text, str):
        raise TypeError("Input must be a string.")

    t = re.sub(r'(?i)\b(password|passwd|pwd|token|secret|api_key|apikey)(\s*[:=]\s*)\S+',
               lambda m: m.group(1) + m.group(2) + '[REDACTED]', text)
    t = re.sub(r'(?i)\b(bearer )\S+', lambda m: m.group(1) + '[REDACTED]', t)
    t = re.sub(r'tskey-[A-Za-z0-9-]+', '[REDACTED]', t)
    t = re.sub(r'\b[0-9a-fA-F]{32,}\b', '[REDACTED]', t)
    return t
