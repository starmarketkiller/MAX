"""Fattibilita' di sizing per un contratto broker esplicito.

Non contiene una presunta specifica universale di XAUUSD: ogni broker puo'
usare contract size, tick value, volume minimo e leva differenti.
"""
from dataclasses import asdict, dataclass
import math
import statistics


@dataclass(frozen=True)
class BrokerSpec:
    name: str
    symbol: str
    tick_size: float
    tick_value_per_lot: float
    contract_size: float
    volume_min: float
    volume_step: float
    leverage: float
    quote_to_account_fx: float = 1.0

    def to_dict(self):
        return asdict(self)


# Profilo di ricerca, da sostituire con SymbolInfoDouble del broker scelto.
XAUUSD_RESEARCH_001 = BrokerSpec(
    name="XAUUSD research 0.01 lot / leverage 1:100",
    symbol="XAUUSD",
    tick_size=0.01,
    tick_value_per_lot=1.0,
    contract_size=100.0,
    volume_min=0.01,
    volume_step=0.01,
    leverage=100.0,
)


# Profilo retail europeo verificabile per il margine (5% = leva effettiva
# 1:20 sul Gold) e conservativo sul volume MT5 (0.01). Non e' una specifica
# universale: nome simbolo, tick value e volume vanno sempre riletti dal
# terminale del broker scelto prima di qualsiasi test operativo.
XAUUSD_EU_RETAIL_001 = BrokerSpec(
    name="XAUUSD EU retail research 0.01 lot / leverage 1:20",
    symbol="XAUUSD",
    tick_size=0.01,
    tick_value_per_lot=1.0,
    contract_size=100.0,
    volume_min=0.01,
    volume_step=0.01,
    leverage=20.0,
)


# Scenario condizionale per cercare il contratto minimo necessario a un
# account da EUR 200. Non identifica un broker europeo gia' verificato.
XAUUSD_EU_HYPOTHETICAL_0001 = BrokerSpec(
    name="XAUUSD EU hypothetical 0.001 lot / leverage 1:20",
    symbol="XAUUSD",
    tick_size=0.01,
    tick_value_per_lot=1.0,
    contract_size=100.0,
    volume_min=0.001,
    volume_step=0.001,
    leverage=20.0,
)


# Scenario richiesto dall'utente. La leva 1:500 e' solo un input di ricerca:
# non implica che sia disponibile a un cliente retail italiano e non modifica
# il rischio economico allo stop.
XAUUSD_HIGH_LEVERAGE_001 = BrokerSpec(
    name="XAUUSD high-leverage research 0.01 lot / leverage 1:500",
    symbol="XAUUSD",
    tick_size=0.01,
    tick_value_per_lot=1.0,
    contract_size=100.0,
    volume_min=0.01,
    volume_step=0.01,
    leverage=500.0,
)


EURUSD_EU_RETAIL_001 = BrokerSpec(
    name="EURUSD EU retail research 0.01 lot / leverage 1:30",
    symbol="EURUSD",
    tick_size=0.00001,
    tick_value_per_lot=1.0,
    contract_size=100000.0,
    volume_min=0.01,
    volume_step=0.01,
    leverage=30.0,
)


def _floor_to_step(value, step):
    return math.floor((value + 1e-12) / step) * step


def size_leg(entry, risk_dist, risk_money, equity, spec):
    if min(entry, risk_dist, risk_money, equity) <= 0:
        return {"executable": False, "reason": "input non positivo"}
    ticks_at_stop = risk_dist / spec.tick_size
    risk_per_lot = ticks_at_stop * spec.tick_value_per_lot * spec.quote_to_account_fx
    desired_lots = risk_money / risk_per_lot if risk_per_lot > 0 else 0.0
    lots = _floor_to_step(desired_lots, spec.volume_step)
    if lots < spec.volume_min:
        min_lot_risk = risk_per_lot * spec.volume_min
        return {
            "executable": False,
            "reason": "lotto richiesto sotto il minimo",
            "desired_lots": round(desired_lots, 6),
            "min_lot_risk_money": round(min_lot_risk, 4),
            "min_lot_risk_pct": round(min_lot_risk / equity * 100.0, 4),
        }
    lots = round(lots, 8)
    actual_risk = lots * risk_per_lot
    margin = (entry * spec.contract_size * lots / spec.leverage) * spec.quote_to_account_fx
    if margin > equity:
        return {
            "executable": False, "reason": "margine insufficiente",
            "lots": lots, "required_margin": round(margin, 4),
        }
    return {
        "executable": True, "reason": "eseguibile",
        "desired_lots": round(desired_lots, 6), "lots": lots,
        "actual_risk_money": round(actual_risk, 4),
        "actual_risk_pct": round(actual_risk / equity * 100.0, 4),
        "required_margin": round(margin, 4),
    }


def evaluate_trades(trades, spec):
    legs = []
    for trade in trades:
        for leg in trade.get("leg_risks", []):
            legs.append(size_leg(
                entry=leg["entry"], risk_dist=leg["risk_dist"],
                risk_money=leg["risk_money"], equity=leg["equity"], spec=spec,
            ))
    executable = sum(1 for leg in legs if leg["executable"])
    reasons = {}
    for leg in legs:
        if not leg["executable"]:
            reasons[leg["reason"]] = reasons.get(leg["reason"], 0) + 1
    min_lot_risks = [leg["min_lot_risk_pct"] for leg in legs
                     if "min_lot_risk_pct" in leg]
    required_capitals = [leg["min_lot_risk_money"] / 0.005 for leg in legs
                         if "min_lot_risk_money" in leg]
    return {
        "legs_checked": len(legs),
        "executable_legs": executable,
        "executable_pct": round(executable / len(legs) * 100.0, 1) if legs else 0.0,
        "rejection_reasons": reasons,
        "median_min_lot_risk_pct": (round(statistics.median(min_lot_risks), 3)
                                    if min_lot_risks else None),
        "max_min_lot_risk_pct": round(max(min_lot_risks), 3) if min_lot_risks else None,
        "median_capital_for_0_5pct": (round(statistics.median(required_capitals), 2)
                                     if required_capitals else None),
        "capital_for_all_legs_at_0_5pct": (round(max(required_capitals), 2)
                                           if required_capitals else None),
    }


def replay_trades(trades, spec, start_equity=200.0,
                  round_up_below_min=False, max_trade_risk_pct=None):
    """Ricalcola la sequenza con volume step/minimo e margine reali.

    Il backtest deve aver salvato ``r_net`` per ogni gamba. Se il volume
    desiderato e' sotto il minimo, la gamba viene saltata oppure arrotondata
    al minimo. In quest'ultimo caso ``max_trade_risk_pct`` limita il rischio
    aggregato di tutte le gambe dello stesso trade.
    """
    equity = peak = float(start_equity)
    max_dd = 0.0
    pnls = []
    returns = []
    executed_trades = executed_legs = skipped_legs = forced_min_legs = 0
    margin_rejected_legs = risk_cap_rejected_legs = 0
    trade_risks_pct = []

    for trade in trades:
        trade_equity = equity
        trade_pnl = trade_risk = trade_margin = 0.0
        used_legs = 0
        for leg in trade.get("leg_risks", []):
            if "r_net" not in leg:
                raise ValueError("r_net mancante: rigenerare il backtest")
            original_equity = leg.get("equity", 0.0)
            if original_equity <= 0:
                skipped_legs += 1
                continue
            target_fraction = leg["risk_money"] / original_equity
            target_money = trade_equity * target_fraction
            sized = size_leg(
                entry=leg["entry"], risk_dist=leg["risk_dist"],
                risk_money=target_money, equity=trade_equity, spec=spec)

            forced = False
            if sized["executable"]:
                actual_risk = sized["actual_risk_money"]
                margin = sized["required_margin"]
            elif (round_up_below_min and
                  sized.get("reason") == "lotto richiesto sotto il minimo"):
                ticks_at_stop = leg["risk_dist"] / spec.tick_size
                risk_per_lot = ticks_at_stop * spec.tick_value_per_lot * spec.quote_to_account_fx
                actual_risk = risk_per_lot * spec.volume_min
                margin = (leg["entry"] * spec.contract_size * spec.volume_min /
                          spec.leverage) * spec.quote_to_account_fx
                forced = True
            else:
                skipped_legs += 1
                continue

            if trade_margin + margin > trade_equity:
                skipped_legs += 1
                margin_rejected_legs += 1
                continue
            if (max_trade_risk_pct is not None and
                    (trade_risk + actual_risk) / trade_equity * 100.0 >
                    max_trade_risk_pct + 1e-12):
                skipped_legs += 1
                risk_cap_rejected_legs += 1
                continue

            trade_risk += actual_risk
            trade_margin += margin
            trade_pnl += actual_risk * leg["r_net"]
            used_legs += 1
            executed_legs += 1
            forced_min_legs += int(forced)

        if not used_legs:
            continue
        executed_trades += 1
        pnl = round(trade_pnl, 2)
        pnls.append(pnl)
        returns.append(pnl / trade_equity if trade_equity else -1.0)
        trade_risks_pct.append(trade_risk / trade_equity * 100.0)
        equity = max(0.0, equity + pnl)
        peak = max(peak, equity)
        max_dd = max(max_dd, (peak - equity) / peak * 100.0 if peak else 100.0)

    wins = [pnl for pnl in pnls if pnl > 0]
    losses = [pnl for pnl in pnls if pnl < 0]
    gross_profit = sum(wins)
    gross_loss = abs(sum(losses))
    profit_factor = (gross_profit / gross_loss if gross_loss > 0
                     else None if gross_profit == 0 else 999.0)
    return {
        "spec": spec.to_dict(),
        "start_equity": round(start_equity, 2),
        "final_equity": round(equity, 2),
        "return_pct": round((equity / start_equity - 1.0) * 100.0, 2),
        "max_dd_pct": round(max_dd, 2),
        "profit_factor": round(profit_factor, 2) if profit_factor is not None else None,
        "executed_trades": executed_trades,
        "executed_legs": executed_legs,
        "skipped_legs": skipped_legs,
        "forced_min_legs": forced_min_legs,
        "margin_rejected_legs": margin_rejected_legs,
        "risk_cap_rejected_legs": risk_cap_rejected_legs,
        "median_trade_risk_pct": (round(statistics.median(trade_risks_pct), 3)
                                  if trade_risks_pct else None),
        "max_trade_risk_pct": (round(max(trade_risks_pct), 3)
                               if trade_risks_pct else None),
        "trade_returns": returns,
    }
