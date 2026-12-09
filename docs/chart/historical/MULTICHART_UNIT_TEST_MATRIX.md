# Test unitari del multigrafico — matrice dei criteri (FINAL-FIX-01, punto 02)

Nuovi file (fixture **sintetiche e deterministiche** in `frontend/src/test/multichart.fixtures.js`; nessun dataset locale, nessun dato di mercato, nessun orologio reale):
| File | Test | Cosa copre |
|---|---|---|
| `components/ChartPane.test.jsx` | **40** | caricamento asincrono, TF/dataset/simbolo, risposte obsolete, paginazione, `focusRange`, assenza di echi, errori, ciclo di vita |
| `pages/DiscoveryWorkspace.test.jsx` | **39** | coerenza dataset/simbolo/TF, sync selettiva, navigazione, persistenza/ripristino, creazione scheda, vista generale (pane/panel/overview sostituiti da stub; `useDiscovery` reale con API simulata) |
| `lib/geometry/useDiscovery.test.jsx` | **14** | caricamento, risposte obsolete di sessione, scritture serializzate, errori, persistenza |
| `lib/geometry/provenance.test.jsx` | **6** | etichetta di provenienza (helper + pannello) |
Totale **99** nuovi test; suite frontend completa **252** (prima 153), 20 suite, 0 falliti.

## Criteri richiesti → test (un test può coprire più criteri; conteggi per criterio principale)
| Criterio | Test | Esempi |
|---|---|---|
| Cambio timeframe preservando la posizione temporale | 7 | il pane applica la finestra impostata con `setPending` ai dati del nuovo TF (non la coda); il workspace la salva prima del cambio; senza finestra → ultime barre |
| Cambio dataset e simbolo | 8 | simbolo ricondotto a un alias del dataset e TF a uno disponibile **in modo sincrono**; l'ancora vecchia non viene mai usata sul nuovo dataset |
| Risposte obsolete durante la navigazione | 6 | risposta M15 dopo il passaggio a H1 scartata; pagina in volo dopo il cambio TF scartata; risposta della sessione A dopo il passaggio a B scartata; errore obsoleto ignorato |
| Caricamento asincrono delle barre | 9 | richiesta/limiti, PARTIAL/GAP colorate, paginazione una-alla-volta, anteposizione senza buchi, vista che non salta |
| Navigazione verso eventi lontani | 15 | pagina fino a 4 volte poi riancora (`before` = fine + 30 %); nuovo riancoraggio oltre la finestra; goTo per scala; evento lontano dalla vista generale; multiscala che attende i dati; `goToEpoch`; intervallo; data |
| Sincronizzazione selettiva | 7 | una sola applicazione agli altri pane collegati, mai alla sorgente; pane scollegato né invia né riceve; finestra/crosshair indipendenti |
| Assenza di cicli di propagazione | 6 | eco del range (300 ms) e del crosshair (90 ms) soppressi; range di paginazione non propagato; sospensione di 4 s dopo goTo, poi ripresa |
| Persistenza e ripristino della ricerca | 10 | ripristino di layout/sync/unità/finestra/dataset/simbolo/evento, una sola volta; salvataggio con debounce (una scrittura); mai prima del ripristino; cambio sessione |
| Gestione degli errori | 20+ | 401/403/500/rete/stato non disponibile/annullata, TF incoerente, fonti assenti, data/intervallo non validi, scrittura fallita, pivot mancante |
| Coerenza evento selezionato ↔ grafici | 6 | evento selezionato, marcatore evidenziato e ultima finestra si riferiscono sempre allo stesso evento; scheda creata coerente con il punto scelto |

## Qualità dei test (mutazioni)
17 mutazioni manuali dei sorgenti (eco verso il pane sorgente, propagazione dei non collegati, sospensione 4 s, ripristino ripetuto, `setPending` omesso, salvataggio prima del ripristino, risposta obsoleta applicata, eco range/crosshair non soppresso, pagine concorrenti, ancora vecchia, corsa del riancoraggio, TF incoerente, consumo dell'intervallo con barre obsolete, risposta obsoleta di sessione, scritture non serializzate, autore dichiarato mostrato come verificato): **16 uccise, 1 sopravvissuta** (17/17 = 94 % uccise). Due mutanti iniziali sopravvissuti (ripristino ripetuto, pagine concorrenti) sono stati uccisi rafforzando i test.
**Sopravvissuta:** «riancoraggio — correzione annullata» (`afterLoadRange`): dopo la correzione del cambio TF, la guardia sulle barre obsolete neutralizza la stessa corsa anche nell'ambiente jsdom, dove React raggruppa i due aggiornamenti in un unico commit; i test non distinguono le due protezioni. Le **due protezioni sono mantenute** (coprono percorsi temporali diversi: la guardia non basta se il render delle barre intermedie avviene prima dell'effetto di caricamento ancorato). Risultati: `04_scripts/mutants_result.json` del pacchetto.

## Difetti reali trovati dai nuovi test (e corretti con test di regressione)
1. **`useDiscovery` — risposta obsoleta:** una risposta lenta della sessione A sovrascriveva le schede della sessione B e le etichettava come caricate per B. Corretto (la richiesta ricorda la sessione per cui è stata fatta).
2. **`ChartPane` — riancoraggio:** l'intervallo da mostrare dopo il riancoraggio veniva consumato dalle barre intermedie dell'ultima pagina; i dati ancorati arrivavano senza intervallo e la vista cadeva in coda alla finestra. Corretto (`afterLoadRange`).
3. **`ChartPane` — cambio timeframe:** l'effetto sulle barre ripartiva con barre obsolete (la sua dipendenza `setRange` cambia col TF) e consumava la finestra da conservare: **dopo un cambio di TF la vista finiva sempre in coda**. Dimostrato nel browser reale (check `T1`: 2/5 prima, 5/5 dopo). Corretto con una guardia.
I tre difetti non erano visti né dalle suite browser precedenti (che non controllavano la finestra dopo il cambio di TF) né dai test esistenti.

## Limiti
I test sono unitari: gli stub sostituiscono `lightweight-charts`, i pane e il pannello; non sostituiscono le verifiche nel browser reale, che restano (Lab 65, Geometry-01 66, paginazione 5, storico 43, TF-finestra 5). Non coperti: rendering reale del canvas e hit-test delle geometrie (browser), 4 pane con dati reali (browser), prestazioni.
