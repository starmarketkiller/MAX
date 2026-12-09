# JV-23 — Finestra desktop

**Base verificata:** `c34ac0c` sul branch `cursor/jv22-personal-os-1242`.
**Lavoro:** worktree isolato `C:\Users\User\ClaudeWork\MAX-jv23`, branch `cursor/jv23-desktop-v1-1242`.
**Data:** 13 novembre 2026 (Europe/Rome).

# READY_FOR_USER_DESKTOP_ACCEPTANCE

Prontezza end-to-end sui 10 criteri dell’audit V1: **3/10 = 30%**.

Il PONG da 56 359 ms non entra in questo conto. I tre punti nuovi sono prove di questa missione:

| Criterio V1 | Prova | Punto |
|---|---|---|
| Chat naturale | Due risposte mostrate nella cronologia della sessione desktop, 13 novembre 2026. Prima: 11 205 ms. Seconda: 19 034 ms | 1 |
| Finestra | `tkinter` 8.6, già installato. Il test crea la finestra, legge il titolo `Jarvis` e la chiude | 1 |
| Stato NEXUS | La skill esistente restituisce `QUEUE_ABSENT`. Il testo dice che non è una missione fallita | 1 |
| Avvio automatico, voce, memoria completa, promemoria di sistema, dispatcher, raccolta rapporti, collaudo dei dieci insieme | Non eseguiti. L’avvio automatico e le notifiche di sistema non sono autorizzati | 0 |

## Cosa è stato riusato

Il gateway `127.0.0.1:8765`, `local_chat_cli`, `ask_mistral_direct`, `get_nexus_status` e il suo grant. Coda, ledger e dispatcher non sono stati modificati e il dispatcher non è stato importato né avviato.

## Risposta osservata

Gateway e Ollama erano raggiungibili. Il collegamento di health ha impiegato 43 ms. Il client non riceve il primo token: la risposta arriva intera, quindi `first_token_ms` è assente.

La cronologia ha mostrato, alla domanda «Come ti scrivo in questa finestra, in due frasi?»:

> In questa finestra parlo in modo chiaro e diretto, come se fossimo in conversazione normale. Ti rispondo in italiano semplice, senza complicazioni, senza inventare cose che non so o non posso verificare.

Alla domanda successiva ha detto di non eseguire azioni concrete da sola. La data «ottobre 2023» nella stessa risposta è testo del modello, non un fatto verificato.

Una prova precedente, senza il contesto della finestra, aveva risposto parlando di Telegram. Il prompt di sistema del gateway è ancora quello della modalità Telegram. La finestra aggiunge un contesto fisso prima del messaggio dell’utente. Con quel contesto la risposta osservata non invita a Telegram. Il prompt del gateway non è stato cambiato.

## Profilo

Quattro categorie: preferenze, obiettivi, strumenti, progetti. Nascono `UNKNOWN`. L’autonomia livello 2 è `CONFIRMED` perché è l’autorizzazione di questa missione. Una chat che nomina un obiettivo non scrive il profilo. Il file sta in `%LOCALAPPDATA%\NEXUS\jarvis-desktop`, non nel repository.

## Limiti

`.pyw` non ha un’associazione Windows. Non è stata creata. Il doppio clic previsto è `JarvisDesktop.vbs`, che usa `pyw.exe` già presente e non è stato eseguito: aprirebbe la finestra e la lascerebbe aperta. Il worktree non contiene `LocalBridge/.env`, che è ignorato da git. Il token resta nel checkout principale e non è stato copiato né stampato.

## Prossimi tre passi

1. Aprire `JarvisDesktop.vbs` con un doppio clic e scrivere una frase nella finestra.
2. Non registrare l’estensione `.pyw` e non mettere Jarvis in Esecuzione automatica.
3. Non cambiare il prompt Telegram del gateway senza un’autorizzazione separata.
