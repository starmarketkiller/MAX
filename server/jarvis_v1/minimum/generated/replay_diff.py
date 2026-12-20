"""Prima divergenza tra due replay — written by agent-a (code sha b3d495ca24c6), reviewed by agent-b; acceptance tests + independent oracle passed in AppContainer.
Mission MA-008, attempt 1, impl MSG-323090808be4, review MSG-268d08a7b4d6, receipt mac c540391c41c89154. CANDIDATE: not loaded by services until qualified."""
import json

def first_divergence(a, b):
    """
    Analizza le liste a e b per trovare la prima differenza nella loro forma canonica.

    Args:
        a: La prima lista.
        b: La seconda lista.

    Returns:
        L'indice del primo elemento la cui forma canonica differisce.
        Se una lista è prefisso dell'altra, restituisce la lunghezza della più corta.
        Se sono uguali, restituisce -1.
    """
    if not isinstance(a, list) or not isinstance(b, list):
        raise TypeError
    
    def c(x):
        return json.dumps(x, sort_keys=True, separators=(',', ':'), ensure_ascii=False, allow_nan=False)

    for i in range(min(len(a), len(b))):
        if c(a[i]) != c(b[i]):
            return i
    
    if len(a) != len(b):
        return min(len(a), len(b))
    
    return -1
