# Matrice agenti

I costi non misurati restano `UNKNOWN`. Nessuna chiave è stata letta o attivata in questo giro.

| Candidato | Integrazione osservata qui | Costo osservato | Limite |
|---|---|---|---|
| Ollama `ministral-3:3b` | Usato dalla chat locale e dalle misure JV-24R | 0, sul PC | Non tiene stabile nome e stato. Radar 05 ha mostrato scarsa fedeltà su task di codice. Non riceve audit complessi |
| Gateway locale | Processo vivo sulla 8765, codice vecchio. Codice nuovo solo nel worktree | 0 | Due porte condividerebbero lo stesso Ollama |
| Aider 0.86.2 | Installato nel virtualenv temporaneo di Radar 04/05. Radar 07 ha applicato una modifica sintetica e rifiutato due scritture | 0, modello locale | Il virtualenv non è una sandbox. Non promosso |
| Grok Linux | Non presente in questo worktree. L'utente riferisce PASS funzionali su 03 e persistenza su 04 | `UNKNOWN` | Review indipendente ancora richiesta. Nessun collegamento a Jarvis |
| Cursor Cloud Agents | Non usati da Jarvis | Non misurato su una fattura. La documentazione pubblica dice che non sono gratuiti per definizione | Non attivati |
| Codex, Claude, OpenRouter, Groq | Non collegati | `UNKNOWN` | Nessun account e nessuna chiave in questo programma |
| Gemini | Non collegato | `UNKNOWN` | Le condizioni EEA già viste nel Radar impediscono il collegamento a Jarvis senza un termine per servizi a pagamento |
| Dispatcher NEXUS | Codice presente, processo non avviato | 0 | JV-20 non è il dispatcher di produzione |
| Control Center | Progetto distinto | — | Nessuna modifica autorizzata |

Il primo collegamento reale, quando sarà autorizzato, resta da scegliere dopo JV-26. Il candidato più economico già esercitato è Aider con Ollama, e non è ancora isolato.
