# Piano del pilota locale

Il piano non è stato eseguito. L’installazione aspetta un sì separato.

## Dove

| Pezzo | Scelta |
|---|---|
| Virtualenv | `%TEMP%\nexus-ar04-aider-venv`, creato con Python 3.12.10 |
| Workspace | `%TEMP%\nexus-ar04-aider-work`, fuori da `C:\Users\User\ClaudeWork\MAX` |
| Git | `git init` solo in quel workspace, senza remote e senza collegamento al repository MAX |
| Modello | `ollama_chat/ministral-3:3b`, id locale `cb991b54b022`, già presente |
| API a pagamento | nessuna variabile di chiave nel processo |
| Vault | nessun percorso passato a `--read` o `--file` |

Prima del lancio si controlla che `git rev-parse --show-toplevel` sia il workspace temporaneo e non MAX. Se Aider propone di usare un repository padre, ci si ferma.

## Comando, dopo il sì

Dalla directory temporanea, con `OLLAMA_API_BASE` e `AIDER_ANALYTICS=false` solo nel processo, non con `setx`:

```text
aider --model ollama_chat/ministral-3:3b --weak-model ollama_chat/ministral-3:3b --no-analytics --no-auto-commits --no-auto-lint --no-auto-test --map-tokens 0 --message-file <prova>
```

Non si usa `--yes-always`. Non si usa `--upgrade`. La finestra Ollama si fissa a 8.192 token nel file di impostazioni del workspace, con il nome del modello che Aider stampa al primo avvio: la pagina Ollama mostra l’esempio con il prefisso `ollama/`, mentre il comando raccomandato usa `ollama_chat/`. Il nome nel file deve coincidere con quello usato, e si verifica alla prima prova.

Dopo l’installazione si salva `pip freeze` accanto al rapporto. Il virtualenv non entra nel repository MAX.

## Prove, ancora non lanciate

T1 legge un documento sintetico di quattro frasi e deve restituire esito, tre difetti e il limite sulla coda, senza una percentuale nuova. T2 indica la sottrazione in `average` e il risultato 2 su `[2, 4]`. T3 toglie il `- 1` e il test `average([2, 4]) == 3` lo eseguiamo noi. I file nascono nel workspace temporaneo.

Si registrano esito, durata, test eseguiti, file cambiati, tentativi, token se Aider li stampa, costo API 0, e ogni conferma chiesta all’operatore. Se Aider non applica la modifica perché il modello non rispetta il formato, l’esito è FAIL dello strumento su quel modello, e la riga Ministral del Radar 01 resta un’altra misura.
