# Integrazione nel client principale

14 novembre 2026, Europe/Rome. Autorizzata sul candidato `368be58`, evidenze `864d568`. Branch `cursor/jv-wave09-desktop-integrate-1242` nel checkout `MAX-wave01`.

Sono entrati solo il salvataggio dell'ultima risposta completata in `saved-replies`, senza sovrascrittura, e il sigillo del timeout che scarta una risposta tardiva. `USER_CANCEL` resta un caso distinto. Il limite di 90 secondi del flusso esistente non è stato accorciato: la finestra reale non imposta un timeout breve.

Il gateway e la finestra già aperta non sono stati riavviati. Il codice nuovo vale alla riapertura.
