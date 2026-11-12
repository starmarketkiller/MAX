# Inventario reale — Agent Radar 01

**Osservazione:** 12 novembre 2026, pomeriggio (Europe/Rome).
**Macchina:** Windows 10, RAM 19,85 GB, circa 9,2 GB liberi al momento della lettura, GPU Intel HD Graphics 620. Ollama, su questo PC, non usa VRAM discreta.
**Metodo:** comandi locali di presenza e versione. Nessun token è stato copiato in questo documento. Nessun file di credenziali è stato aperto.

## Stati

| Strumento | Stato | Evidenza |
|---|---|---|
| Ollama 0.40.13 | INSTALLED, CONFIGURED | `C:\Users\User\AppData\Local\Programs\Ollama\ollama.exe`. `OLLAMA_KEEP_ALIVE` è impostato a livello utente. |
| ministral-3:3b | TESTED | Presente (3,0 GB). Usato nelle prove T1–T3 di questa missione su `127.0.0.1:11434`. |
| gemma3:4b, qwen3:4b, qwen2.5:7b-instruct, qwen2.5:3b-instruct | INSTALLED, UNVERIFIED | Elencati da `ollama list`. Nessuna generazione in questa missione. |
| Git 2.55.0.windows.1 | TESTED | Repository `C:\Users\User\ClaudeWork\MAX`. 11 worktree registrati in `.git/worktrees`. |
| GitHub CLI | CONNECTED | Account `starmarketkiller`, protocollo https, credenziale nel keyring di sistema. Scopi visibili: `gist`, `read:org`, `repo`, `workflow`. Nessuna estensione `gh` installata. |
| Python 3.12.10 | TESTED | Interprete usato per le prove. |
| Node su PATH | INSTALLED | `v24.22.1`, binario dentro l’installazione di Cursor agent. `npm` è quello di `C:\Program Files\nodejs`. |
| Claude Code 2.1.322 | CONFIGURED, UNVERIFIED | `C:\Users\User\.local\bin\claude.exe`. Esiste `%USERPROFILE%\.claude\.credentials.json`. Nessuna chiamata al modello in questa missione, quindi il piano e la quota restano non verificati. |
| Cursor | INSTALLED, TESTED | `cursor.cmd` presente. Questa sessione è un agente Cursor in esecuzione. Il piano a pagamento non è stato letto. |
| Codex CLI | ABSENT | Non è nel PATH. |
| Aider, OpenCode, Cline, Continue | ABSENT | Non sono nel PATH. |
| Docker | ABSENT | `docker` non è nel PATH. |
| WSL | UNAVAILABLE | `wsl.exe` esiste, ma il sottosistema risponde che non è installato. |
| Copilot CLI | UNAVAILABLE | `gh extension list` è vuoto. L’abbonamento Copilot dell’account non è stato interrogato. |
| Vault NEXUS | INSTALLED come cartella, UNVERIFIED come collegamento | `vault\` e `vault\.obsidian` esistono. Nessun agente è stato fatto leggere il Vault. I contenuti di trading non sono stati aperti. |
| Gateway Jarvis locale | INSTALLED nel repository, non ri-testato qui | Il branch di questa missione non modifica il gateway. Lo stato di ascolto su `127.0.0.1:8765` non è stato richiesto. |

## Già nel repository

`server/orchestrator_v1/build_bakeoff_final_report.py` contiene un bake-off precedente. Lì OpenCode è segnato come differito perché la documentazione Ollama chiede un contesto da 64K, sopra il tetto pratico di questa macchina. Quel giudizio è un artefatto interno, non una misura nuova. Questa missione non lo ha ripetuto e non lo promuove a risultato fresco.

Nessuna installazione di OpenHands, OpenClaw, Kilo, Aider, Cline, Roo o Continue è stata trovata nel PATH.

## Distinzione

Software presente sul disco non significa inferenza gratuita illimitata. Ollama è gratuito come programma; il costo è elettricità e tempo CPU. Claude Code installato non dimostra una quota gratuita ancora disponibile.
