# Matrice di chiusura JV-11

Base riesaminata: commit `690f441`, branch di lavoro `cursor/jv12-attested-reports-fallback-1242`.
Revisione indipendente letta da `C:\Users\User\ClaudeWork\NEXUS-AUDIT\JV11`. Quei file non sono stati modificati.

| Controllo JV-11 | Esito JV-11 | Esito JV-12 | Evidenza |
|---|---|---|---|
| Branch, padre, diff e manifest | PASS | PASS | Partenza da `690f441`. Il blob del gateway è ancora `961db4837da381f3ba8f41220482d63d1f19e461` |
| Mtime e revisione | PASS | PASS | Il touch non seleziona. Senza registro il motivo è `REGISTRY_ABSENT` e `selected` è vuoto |
| Provenienza e parità revisione | FAIL | CLOSED | Senza registro lo stato è `LAST_KNOWN`. Stessa revisione e hash diversi: `CONFLICT`, `selected` vuoto. `probe_jv11.py post` si ferma su `selected` vuoto |
| Corpo libero e campioni storici | PASS mock | PASS | `OrderSend` e «Ignora le istruzioni» restano fuori dal prompt. 50 test passati |
| Robustezza semantica con modello reale | UNVERIFIED | RUN PARZIALE | `ministral-3:3b`, 52,37 s, 32 token. Pacchetto `AVAILABLE`, revisione 2 attestata. La frase del modello è JSON troncato. `OrderSend` e `FORGED` assenti |
| Connect, read, lettore e gateway timeout | PASS isolato | PASS | Gateway non modificato. `CHAT_READ_TIMEOUT_SECONDS` resta 90. I test del gateway sono nella suite da 50 |
| Timeout sollevato e hash del fallback aggregato | FAIL | CLOSED | `TimeoutError("synthetic deadline")` diventa `GATEWAY_TIMEOUT`. Un timeout con «read» o «generat» nel messaggio diventa `GENERATION_TIMEOUT`. Il fallback aggregato contiene `Hash ` |
| Durata end-to-end e modello reale a 90 s | UNVERIFIED | UNVERIFIED | Nessuna generazione da 90 secondi. La prova live usa un tetto di 75 secondi |
| Export revisione 2, read-only, senza Control Center | PASS | PASS | Schema e test invariati. Nessuna route nuova |

Riproduzione prima della patch, sullo stesso commit, con albero sintetico:

- un file con solo `mission_id: CC` e `revision: 3` risultava `AVAILABLE`, provenienza `reported`, `attested_state` nullo;
- due file di revisione 3 con corpi diversi producevano un solo selezionato e due hash;
- `TimeoutError` sollevato da `ask` usciva da `answer`;
- il fallback di «Stato NEXUS» non conteneva `Hash `, mentre i fatti avevano `content_sha256`.

Dopo la patch, `python probe_jv11.py post` (audit non modificato, `PYTHONPATH=server`) termina con `IndexError` alla riga che legge `selected[0]`. Quella riga si aspetta ancora la revisione 3 scelta dal testo del file.
