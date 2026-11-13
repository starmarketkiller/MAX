# Programma continuo — ciclo 1

**Verdetto:** NEEDS_USER_AUTHORIZATION
**Worktree:** `C:\Users\User\ClaudeWork\MAX-jv23`, partenza `c917f5e`.
**Data:** 13 novembre 2026 (Europe/Rome).
**Prontezza V1 verificata:** 3/10 = 30%. Invariata.

La regola resta quella della prontezza: un punto entra solo con una prova ripetibile, senza mock. Le voci PARTIAL non alzano la percentuale.

## Questo ciclo

È stato scritto il registro delle 70 voci della checklist. L'unica modifica di codice è l'orologio di attesa nella finestra: durante la risposta mostra i secondi trascorsi. Non è streaming e non dice che il modello sia pronto.

`test_jv23_desktop_v1.py`: 12 passati, incluso il nuovo controllo sull'orologio. Il gateway sulla porta 8765 non è stato toccato. JV-24S non è stato eseguito. Nessun token reale è stato letto.

## Conteggi

DONE 6, PARTIAL 22, NOT_STARTED 42. Le autorizzazioni già concesse sono 16. Le voci che chiedono un sì nuovo sono 54.

| Milestone | DONE | Voci | Lettura |
|---|---|---|---|
| M1 Desktop e conversazione | 3 | 8 | Finestra, chat e lettura `QUEUE_ABSENT` |
| M2 Personalizzazione | 0 | 17 | Schema e pulsanti presenti, valori `UNKNOWN` |
| M3 Agenti | 3 | 19 | Ollama, Aider sintetico, JV-20 sintetico |
| M4 Disponibilità | 0 | 11 | Voce, avvio e iPhone spenti |
| M5 Collaudo | 0 | 15 | Nessun percorso unico dei dieci criteri |

## Criteri V1 completati

Chat locale, finestra e stato `QUEUE_ABSENT`. Identità Jarvis, streaming, voce, memoria, promemoria di sistema, dispatcher, rapporti e percorso unico restano a zero.

## Blocchi nuovi

L'identità è pronta nel commit `cfa579e` e non è nel processo vivo. Lo streaming richiede una modifica del gateway non autorizzata. L'orologio di attesa non sostituisce il primo token.

## Prossime tre attività

1. Autorizzare JV-24S sulla porta 8766, senza chiudere il PID 1504.
2. Non misurare altri modelli e non modificare il gateway finché quel collaudo non è chiuso.
3. Non attivare avvio automatico, voce, dispatcher o provider esterni.
