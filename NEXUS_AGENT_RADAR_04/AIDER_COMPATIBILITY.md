# Compatibilità di Aider

**Fonti lette il 12 novembre 2026, sera (Europe/Rome):** [installazione](https://aider.chat/docs/install.html), [Ollama](https://aider.chat/docs/llms/ollama.html), [Git](https://aider.chat/docs/git.html), [opzioni](https://aider.chat/docs/config/options.html), [LLM](https://aider.chat/docs/llms.html), JSON PyPI di `aider-chat` 0.86.2, licenza GitHub `Aider-AI/aider`.

## Versione e piattaforma

PyPI indica la versione 0.86.2, non ritirata. `requires_python` è `>=3.10,<3.13`. Il classificatore elenca Python 3.10, 3.11 e 3.12. Su questo PC c’è Python 3.12.10. La guida di installazione dice che `pip` e `pipx` accettano fino a 3.12 e che lo script Windows installa, se manca, un Python 3.12 separato. Windows è fra i sistemi richiesti da `aider-install`.

La licenza del repository GitHub è Apache-2.0. Il classificatore PyPI è `License :: OSI Approved :: Apache Software License`.

## Esecuzione minima

Il comando ufficiale per Ollama è `aider --model ollama_chat/<modello>`. Il prefisso `ollama_chat/` è quello raccomandato rispetto a `ollama/`. L’endpoint è `OLLAMA_API_BASE=http://127.0.0.1:11434`. Per una prova non interattiva la stessa guida delle opzioni prevede `--message`, che invia un solo testo e poi esce.

Configurazione minima per questo PC, da usare solo dopo il sì:

- modello e weak model entrambi `ollama_chat/ministral-3:3b`;
- `--no-analytics`, perché il default dell’opzione è casuale;
- `--no-auto-commits` e nessun remote;
- niente `--yes-always`;
- niente chiavi di API nel processo.

## Dipendenze

Il JSON PyPI della 0.86.2 elenca 108 requisiti senza marcatore `extra`. Fra quelli che contano per il confine della prova ci sono `litellm`, `gitpython`, `python-dotenv`, `posthog` e `mixpanel`. Il freeze completo si registra solo dopo l’installazione autorizzata. Lo script `irm https://aider.chat/install.ps1 | iex` non è il metodo scelto: scarica ed esegue uno script remoto. Il metodo scelto è un virtualenv e `pip install aider-chat==0.86.2`.

## Problemi noti, dalle pagine ufficiali

- Ollama usa di default una finestra da 2.000 token e scarta il resto senza dirlo. Aider allarga la finestra alla richiesta più 8.000 token di risposta. Su questo PC, con un modello da 3 GB, quell’allargamento va fissato e osservato, non lasciato crescere.
- La pagina LLM dice che i modelli più deboli di GPT-3.5 spesso non riescono a restituire le modifiche nel formato che Aider sa applicare. `ministral-3:3b` può riuscire nel testo e fallire come editore. Quello è un limite del modello, non una prova che Aider non parte.
- Git è acceso di default. Ogni modifica diventa un commit. I hook di pre-commit sono saltati salvo `--git-commit-verify`. Il comando in chat `/git` lancia Git grezzo.
- Aider cerca `.aider.conf.yml` nella home, nella radice Git e nella directory corrente. Stasera i tre percorsi in home non esistono. `python-dotenv` può leggere un `.env` della directory di lavoro.

Nessuna di queste pagine è stata trattata come autorizzazione a installare.
