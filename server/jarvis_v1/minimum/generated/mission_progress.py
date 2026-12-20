"""Avanzamento delle missioni — written by agent-a (code sha 5285cbaa91df), reviewed by agent-b, tests passed in AppContainer.
Mission MA-005, impl MSG-1cd1b2132006, review MSG-9b209f5df567. Do not edit by hand: re-run the mission."""
def mission_progress(steps):
    if not isinstance(steps, list):
        raise TypeError

    total = len(steps)
    done = sum(isinstance(s, dict) and s.get('status') == 'DONE' for s in steps)
    failed = sum(isinstance(s, dict) and s.get('status') == 'FAILED' for s in steps)

    if total == 0:
        return {"total": 0, "done": 0, "failed": 0, "percent": 0}

    percent = int(round(100 * done / total))
    return {"total": total, "done": done, "failed": failed, "percent": percent}
