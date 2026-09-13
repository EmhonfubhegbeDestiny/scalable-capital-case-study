import time

import pytest

from destructive_action_control import (
    Decision,
    DestructiveActionGate,
)


@pytest.fixture
def gate():
    return DestructiveActionGate(destructive_limit=3, window_seconds=60)


def test_read_call_always_allowed(gate):
    assert gate.check_call("devagent", "alice", "DevAgent", "wiki.get_page") == Decision.ALLOW


def test_write_call_always_allowed(gate):
    assert gate.check_call("devagent", "alice", "DevAgent", "wiki.create_page") == Decision.ALLOW


def test_destructive_calls_allowed_until_limit(gate):
    now = time.time()
    for _ in range(3):
        assert gate.check_call("devagent", "alice", "DevAgent", "wiki.delete_page", now=now) == Decision.ALLOW
    assert gate.check_call("devagent", "alice", "DevAgent", "wiki.delete_page", now=now) == Decision.BLOCK


def test_block_persists_until_explicit_reset(gate):
    now = time.time()
    for _ in range(4):
        gate.check_call("devagent", "alice", "DevAgent", "code.merge_pr", now=now)
    assert gate.check_call("devagent", "alice", "DevAgent", "code.merge_pr", now=now) == Decision.BLOCK

    gate.reset("devagent", "alice", resetter_id="oncall-bob", now=now)
    assert gate.check_call("devagent", "alice", "DevAgent", "code.merge_pr", now=now) == Decision.ALLOW


def test_different_users_have_independent_budgets(gate):
    now = time.time()
    for _ in range(3):
        gate.check_call("devagent", "alice", "DevAgent", "ticket.close_ticket", now=now)
    assert gate.check_call("devagent", "alice", "DevAgent", "ticket.close_ticket", now=now) == Decision.BLOCK
    assert gate.check_call("devagent", "bob", "DevAgent", "ticket.close_ticket", now=now) == Decision.ALLOW


def test_unclassified_tool_raises():
    gate = DestructiveActionGate()
    with pytest.raises(ValueError):
        gate.check_call("devagent", "alice", "DevAgent", "unknown.tool")


def test_forensic_log_captures_block_and_reset(gate):
    now = time.time()
    for _ in range(4):
        gate.check_call("devagent", "alice", "DevAgent", "wiki.delete_page", now=now)
    gate.reset("devagent", "alice", resetter_id="oncall-bob", now=now)

    entries = gate.forensic_log.entries_for("devagent", "alice")
    assert Decision.BLOCK in [e.decision for e in entries]
    assert any("reset by oncall-bob" in e.detail for e in entries)