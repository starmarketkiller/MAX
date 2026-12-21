"""Riepilogo dell'uso delle inferenze — written by agent-b (code sha 2074ad9248ef), reviewed by agent-a; acceptance tests + independent oracle passed in AppContainer.
Mission MA-015, attempt 7, impl MSG-888141018480, review MSG-dbce07066681, receipt mac 147864ba4bd8bf8b. CANDIDATE: not loaded by services until qualified."""
def summarize_usage(records):
    if not isinstance(records, list):
        raise TypeError

    models = {}
    premium = 0

    for r in records:
        if not isinstance(r, dict) or not isinstance(r.get('model'), str) or not r['model']:
            continue

        m = models.setdefault(r['model'], {'calls': 0, 'ok': 0, 'cached': 0, 'seconds': 0.0})
        m['calls'] += 1

        if r.get('success') is True:
            m['ok'] += 1
            if r.get('cached') is True:
                m['cached'] += 1

        w = r.get('wall_s')
        if isinstance(w, (int, float)) and not isinstance(w, bool):
            m['seconds'] += w

        premium_val = r.get('premium')
        if premium_val is not False:
            premium += 1

    for m in models.values():
        m['seconds'] = round(m['seconds'], 1)

    return {
        'models': models,
        'total_calls': sum(m['calls'] for m in models.values()),
        'premium': premium
    }
