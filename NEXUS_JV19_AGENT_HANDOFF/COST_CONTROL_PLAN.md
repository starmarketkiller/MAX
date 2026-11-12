# Controllo dei costi

Modalità di questa missione: local-first. Nessun account è stato creato, nessun billing è stato acceso, nessuna quota è stata letta dai fornitori.

## Costi già osservati

| Corsia | API | Quota premium | Tempo macchina | Fonte |
|---|---|---|---|---|
| Aider + Ministral, Radar 07 | 0 euro | 0 | 185,58 secondi di prove, parete 189,52 secondi | `NEXUS_AGENT_RADAR_07/AR07_REPORT.md` |
| Ollama diretto, Radar 01 | 0 euro | 0 | T1 69,80 s, T2 23,64 s, T3 8,83 s | rapporto Radar 01, non ripetuto qui |
| Grok Linux | non misurato | il rapporto 01 dice che il consumo attinge al pool condiviso con Cursor | non misurato | `87bcaf1` |
| Cursor Cloud | non misurato su una fattura | non letto | non misurato | documentazione pubblica, sotto |
| OpenRouter, Groq, Gemini | non chiamati | non attivati | 0 | Radar 03 |

## Cursor Cloud, solo documentazione

Pagine lette il 13 novembre 2026:

- `https://cursor.com/docs/cloud-agent` — i Cloud Agents consumano l’uso del piano alla tariffa del modello scelto. Sui piani legacy a richieste, la pagina indica tariffe API più il sovrapprezzo Max Mode. Una finestra di contesto più grande aumenta i token. Al primo uso viene chiesto un limite di spesa. Servono piani che includono i Cloud Agents: Premium e superiori, Teams, Enterprise, o un piano a pagamento legacy. Free e Plus non li includono.
- `https://cursor.com/docs/models-and-pricing` e `https://cursor.com/pricing` — il pool dei modelli Cursor è settimanale e condiviso fra editor, CLI, Cloud Agents e Grok. I modelli di terze parti, da Premium in su, sono a prezzo di listino API e si pagano da credito prepagato. I prezzi di piano pubblicati partono da 0 per Free, 8 USD al mese per Plus, 30 per Premium, 100 per Super e 200 per Ultra, tasse escluse.

Un thread del forum Cursor contiene una correzione dello staff: l’uso incluso viene consumato prima dell’on-demand, e l’on-demand va comunque abilitato. Quella pagina non sostituisce il documento di prodotto. Nessuna delle due è una fattura di questo account. Il piano effettivo resta sconosciuto, come già nel rapporto Grok 01.

Conclusione operativa: un’automazione Cloud non è gratuita per definizione. Non si abilita finché il limite di spesa dell’account è noto e il task ha un `cost_limit` più basso di quel limite.

## Regole del dispatcher, da applicare al pilota reale e non ora

- Ogni missione ha un budget massimo nel sidecar. L’unità è dichiarata: euro di API, oppure secondi di macchina per il locale.
- A budget esaurito il record va in `BLOCKED` con motivo `BUDGET_EXHAUSTED`. Non parte un altro agente.
- `premium_allowed=false` e `FREE_ONLY` restano i gate di `allow_premium`. Un errore di un modello gratuito non apre un id a pagamento. Il Radar 03 vieta anche `openrouter/free`, perché sceglie il modello da solo.
- La quota consumata si scrive nel ledger come numero osservato. Se il fornitore non la restituisce, il campo è `UNKNOWN` e il task non viene segnato a costo zero.
- Nessun connettore crea un account, accetta termini o accende il billing.

Il locale resta la prima corsia. Il suo costo è tempo CPU ed elettricità, già distinto dal costo API nei radar precedenti.
