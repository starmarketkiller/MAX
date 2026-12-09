# Prototipo PWA

File in `NEXUS_JARVIS_MOBILE_V1/pwa/`:

| File | Ruolo |
|---|---|
| `index.html` | Struttura delle cinque zone e pulsante vocale disabilitato |
| `app.css` | Layout a colonna, dock fisso, viewport iPhone |
| `app.js` | Lettura della fixture, filtri, disegno. Nessuna scrittura |
| `synthetic_feed.json` | Uscita di `fixture.write_feed`, orario fisso |
| `manifest.webmanifest` | Installazione della pagina. Nessun widget |
| `sw.js` | Cache della shell, non del feed |
| `icon-180.png`, `icon-512.png` | Icone generate in locale, senza rete |

Il server è `jarvis_v1.mobile.preview.serve`. Non fa da proxy. La pagina chiede solo `./synthetic_feed.json`. Se la risposta manca, o se `synthetic` non è true, i riquadri mostrano OFFLINE.

Per rigenerare la fixture dalla radice del worktree:

```
$env:PYTHONPATH = "server"
python -c "from pathlib import Path; from jarvis_v1.mobile.fixture import write_feed; write_feed(Path('NEXUS_JARVIS_MOBILE_V1/pwa/synthetic_feed.json'))"
```

Nessuna dipendenza è stata installata. Python e Node erano già presenti. Node esegue gli stessi filtri di `app.js` nel test. Chrome, già installato, ha aperto la pagina in headless.
