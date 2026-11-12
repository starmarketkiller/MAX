# Confronto degli agenti di coding

Nessuno dei cinque è installato. `Get-Command` non trova `aider`, `opencode`, `openhands`, `kilocode` né `cline`. Ollama è presente in `C:\Users\User\AppData\Local\Programs\Ollama\ollama.exe`. Non è stata fatta alcuna installazione.

Le celle sotto uniscono il controllo di stasera con quanto già scritto in `1a7076f` e nel bake-off locale del repository. Una cella non misurata su questo PC resta una proprietà documentata, non un punteggio.

| | Aider | OpenCode | OpenHands | Kilo Code | Cline |
|---|---|---|---|---|---|
| Installazione | `pip` o lo script PowerShell ufficiale | npm o script | npm, Node 24 e uv nelle guide recenti | estensione o npm | estensione o npm |
| Windows | script PowerShell ufficiale | documentato, con avvertenze sui package manager | documentato; il percorso Docker/WSL era assente nel Radar 01 | estensione VS Code | estensione VS Code |
| Ollama | guida ufficiale, modello `ollama/...` | possibile via provider compatibile | possibile | guida ufficiale; per i modelli citati chiede molta VRAM | provider locale configurabile |
| OpenRouter e Groq | provider OpenAI-compatibili, quindi raggiungibili con una chiave | sì, da configurare | sì, da configurare | sì, da configurare | sì, da configurare |
| Git | commit per modifica, disattivabile | sì | sì | sì | sì |
| Test | può lanciare comandi nel repo | sì | sì | sì | chiede conferma prima dei passi |
| Workspace isolato | un repository temporaneo basta | sì | il server senza Docker vede il filesystem | sì | sì |
| Contesto | quello del modello | il bake-off del repository lo ferma sotto i 64K | dipende dal modello | la guida chiede almeno 32K | la guida consiglia il prompt compatto in locale |
| Costo dell’inferenza | 0 con Ollama; il cloud costa quanto il provider | uguale | uguale | uguale | uguale |
| Permessi | scrive nel repo Git scelto | scrive nel workspace | ampi se non è in sandbox | scrive nel workspace | approvazione per passo |

## Candidato unico

**Aider.** È il più leggero da provare su questo Windows: non chiede Docker, WSL, un’estensione o un account del fornitore. Con Ollama il costo dell’inferenza resta 0. Il primo benchmark, quando autorizzato, userà un repository temporaneo fuori da MAX, senza il Vault, con i commit disattivati e con il solo modello locale già presente.

OpenHands resta fuori finché non ci sono Docker e WSL. OpenCode resta fuori finché il vincolo dei 64K non è rimisurato su questa RAM. Kilo e Cline restano fuori dal primo giro perché passano da un IDE e, nel caso di Kilo, la guida hardware supera questa macchina per i modelli che la guida stessa raccomanda.

Il benchmark di Aider è `NOT_RUN`. Installarlo stasera avrebbe solo richiamato Ministral, già misurato, oppure un provider senza chiave.
