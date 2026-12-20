"""Dimensioni leggibili (RAM e disco) — written by agent-b (code sha ad51585efc65), reviewed by agent-a, tests passed in AppContainer.
Mission MA-004, impl MSG-ea5ce17e4ac1, review MSG-c1e3900de96b. Do not edit by hand: re-run the mission."""
import math

def human_bytes(n):
    if not isinstance(n, (int, float)):
        raise TypeError("n deve essere un numero intero o float")
    if n < 0:
        raise ValueError("n non può essere negativo")
    if isinstance(n, bool):
        raise TypeError("n deve essere un numero intero o float")
    if n == 0:
        return "0 B"

    v = float(n)
    units = ['B', 'KB', 'MB', 'GB', 'TB']
    unit_index = 0

    while v >= 1024 and unit_index < len(units) - 1:
        v /= 1024
        unit_index += 1

    s = f'{v:.1f}'
    if s.endswith('.0'):
        s = s[:-2]
    elif '.' in s:
        s = s.replace('.', ',')

    return f'{s} {units[unit_index]}'
