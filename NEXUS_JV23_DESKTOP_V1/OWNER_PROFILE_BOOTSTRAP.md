# Profilo iniziale

File: `%LOCALAPPDATA%\NEXUS\jarvis-desktop\profile.json`. Nasce al primo avvio. Non è nel repository pubblico.

| Campo | Verifica iniziale | Chi lo cambia |
|---|---|---|
| Preferenze | `UNKNOWN` | Il pulsante «Salva preferenze» |
| Obiettivi | `UNKNOWN` | Il pulsante «Salva obiettivi» |
| Strumenti | `UNKNOWN` | Il pulsante «Salva strumenti» |
| Progetti | `UNKNOWN` | Il pulsante «Salva progetti» |
| Autonomia | `CONFIRMED`, valore 2, fonte `owner-authorization-jv23` | Non la chat. Il codice non sale sopra 2 |

Un campo salvato vuoto torna `UNKNOWN`. Una frase in chat, anche se contiene un obiettivo o una parola sensibile, non modifica il file. Il test `test_profile_stays_unknown_until_manual_save` lo verifica con un obiettivo e una parola di credenziale finti.

Non c’è importazione da Vault, da file privati o da conversazioni precedenti. Nessun record personale è stato compilato in questa missione.
