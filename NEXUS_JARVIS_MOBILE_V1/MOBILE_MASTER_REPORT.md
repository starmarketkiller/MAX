# Jarvis Mobile Companion V1

14 novembre 2026, Europe/Rome. Verdetto: `READY_FOR_LOCAL_MOBILE_ACCEPTANCE`.

Il prototipo è una proiezione locale e sintetica. Non è il feed del sistema vivo. Prontezza desktop V1: **3/10**. Registro delle 70: **7 DONE, 24 PARTIAL, 39 NOT_STARTED**. Nessuna delle due misure sale.

## Stato raggiunto

| Stato | Prova | Esito |
|---|---|---|
| Progettato | Schema, regole, specifica UI, modello di anteprima | Sì |
| Prototipo sintetico | Fixture, 24 test, pagina servita su loopback e aperta in Chrome | Sì |
| Integrato localmente ai registri veri | Lettura di coda, ledger o gateway | No |
| Accessibile da iPhone | Apertura dal telefono | No. Il collaudo è sul computer |
| Disponibile da remoto | Tunnel, dominio o rete pubblica | No |
| Distribuzione commerciale | Account, push, widget nativo | No |

L'identificativo libero successivo è JV-29. Qui è solo l'etichetta del prototipo. Non è una riga nuova delle 70.

## Cosa è implementato

- Contratto eventi versione 1, con gli stati già definiti in `orchestrator_v1.core.task_queue.STATES`.
- Proiezione in card: deduplica, bande di priorità, STALE, OFFLINE, UNKNOWN.
- API di sola lettura in processo, con sessione del proprietario da 15 minuti, revoca e rifiuto del token del gateway.
- PWA statica in `NEXUS_JARVIS_MOBILE_V1/pwa/`, servita solo su `127.0.0.1`.
- Anteprima compatta. `native_widget` è false.

## Cosa non è implementato

Voce, microfono, approvazioni, push, widget iOS, lettura del Vault, lettura della coda vera, proxy verso `127.0.0.1:8765`, accesso dal telefono.

## Come aprirlo

Dalla radice del worktree, senza variabili di token:

```
$env:PYTHONPATH = "server"
python -c "from pathlib import Path; from jarvis_v1.mobile.preview import serve; serve(Path('NEXUS_JARVIS_MOBILE_V1/pwa'), port=8791).serve_forever()"
```

Poi aprire `http://127.0.0.1:8791/index.html`. Il server rifiuta POST, query string, percorsi con `8765` e percorsi che contengono l'archivio documenti. Non aprire il file da `file://`: la fixture non verrebbe letta e la pagina deve mostrare OFFLINE, non uno zero.

## Dati sintetici

Tutte le card arrivano da `synthetic_feed.json`, generata da `jarvis_v1.mobile.fixture` con orario fisso 13 novembre 2026, 22:00 Europe/Rome. Le etichette `real`, `synthetic`, `partial` e `unverified` sono valori del contratto dentro la fixture. Non sono osservazioni del gateway, della coda o del ledger.

## Collegamento futuro più stretto

Un servizio di sola lettura, su una porta diversa da 8765, con una sessione breve del proprietario che non è il token permanente del desktop. Il telefono lo raggiunge solo attraverso una rete privata già fidata dal proprietario. Nessun tunnel pubblico in questo passaggio.

## Prossime tre azioni

1. Aprire `http://127.0.0.1:8791/index.html` e accettare o rifiutare la disposizione.
2. Autorizzare, a parte, una proiezione di sola lettura della coda e del ledger quando i file esistono davvero.
3. Approvare il disegno del collegamento privato prima che un telefono possa raggiungere la macchina.
