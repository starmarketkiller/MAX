# Implementazione

Modulo nuovo `server/jarvis_v1/knowledge_pilot/`. Il ponte della Wave 07 resta com'è: `build_pilot` continua a rifiutare i 249 candidati e i percorsi assoluti. Il pilota non importa quel grant e non importa il gateway.

| Pezzo | Dove | Scelta |
|---|---|---|
| Allowlist | `sources.py` | Quattro record con hash, dimensione e commit |
| Validator | `validate` | Rifiuta prima della lettura se il percorso non è uno dei quattro, se contiene `..`, Vault o `.env`. Poi controlla reparse point, file regolare, hash e sensibilità |
| Extractor | `extract.py` | Fatti solo se l'ancora è ancora nel testo. 43 fatti, id univoci |
| Evidence store | Indice in memoria | Nessun database esterno. Impronta degli id `4ac9bc2c96ea803dc9245a848131d1d9f20e6621cf1f51110ee9d71ccc27d251` |
| Query | `query.py` | Sette domande. Stati ammessi: `VERIFIED_FROM_SOURCE` sul testo citato, e per il mondo `SOURCE_CLAIM_UNVERIFIED`, `HISTORICAL`, `UNKNOWN`, `DENIED`. `STALE` è coperto dalla fixture del test |
| Contraddizioni | `consciousness.py` più `evidence_link.link_records` | Due stati sullo stesso soggetto, nessuna scelta automatica |
| Decisioni | `decision_record` | Conferma solo il pilota. Gateway e quinto documento restano `PENDING` |
| Memoria personale | `accept_report_as_memory` | Non promossa |

`live` è falso su ogni fatto. Una frase storica non diventa lo stato di oggi.

L'inferenza Ollama non ha un percorso nel modulo: i sorgenti non nominano la porta del gateway, non aprono URL e non inviano estratti. È la condizione per `PASS_ISOLATED`.
