"""NEXUS Minimum Autonomy 01 — minimum autonomous development loop, local collaborative workforce, Jarvis mobile.

Reuses: orchestrator_v1.core.task_queue (missions), ollama_worker (local inference + Resource Governor),
jarvis_v1.autoprog_sandbox (AppContainer confinement, qualified before every execution session),
the local inference gateway (chat). Nothing here calls a paid or remote API.
"""
