# Provenienza dell'autore — comportamento effettivo del candidato (FINAL-FIX-01, punto 01)

Esito: **già implementato correttamente nel backend; una lacuna nell'interfaccia (ispettore delle geometrie) corretta con modifica circoscritta.** Nessuna modifica al backend, al formato di export o all'hash.

## Verifica richiesta → evidenza
| Richiesta | Comportamento verificato | Evidenza |
|---|---|---|
| L'identità autenticata dell'importatore è registrata | `imported_by` = utente della richiesta (token/sessione), mai un valore del file; presente su geometrie ed eventi, conservato dopo modifica/archivio/ripristino | `server/tests/test_chart_author_provenance.py` (store: 9 test) + API reale con due identità (1 test, sottoprocesso HTTP): importatore `other-user@local` |
| L'autore originale dichiarato è conservato a parte | `author` resta quello scritto nel file; `imported_by` è un campo separato | idem; export→import: `author="alice"`, `imported_by="bob"` |
| L'autore dichiarato non è presentato come autenticato | `author_verified` è `true` solo per oggetti creati localmente dall'utente autenticato; per importati è `false` anche se il file lo dichiara `true` o dichiara `imported_by` | test «campi di provenienza dichiarati nel file ignorati»; file con autore falsificato e **hash ricalcolato**: accettato (integro) ma `author_verified=false`, `imported_by`=importatore |
| L'hash garantisce solo l'integrità | un file con contenuto alterato e hash non ricalcolato è rifiutato (`IMPORT_HASH_MISMATCH`, nessuna sessione creata); un file con autore falsificato e hash ricalcolato è *integro* ma non autenticato; il documento di export non contiene alcun campo di autenticità (solo `schema, session, layers, geometries, events, research, sha256`) | test «hash non autentica l'autore», «manomissione senza ricalcolo», «documento senza claim» |
| L'interfaccia non attribuisce provenienza verificata a dati non autenticati | **corretto in questa missione** (vedi sotto) | test frontend `provenance.test.jsx` (6) + browser reale Geometry-01: controlli `09 UI` e `10 UI` |

## Lacuna trovata e correzione
- **Prima:** la scheda evento del Lab mostrava già «autore X (dichiarato; importato da Y)», ma l'**ispettore delle geometrie** (`GeometryLayer.jsx`) stampava «autore {author}» senza distinguere: un oggetto importato appariva come scritto da un autore verificato.
- **Dopo:** helper unico `frontend/src/lib/geometry/provenance.js` (`authorProvenance`) usato da entrambe le interfacce. Verificato solo se `author_verified === true`; qualunque altro valore (anche campo assente) = «non verificato». Testi: `alice` (verificato) · `alice (dichiarato; importato da bob)` · `alice (dichiarato; non verificato)`. Attributi diagnostici `data-testid="geo-author"` / `lab-author` con `data-author-verified`.
- **Browser reale:** `09 UI` — ispettore dell'oggetto importato: `chart-geo@local (dichiarato; importato da chart-geo@local)`, `data-author-verified=false`; `10 UI` — oggetto creato dall'utente: `chart-geo@local`, verificato, senza diciture.

## Limiti dichiarati (non corretti)
1. **Catena di custodia:** dopo `A → export → B importa → B esporta → C importa`, il documento di C conserva l'autore dichiarato originale (A) e l'importatore **ultimo** (C); B non è conservato. Test: `test_re_export_and_re_import_keeps_original_declared_author_but_not_the_intermediate_importer`.
2. **Auto-importazione:** importare il proprio export marca comunque gli oggetti come non verificati (scelta conservativa).
3. «Autenticato» significa utente del servizio al momento dell'importazione; non è una firma crittografica dell'autore originale (nessuna firma digitale è prevista).
4. La provenienza descrive gli oggetti importati *dopo* l'introduzione del campo `imported_by`; la migrazione aggiunge la colonna in modo additivo (`ALTER TABLE … ADD COLUMN`), con valore nullo per i dati esistenti, che risultano quindi verificati. Nessun dato di produzione esiste su Render.
