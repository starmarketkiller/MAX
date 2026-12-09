"""Build the durable Malaysian SNR V4 diagnostic report artifact.

The builder consumes only the already-open development and validation windows
from ``malaysian_snr_v4_deep_diagnostic_v1.json``.  It never reads or runs the
sealed final interval.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
INPUT = ROOT / "server/data_cache/malaysian_snr_v4_deep_diagnostic_v1.json"
OUTPUT = ROOT / "docs/testing/malaysian_snr_v4_deep_report_artifact.json"


def _round(value, digits=6):
    return round(float(value), digits)


def _summary(rows):
    values = [float(row["r"]) for row in rows]
    gains = sum(value for value in values if value > 0)
    losses = -sum(value for value in values if value < 0)
    return {
        "trades": len(values),
        "wins": sum(value > 0 for value in values),
        "expectancy_net_r": _round(sum(values) / len(values)) if values else None,
        "profit_factor": _round(gains / losses) if losses else None,
    }


def _source(source_id, label, path=None, href=None, description=None):
    item = {"id": source_id, "label": label}
    if path:
        item["path"] = path
    if href:
        item["href"] = href
    if description:
        item["query"] = {
            "description": description,
            "engine": "Python 3 / deterministic JSON snapshot",
            "executed_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "language": "python",
            "code": "See server/research_scripts/malaysian_snr_v4_deep_diagnostic.py and this report builder.",
            "filters": [
                "Development: folds 0.00-0.60 already opened",
                "Validation: interval 0.62-0.80 already opened",
                "Final interval 0.82-1.00 was neither read nor run",
            ],
            "metric_definitions": [
                "Expectancy net R: mean trade return after modeled costs in units of initial risk.",
                "Profit factor: positive net R divided by absolute negative net R.",
            ],
        }
    return item


def _table(table_id, title, description, dataset, columns, source_id="deep_diag"):
    return {
        "id": table_id,
        "title": title,
        "description": description,
        "dataset": dataset,
        "columns": [
            {"field": field, "label": label, "type": kind}
            for field, label, kind in columns
        ],
        "defaultSort": {"field": columns[0][0], "direction": "asc"},
        "sourceId": source_id,
    }


def _sql_literal(value):
    if value is None:
        return "NULL"
    if isinstance(value, bool):
        return "1" if value else "0"
    if isinstance(value, (int, float)):
        return str(value)
    return "'" + str(value).replace("'", "''") + "'"


def _dataset_sql(rows):
    if not rows:
        return "SELECT 1 WHERE 0;"
    fields = list(rows[0])
    quoted_fields = ", ".join(f'"{field}"' for field in fields)
    values = ", ".join(
        "(" + ", ".join(_sql_literal(row.get(field)) for field in fields) + ")"
        for row in rows
    )
    return f"WITH snapshot({quoted_fields}) AS (VALUES {values}) SELECT * FROM snapshot;"


def _widget_source(dataset, rows):
    return {
        "id": f"{dataset}_snapshot",
        "label": f"Snapshot certificato: {dataset}",
        "path": "docs/testing/malaysian_snr_v4_deep_report_artifact.json",
        "query": {
            "description": f"Ricostruisce esattamente il dataset bounded {dataset} mostrato nel report.",
            "engine": "SQLite",
            "language": "sql",
            "sql": _dataset_sql(rows),
            "tables_used": ["snapshot CTE"],
            "metric_definitions": [
                "Expectancy R: media del risultato netto per trade in unità di rischio iniziale.",
                "Profit factor: somma degli R positivi divisa per il valore assoluto degli R negativi.",
            ],
        },
    }


def main():
    diagnostic = json.loads(INPUT.read_text(encoding="utf-8"))
    if diagnostic["observed_windows_only"].get("final_read_or_run"):
        raise RuntimeError("Refusing to report: sealed final interval was opened")
    if not diagnostic["reproducibility"]["recorded_validation_replayed_exactly"]:
        raise RuntimeError("Refusing to report: recorded validation did not replay exactly")

    headline = diagnostic["headline"]
    trade_rows = diagnostic["trade_rows"]
    period_month = diagnostic["driver_tables"]["period_month"]
    month_names = {
        "01": "Gen", "02": "Feb", "03": "Mar", "04": "Apr",
        "05": "Mag", "06": "Giu", "07": "Lug", "08": "Ago",
        "09": "Set", "10": "Ott", "11": "Nov", "12": "Dic",
    }
    monthly = []
    for row in period_month:
        month = row["month"]
        monthly.append({
            "month_order": int(month.replace("-", "")),
            "month_label": month_names[month[-2:]],
            "period": "Sviluppo" if row["period"] == "development" else "Validazione",
            "trades": row["trades"],
            "wins": row["wins"],
            "expectancy_net_r": row["expectancy_net_r"],
            "profit_factor": row["profit_factor"],
        })

    validation_variants = []
    for row in diagnostic["validation_all_pre_registered_variants"]:
        validation_variants.append({
            "variant": row["variant"],
            "trades": row["trades"],
            "win_rate": row["win_rate"],
            "profit_factor": row["profit_factor"],
            "expectancy_r": row["expectancy_r"],
            "signals": row["signals"],
            "blocked": row["execution_blocked_signals"],
            "verdict": "Campione insufficiente" if row["trades"] < 10 else (
                "Negativa" if row["expectancy_r"] <= 0 else "Positiva"),
        })

    factorial = []
    for row in diagnostic["posthoc_qmx_factorial"]["rows"]:
        val = row["validation_metrics"]
        factorial.append({
            "line_kind": "Direzionale" if row["line_kind"] == "directional" else "Qualsiasi",
            "spacing_tolerance": row["spacing_tolerance"],
            "price_tolerance_atr": row["price_tolerance_atr"],
            "development_trades": row["development"]["total_trades"],
            "positive_folds": row["development"]["positive_folds"],
            "development_expectancy_r": row["development"]["weighted_expectancy_r"],
            "validation_trades": val["trades"],
            "validation_pf": val["profit_factor"],
            "validation_expectancy_r": val["expectancy_r"],
        })
    factorial.sort(key=lambda row: row["development_expectancy_r"], reverse=True)

    def regime_rows(table_name, bucket):
        rows = diagnostic["driver_tables"][table_name]
        return {
            row["period"]: row for row in rows if row.get("bucket") == bucket
        }

    atr_mid = regime_rows("atr14_regime", "mid")
    spacing_high = regime_rows("spacing_ratio_regime", "high")
    no_europe = {
        period: _summary([
            row for row in trade_rows
            if row["period"].startswith(period) and row["wgc_session"] != "Europe 11-14 UTC"
        ])
        for period in ("development", "validation")
    }
    hypotheses = [
        {
            "hypothesis": "Escludere Europa 11-14 UTC",
            "development_trades": no_europe["development"]["trades"],
            "development_expectancy_r": no_europe["development"]["expectancy_net_r"],
            "validation_trades": no_europe["validation"]["trades"],
            "validation_expectancy_r": no_europe["validation"]["expectancy_net_r"],
            "validation_pf": no_europe["validation"]["profit_factor"],
            "status": "Ipotesi V4; non risolve da sola",
        },
        {
            "hypothesis": "ATR14 intermedio (cut da sviluppo)",
            "development_trades": atr_mid["development"]["trades"],
            "development_expectancy_r": atr_mid["development"]["expectancy_net_r"],
            "validation_trades": atr_mid["validation"]["trades"],
            "validation_expectancy_r": atr_mid["validation"]["expectancy_net_r"],
            "validation_pf": atr_mid["validation"]["profit_factor"],
            "status": "Promettente ma post-hoc e n=6",
        },
        {
            "hypothesis": "Spacing ratio alto (>0,571 da sviluppo)",
            "development_trades": spacing_high["development"]["trades"],
            "development_expectancy_r": spacing_high["development"]["expectancy_net_r"],
            "validation_trades": spacing_high["validation"]["trades"],
            "validation_expectancy_r": spacing_high["validation"]["expectancy_net_r"],
            "validation_pf": spacing_high["validation"]["profit_factor"],
            "status": "Promettente ma post-hoc e n=6",
        },
    ]

    exit_mix = []
    for row in diagnostic["exit_path"]["gross_reason_mix_decomposition"]["detail"]:
        exit_mix.extend([
            {
                "reason": row["reason"], "period": "Sviluppo",
                "share_pct": _round(row["development_share"] * 100, 2),
                "gross_mean_r": row["development_mean"],
            },
            {
                "reason": row["reason"], "period": "Validazione",
                "share_pct": _round(row["validation_share"] * 100, 2),
                "gross_mean_r": row["validation_mean"],
            },
        ])

    stop_rows = []
    for period, label in (("development", "Sviluppo"), ("validation", "Validazione")):
        row = diagnostic["exit_path"][f"{period}_post_stop_followthrough"]
        stop_rows.append({
            "period": label,
            "stopped_trades": row["stopped_trades"],
            "later_1r_4h": row["eventual_1r_original_horizon"],
            "later_2r_4h": row["eventual_2r_original_horizon"],
            "later_2r_8h": row["eventual_2r_double_horizon"],
        })

    contract_audit = [
        {
            "finding": "La QMX non è legata all'impulso SNR",
            "evidence": "La funzione riceve solo candles, indice segnale, direzione, livello e ATR; non riceve created_i o origine impulso.",
            "impact": "Può scegliere una trendline numericamente conveniente ma semanticamente diversa dal disegno.",
            "v4_repair": "Persistire zone_id, impulse_origin_i e impulse_end_i; obbligare anchor A all'impulso della zona.",
        },
        {
            "finding": "Ricerca combinatoria della coppia migliore",
            "evidence": "Enumera ogni coppia di pivot in 96 barre e prende il punteggio minimo.",
            "impact": "Aumenta gli allineamenti casuali e rende il setup dipendente dal regime.",
            "v4_repair": "Una sola sequenza causale A→B→terzo contatto, senza best-of-many.",
        },
        {
            "finding": "La variante lasca quasi annulla l'equal spacing",
            "evidence": "spacing_tolerance=1,0 ammette un rapporto da 0 a 2; price tolerance=0,30 ATR.",
            "impact": "Più trade, ma geometria molto più ampia di quella mostrata nei disegni.",
            "v4_repair": "Separare i parametri e preregistrare intervalli strutturali, non etichette strict/loose.",
        },
        {
            "finding": "Tolleranza storica non causale rispetto alla volatilità",
            "evidence": "L'ATR della barra segnale è usato per perdonare tutte le chiusure passate contro la linea.",
            "impact": "Un ATR alto oggi può riabilitare retrospettivamente una linea già rotta.",
            "v4_repair": "Usare ATR della zona o ATR contemporaneo a ogni barra nella verifica di integrità.",
        },
    ]

    headline_rows = [
        {"period": "Sviluppo", **headline["development"]},
        {"period": "Validazione", **headline["validation"]},
    ]
    for row in headline_rows:
        row.pop("reason_counts", None)
        row.pop("bootstrap_net_mean", None)

    datasets = {
        "headline": headline_rows,
        "monthly": monthly,
        "exit_mix": exit_mix,
        "validation_variants": validation_variants,
        "factorial": factorial,
        "contract_audit": contract_audit,
        "hypotheses": hypotheses,
        "stop_followthrough": stop_rows,
    }

    sources = [
        _source(
            "deep_diag", "Diagnostica profonda Malaysian SNR V4",
            "server/data_cache/malaysian_snr_v4_deep_diagnostic_v1.json",
            description="Riconcilia sviluppo e validazione, segmenta i driver e testa il fattoriale QMX post-hoc."),
        _source("confluence_code", "Implementazione QMX corrente", "server/research_scripts/malaysian_snr_confluence.py"),
        _source("v2_code", "Motore Malaysian SNR V2", "server/research_scripts/malaysian_snr_v2.py"),
        _source("walkforward_code", "Configurazione walk-forward V3", "server/research_scripts/malaysian_snr_v3_long_walkforward.py"),
        _source("sequence_pdf", "Sequence.pdf", "docs/sources/corpus/Sequence.pdf"),
        _source("rare_snr_pdf", "My Rare SNR Course 2.pdf", "docs/sources/corpus/My Rare SNR Course 2.pdf"),
        _source("wgc_tally", "World Gold Council — Let's tally the rally", href="https://www.gold.org/download/file/19260/let%27s-tally-the-rally.pdf"),
        _source("wgc_oct", "World Gold Council — Gold Market Commentary October 2024", href="https://www.gold.org/goldhub/research/gold-market-commentary-october-2024"),
        _source("wgc_sep", "World Gold Council — Gold Market Commentary September 2024", href="https://www.gold.org/goldhub/research/gold-market-commentary-september-2024"),
    ]

    charts = [
        {
            "id": "monthly_expectancy_chart",
            "title": "Expectancy netta mensile di QMX lasca",
            "description": "QMX lasca M30→M5, R netti medi per trade nei soli periodi già aperti.",
            "type": "bar",
            "dataset": "monthly",
            "encodings": {
                "x": {"field": "month_label", "type": "nominal", "title": "Mese 2024"},
                "y": {"field": "expectancy_net_r", "type": "quantitative", "title": "Expectancy netta (R/trade)"},
                "color": {"field": "period", "type": "nominal", "title": "Fase"},
            },
            "options": {
                "orientation": "vertical", "grouping": "grouped",
                "legend": {"position": "top"}, "valueLabels": True,
                "zeroBaseline": True,
            },
            "sourceId": "deep_diag",
        },
        {
            "id": "exit_mix_chart",
            "title": "Distribuzione dei motivi di uscita",
            "description": "Distribuzione dei motivi di uscita nello sviluppo e in validazione.",
            "type": "bar",
            "dataset": "exit_mix",
            "encodings": {
                "x": {"field": "reason", "type": "nominal", "title": "Uscita"},
                "y": {"field": "share_pct", "type": "quantitative", "title": "Quota trade (%)"},
                "color": {"field": "period", "type": "nominal", "title": "Fase"},
            },
            "options": {
                "orientation": "vertical", "grouping": "grouped",
                "legend": {"position": "top"}, "valueLabels": True,
                "zeroBaseline": True,
            },
            "sourceId": "deep_diag",
        },
    ]

    tables = [
        _table("headline_table", "Sviluppo contro validazione", "Stesso setup e stessi costi.", "headline", [
            ("period", "Fase", "text"), ("trades", "Trade", "number"),
            ("win_rate", "Win rate %", "number"), ("profit_factor", "PF", "number"),
            ("expectancy_gross_r", "Exp. lorda R", "number"),
            ("expectancy_net_r", "Exp. netta R", "number"),
            ("mean_cost_drag_r", "Costo R", "number"),
            ("max_losing_streak", "Max serie loss", "number"),
        ]),
        _table("validation_variants_table", "Tutta la famiglia in validazione", "Il risultato non dipende solo dalla scelta QMX lasca.", "validation_variants", [
            ("variant", "Variante", "text"), ("trades", "Trade", "number"),
            ("win_rate", "WR %", "number"), ("profit_factor", "PF", "number"),
            ("expectancy_r", "Exp. R", "number"), ("signals", "Segnali", "number"),
            ("blocked", "Bloccati", "number"), ("verdict", "Lettura", "text"),
        ]),
        _table("factorial_table", "Fattoriale QMX 2×2×2 (solo diagnostico)", "Separa direzione, equal spacing e tolleranza prezzo; è post-hoc e non costituisce validazione.", "factorial", [
            ("line_kind", "Linea", "text"), ("spacing_tolerance", "Tol. spacing", "number"),
            ("price_tolerance_atr", "Tol. prezzo ATR", "number"),
            ("development_trades", "N sviluppo", "number"),
            ("positive_folds", "Fold +", "number"),
            ("development_expectancy_r", "Exp. sviluppo", "number"),
            ("validation_trades", "N validazione", "number"),
            ("validation_pf", "PF validazione", "number"),
            ("validation_expectancy_r", "Exp. validazione", "number"),
        ]),
        _table("contract_audit_table", "Audit del contratto visivo", "Confronto tra significato del disegno e implementazione corrente.", "contract_audit", [
            ("finding", "Problema", "text"), ("evidence", "Evidenza", "text"),
            ("impact", "Impatto", "text"), ("v4_repair", "Correzione V4", "text"),
        ], "confluence_code"),
        _table("hypotheses_table", "Filtri osservati da non promuovere ancora", "Tagli scoperti dopo aver visto la validazione; servono solo per progettare V4.", "hypotheses", [
            ("hypothesis", "Ipotesi", "text"),
            ("development_trades", "N sviluppo", "number"),
            ("development_expectancy_r", "Exp. sviluppo", "number"),
            ("validation_trades", "N validazione", "number"),
            ("validation_expectancy_r", "Exp. validazione", "number"),
            ("validation_pf", "PF validazione", "number"),
            ("status", "Stato", "text"),
        ]),
        _table("stop_table", "Cosa succede dopo uno stop", "MFE dopo lo stop entro 4h e 8h; diagnostica, non simulazione tradabile.", "stop_followthrough", [
            ("period", "Fase", "text"), ("stopped_trades", "Stop", "number"),
            ("later_1r_4h", "Poi 1R entro 4h", "number"),
            ("later_2r_4h", "Poi 2R entro 4h", "number"),
            ("later_2r_8h", "Poi 2R entro 8h", "number"),
        ]),
    ]
    for asset in charts + tables:
        asset["source"] = _widget_source(asset["dataset"], datasets[asset["dataset"]])

    blocks = [
        {"id": "title", "type": "markdown", "body": "# Malaysian SNR V4: diagnosi profonda della QMX su Gold"},
        {
            "id": "executive_summary", "type": "markdown", "sourceId": "deep_diag",
            "body": "## Executive Summary\n\n- **Il problema principale non è il numero di trade:** QMX lasca ha 55 segnali e 52 aperture nello sviluppo; solo 3 sono bloccati. In validazione 17 segnali producono 17 trade.\n- **Il fallimento è nel segnale lordo, non nei costi:** l'expectancy passa da +0,408R lordi a -0,199R, mentre il costo medio cambia di appena +0,0007R.\n- **La causa tecnica più importante è una discordanza col disegno:** il codice non vincola la trendline all'impulso che ha creato la zona. Cerca invece la migliore coppia tra tutti i pivot delle ultime 96 barre.\n- **Il risultato di sviluppo è fragile:** gennaio e agosto spiegano l'80,8% di tutti gli R dei mesi positivi; senza quei due mesi l'expectancy di sviluppo è -0,068R.\n- **La V4 deve ricostruire il setup come sequenza causale impulso→correzione→terzo contatto.** Nessuna variante attuale va abilitata live e il rischio 5% resta escluso.",
        },
        {"id": "headline_block", "type": "table", "tableId": "headline_table"},
        {
            "id": "gross_not_costs", "type": "markdown", "sourceId": "deep_diag",
            "body": "## Il broker non spiega il collasso\n\nTra sviluppo e validazione l'expectancy netta peggiora di -0,608R. Quasi tutto il movimento è già presente prima dei costi: -0,607R lordi, contro appena +0,0007R di maggiore drag. Il bootstrap della differenza va da -1,273R a +0,111R e il permutation test produce p=0,0957: il segnale di cambio regime è forte ma il campione di 17 trade resta troppo piccolo per una conclusione statistica definitiva.\n\n**Decisione:** non ottimizzare spread, leva o sizing prima di correggere la semantica del setup.",
        },
        {"id": "monthly_chart_block", "type": "chart", "chartId": "monthly_expectancy_chart"},
        {
            "id": "monthly_narrative", "type": "markdown", "sourceId": "deep_diag",
            "body": "## L'edge osservato è a raffiche\n\nLo sviluppo totalizza +13,06R, ma gennaio (+10,16R) e agosto (+5,62R) dominano i mesi positivi. Eliminandoli, la media scende a -0,068R per trade. In validazione agosto resta positivo, settembre è quasi piatto lordo ma negativo netto e ottobre registra 6 perdite su 6. Questa concentrazione rende plausibile una dipendenza dal regime, non una regola universale.",
        },
        {"id": "exit_chart_block", "type": "chart", "chartId": "exit_mix_chart"},
        {
            "id": "exit_narrative", "type": "markdown", "sourceId": "deep_diag",
            "body": "## Le entrate falliscono prima del timeout\n\nLa quota di stop sale dal 36,5% al 64,7%. La decomposizione lorda attribuisce -0,508R, circa l'84% del deterioramento totale, al cambiamento del mix delle uscite; soltanto -0,098R deriva dalla resa media interna alle stesse categorie. Il problema non è principalmente un take profit troppo ambizioso: molte più entrate diventano stop pieni.",
        },
        {
            "id": "contract", "type": "markdown", "sourceId": "confluence_code",
            "body": "## Il codice non rappresenta ancora la ‘linea sull'impulso’\n\nI disegni Sequence e Malaysian SNR descrivono una costruzione ordinata. L'implementazione corrente riceve il livello QML, ma non l'indice di creazione della zona né l'origine dell'impulso. Dentro una finestra di 96 barre identifica pivot locali con raggio 1, prova tutte le coppie, accetta anche entrambe le famiglie di linea nella variante lasca e sceglie il punteggio numerico migliore. È quindi possibile ottenere una confluenza geometricamente vicina al livello ma appartenente a un'altra struttura.\n\nQuesta è la spiegazione più coerente sia con i pochi QMX sia con la scarsa generalizzazione: stiamo testando ‘QML + una trendline conveniente’, non ancora la regola visuale letterale.",
        },
        {"id": "contract_table_block", "type": "table", "tableId": "contract_audit_table"},
        {"id": "variants_block", "type": "table", "tableId": "validation_variants_table"},
        {
            "id": "variants_narrative", "type": "markdown", "sourceId": "deep_diag",
            "body": "## Non basta scegliere un'altra variante esistente\n\nQML base, Marriage stretta/lasca e QMX lasca sono tutte negative nella validazione. QMX stretta appare positiva, ma su soli 2 trade non è valutabile. Il fallimento è quindi di famiglia e non un semplice errore nella selezione del candidato.",
        },
        {"id": "factorial_block", "type": "table", "tableId": "factorial_table"},
        {
            "id": "factorial_narrative", "type": "markdown", "sourceId": "deep_diag",
            "body": "## ‘Stretta’ e ‘lasca’ confondevano tre decisioni\n\nIl test originario cambiava insieme tipo di linea, tolleranza dello spacing e tolleranza prezzo. Il fattoriale separato mostra che 0,15 ATR riduce drasticamente il campione, mentre 0,30 ATR genera più segnali ma nessuna cella con un campione di validazione significativo diventa profittevole. Restringere o allargare la stessa ricerca di pivot non ripara il contratto.",
        },
        {"id": "hypotheses_block", "type": "table", "tableId": "hypotheses_table"},
        {
            "id": "regime_context", "type": "markdown", "sourceId": "wgc_tally",
            "body": "## Sessione e volatilità sono contesto, non la cura\n\nLa fascia Europa 11–14 UTC è negativa sia nello sviluppo (-0,451R) sia in validazione (-1,11R), ma rimuoverla lascia comunque la validazione sotto zero. ATR intermedio e spacing alto sono gli unici tagli individuali positivi in entrambe le fasi, ciascuno però con appena 6 trade di validazione e scoperto post-hoc. Il World Gold Council ha inoltre osservato che nell'ottobre 2024 gran parte del rendimento dell'oro si è concentrata nelle ore asiatiche mentre la volatilità si è manifestata soprattutto in Europa/USA: è un motivo per modellare il regime, non per promuovere un filtro già adattato ai dati.",
        },
        {"id": "stop_block", "type": "table", "tableId": "stop_table"},
        {
            "id": "stop_narrative", "type": "markdown", "sourceId": "deep_diag",
            "body": "## Allargare lo stop non basta\n\nDegli 11 stop in validazione, 4 raggiungono successivamente 1R e 3 raggiungono 2R entro l'orizzonte originale di 4 ore; gli altri 8 non arrivano al target. Un break-even idealizzato dopo 1R migliorerebbe l'expectancy solo da -0,356R a -0,298R. Vale la pena testare una singola re-entry strutturale, ma non aumentare lo stop in modo indiscriminato.",
        },
        {
            "id": "v4_spec", "type": "markdown", "sourceId": "confluence_code",
            "body": "## Specifica proposta per Malaysian SNR V4\n\n1. **Identità causale della zona:** salvare `zone_id`, `impulse_origin_i`, `impulse_end_i`, tipo e direzione dell'impulso. Un flip deve creare una nuova identità, non ereditare liberamente la geometria precedente.\n2. **Anchor A obbligatoria:** deve appartenere all'impulso che crea o ribalta quella specifica SNR; nessuna ricerca su pivot antecedenti scollegati.\n3. **Anchor B ordinata:** primo pullback strutturale compatibile dopo l'impulso, confermato causalmente. Il segnale è il terzo contatto/intersezione con QML, non il minimo score fra molte coppie.\n4. **Integrità della linea causale:** verificare ogni barra con l'ATR contemporaneo oppure con l'ATR congelato alla creazione della zona.\n5. **Parametri separati:** tipo linea, spacing e tolleranza prezzo diventano assi indipendenti; niente più pacchetti ‘strict/loose’ confondenti.\n6. **Tre candidati preregistrati al massimo:** ImpulseBound-QMX letterale; la stessa con spacing minimo derivato solo dallo sviluppo; la stessa con regime ATR intermedio. Non combinarli finché un secondo campione non conferma i singoli effetti.\n7. **Uscita come esperimento separato:** una sola re-entry se la struttura resta valida; nessun allargamento automatico dello stop.\n8. **Protocollo:** sviluppo walk-forward, validation già aperta usata soltanto come diagnostica, poi nuovo anno completamente fresco. L'intervallo finale 0,82–1,00 resta sigillato finché il codice V4 e i gate non sono congelati.",
        },
        {
            "id": "decision", "type": "markdown", "sourceId": "deep_diag",
            "body": "## Decisione\n\n**Non boccio Malaysian SNR come idea. Boccio la rappresentazione corrente come test fedele della strategia visuale.** La prossima modifica utile è semantica: costruire ImpulseBound-QMX e poi rieseguire lo stesso protocollo senza leggere il final. Ottimizzare il rischio al 5%, la leva o il numero di trade prima di questa correzione renderebbe soltanto più veloce una versione non ancora validata.",
        },
        {
            "id": "caveats", "type": "markdown", "sourceId": "deep_diag",
            "body": "## Limiti\n\n- La validazione contiene 17 trade: gli intervalli di confidenza sono ampi.\n- Fattoriale, segmentazioni, filtri di sessione e stop follow-through sono analisi post-hoc; non sono una nuova validazione.\n- Il follow-through dopo stop usa barre M5 e non ricostruisce l'ordine intrabar.\n- I dati sono Dukascopy BID/ASK con costi modellati; un candidato finale richiederà tick e contratto del broker reale.\n- Il final 0,82–1,00 non è stato letto né eseguito.",
        },
    ]

    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    artifact = {
        "surface": "report",
        "manifest": {
            "version": 1,
            "surface": "report",
            "title": "Malaysian SNR V4: diagnosi profonda della QMX su Gold",
            "description": "Audit quantitativo e semantico del fallimento M30→M5, con specifica causale ImpulseBound-QMX.",
            "generatedAt": now,
            "sources": sources,
            "charts": charts,
            "tables": tables,
            "blocks": blocks,
        },
        "snapshot": {
            "version": 1,
            "status": "ready",
            "generatedAt": now,
            "datasets": datasets,
        },
    }
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT.write_text(json.dumps(artifact, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({
        "output": str(OUTPUT.relative_to(ROOT)),
        "final_read_or_run": diagnostic["observed_windows_only"]["final_read_or_run"],
        "datasets": {key: len(value) for key, value in artifact["snapshot"]["datasets"].items()},
    }, indent=2))


if __name__ == "__main__":
    main()
