# Catalogo funzionale

Ogni area è un modulo che si può lasciare spento. Lo stato dice il codice di oggi, non il progetto.

| Area | Stato oggi | Cosa può fare quando sarà accesa | Divieto nella prima versione |
|---|---|---|---|
| A. Daily Assistant | PARTIAL | Briefing, priorità, riepilogo, promemoria, scadenze, ricorrenze, appuntamenti, suggerimenti | Il suggerimento non parte da solo. La chat c’è. Il resto manca |
| B. Personal Finance | MISSING | Budget, spese ricorrenti, abbonamenti, scadenze, risparmio, costi evitabili, riepilogo | Nessun pagamento o bonifico |
| C. Work & Opportunities | MISSING | Impegni, attività, opportunità, bozze di curriculum, formazione, confronto offerte, follow-up | Nessun invio di candidatura |
| D. Communications | MISSING | Bozze, contatti, classificazione, promemoria di richiamata | Nessun invio a terzi |
| E. Projects & NEXUS | PARTIAL | Stato, dipendenze, missioni, blocchi, risultati verificati, percentuali con criterio, task, rapporti, avviso | Nessun accesso generale a MAX o al Vault. Si riusano coda, ledger e manifest |
| F. Technical assistant | MISSING | Lettura di manuali e foto fornite, checklist, stima informativa | Una procedura pericolosa resta un invito a un tecnico, non un ordine |
| G. Learning | MISSING | Spiegazioni, esercizi, verifica, archivio competenze dichiarate | Non certifica un titolo |
| H. Health | MISSING | Promemoria non clinici, routine, riposo, obiettivi scritti dall’utente | Nessuna diagnosi e nessuna gestione di farmaci |
| I. Home & devices | MISSING | Promemoria domestici, stato del PC se l’utente lo chiede | Nessun controllo di un dispositivo fisico |
| J. Ideas radar | MISSING | Idee, collegamento a progetti, fattibilità, costi, archivio di ciò che è stato rinviato | Nessuna ricerca esterna senza un sì sulla singola ricerca |

La frase «controlla le missioni ferme, assegna quelle autorizzate e avvisami» usa solo l’area E, e solo gli agenti con `integration_status` reale. Oggi quell’insieme è vuoto. La risposta corretta è: la coda è assente oppure elenca i task, e non assegna nulla.
