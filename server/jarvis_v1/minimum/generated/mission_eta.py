"""Stima del tempo residuo di una missione — written by agent-a (code sha aadb7fc2b4eb), reviewed by agent-b; acceptance tests + independent oracle passed in AppContainer.
Mission MA-014, attempt 2, impl MSG-0094865df623, review MSG-d33742749391, receipt mac 3b4f468a176b49d3. CANDIDATE: not loaded by services until qualified."""
import math

def is_int(x):
    return isinstance(x, int) and not isinstance(x, bool)

def eta_seconds(elapsed_s, done, total):
    if not is_int(done) or not is_int(total) or isinstance(elapsed_s, bool) or not isinstance(elapsed_s, (int, float)):
        raise TypeError
    if isinstance(elapsed_s, float) and (math.isnan(elapsed_s) or math.isinf(elapsed_s)):
        raise ValueError
    if elapsed_s < 0 or done < 0 or total < 0 or done > total:
        raise ValueError
    if total == 0:
        return 0
    if done == total:
        return 0
    if done == 0:
        return None
    return int(round(elapsed_s / done * (total - done)))
