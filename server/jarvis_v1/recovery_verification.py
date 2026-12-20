"""Recovery completion contract. No filesystem or ACL authority is granted here."""
def complete_recovery(record, *, lock, attest_owner, inspect, cleanup):
    with lock:
        current = inspect(record)
        if not attest_owner(record, current):
            return {"state":"RECOVERY_BLOCKED","reason":"OWNERSHIP_UNVERIFIED"}
        if current.get("supervisor_state") != "DEAD" or current.get("worker_state") != "DEAD":
            return {"state":"RECOVERY_BLOCKED","reason":"PROCESS_UNVERIFIED"}
        try:
            cleanup(record)
            after = inspect(record)
        except Exception:
            return {"state":"RECOVERY_BLOCKED","reason":"CLEANUP_ERROR"}
        if not attest_owner(record, after):
            return {"state":"RECOVERY_BLOCKED","reason":"OWNERSHIP_UNVERIFIED"}
        required = ("jail_absent","grant_absent","profile_absent_or_retained")
        if after.get("supervisor_state") != "DEAD" or after.get("worker_state") != "DEAD" or any(after.get(k) is not True for k in required):
            return {"state":"RECOVERY_BLOCKED","reason":"CLEANUP_UNVERIFIED"}
        return {"state":"DONE","evidence":{k:True for k in required}}
