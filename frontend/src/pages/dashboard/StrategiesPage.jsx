import { useState, useMemo } from "react";
import { Layers, Cpu, Lock, Filter, Sparkles } from "lucide-react";
import {
  Card, cls, STRAT_LIST, STRAT_FAMILIES, STRAT_FAMILY_COLOR,
  STRAT_EVIDENCE, EVIDENCE_COLOR, EVIDENCE_HINT,
} from "@/pages/dashboard/shared";
import { useStrategyHub } from "@/lib/strategyHub";
import DataProvenanceBadge from "@/components/DataProvenanceBadge";

// Fase A / MM-08: la voce era "CISD", che e' un ALIAS. Le chiavi di STRAT_LIST
// sono id canonici, quindi il confronto non riusciva mai e il badge non
// compariva per quella strategia. Id canonico, alias conservato accanto.
const READY_FOR_BACKTEST = new Set([
  "THREE_BAR_DELIVERY_BREAK", "CISD",
  "AMD_CONT", "JUDAS_SWING", "LDN_REVERSAL", "NY_REVERSAL",
  "WEEKLY_EXP", "PO3", "LIQ_VOID", "DISP_REBAL",
]);

export default function StrategiesPage({ settings, onSave, status }) {
  const { open: openStrategy } = useStrategyHub();
  // AUD0-FE-STRAT-003: quando `settings.strategies` mancava (dati parziali,
  // errore di rete) la pagina costruiva una mappa con TUTTE le strategie
  // abilitate. Un salvataggio in quel momento le avrebbe attivate davvero.
  // Ora l'assenza di configurazione autoritativa blocca il salvataggio.
  const authoritative = settings?.strategies && typeof settings.strategies === "object"
    ? settings.strategies
    : null;
  const settingsUnavailable = authoritative === null;
  const enabled = authoritative || Object.fromEntries(STRAT_LIST.map(([k]) => [k, false]));
  const [local, setLocal] = useState(enabled);
  const [familyFilter, setFamilyFilter] = useState("ALL");
  // AUD0-FE-STRAT-004: il conteggio "live" veniva dallo stato locale non
  // salvato. Si distingue esplicitamente la bozza dallo stato applicato.
  const [dirty, setDirty] = useState(false);

  const toggle = (k) => { setDirty(true); setLocal((s) => ({ ...s, [k]: !s[k] })); };
  const blocked = status?.newsBlock;
  const activeCount = Object.values(local).filter(Boolean).length;
  const total = STRAT_LIST.length;

  const familyCounts = useMemo(() => {
    const m = {};
    STRAT_LIST.forEach(([, , fam]) => { m[fam] = (m[fam] || 0) + 1; });
    return m;
  }, []);

  const evidenceCounts = useMemo(() => {
    const m = {};
    STRAT_LIST.forEach(([k]) => {
      const st = STRAT_EVIDENCE[k]?.status;
      if (st) m[st] = (m[st] || 0) + 1;
    });
    return m;
  }, []);

  const collisionCount = useMemo(() => (
    STRAT_LIST.filter(([k]) => STRAT_EVIDENCE[k]?.hasCollision).length
  ), []);

  const filtered = useMemo(() => (
    familyFilter === "ALL" ? STRAT_LIST : STRAT_LIST.filter(([, , fam]) => fam === familyFilter)
  ), [familyFilter]);

  const toggleFamily = (famId, turnOn) => {
    const next = { ...local };
    STRAT_LIST.forEach(([k, , fam]) => {
      if (fam === famId) next[k] = turnOn;
    });
    setDirty(true);
    setLocal(next);
  };

  // AUD0-FE-STRAT-002: il salvataggio non elencava le strategie effettivamente
  // modificate rispetto allo stato salvato.
  const changes = useMemo(() => (
    STRAT_LIST
      .map(([k]) => k)
      .filter((k) => Boolean(local[k]) !== Boolean(enabled[k]))
      .map((k) => ({ id: k, from: Boolean(enabled[k]), to: Boolean(local[k]) }))
  ), [local, enabled]);

  const handleSave = () => {
    if (settingsUnavailable) return;
    if (changes.length === 0) return;
    const turningOn = changes.filter((c) => c.to).map((c) => c.id);
    const turningOff = changes.filter((c) => !c.to).map((c) => c.id);
    const lines = [
      `Confermi ${changes.length} modifica/e alla configurazione strategie?`,
      turningOn.length ? `ATTIVA (${turningOn.length}): ${turningOn.join(", ")}` : "",
      turningOff.length ? `DISATTIVA (${turningOff.length}): ${turningOff.join(", ")}` : "",
      "Le modifiche raggiungono l'EA al prossimo poll delle impostazioni.",
    ].filter(Boolean);
    // eslint-disable-next-line no-alert
    if (!window.confirm(lines.join("\n\n"))) return;
    onSave({ strategies: local });
    setDirty(false);
  };

  return (
    <div className="space-y-6 fade-in">
      <Card className="p-6 lg:p-8 flex flex-col md:flex-row md:items-end md:justify-between gap-4">
        <div>
          <div className="eyebrow flex items-center gap-1.5">
            <Layers className="h-3.5 w-3.5" /> Strategies <DataProvenanceBadge source={settingsUnavailable ? "UNAVAILABLE" : status?.online ? "LIVE" : "CACHED"} />
          </div>
          <h2 className="text-2xl font-semibold tracking-tight mt-1">
            <span className="font-normal text-muted-foreground">{total} engines · </span>
            {activeCount}{" "}
            <span className="font-normal text-muted-foreground">
              {dirty ? "in bozza (non salvate)" : "salvate"}
            </span>
          </h2>
          {dirty && (
            <p className="text-xs text-amber-600 dark:text-amber-400 mt-1">
              Stato locale non ancora applicato: l'EA continua a usare la
              configurazione salvata finché non premi «Save changes».
            </p>
          )}
          <p className="text-sm text-muted-foreground mt-1.5">
            Trend {familyCounts.TREND} · Reversal {familyCounts.REVERSAL} · SMC/ICT {familyCounts.SMC} ·{" "}
            <span className="text-emerald-600 dark:text-emerald-400 font-medium">
              Institutional {familyCounts.INSTITUTIONAL} <Sparkles className="inline h-3 w-3" />
            </span>
          </p>
          {/* Fase A / MM-06: quante di queste hanno davvero una misura. */}
          <p data-testid="evidence-summary" className="text-xs text-muted-foreground mt-1">
            Evidenza:{" "}
            <span className="text-emerald-600 dark:text-emerald-400 font-medium">
              {evidenceCounts.MEASURED || 0} misurate
            </span>{" · "}
            <span className="text-amber-600 dark:text-amber-400 font-medium">
              {evidenceCounts.SURROGATE || 0} surrogate
            </span>{" · "}
            {evidenceCounts.UNKNOWN || 0} mai misurate
            {collisionCount > 0 && (
              <> · <span className="text-amber-600 dark:text-amber-400">
                {collisionCount} con implementazione di ricerca condivisa
              </span></>
            )}
          </p>
        </div>
        <button
          data-testid="save-strategies-button"
          onClick={handleSave}
          disabled={settingsUnavailable || changes.length === 0}
          className="h-11 px-6 rounded-lg bg-sky-600 hover:bg-sky-700 dark:bg-sky-500 dark:hover:bg-sky-400 text-white text-sm font-semibold shadow-sm transition-colors disabled:opacity-40 disabled:cursor-not-allowed"
        >
          {changes.length > 0 ? `Save ${changes.length} change(s)` : "Save changes"}
        </button>
      </Card>

      {settingsUnavailable && (
        <div className="rounded-xl bg-rose-500/10 text-rose-700 dark:text-rose-400 border border-rose-500/30 px-4 py-2.5 text-sm flex items-center gap-2">
          <Lock className="h-4 w-4" />
          Configurazione strategie non disponibile dal backend: il salvataggio è
          bloccato per non riscrivere lo stato con valori non autoritativi.
        </div>
      )}

      {blocked && (
        <div className="rounded-xl bg-rose-500/10 text-rose-700 dark:text-rose-400 border border-rose-500/30 px-4 py-2.5 text-sm flex items-center gap-2">
          <Lock className="h-4 w-4" /> News filter is currently blocking all entries.
        </div>
      )}

      {/* Family filter chips + bulk on/off */}
      <Card className="p-4 lg:p-5">
        <div className="flex items-center gap-2 flex-wrap">
          <span className="inline-flex items-center gap-1 text-[11px] text-muted-foreground mr-1">
            <Filter className="h-3 w-3" /> Family:
          </span>
          <button
            onClick={() => setFamilyFilter("ALL")}
            data-testid="strat-family-chip-ALL"
            className={cls(
              "px-2.5 py-1 rounded-full text-[11px] font-medium border transition-colors",
              familyFilter === "ALL"
                ? "border-sky-500 bg-sky-500/10 text-sky-700 dark:text-sky-400"
                : "border-border text-muted-foreground hover:bg-secondary/60"
            )}
          >
            All ({total})
          </button>
          {STRAT_FAMILIES.map((f) => (
            <button
              key={f.id}
              onClick={() => setFamilyFilter(f.id)}
              data-testid={`strat-family-chip-${f.id}`}
              className={cls(
                "px-2.5 py-1 rounded-full text-[11px] font-medium border transition-colors",
                familyFilter === f.id
                  ? "border-sky-500 bg-sky-500/10 text-sky-700 dark:text-sky-400"
                  : "border-border text-muted-foreground hover:bg-secondary/60"
              )}
            >
              {f.label} ({familyCounts[f.id] || 0})
            </button>
          ))}
          {familyFilter !== "ALL" && (
            <div className="ml-auto flex items-center gap-2">
              <button
                onClick={() => toggleFamily(familyFilter, true)}
                data-testid="bulk-enable-family"
                className="px-2.5 py-1 rounded-md text-[10px] font-semibold border border-emerald-500/30 text-emerald-700 dark:text-emerald-400 hover:bg-emerald-500/10"
              >
                Enable all
              </button>
              <button
                onClick={() => toggleFamily(familyFilter, false)}
                data-testid="bulk-disable-family"
                className="px-2.5 py-1 rounded-md text-[10px] font-semibold border border-rose-500/30 text-rose-700 dark:text-rose-400 hover:bg-rose-500/10"
              >
                Disable all
              </button>
            </div>
          )}
        </div>
      </Card>

      <div className="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-3 gap-4">
        {filtered.map(([key, label, family]) => {
          const on = !!local[key];
          const isRFB = READY_FOR_BACKTEST.has(key);
          const ev = STRAT_EVIDENCE[key];
          return (
            <Card
              key={key}
              testId={`strategy-card-${key.toLowerCase()}`}
              className={cls("p-5 flex items-center justify-between transition-colors", on && "border-sky-500/30")}
            >
              <div className="flex items-center gap-3 min-w-0">
                <div className={cls(
                  "h-10 w-10 rounded-lg flex items-center justify-center flex-shrink-0",
                  on ? "bg-sky-500/10 text-sky-600 dark:text-sky-400" : "bg-secondary text-muted-foreground"
                )}>
                  <Cpu className="h-4 w-4" />
                </div>
                <div className="min-w-0">
                  <div className="flex items-center gap-1.5">
                    <button onClick={() => openStrategy(key)}
                      data-testid={`strategy-open-${key.toLowerCase()}`}
                      className="font-semibold text-sm leading-tight truncate text-left hover:text-primary hover:underline transition-colors">
                      {label}
                    </button>
                    {isRFB && (
                      <span className="inline-flex items-center gap-0.5 text-[9px] font-bold text-sky-600" title="Ready for backtest">
                        <Sparkles className="h-2.5 w-2.5" /> RFB
                      </span>
                    )}
                  </div>
                  <div className="text-[10px] uppercase tracking-[0.1em] text-muted-foreground mt-1 font-mono flex items-center gap-1.5 flex-wrap">
                    {key}
                    <span className={cls(
                      "px-1 py-0.5 rounded text-[8px] font-bold border tabular-nums",
                      STRAT_FAMILY_COLOR[family]
                    )}>{family}</span>
                    {/* Fase A / MM-09: misurata, surrogata o mai misurata.
                        Senza questo, scegliere dalla dashboard significa
                        scegliere senza sapere se esiste evidenza. */}
                    {ev && (
                      <span
                        data-testid={`strategy-evidence-${key.toLowerCase()}`}
                        title={[
                          EVIDENCE_HINT[ev.status],
                          ev.sourceRound ? `Round: ${ev.sourceRound}` : null,
                        ].filter(Boolean).join(" ")}
                        className={cls(
                          "px-1 py-0.5 rounded text-[8px] font-bold border",
                          EVIDENCE_COLOR[ev.status]
                        )}
                      >{ev.label}</span>
                    )}
                    {ev?.hasCollision && (
                      <span
                        data-testid={`strategy-collision-${key.toLowerCase()}`}
                        title={`Condivide l'implementazione di ricerca con ${ev.collisionPartners.join(", ")}: il gruppo vale UN generatore di segnali finche' la collisione non e' risolta.`}
                        className="px-1 py-0.5 rounded text-[8px] font-bold border bg-amber-500/15 text-amber-700 dark:text-amber-400 border-amber-500/30"
                      >= {ev.collisionPartners.join("/")}</span>
                    )}
                  </div>
                </div>
              </div>
              <button
                role="switch"
                aria-checked={on}
                onClick={() => toggle(key)}
                data-testid={`strategy-toggle-${key.toLowerCase()}`}
                className={cls(
                  "relative h-6 w-11 rounded-full transition-colors flex-shrink-0 ml-3",
                  on ? "bg-sky-600 dark:bg-sky-500" : "bg-secondary border border-border"
                )}
              >
                <span className={cls(
                  "absolute top-0.5 h-5 w-5 rounded-full bg-white shadow transition-transform",
                  on ? "translate-x-5" : "translate-x-0.5"
                )} />
              </button>
            </Card>
          );
        })}
      </div>
    </div>
  );
}
