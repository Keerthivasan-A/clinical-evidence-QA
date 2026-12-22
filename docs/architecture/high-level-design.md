# Clinical Evidence QA: high-level design

How one chat request runs, and the gates every change must pass before it ships.

![High-level architecture](hld-diagram.png)

Source: the editable diagram lives in the KeerthiLabs design canvas. [`hld-diagram.html`](hld-diagram.html) is a standalone copy you can open in a browser.

The layer-by-layer evaluation plan is in [eval-plan.md](eval-plan.md).

**Status legend.** `In repo` means work has started in this repository. `Planned` means not started yet.

---

## 1. Runtime: one chat request

```mermaid
flowchart LR
    UI["Chat client<br/>React UI"] --> IG["Input guardrail<br/>Filter bad input"]
    IG --> CTX["Contextualize<br/>Uses chat history"]
    CTX --> RET["Hybrid + rerank<br/>Dense only so far"]
    RET --> GR{"Grade evidence"}
    GR -- enough evidence --> GEN["Generate<br/>Inline citations"]
    GR -. weak evidence: abstain .-> SA
    GEN --> OG["Output guardrail<br/>Check the answer"]
    OG --> SA["Stream answer<br/>SSE"]
    SA -->|streamed answer with citations| UI

    DS[("Data stores<br/>Vectors, chat threads")] -. chat history .-> CTX
    DS -. vectors .-> RET
    LLM["LiteLLM gateway"] -. LLM calls .-> GR
    LLM -. LLM calls .-> GEN
    LLM -. LLM calls .-> OG
    PR["Prompt registry<br/>Versioned prompts"] -.-> LLM
    IG -. spans from every node .-> LF["Langfuse traces<br/>Latency and token cost"]

    classDef started stroke:#8B5CF6,stroke-width:2px;
    class RET,DS started;
```

| Step | Responsibility | Status |
|---|---|---|
| Input guardrail | Reject or clean unsafe, off-topic or malformed input before any retrieval runs. | Planned |
| Contextualize | Rewrite the question into a standalone query using the chat thread. | Planned |
| Hybrid + rerank | Retrieve PubMed evidence (dense today, sparse to follow) and rerank it. | In repo (dense only) |
| Grade evidence | Score whether the retrieved evidence can answer the question. If it is weak, abstain with a reason. | Planned |
| Generate | Write the answer with inline citations to the retrieved documents. | Planned |
| Output guardrail | Check the answer for unsupported claims and unsafe content. | Planned |
| Stream answer | Stream tokens to the React UI over SSE. | Planned |

### Shared services

| Service | Role | Status |
|---|---|---|
| Data stores | Vector index for retrieval; chat threads for context. | In repo |
| LiteLLM gateway | One API for every LLM call, so providers can be swapped without code changes. | Planned |
| Prompt registry | Versioned prompts pulled by the gateway at call time. | Planned |
| Langfuse traces | A span for every node, with latency and token cost. | Planned |

---

## 2. Build time: every change and every model passes these

```mermaid
flowchart LR
    CH["Change<br/>Code, prompt or model"] --> OE["Offline eval<br/>MLflow, NDCG, CI"]
    OE -->|scores logged to MLflow| RG{"Regression gate<br/>pytest, promptfoo"}
    RG -->|pass: beats the baseline| CD["CI/CD deploy<br/>Actions, Docker"]
    RG -. fails the gate: fix and rerun .-> CH

    subgraph MC["Model choices"]
        MS["Model scorecard<br/>Compare 3 models"]
        EL["Embedding limit<br/>Switch = re-index"]
    end
    subgraph EI["Eval inputs"]
        GS["Golden set<br/>100 + 10 chats"]
        CJ["Calibrated judge<br/>Kappa, 50 labels"]
        RC["Ragas check<br/>Judge baseline"]
    end
    subgraph GRL["Gate rules"]
        PB["Pinned baseline<br/>Set on Day 2"]
        QB["Quality bar<br/>Beats baseline"]
        FT["Fallback test<br/>Same gate as main"]
    end
    MC -. informs model swaps .-> CH
    EI -. feeds every eval run .-> OE
    GRL -. thresholds to beat .-> RG

    classDef started stroke:#8B5CF6,stroke-width:2px;
    class OE,GS started;
```

| Group | Item | What it means | Status |
|---|---|---|---|
| Pipeline | Offline eval | Retrieval and answer metrics (NDCG and others) run in CI and logged to MLflow. | In repo |
| Pipeline | Regression gate | pytest and promptfoo checks that block a merge when quality drops. | Planned |
| Pipeline | CI/CD deploy | GitHub Actions builds and ships Docker images. | Planned |
| Eval inputs | Golden set | 100 single-turn questions plus 10 multi-turn chats. | In repo |
| Eval inputs | Calibrated judge | LLM judge checked against 50 human labels with Cohen's kappa. | Planned |
| Eval inputs | Ragas check | Ragas scores as a second opinion on the judge's baseline. | Planned |
| Gate rules | Pinned baseline | Baseline scores frozen on Day 2. | Planned |
| Gate rules | Quality bar | A change ships only if it beats the baseline. | Planned |
| Gate rules | Fallback test | The fallback model passes the same gate as the main model. | Planned |
| Model choices | Model scorecard | Three candidate models compared on the same gate. | Planned |
| Model choices | Embedding limit | Changing the embedding model means a full re-index. | Planned |

---

## 3. Stretch, only if time

- Semantic cache
- Prometheus + Grafana
- Azure deploy
