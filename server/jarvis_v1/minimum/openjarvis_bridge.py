"""Read-only raccordo from OpenJarvis to the existing Jarvis OAC-011 chain.

Does not create a queue, coordinator, or authorization system. Does not activate
Release 07 and does not dispatch work. Historical receipt is not a new permission.
"""
from . import review_bridge


def readonly_chain_view(attempt=1):
    view = review_bridge.present_readonly_result(attempt)
    view.update({
        "transport": "existing-jarvis-f2-and-task-readback",
        "openjarvis_release07_activated": False,
        "dispatch_authorized": False,
        "task_created": False,
        "reviewer_distinct_required": True,
    })
    return view
