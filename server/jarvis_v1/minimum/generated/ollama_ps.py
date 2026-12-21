"""Lettura dei modelli residenti in Ollama — written by agent-b (code sha bca8df668309), reviewed by agent-a; acceptance tests + independent oracle passed in AppContainer.
Mission MA-012, attempt 7, impl MSG-645364390de5, review MSG-cac90968764a, receipt mac 101ecca6044d3cf2. CANDIDATE: not loaded by services until qualified."""
def resident_models(payload: dict) -> list[dict]:
    # 1. Se payload non è un dict, TypeError
    if not isinstance(payload, dict):
        raise TypeError

    # 2. models = payload.get('models'); se non lista, return []
    models = payload.get('models')
    if not isinstance(models, list):
        return []

    def ok_int(x):
        return isinstance(x, int) and not isinstance(x, bool) and x >= 0

    out = []
    for m in models:
        if (isinstance(m, dict) and
            isinstance(m.get('name'), str) and
            m['name'] != '' and
            ok_int(m.get('size'))):
            name = m['name']
            size = m['size']
            size_vram = m.get('size_vram')
            out.append({
                'name': name,
                'size_gb': round(size / 1024**3, 2),
                'vram_gb': round(size_vram / 1024**3, 2) if ok_int(size_vram) else 0.0
            })

    out.sort(key=lambda d: (-d['size_gb'], d['name']))
    return out
