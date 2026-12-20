"""Durata leggibile per l'interfaccia mobile — written by agent-b (code sha a7c3cc28b43c), reviewed by agent-a, tests passed in AppContainer.
Mission MA-001, impl MSG-4370b366bc83, review MSG-5b5abb412306. Do not edit by hand: re-run the mission."""
import math
from typing import Union

def fmt_duration(seconds: Union[int, float]) -> str:
    if isinstance(seconds, bool) or not isinstance(seconds, (int, float)) or math.isnan(seconds) or seconds < 0:
        return "\u2014"

    seconds = int(round(seconds))
    days = seconds // 86400
    remaining_seconds = seconds % 86400
    hours = remaining_seconds // 3600
    remaining_seconds %= 3600
    minutes = remaining_seconds // 60
    seconds_val = remaining_seconds % 60

    parts = [(days, 'g'), (hours, 'h'), (minutes, 'min'), (seconds_val, 's')]

    # Trova il primo elemento non nullo
    i = 0
    while i < len(parts) and parts[i][0] == 0:
        i += 1

    if i == len(parts):
        return "0 s"

    out = f"{parts[i][0]} {parts[i][1]}"
    if i + 1 < len(parts) and parts[i + 1][0] > 0:
        out += f" {parts[i + 1][0]} {parts[i + 1][1]}"

    return out
