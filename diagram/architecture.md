# Target-State Architecture

```mermaid
flowchart TB
    subgraph Teams["Teams"]
        AC[AdvisorChat]
        DB[DigestBot]
        KYC[KYC]
        DA[DevAgent]
        RS[Research]
        MK[Marketing]
    end

    subgraph Gateway["AI Gateway (LiteLLM on ECS Fargate)"]
        RT[Router / data_class enforcement]
        DAG[Destructive Action Gate\nread / write / destructive classification\nper-agent-user budget + block]
        BUD[Tiered Budget Check\n75% / 90% / 100% - deferred, Section 7]
    end

    subgraph Providers["Model Providers"]
        BR[AWS Bedrock - Frankfurt\nAnthropic + open-weight models]
        EP[External LLM Provider\nZero Data Retention]
    end

    subgraph MCP["MCP Tool Servers"]
        WIKI[Wiki]
        TICK[Ticket Tracker]
        CODE[Code / PR System]
    end

    subgraph DataStores["Platform Data Stores"]
        PG[(Postgres\nkeys, spend, request logs)]
        LF[(Langfuse\nPostgres + ClickHouse\ntrace observability)]
    end

    subgraph Obs["Observability"]
        SLI[Platform SLI Service\nlatency / error / cost / quality signals]
        DD[Datadog\ninfra + derived metrics only\nno PII / raw content]
    end

    AC --> RT
    DB --> RT
    KYC --> RT
    DA --> RT
    RS --> RT
    MK --> RT

    RT --> BR
    RT --> EP
    RT -.logs every call.-> PG
    RT -.traces.-> LF

    DA -->|agentic tool calls| DAG
    DAG -->|allow| WIKI
    DAG -->|allow| TICK
    DAG -->|allow| CODE
    DAG -.block + forensic log.-> PG

    RT --> BUD

    LF --> SLI
    PG --> SLI
    SLI --> DD

    style DAG fill:#f9d5d5,stroke:#c0392b,stroke-width:2px
```

## Reading this diagram

- **Every team's calls pass through the AI Gateway** — this is the single sanctioned boundary described in the case study; no team calls a provider or an MCP server directly.
- **The Destructive Action Gate (highlighted, built for this submission)** sits inline in the gateway's request path specifically for agentic, tool-calling traffic (DevAgent today). It intercepts calls before they reach the wiki, ticket tracker, or code system — not as a separate proxy per MCP server (see Rejected Alternatives, design doc Section 8).
- **Routing enforces `data_class`** (Section 2 of the design doc) before a request ever reaches a provider — this is what makes data residency and ZDR guarantees structural rather than a matter of a team choosing the right model alias.
- **Postgres and Langfuse are the existing raw stores**; the Platform SLI Service (Section 4, deferred build) reads from both and emits only derived, aggregated metrics to Datadog — raw prompt/response content never crosses into Datadog.
- **Tiered Budget Check** (Section 1, deferred build) is shown as a near-term addition alongside the Destructive Action Gate, since both address the same underlying risk — DevAgent's unbounded growth — from two different angles (spend vs. tool-call behavior).