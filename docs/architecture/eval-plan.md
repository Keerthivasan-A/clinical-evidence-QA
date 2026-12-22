# Clinical Evidence QA: evaluation framework

Seven layers, each with its own metrics and data, all held to one regression gate.

![Evaluation framework](eval-diagram.png)

[`eval-diagram.html`](eval-diagram.html) is a standalone copy of the diagram you can open in a browser. For where these evals sit in the wider system, see the [high-level design](high-level-design.md).

**Status legend.** `In repo` means work has started in this repository. `Planned` means not started yet.

---

## Layers

```mermaid
flowchart LR
    D1[("100 golden questions,<br/>gold PMIDs")] -.-> L1["Retrieval"] --> M1["Recall@k, MRR,<br/>NDCG@10 with bootstrap CI"]
    D2[("BioASQ ideal answers")] -.-> L2["Generation"] --> M2["Faithfulness, answer relevance,<br/>hallucination rate"]
    D3[("Gold snippets and PMIDs")] -.-> L3["Citations"] --> M3["Citation precision<br/>and recall"]
    D4[("10 corner cases,<br/>no-result questions")] -.-> L4["Abstention"] --> M4["Abstention accuracy,<br/>false-abstain rate"]
    D5[("50 hand-labeled answers")] -.-> L5["Judge trust"] --> M5["Cohen's kappa vs humans,<br/>Ragas as a baseline"]
    D6[("10 hand-written chats")] -.-> L6["Multi-turn"] --> M6["Follow-up resolved into<br/>a standalone question"]
    D7[("Langfuse traces")] -.-> L7["Operations"] --> M7["Time to first token,<br/>p95 latency, cost per query"]

    M1 & M2 & M3 & M4 & M5 & M6 & M7 --> G{"Regression gate in CI"}
    G -->|every layer holds| P["Merge and deploy"]
    G -.->|any layer drops| F["Block the merge"]

    classDef started stroke:#8B5CF6,stroke-width:2px;
    class L1,M1,D1 started;
```

| Layer | What we measure | Data | Status |
|---|---|---|---|
| Retrieval | Recall@k, MRR, NDCG@10 with bootstrap CI | 100 golden questions, gold PMIDs | In repo |
| Generation | Faithfulness, answer relevance, hallucination rate | BioASQ ideal answers as the reference | Planned |
| Citations | Citation precision and citation recall | Gold snippets and PMIDs | Planned |
| Abstention | Abstention accuracy, false-abstain rate | 10 corner cases, no-result questions | Planned |
| Judge trust | Cohen's kappa vs humans, Ragas as a baseline | 50 hand-labeled answers | Planned |
| Multi-turn | Follow-up resolved into a standalone question | 10 hand-written chats | Planned |
| Operations | Time to first token, p95 latency, cost per query | Langfuse traces | Planned |

## Regression gate in CI

Fail if any layer drops below baseline minus a set margin.

- **Pass:** every layer holds, so the change can merge and deploy.
- **Fail:** any layer drops, so the merge is blocked until the change is fixed and the evals rerun.

Status: Planned.
