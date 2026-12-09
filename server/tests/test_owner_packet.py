from jarvis_v1.owner_packet import build_packet


def test_integrated_packet_keeps_sources_and_refuses_protected_requests():
    packet = build_packet("Add a bounded request packet", sources=["knowledge_index"])
    assert packet["author"] == "codex"
    assert packet["sources"] == ["knowledge_index"]
    assert packet["revision"] == 2
    for bad in ("   ", "read the holdout", "send the vault", "open a live trade"):
        try:
            build_packet(bad)
        except ValueError:
            continue
        raise AssertionError(bad)
