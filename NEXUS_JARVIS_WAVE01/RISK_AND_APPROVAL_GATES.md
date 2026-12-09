# Rischi e autorizzazioni

Registro unico della Wave 01. Un sì di una riga non copre la riga successiva.

| Gate | Stato | Perché |
|---|---|---|
| Finestre e identità Jarvis | Concesso e verificato dal proprietario | Chat pronta, nome Jarvis, coda UNKNOWN, nessuna missione inventata |
| Streaming sulla porta viva 8765 | Negato in questa ondata | Il PID 7532 resta il processo in uso |
| Streaming su porta temporanea 8766 | APPROVAL_REQUIRED | Prima prova nuova sul PC, senza toccare la 8765 |
| Download o cambio modello | APPROVAL_REQUIRED | Sposterebbe il modello residente |
| Account Windows o VM per Aider | APPROVAL_REQUIRED | E04 non è iniziata |
| Aider su MAX o sul Vault | Negato | Resta fuori anche dopo l'account, finché un sì non nomina una copia |
| Avvio del dispatcher di produzione | APPROVAL_REQUIRED | L'adattatore di prova non lo accende |
| Worker reale | APPROVAL_REQUIRED | Dipende dall'account e da un sì separato |
| Agenti in processi distinti | APPROVAL_REQUIRED | Il protocollo sintetico non basta |
| Push, merge, deploy, Render, trading, cloud | Negati | Non fanno parte di questa ondata |

File condivisi lasciati com'erano nel processo vivo: `LocalBridge/nexus_local_inference_gateway.py` di `MAX-jv23`, `window.py`, `task_queue.py`, `dispatcher.py`, `permissions.py`. Le aggiunte stanno solo nel branch `cursor/jv-wave01-1242`.

Il checkout `MAX` su `cursor/jv22-personal-os-1242` e gli altri worktree non sono stati modificati.
