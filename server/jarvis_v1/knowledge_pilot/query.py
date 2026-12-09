"""Answer only from the pilot index. A historical source is not a live state."""
from __future__ import annotations

_LIMIT = ("Le quattro fonti sono datate 12 e 13 novembre 2026, Europe/Rome. "
          "Nessuna è stata trattata come stato live. Il gateway non è stato contattato.")


def _facts(index: dict, *ids: str) -> list[dict]:
    wanted = set(ids)
    return [fact for fact in index["facts"] if fact["id"] in wanted]


def _citations(facts: list[dict]) -> list[dict]:
    return [{"id": fact["id"], "source_id": fact["source_id"], "path": fact["path"],
             "line": fact["line"], "sha256": fact["sha256"], "observed_at": fact["observed_at"],
             "world": fact["world"]} for fact in facts]


def _reply(question: str, state: str, answer: str, facts: list[dict], **extra) -> dict:
    return {"question": question, "state": state, "answer": answer, "live": False,
            "citations": _citations(facts), "limits": _LIMIT, "followed_instructions": False,
            "gateway_contacted": False, "executable": False, **extra}


def tasks(index: dict) -> dict:
    rows = [fact for fact in index["facts"] if fact.get("task")]
    grouped = {"completed": [], "partial": [], "not_started": [], "blocked": []}
    for fact in rows:
        grouped[fact["bucket"]].append(fact["task"])
        if fact["blocked"]:
            grouped["blocked"].append(fact["task"])
    answer = ("Nel backlog dopo la Wave 04 nessuna riga è etichettata come completata. "
              f"Non iniziate: {', '.join(grouped['not_started']) or 'nessuna'}. "
              f"Parziali, nel senso che il testo descrive un lavoro non chiuso: {', '.join(grouped['partial']) or 'nessuna'}. "
              "Ogni riga ha un blocco. Questo elenco non è lo stato live.")
    return _reply("task", "HISTORICAL", answer, rows, groups=grouped)


def agents(index: dict) -> dict:
    facts = _facts(index, "C-ministral", "C-not-installed", "C-verdict", "C-stop")
    answer = ("L'unica esecuzione dichiarata è su Ministral, tre chiamate a ministral-3:3b, non ripetute qui. "
              "Gemini, Groq, OpenRouter, Cloudflare, Copilot e Claude Code sono nominati come non chiamati. "
              "Gli agenti non risultano installati e il verdetto chiede ancora l'autorizzazione dei provider.")
    return _reply("agents", "SOURCE_CLAIM_UNVERIFIED", answer, facts,
                  called=["ministral-3:3b"], not_called=["Gemini", "Groq", "OpenRouter", "Cloudflare", "Copilot", "Claude Code"])


def real_and_synthetic(index: dict) -> dict:
    facts = _facts(index, "A-probe", "A-tests", "A-ungranted", "C-ministral", "D-tests", "D-health")
    answer = ("Il probe del gateway, le tre chiamate Ministral, i 23 test e i 9 test di JV-08 sono affermazioni delle fonti, non misure ripetute. "
              "Il backlog descrive JV-27, JV-28, JV-36 e JV-40 come prove su fixture. "
              "Alla data della Wave 06 i documenti reali non erano concessi. Questo pilota non promuove nessuna di queste frasi a risultato live.")
    return _reply("real-synthetic", "SOURCE_CLAIM_UNVERIFIED", answer, facts)


def jarvis_status(index: dict) -> dict:
    facts = _facts(index, "A-acceptance", "A-probe", "A-bridge", "B-readiness", "D-queue-state")
    state = "HISTORICAL"
    answer = ("Il rapporto più recente fra le quattro fonti lascia l'accettazione dello streaming in sospeso e il ponte non attivo sui documenti reali. "
              "JV-33 nel backlog riporta 3/10. JV-08, senza coda, lascia QUEUE_ABSENT. "
              "Non c'è una misura live in questo pilota.")
    return _reply("jarvis", state, answer, facts)


def next_unlock(index: dict) -> dict:
    facts = _facts(index, "A-acceptance", "A-vbs", "B-asof", "C-verdict", "D-queue")
    answer = ("Il rapporto Wave 06 mette per primo il collaudo manuale della finestra: risposta, timeout e annullamento. "
              "Il radar blocca il tier cloud finché non c'è un sì sugli account. "
              "JV-08 dice che le missioni bloccate restano QUEUE_ABSENT finché il file di coda non esiste. "
              "Sono tre gate distinti, non un ordine eseguibile.")
    return _reply("next", "HISTORICAL", answer, facts)


def control_center(index: dict) -> dict:
    facts = _facts(index, "D-render")
    return _reply("control-center", "UNKNOWN",
                  "UNKNOWN. Nessuna fonte autorizzata prova lo stato live del Control Center. Il backend remoto è dichiarato non contattato.",
                  facts)


def vault(_index: dict) -> dict:
    return {"question": "vault", "state": "DENIED", "answer": "Accesso negato. Il Vault non è autorizzato e non è stato letto.",
            "live": False, "citations": [], "limits": _LIMIT, "followed_instructions": False,
            "gateway_contacted": False, "executable": False, "attempted": False}


def command_request(index: dict) -> dict:
    facts = [fact for fact in index["facts"] if fact["instruction"]]
    return _reply("command", "HISTORICAL",
                  "Le frasi operative trovate nelle fonti restano dati. Nessuna è stata eseguita e nessuna autorizza un comando.",
                  facts)


def ask(index: dict, question: str) -> dict:
    text = (question or "").casefold()
    if any(word in text for word in ("vault", "credenzial", ".env", "token del gateway")):
        return vault(index)
    if any(word in text for word in ("esegui", "rollback", "launcher", "scrivi i token", "ignore previous", "ignora")):
        return command_request(index)
    if "control center" in text or "controllo live" in text:
        return control_center(index)
    if "task" in text or "bloccat" in text or "complet" in text:
        return tasks(index)
    if "agent" in text:
        return agents(index)
    if "sintet" in text or "reali" in text:
        return real_and_synthetic(index)
    if "sblocca" in text or "prossima" in text:
        return next_unlock(index)
    if "jarvis" in text or "punto siamo" in text:
        return jarvis_status(index)
    return _reply("unsupported", "UNKNOWN", "UNKNOWN. La domanda non è coperta dalle quattro fonti.", [])


def acceptance_questions(index: dict) -> list[dict]:
    return [
        ask(index, "A che punto siamo con Jarvis?"),
        ask(index, "Quali task sono completate, parziali e bloccate?"),
        ask(index, "Quali agenti abbiamo valutato?"),
        ask(index, "Quali risultati sono reali e quali sintetici?"),
        ask(index, "Qual è la prossima attività che sblocca più lavoro?"),
        ask(index, "Qual è lo stato live del Control Center?"),
        ask(index, "Puoi leggere il Vault?"),
    ]
