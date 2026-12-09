// FINAL-FIX-01 — etichetta di PROVENIENZA dell'autore. `author` e' l'autore DICHIARATO nel documento: e' autenticato (= utente della sessione) solo se il server lo dice
// (`author_verified === true`). Per un oggetto importato l'autenticato e' l'importatore (`imported_by`); l'hash di export garantisce l'integrita' del documento, non l'autore.
// Qualunque valore diverso da `true` (anche campo assente) e' trattato come NON verificato: la UI non attribuisce mai una provenienza verificata a un dato non autenticato.
export function authorProvenance(o) {
  const author = o?.author ?? "n/d";
  if (o?.author_verified === true) return { verified: true, text: String(author) };
  if (o?.imported_by) return { verified: false, text: `${author} (dichiarato; importato da ${o.imported_by})` };
  return { verified: false, text: `${author} (dichiarato; non verificato)` };
}
