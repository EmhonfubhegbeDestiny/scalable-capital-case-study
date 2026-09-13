# MCP Destructive Action Control

A gateway-level control that classifies outgoing MCP tool calls by impact (read / write / destructive), enforces a budget of destructive operations per `(agent, user)` pair within a rolling time window, hard-blocks further destructive calls once that budget is exceeded, and requires an explicit human reset to recover. Every decision is logged forensically. Full design reasoning is in `docs/design-doc.md`, Section 3 (Agentic Safety).

## Why this exists

DevAgent (an internal developer assistant with MCP write access to the wiki and ticket tracker) showed the fastest-growing spend of any team in the last 30 days, and it is the only team with write-capable agentic tool access. This control gives every agentic workload a default safety net — least privilege by classification, a hard limit on destructive blast radius, and an audit trail — without each team having to build this themselves.

## How it works

1. Every outgoing MCP tool call is checked against `tool_classification.json`, which maps each tool to `read`, `write`, or `destructive`. An unclassified tool is rejected outright rather than defaulting to "safe" — new tools must be explicitly classified before they can be used.
2. `read` and `write` calls are always allowed and logged.
3. `destructive` calls are checked against a budget scoped to `(agent_id, user_id)` — default: 10 destructive calls per rolling 1-hour window. Once exceeded, the pair is marked blocked and every further destructive call is rejected, even after the time window would otherwise reset, until an explicit reset happens.
4. A reset is a deliberate action taken by someone other than the blocked user (e.g., a team lead or on-call engineer), passed in as `resetter_id`, and is itself logged.
5. Every decision — allow, block, and reset — is recorded in the `ForensicLog` with a timestamp, request ID, agent, user, team, tool name, tier, and decision, so a blocked incident can be fully reconstructed later.

## Files

- `destructive_action_control.py` — the gate itself: `ToolClassifier`, `BudgetStore`, `ForensicLog`, and the main `DestructiveActionGate` class.
- `tool_classification.json` — the per-tool read/write/destructive mapping. Adding a new tool means adding one line here; there is no runtime inference of risk level.

## Usage

```python
from destructive_action_control import DestructiveActionGate

gate = DestructiveActionGate(destructive_limit=10, window_seconds=3600)

decision = gate.check_call(
    agent_id="devagent",
    user_id="alice",
    team_id="DevAgent",
    tool_name="wiki.delete_page",
)
# decision is Decision.ALLOW or Decision.BLOCK

# To recover after a block:
gate.reset(agent_id="devagent", user_id="alice", resetter_id="oncall-bob")
```

## Where this sits in the platform

This runs as a pre-call hook inside the AI gateway, intercepting every outgoing MCP tool call before it reaches the wiki, ticket tracker, or code system — not as a separate proxy in front of each MCP server. See the architecture diagram (`diagram/`) for the full request path.

## What's not built here (deferred, see design doc Section 7)

- Per-tool-risk-level time windows (currently one fixed window for all destructive calls).
- Persistent storage for `BudgetStore`/`ForensicLog` — this implementation is in-memory, suitable for the logic itself; a production version would back these with Postgres (consistent with the platform's existing key/spend/log storage) so budgets and logs survive a gateway restart.
- Wiring into a real MCP client/server — this implements the decision logic; connecting it to actual outgoing calls is an integration task in the gateway codebase.

## Tests

Run from the repo root:
```
python -m pytest tests/ -v
```
Covers: read/write always allowed, destructive calls allowed up to the limit then blocked, blocks persisting until explicit reset, independent budgets per user, rejection of unclassified tools, and forensic log correctness for both blocks and resets.