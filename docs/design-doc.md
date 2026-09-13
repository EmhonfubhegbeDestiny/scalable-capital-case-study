# AI Platform Engineer — Design Document

## 1. Cost Governance

Six teams currently share one bill with very different cost profiles. Thirty days of spend data (`data/spend_30d.csv`) shows the problem is not evenly distributed: DevAgent alone accounts for roughly $20,150 of the last 30 days, more than double AdvisorChat's $9,180, and its daily spend grew from ~$140/day in early November to over $1,600–1,800/day by month end. The data also surfaced an untagged key (`key-personal-mhuber`) with no team attribution that burned ~$2,000 with no owner of record — a governance gap, not just a cost one.

**Right-model defaults, not right-model requests.** Teams should not have to know which model is "correct" for their workload. The platform assigns each team a default model per task class (e.g., DigestBot's batch summarization defaults to Haiku-class models; AdvisorChat's customer-facing Q&A defaults to Sonnet-class). Teams can override per call, but overrides are logged and visible on the team's cost dashboard — this keeps the paved road cheap by default while not blocking legitimate exceptions.

**Near real-time spend surfacing.** LiteLLM already tracks spend per key in Postgres. The platform exposes this as a per-team, per-model dashboard updated on a short interval (target: under 5 minutes of lag), not the end-of-month invoice teams currently learn from. Every key is required to carry a team tag at issuance time; the gateway rejects any request from an untagged or orphaned key rather than silently logging it as untagged — this directly closes the `key-personal-mhuber` gap.

**Stopping a runaway before the invoice.** DevAgent's growth curve is the reference case: a shared, agentic tool whose usage crept up gradually and would only have been caught at month-end reconciliation under the current setup. The recommended mechanism is tiered budget enforcement — warn at 75% of a rolling budget, warn again at 90%, and automatically downgrade to a cheaper model at 100%, signaling the downgrade back to the calling application so it can decide whether to proceed or hold. This is scoped as a near-term platform addition (see Six-Month Direction); it is not the component built for this submission, but it is the natural complement to the agentic safety control that is built (Section 3), since DevAgent's cost growth and its unrestricted MCP write access are two symptoms of the same underlying gap: unbounded agent behavior.

## 2. Data Governance

The provider posture is already sound — Bedrock in Frankfurt keeps EU data in-region, and the External LLM Provider operates under a Zero Data Retention agreement. The gap is that these guarantees currently depend on a team *choosing* the right model alias correctly every time. The platform's job is to make that structural rather than a matter of discipline.

**Where data can go, enforced not documented.** Every team is assigned a `data_class` at onboarding (e.g., `pii_sensitive` for AdvisorChat, `regulated_kyc` for KYC, `no_pii` for DigestBot/Marketing/Research). The gateway maps `data_class` to an allowed-model allowlist — a `pii_sensitive` or `regulated_kyc` key can only route to Bedrock-hosted models or the ZDR provider; it is structurally impossible for such a key to reach a non-ZDR or non-EU endpoint, because the routing config rejects the request rather than relying on the team to only ever request approved models.

**What we log, and for how long.** Three tiers, by necessity:
- *Metadata* (team, key, model, token counts, cost, latency, timestamp, request ID) — retained long-term (proposed: 2 years) since it carries no customer content and is what auditability and cost analysis run on.
- *Full prompt/response content* — retained short-term (proposed: 30–90 days, aligned with the existing Langfuse trace window) and only for teams whose `data_class` requires it for audit (KYC is the clear case — "full audit trail required" is explicit in the brief). Lower-sensitivity teams (Marketing, Research) can have this window shortened further or disabled.
- *Datadog* — infrastructure and derived metrics only, by explicit policy already stated in the brief; the gateway must guarantee no raw prompt/response content or PII crosses into Datadog, which is a code-level assertion (a redaction/allowlist step before any metric emission), not a convention teams are trusted to follow.

**Reconstructing a past interaction.** The `request_id` is the join key across every system: LiteLLM's Postgres log, Langfuse's trace store, and any downstream ticket/wiki write an agent made. Given a request ID (or a time range + team + user), the platform should be able to produce: the exact prompt sent, the exact model and version that answered, the response returned, and any tool/MCP action taken as a result — this is what "how would we reconstruct a past interaction if challenged" requires in practice, and it only works if every write an agent makes (Section 3) is logged with the request ID that triggered it, not just the LLM call itself.

**Position taken:** enforce `data_class` → allowed-model mapping at the routing layer (structural), not as a policy document (aspirational). This is the single highest-leverage data governance change, because it converts every other guarantee (region, retention, ZDR) from "true if used correctly" to "true by construction."

## 3. Agentic Safety

DevAgent is the clearest case in scope today: an internal developer assistant with agentic, MCP-based tool access, including write access to the wiki and ticket tracker, and its usage has grown faster than any other team's in the last 30 days (Section 1). The platform's job is to give every agentic workload a default safety posture — least privilege, blast-radius limits, and a forensic trail — without each team having to build this themselves before they can ship.

**Where the control sits.** Every LLM call already routes through the AI gateway boundary; this is the one point in the system guaranteed to see every tool call regardless of which team or MCP server is involved. The destructive-action control is implemented as a pre-call hook inside the gateway, intercepting outgoing MCP tool calls before they reach the wiki, ticket tracker, or code system. A per-MCP-server proxy was considered and rejected (see Rejected Alternatives) — it creates N enforcement points to keep in sync instead of one, and leaves an obvious bypass path for any new MCP client pointed directly at a server.

**Classifying impact.** Tool calls are classified by declared operation type against a per-tool config, not inferred from the tool's name at runtime (name-based inference is guessable and gameable by a model under adversarial or degenerate conditions):

| Tier | Definition | Examples |
|---|---|---|
| Read | No state change | `get_page`, `search_tickets`, `list_prs` |
| Write | Additive, correctable, single-object | `create_page`, `open_ticket`, `open_pr` |
| Destructive | Irreversible, multi-object, or touches permissions/access | `delete_page`, `bulk_update_tickets`, `merge_pr`, `force_push`, `change_permissions` |

A bulk update is destructive even with no delete verb present, because blast radius — not the verb — is what defines the tier.

**Budget scope and enforcement.** The budget key is `(agent_id, triggering_user_id)` — pure per-agent budgets would let one noisy engineer starve everyone else sharing DevAgent; pure per-user budgets would miss a single compromised session hammering the tool. A secondary team-level ceiling backstops coordinated abuse across multiple users on one team. Default: 10 destructive operations per rolling 1-hour window per `(agent, user)` pair. Once exceeded, destructive-tier calls hard-block for that pair; read and write tiers remain available, so the agent stays partially useful instead of going fully dark.

**Recovery.** Recovery requires an explicit human reset — not a timer, not self-service by the triggering user, since either would make the control decorative. Reset authority sits with the user's team lead or platform on-call. Every block and every reset is logged forensically (who/what triggered the block, the exact calls that tripped it, who reset it, when), tagged with the same `request_id` used elsewhere in the platform — this control's audit trail doubles as evidence for the Data Governance reconstruction requirement (Section 2).

**Scaling as agents multiply.** The per-tool destructive/write/read mapping ships as versioned config, not code, so onboarding a new MCP server's safety classification is a pull request against that config — consistent with the Self-Service pillar (Section 5) rather than a one-off review each time.

## 4. Observability

LiteLLM and Langfuse already give raw telemetry — gateway-level metrics and request-level traces you can drill into one call at a time. What's missing is a platform-owned layer that answers "what's degrading, where, for whom" without a human opening individual traces to find out.

**Consistent SLIs/SLOs across teams, routes, and models.** Every route (team + model + task class) gets the same core SLIs, so a platform engineer can compare AdvisorChat's latency to KYC's the same way, rather than each team defining its own metrics:
- Latency: p50/p95/p99 time-to-first-token and total completion time
- Error rate: by error type (throttling, timeout, provider error, policy block)
- Cost per route: $/request and $/1K tokens, rolling
- A quality signal: completion-length anomaly (responses far outside a route's historical length distribution) as a cheap, model-agnostic proxy for "something's off," flagged for review rather than auto-blocked

SLOs are set per task class, not globally — AdvisorChat (customer-facing, latency-sensitive) and DigestBot (batch, cost-sensitive) should not share a latency target.

**Alert vs. page — the line that matters.** Not every SLO breach needs a human woken up at 2 a.m.:
- **Alert (investigate during business hours):** a single route's p95 latency drifts up gradually, a team's cost-per-request creeps above its historical baseline, a quality-signal anomaly rate rises but error rate stays flat.
- **Page (immediate on-call action):** error rate on any production route exceeds a hard threshold (e.g., >5% over 5 minutes), a customer-facing route (AdvisorChat) breaches its latency SLO outright, or the destructive-action control (Section 3) triggers a block on a production agent — a control tripping is itself an operational event, not just a security one.

**Separation of concerns.** Langfuse remains the tool for trace-level debugging — a human looking at exactly what one request did. The platform's SLI service (built for this submission as Option D would have been, though Option A was chosen instead — see Six-Month Direction for the deferred build) reads from Langfuse/LiteLLM's existing stores and emits *derived*, aggregated metrics to Datadog for dashboards and alerting, without duplicating raw trace content into a second store — keeping the "no PII/raw content to Datadog" rule (Section 1) intact by construction.

## 5. Self Service

Onboarding a new model, team, or use case should be a pull request against config, not a ticket that waits on a platform engineer's calendar. The platform's job is to make the paved road wide enough that teams default to it instead of routing around it.

**What a team changes.** A new model, team, or use case is expressed as a config entry (not application code) in a single, well-known location in the platform repo — e.g., a `models/` or `teams/` directory of YAML/HCL files. A new team onboarding looks like: a `data_class` (Section 2), a default model per task class (Section 1), a starting budget tier (Section 1), and — if agentic — which MCP tools it needs and their pre-classified read/write/destructive tiers (Section 3). All of this is declarative, reviewable in a diff, and mirrors exactly the fields already defined elsewhere in this document, so onboarding never requires inventing a new concept.

**Validations that run automatically, before a human reviews anything.** A CI check on every PR verifies: the `data_class` maps to an allowed-model list that actually exists (Section 2), the budget tier references a real tier with real thresholds (Section 1), and — if new MCP tools are declared — every tool has an explicit read/write/destructive classification, with no unclassified tool allowed to merge (Section 3). This catches the most common mistakes before a reviewer ever looks at the diff.

**What a team inherits for free.** By merging one config file, a new team automatically gets: routing enforcement to its allowed models, a cost dashboard entry (Section 1), the tiered budget warnings, SLI tracking on its routes (Section 4), and — if agentic — the destructive-action control with sane defaults (Section 3), rather than each team building its own throttling, logging, and safety layer from scratch. This is the concrete meaning of "paved road, not bottleneck": the defaults are good enough that opting out requires an explicit, reviewed exception, not that every team starts from zero.

**Approval, kept lightweight.** A required review from one platform team member is enough for most changes, since the automated validations already catch structural mistakes. Only changes that touch a `regulated_kyc`-class team or that raise a budget tier by a large margin require a second approver — an explicit escalation path, not a blanket second-reviewer rule that would slow down the common case.

## 6. Model Sourcing

**Current state, from the data.** Total spend across all teams over the last 30 days: ~$36,470 (~$438K annualized run rate). DevAgent alone is ~$20,150 of that (55%), AdvisorChat ~$9,180 (25%), the rest split across DigestBot, KYC, Research, Marketing, and one untagged key.

**The three options, evaluated:**

**Option 1 — Stay with Bedrock (Anthropic) + External Provider (ZDR).** No new infra, no new ops burden, existing data-residency and ZDR guarantees carry over unchanged. Cost is the ceiling case — no lever pulled.

**Option 2 — Add Bedrock-managed open-weight models for suitable workloads.** Bedrock now hosts several strong open-weight models with the same managed operational profile (no new infra to run, same IAM/network boundary, same region guarantees) at meaningfully lower per-token cost than frontier proprietary models — call it roughly 40–60% cheaper for comparable throughput, a reasonable range for current open-weight vs. frontier pricing gaps (**assumption**, since exact current pricing should be re-verified against Bedrock's price list at implementation time).

The workloads this fits are the ones that don't need frontier-level reasoning: DigestBot (batch summarization), Marketing (low-volume drafts), Research (exploratory), and a portion of DevAgent's traffic — specifically the read-tier tool orchestration calls (Section 3), which are higher-volume and lower-stakes than the model's actual code-reasoning calls.

*Rough math:* if ~50% of DevAgent's $20,150/month is shiftable read-tier traffic, and an open-weight model cuts that portion's cost by ~50%, that's ~$5,000/month saved (~$60K/year) from DevAgent alone. Applying the same logic lightly across DigestBot/Marketing/Research (~$2,330/month combined) yields a further ~$1,000–1,400/month. **Total estimated savings: roughly $6,000–6,400/month (~$72–77K/year)**, with zero new infrastructure to operate.

AdvisorChat and KYC are explicitly excluded from this shift — customer-facing/latency-sensitive and regulated/audit-critical workloads respectively are not where you experiment with a newer model class first.

**Option 3 — Self-host open-weight models.** Estimating the fixed cost of running this ourselves, reliably, in a regulated environment: a redundant inference cluster (4x A100/H100-class nodes for headroom and failover) at roughly $6–8K/node/month reserved pricing = **$24–32K/month**, plus at least 1.5 FTE of ML infra engineering time to run it (model lifecycle, security patching, monitoring, on-call) at a loaded cost of roughly $225K/year = **$18.75K/month**, plus tooling/monitoring overhead (~$2K/month). **Total: roughly $45–53K/month** — which already exceeds our entire current spend of $36.5K/month, before accounting for losing Bedrock's existing compliance posture (SOC2, data residency, audit certifications a regulated bank needs) and the opportunity cost of platform-team time spent on ML infra instead of the platform itself (Sections 1–5).

**Recommendation: Option 2.** Keep Bedrock (Anthropic) and the ZDR external provider for AdvisorChat and KYC; add Bedrock-managed open-weight models as the default for DigestBot, Marketing, Research, and DevAgent's read-tier traffic. This captures most of the achievable savings (~$72–77K/year) with no new operational surface, no new compliance review, and no new team to run infrastructure.

**What would change this recommendation:** self-hosting only clears the break-even bar if (a) total platform volume grows 3–4x from current levels, spreading the fixed cluster and FTE cost over enough tokens to beat managed pricing, or (b) a workload emerges that genuinely cannot use Bedrock or the ZDR provider — e.g., a hard requirement for on-prem inference with no third-party data processor at all, which is a legal/compliance question this document can't answer and belongs in Open Questions.

## 7. Six-Month Direction

**Ship first (Month 1–2):**
- MCP destructive-action control (Section 3) — built as part of this submission. This is first because DevAgent's cost trajectory and its unrestricted write access are the two most urgent, live risks in the current data.
- Untagged-key rejection at the gateway (Section 1) — closes the `key-personal-mhuber` gap. Small change, immediate governance win.
- `data_class` → allowed-model routing enforcement (Section 2) — the single highest-leverage structural change; everything else in Data Governance depends on this existing first.

**Next (Month 2–4):**
- Tiered budget enforcement with graceful downgrade (Section 1) — the natural complement to the destructive-action control; DevAgent needs both a behavior limit and a spend limit.
- Platform-owned SLI service reading from Langfuse/LiteLLM (Section 4) — depends on the routing and data-class work above being in place first, since SLIs are cut by `data_class` and route.

**Then (Month 4–6):**
- Self-service onboarding via Terraform/config PR (Section 5) — deliberately sequenced last, since the config schema it depends on (data_class, budget tiers, MCP tool classifications) needs to be stable from the earlier work, not designed twice.
- First Bedrock-managed open-weight model onboarded for DigestBot (Section 6) — a real-world test of both the self-service flow and the sourcing recommendation, on the lowest-stakes team first.

**Explicitly deferred:** per-tool-risk-level time windows for the destructive-action control (fixed window is v1 — Section 3); self-hosting evaluation (Section 6) revisited only if volume or compliance triggers hit; per-team custom SLOs beyond the task-class defaults (Section 4).

## 8. Rejected Alternatives

- **Per-MCP-server proxy instead of a single gateway hook (Section 3):** rejected because it creates N enforcement points to keep consistent instead of one, and leaves a bypass path for any new MCP client pointed directly at a server.
- **Inferring tool destructiveness from tool name at runtime (Section 3):** rejected as gameable and inconsistent; a per-tool config mapping is auditable and version-controlled instead.
- **Self-hosting open-weight models now (Section 6):** rejected on current math — fixed costs exceed total current platform spend, and it moves the platform team's time away from Sections 1–5 and onto ML infra operations.
- **Auto-reset (timer-based) recovery for the destructive-action control (Section 3):** rejected because it would defeat the purpose of a circuit breaker; a control that resets itself isn't a control.
- **A single global SLO across all teams (Section 4):** rejected because AdvisorChat (latency-sensitive, customer-facing) and DigestBot (cost-sensitive, batch) have fundamentally different failure definitions; a shared threshold would be meaningless for at least one of them.

## 9. Open Questions

- **Legal/Compliance:** what is the actual retention requirement for KYC's full audit trail — is 90 days sufficient, or does regulation require longer? This directly sets the retention window in Section 2.
- **Security:** who should hold reset authority for the destructive-action control in practice — is "team lead or platform on-call" (Section 3) the right pairing, or does this need a named security role?
- **Peer teams:** does DevAgent's engineering team have an existing incident process this control's block-and-log behavior should plug into, rather than creating a new one?
- **Leadership:** is a 3–4x volume growth assumption (Section 6) realistic for the six-month or twelve-month horizon — this is the trigger condition for revisiting self-hosting, and needs a real growth forecast rather than my own guess.