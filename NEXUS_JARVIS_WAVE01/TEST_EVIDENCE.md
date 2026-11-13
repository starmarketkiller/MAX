# Prove della Wave 01

**Data:** 13 novembre 2026 (Europe/Rome).
**Worktree:** `C:\Users\User\ClaudeWork\MAX-wave01`, branch `cursor/jv-wave01-1242`, partenza `dbb5373`.
**Gateway vivo:** PID 7532, stesso comando del worktree `MAX-jv23`, health 200 prima e dopo. Nessuna generazione inviata alla porta 8765.

## Eseguiti

`py -3 -m pytest` sui quattro file, con directory temporanea fuori dal repository:

12 passed in 1,77 s.

| File | Prove |
|---|---|
| `server/tests/test_jv25_chat_path.py` | 4 |
| `server/tests/test_jv26_isolation_policy.py` | 2 |
| `server/tests/test_jv27_desktop_dispatch.py` | 4 |
| `server/tests/test_jv28_agent_protocol.py` | 2 |

`scripts/jv25_synthetic_benchmark.py` ha scritto `jv25_benchmark.json`. Health e `/api/ps` sono sole letture.

## Solo proposti

Stream reale su porta 8766. Confronto fra modelli. Account Windows limitato. Aider sulla copia sintetica. Dispatcher di produzione. Due processi agente separati. Revisore che non condivide l'ambiente del worker.

## Non eseguiti di proposito

Riavvio del gateway, installazioni, download, lettura di `.env`, Render, trading, push, merge, deploy.
