# Agent Radar 04

**Data:** 12 novembre 2026, sera (Europe/Rome).
**Branch:** `cursor/agent-radar-04-1242`, sopra `d377724`.
**Spesa:** 0 euro. Aider non è installato. Nessun account, nessun billing, nessuna chiamata cloud.

# NEEDS_INSTALL_AUTHORIZATION

Completamento: **72%**.

La prova locale è pronta sulla carta e ferma prima dell’installazione. Il PC ha Python 3.12.10 e Ollama 0.40.13, con `ministral-3:3b` già sul disco. PyPI pubblica `aider-chat` 0.86.2 per Python 3.10–3.12, licenza Apache-2.0. Questa missione non tratta quel fatto come un sì a installare.

I tre provider restano senza chiave. OpenRouter tiene ancora l’id fissato a prezzo 0. Groq non pubblica una quota Free per `openai/gpt-oss-20b`, quindi non è stata fatta alcuna richiesta. Gemini non entra in Jarvis.

## Baseline

| Commit | Controllo |
|---|---|
| `1a7076f` | manifest 01, 12 file, hash uguali al checkout CRLF |
| `3d4ae2d` | antenato di `b8f4fd6` |
| `b8f4fd6` | manifest 02, 9 file, hash uguali al checkout CRLF |
| `d377724` | manifest 03, 7 file, hash uguali al checkout CRLF |

`aider` non è nel PATH. Le chiavi OpenRouter, Groq e Gemini sono assenti. In home non ci sono `.aider.conf.yml`, `.aider` né `.aider.model.settings.yml`.

## Cosa non è stato eseguito

L’ambiente virtuale, il repository temporaneo, T1, T2 e T3 con Aider. La riga Aider resta `NOT_RUN`. La qualità già misurata di Ministral, nel Radar 01, non è la qualità di Aider.

## Prossimi tre passi

1. Un sì o un no all’installazione di `aider-chat==0.86.2` nel solo ambiente virtuale descritto in `LOCAL_PILOT_PLAN.md`.
2. Se il sì c’è, lanciare T1–T3 una volta, nel repository temporaneo, con il modello e i flag già scritti, e registrare il freeze delle dipendenze.
3. Lasciare i tre provider chiusi finché non arriva un sì separato per ciascuno. Groq resta fermo finché la pagina limiti dell’account non mostra una quota a costo zero.
