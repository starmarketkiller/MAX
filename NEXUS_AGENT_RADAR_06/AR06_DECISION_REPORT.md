# Decisione

# DESIGN_READY_NOT_RUN

Completamento del progetto: **100%**. Esecuzione del secondo pilota: **0%**. Nessuna prova nuova, nessuna installazione, nessun push.

Base verificata: commit `15dace7`, Aider 0.86.2, modello `ollama_chat/ministral-3:3b`, T1 FAIL, T2 PASS con due creazioni rifiutate, T3 PASS con patch applicata.

## Costo

| Corsia | Costo API | Quota Premium | Tempo macchina |
|---|---|---|---|
| Aider + Ministral, Radar 05 | 0 euro | 0 | 259,77 secondi di prove, parete circa 264 secondi |
| Grok Linux | non misurato | non misurato; un uso futuro attingerebbe al pool già condiviso con Cursor | non misurato, ricognizione senza risultato |
| Provider cloud gratuito | non attivato | 0 finché non esiste una chiamata | non misurato |

L’unico costo osservato è il tempo del PC. Non si attiva un provider per completare la tabella.

## Blocchi

1. Manca il sì per eseguire le tre prove sintetiche.
2. Il virtualenv non è una sandbox. Aider ha scritto `%USERPROFILE%\.aider` e può leggere i file dell’utente.
3. Il materiale NEXUS resta fuori finché un utente separato o una VM non mostra di non leggere il Vault.
4. T1 non è diventato affidabile. Il secondo pilota non lo promuove.

## Prossimi tre passi

1. Un sì o un no per il runner sintetico sotto `%TEMP%`, con le tre prove del piano e stop alla prima violazione.
2. Se il sì c’è, accettare solo l’elenco di file e il canarino temporaneo. Nessun percorso di MAX.
3. Tenere il materiale NEXUS fuori da Aider finché il confine non è un utente o una VM, e non il virtualenv.
