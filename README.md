# AI Platform Engineer — Case Study Submission

This repository contains my submission for the AI Platform Engineer case study: a design document, one built platform component, and a target-state architecture diagram, addressing cost governance, data governance, agentic safety, observability, self-service onboarding, and model sourcing for a shared internal LLM gateway.

## Repository structure

```
├── docs/
│   └── design-doc.md          # Full design document (Tasks: Cost/Data Governance,
│                               # Agentic Safety, Observability, Self Service,
│                               # Model Sourcing, Six-Month Direction, Rejected
│                               # Alternatives, Open Questions)
├── src/
│   ├── destructive_action_control.py   # The built component (Task 2, Option A)
│   ├── tool_classification.json        # Per-tool read/write/destructive mapping
│   └── README.md                       # Component-level documentation
├── tests/
│   ├── conftest.py
│   └── test_destructive_action_control.py
├── diagram/
│   └── architecture.md        # Target-state architecture (Mermaid diagram)
└── data/
    └── spend_30d.csv           # Provided 30-day spend data, used throughout the
                                 # design doc's Cost Governance and Model Sourcing sections
```

## Task 2 choice: Option A — MCP Destructive Action Control

I chose Option A because the provided spend data showed DevAgent — the one team with write-capable MCP tool access (wiki, ticket tracker) — growing from roughly $140/day to over $1,600–1,800/day across the 30-day window, and more than double any other team's spend. That trend, combined with DevAgent's unrestricted write access, made agentic safety the platform's most urgent and under-addressed gap, and the component is designed and reasoned through in detail in `docs/design-doc.md`, Section 3.

## How to run the tests

```
pip install pytest
python -m pytest tests/ -v
```

## Reading order

1. `docs/design-doc.md` — start here for the full reasoning across all six areas.
2. `src/README.md` — how the built component works and where it sits in the platform.
3. `diagram/architecture.md` — the target-state picture, showing where the component fits in the request path.