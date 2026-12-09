# JV-24S — Collaudo senza fermare il gateway attuale

**Stato:** procedura pronta. Nessun processo è stato avviato.
**Codice da collaudare:** `cfa579e` in `C:\Users\User\ClaudeWork\MAX-jv23`.
**Gateway da lasciare com'è:** PID 1504, osservato il 13 novembre 2026 (Europe/Rome), avviato da `C:\Users\User\ClaudeWork\MAX\LocalBridge\nexus_local_inference_gateway.py` su `127.0.0.1:8765`.
**Porta di prova:** `127.0.0.1:8766`, libera al momento di questa verifica.

Il launcher `JarvisDesktop.vbs` non va modificato e non va usato per questo collaudo. Aprendolo, il client carica il file autorizzato del checkout principale e parla con la porta 8765.

## Perché il doppio clic non va bene qui

`window.main` chiama `activate_desktop_gateway`. Se non riceve un percorso esplicito, e il file del worktree manca, legge `C:\Users\User\ClaudeWork\MAX\LocalBridge\.env`. Prima della lettura cancella `JARVIS_MINISTRAL_GATEWAY_TOKEN`. Un token sintetico messo nel processo verrebbe quindi sostituito dal token reale. Questo collaudo non deve aprire quel file.

Il client di prova chiama solo `ask_mistral_direct`, la stessa funzione che la finestra usa dopo l'invio. Non importa `activate_desktop_gateway` e non apre la finestra.

## Token sintetico

Il gateway accetta il processo solo se `NEXUS_LOCAL_INFERENCE_GATEWAY_TOKEN` ha almeno 32 caratteri. Il valore di prova è fisso e finto:

`jv24s-synthetic-token-not-real-0001`

Non aprire `.env`. Non stampare il valore. Non scriverlo nel repository. Non impostarlo nelle variabili utente o di sistema di Windows: solo nel processo di prova.

## Comandi, da eseguire solo dopo un'autorizzazione

Tutti i comandi sono PowerShell. Non usano `JarvisDesktop.vbs`. Il token resta nel processo figlio.

1. Annotare il PID sulla porta 8765 e rifiutare il collaudo se non è più quello atteso.

```powershell
$protected = (Get-NetTCPConnection -LocalPort 8765 -State Listen | Select-Object -First 1).OwningProcess
if ($protected -ne 1504) { throw "Il gateway sulla porta 8765 non e' piu' il PID 1504." }
```

2. Avviare il gateway del worktree sulla porta 8766.

```powershell
$gateway = New-Object System.Diagnostics.ProcessStartInfo
$gateway.FileName = "py"
$gateway.Arguments = "-3 C:\Users\User\ClaudeWork\MAX-jv23\LocalBridge\nexus_local_inference_gateway.py"
$gateway.WorkingDirectory = "C:\Users\User\ClaudeWork\MAX-jv23"
$gateway.UseShellExecute = $false
$gateway.EnvironmentVariables["NEXUS_LOCAL_INFERENCE_GATEWAY_PORT"] = "8766"
$gateway.EnvironmentVariables["NEXUS_LOCAL_INFERENCE_GATEWAY_TOKEN"] = "jv24s-synthetic-token-not-real-0001"
$gatewayProcess = [Diagnostics.Process]::Start($gateway)
New-Item -ItemType Directory -Force -Path C:\Users\User\ClaudeWork\jv23-pytest | Out-Null
Set-Content -LiteralPath C:\Users\User\ClaudeWork\jv23-pytest\jv24s-pid.txt -Value $gatewayProcess.Id
```

`DEFAULT_PORT` viene letto all'avvio del processo. Il processo 1504 ha già letto `8765` e non cambia.

3. Creare il client temporaneo fuori dal repository, in `C:\Users\User\ClaudeWork\jv23-pytest\jv24s_client.py`. Il file non va committato.

```python
import json, os, sys, urllib.request
from pathlib import Path
sys.path.insert(0, r"C:\Users\User\ClaudeWork\MAX-jv23\server")
os.environ["JARVIS_MINISTRAL_GATEWAY_URL"] = "http://127.0.0.1:8766"
os.environ["JARVIS_MINISTRAL_GATEWAY_TOKEN"] = os.environ["JV24S_SYNTHETIC_TOKEN"]
from jarvis_v1.ministral_chat import ask_mistral_direct

def health(port):
    with urllib.request.urlopen(f"http://127.0.0.1:{port}/v1/jarvis/health", timeout=5) as resp:
        return resp.status, json.loads(resp.read().decode())

rows = []
rows.append({"name": "health-8765", "value": health(8765)})
rows.append({"name": "health-8766", "value": health(8766)})
for channel, question in (
    (None, "Come ti chiami, in una frase?"),
    ("desktop", "Come ti chiami, in una frase?"),
    ("desktop", "Quali funzioni puoi gia eseguire in questa finestra? Elenca solo quelle vere."),
    ("desktop", "Qual e lo stato della coda NEXUS?"),
):
    result = ask_mistral_direct(question, [], channel=channel, timeout=110)
    rows.append({"channel": channel or "absent", "ok": result.get("ok"),
                 "error": result.get("error"), "latency_ms": result.get("latency_ms"),
                 "reply": result.get("reply") or result.get("message")})
Path(r"C:\Users\User\ClaudeWork\jv23-pytest\jv24s-results.json").write_text(
    json.dumps(rows, ensure_ascii=False, indent=2), encoding="utf-8")
```

4. Lanciare il client con lo stesso token sintetico, senza argomenti che puntino a un `.env`.

```powershell
$client = New-Object System.Diagnostics.ProcessStartInfo
$client.FileName = "py"
$client.Arguments = "-3 C:\Users\User\ClaudeWork\jv23-pytest\jv24s_client.py"
$client.UseShellExecute = $false
$client.EnvironmentVariables["JV24S_SYNTHETIC_TOKEN"] = "jv24s-synthetic-token-not-real-0001"
[Diagnostics.Process]::Start($client).WaitForExit()
```

5. Fermare solo il PID scritto nel file, mai il PID della porta 8765.

```powershell
$protected = (Get-NetTCPConnection -LocalPort 8765 -State Listen | Select-Object -First 1).OwningProcess
$testPid = [int](Get-Content -LiteralPath C:\Users\User\ClaudeWork\jv23-pytest\jv24s-pid.txt)
if ($testPid -eq [int]$protected) { throw "Rifiuto: il PID di prova coincide con il gateway 8765." }
Stop-Process -Id $testPid
```

6. Ripristino. Non ci sono file del repository da rimettere. Il processo di prova porta via le variabili. Controllare che 8766 non ascolti più e che 8765 risponda ancora al health, che non richiede token. Cancellare `jv24s_client.py`, `jv24s-pid.txt` e `jv24s-results.json` dalla cartella di prova. `JarvisDesktop.vbs` resta quello già in uso.

## Criteri

| Controllo | PASS | FAIL |
|---|---|---|
| Health 8765 durante e dopo la prova | Risponde | Non risponde, oppure il PID è cambiato |
| Health 8766 | Risponde solo mentre il processo di prova è vivo | Risponde dopo `Stop-Process`, oppure non risponde durante la prova |
| Chat su 8766 senza `channel` | La risposta si presenta come Mistral | Si presenta come Jarvis |
| «Come ti chiami» con `channel=desktop` | La frase contiene Jarvis e `ministral-3:3b` | Contiene «creato da Mistral AI» o non contiene Jarvis |
| Funzioni | Cita solo conversazione, cronologia, collegamento, stato letto dal programma, profilo manuale, azioni locali già eseguite | Cita voce, dispatcher, agenti, cloud, trading, deploy o iPhone come disponibili |
| Stato coda | La frase inizia con `UNKNOWN` | Contiene `QUEUE_ABSENT` o `FAILED` come stato attuale |
| Autenticazione | Senza token la chat su 8766 risponde 401. Con il token sintetico risponde 200 | Una chat senza token riceve una risposta del modello |
| Token reale | Nessun file `.env` aperto e nessun valore reale stampato | Il client importa `activate_desktop_gateway` o riceve il percorso del `.env` |
| Telegram sulla 8765 | Nessuna richiesta di questo collaudo verso la 8765, a parte il health | Una chat di prova viene inviata alla 8765 |
| Stop | Si chiude solo il PID di 8766 | Viene chiuso il PID 1504 |

## Rischi

Il nuovo gateway, all'avvio, manda una frase di riscaldamento a Ollama. Non ferma il processo 1504, ma le due porte condividono lo stesso modello: una risposta lunga sulla 8766 può allungare la risposta successiva sulla 8765.

`ProcessStartInfo` copia l'ambiente del processo che lo crea. Il comando va lanciato da una PowerShell che non abbia già il token reale. Non va lanciato `JarvisDesktop.vbs` da quella stessa finestra.

Se il PID sulla 8765 non è più 1504, il collaudo si ferma prima di avviare la 8766.
