# Decisioni ed evidenze

Registro in memoria di processo, costruito con `propose_decision` e `confirm_decision`. Nessun file di preferenze è stato scritto.

| ID | Stato | Autorizzazione | Revisione |
|---|---|---|---|
| W08-PILOT | CONFIRMED | Messaggio della Wave 08, dopo il controllo di sensibilità | Si riapre se cambia un hash o se si chiede il gateway |
| W08-NO-GATEWAY | PENDING | Escluso dalla stessa autorizzazione | Resta pendente. L'alternativa di chiamare il gateway non è confermata |
| W08-FIFTH-SOURCE | PENDING | Il quinto documento è nominato come non autorizzato | Non si deduce un sì da decisioni precedenti |

`accept_report_as_memory` restituisce `promoted: false`. Un rapporto non diventa memoria personale.

## Contraddizione non risolta

Soggetto `gateway.activation`.

- Backlog, 13 novembre 2026, 15:24 Europe/Rome: lo scambio è fermo.
- Wave 06, 13 novembre 2026, 17:40 Europe/Rome: un probe sul gateway vivo è dichiarato riuscito, e l'accettazione umana resta sospesa.

`link_records` vede due stati, `SWAP_STOPPED` e `PROBE_REPORTED`. `resolved` è falso. Lo stato corrente è `UNKNOWN`, perché questo pilota non ha misurato la porta.

L'impronta dell'indice dei fatti è `4ac9bc2c96ea803dc9245a848131d1d9f20e6621cf1f51110ee9d71ccc27d251`.
