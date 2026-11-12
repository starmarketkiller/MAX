# AGENT RADAR 01 — decisione

**Data:** 12 novembre 2026 (Europe/Rome).
**Branch:** `cursor/agent-radar-01-1242`, fermo sul commit di JV-09 `ef157c5`. Nessuna modifica a Jarvis, al gateway, a Trading, al Control Center o a Render.
**Avanzamento:** 84%.

# NEEDS_PROVIDER_AUTHORIZATION

L’inventario locale è fatto. I listini letti sono nel rapporto provider, con i conflitti lasciati aperti. Le prove T1–T3 esistono solo per Ministral. Un bake-off fra agenti non può partire: gli agenti non sono installati, WSL non è installato, Docker non c’è, e i provider gratuiti chiedono un account che questa missione non ha creato.

## Cosa è stato eseguito

Inventario di PATH, versioni, modelli Ollama, stato `gh` senza copiare il token, presenza del Vault senza aprirlo, presenza delle credenziali Claude senza leggerle. Ricerche sulle pagine ufficiali elencate negli altri file. Tre chiamate a `ministral-3:3b`. Un assert locale sullo snippet di T3.

## Cosa non è stato eseguito

Installazioni, registrazioni, pagamenti, chiamate Gemini, Groq, OpenRouter, Cloudflare, Copilot, Claude Code. Nessun push.

## Limiti che tengono il verdetto

- Due pagine Groq non dicono gli stessi RPM e TPM per `gpt-oss-120b`.
- Il listino Anthropic diretto non si è aperto.
- La matrice Copilot modello-per-piano ha perso le spunte nell’estrazione.
- Le quote Gemini per progetto non sono pubbliche in un numero solo.
- OpenCode e i modelli grandi restano incompatibili con 20 GB di RAM finché una misura non dice il contrario. La misura non è stata rifatta.

## Prossimi tre passi

1. Decidere se aprire account senza carta su Gemini, Groq Free, OpenRouter e Cloudflare. Senza quel sì il tier cloud resta spento.
2. Se il sì c’è, ripetere T1–T3 in una sandbox sugli stessi prompt, un provider alla volta, e scrivere i token restituiti dall’API. Nessun sorgente privato.
3. Solo dopo, autorizzare o meno l’installazione di Aider nella stessa sandbox. OpenHands aspetta WSL e Docker. OpenClaw non è nel percorso.

Ci si ferma qui.
