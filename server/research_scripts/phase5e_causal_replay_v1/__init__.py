"""NEXUS Phase 5E - Causal Shadow Replay & Decision Quality Validation.

Offline, read-only, observational. Replays phase5d_shadow_engine_v1 over a
real, already-documented local historical dataset (MARKET_STATE_V1_XAUUSD_H4,
DISCOVERY_REUSE, 2019-02-03..2022-02-03 - NOT the sealed H006 holdout).

No MT5, no broker, no account, no order-sending capability, no command
queue. No modification of Phase 5A-5D artifacts. See
docs/PHASE5E_CAUSAL_SHADOW_REPLAY.md for the full report.
"""
