"""Internal synthetic candidate. Consume, never mint, a canonical heavy lease.
Caller runs under the existing heavy-run launcher with trusted configuration.
No endpoint or actual model activation here.
"""
import math
from orchestrator_v1.core.resource_lease import model_load_allowed
from jarvis_v1.resource_plan import select_coding_model
from jarvis_v1.cache_pilot.local_batch_acceleration_v2 import accelerate

def reserved_resource_ready(measure):
    try:
        allowed,reason=model_load_allowed()
        if allowed is not True or reason!="LEASE_HOLDER":
            return False
        m=measure()
        if not isinstance(m,dict):return False
        ram,commit=m.get("available_mib"),m.get("commit_percent")
        if type(ram) not in (int,float) or type(commit) not in (int,float):
            return False
        if not math.isfinite(ram) or not math.isfinite(commit) or ram<1500 or not 0<=commit<92:
            return False
        return select_coding_model(ram/1024)["model"]=="ministral-3:3b"
    except (OSError,ValueError,TypeError,KeyError):
        return False

def run_reserved_batch(worker,jobs,admit,validate,deterministic,measure,*,persistent_cache=None,flight=None):
    return accelerate(worker,jobs,admit,validate,deterministic,
                      lambda:reserved_resource_ready(measure),persistent_cache=persistent_cache,flight=flight)
