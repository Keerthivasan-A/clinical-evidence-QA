# Keerthi Labs post template: retrieval metrics mental model

Status: TEMPLATE. Sections marked [FILL] wait for real numbers from the project run.
Audience (post 1): ML engineers, data scientists, AI engineers.
Later (post 2, separate): how product managers ask the right questions of technical people.
Format idea: short LinkedIn post (hook + result) with the three parts as a carousel or a longer Keerthi Labs article. Link goes in the first comment.
Write the post LAST. The hook comes from the most surprising number in the run.

---

Name: the FRF ladder (Find -> Rank -> Fit). Use "FRF" as the short label and hashtag; stage names stay Find, Rank, Fit.

## Core idea (one line)
A metric is a probe at one stage of the pipeline. Pick the metric by asking which knob you would turn next.

## Hook [FILL]
Draft shape: "Precision@5 was ___. I almost changed my embedding model. The real problem was ___."
Source: the first gate that returned No in the run.

---

## Part 1: The mental model (Find -> Rank -> Fit)

Story: a research assistant fetches a pile of k papers for a doctor. Each metric asks a different question about the pile.

| Stage | Question | Metrics that probe it | Knobs |
|---|---|---|---|
| Find | Is the evidence reachable at all? | Hit rate@50, Recall@50 | Chunking, embeddings, hybrid search, query rewriting |
| Rank | Is it near the top? | k-gap (recall@50 minus recall@5), MRR, MAP, nDCG | Reranker, score fusion |
| Fit | Is what reaches the LLM clean? | Precision@k, Recall@k (final), F1 | k, thresholds, metadata filters |

Key lines:
- Precision only sees Fit. It cannot say where retrieval broke.
- Debug top-down: if Find fails, ranking metrics mean nothing.
- Three axes: set vs ranked, how many good docs you care about (one / all / weighted), binary vs graded relevance.

Visual: infographic 1 (Find / Rank / Fit with metric clusters and knobs).

---

## Part 2: Metric reference table

Columns: metric | what it tells you | what it does NOT tell you | confused with

| Metric | Tells you | Does not tell you | Confused with |
|---|---|---|---|
| Hit rate@k | Did we get at least one gold doc? | How many, how much junk | Recall |
| Precision@k | Share of retrieved docs that are gold | What was missed, order | Recall |
| Recall@k | Share of gold docs retrieved | Junk, order | Precision |
| F1 | One number balancing P and R | Which one broke, order | Average of P and R |
| MRR | How soon the FIRST gold doc appears | Docs #2, #3 | MAP |
| MAP | Are ALL gold docs stacked high | Graded relevance | MRR, nDCG |
| nDCG | Is the BEST stuff on top (graded) | Needs graded labels | MAP |

Confusing pairs to spell out:
- Precision vs Recall: same numerator, different denominator. precision@k = recall@k x R / k.
- Precision ceiling: max precision@k = min(R, k) / k. With R=1 and k=5, perfect retrieval scores 0.2.
- MRR vs MAP: first hit vs all hits.
- MAP vs nDCG: binary vs graded relevance.
- Hit rate vs Recall: any vs how much.

Caveats to state: unjudged is not irrelevant (incomplete labels make precision pessimistic); compare at the same k and the same query set.

Visual: this table as one slide.

---

## Part 3: The decision flow, run on my own experiment

Flow (infographic 2): Step 0 know your ceiling, then 4 questions, each No leads to a diagnosis and fix.
- Step 0. Know your ceiling: count gold docs per query (R). Best precision@k = min(R, k) / k.
- 1. Can we find it at all? Check hit rate, recall@50. No -> upstream problem (chunking, embeddings, hybrid).
- 2. Is it ranked near the top? Check recall@5 vs @50, MRR. No -> found but buried (reranker).
- 3. Is what we send clean? Check precision@k vs ceiling. No -> noise reaches the LLM (lower k, threshold, filters).
- 4. Good for every query type? Check metrics by segment. No -> a segment is failing (target it).
Rule: after a fix, re-run from that step. If a fix did not move its metric, the cause is one step higher.

### Experiment log [FILL]
Run rules: one change per MLflow run, same query set, same k (cover k=5 and k=50).

Step 0, R distribution: [FILL min / median / max R; share of queries with R=1]
Baseline: hit@50 [FILL], recall@50 [FILL], recall@5 [FILL], k-gap [FILL], MRR [FILL], MAP [FILL], nDCG [FILL], precision@5 [FILL] vs ceiling [FILL]

| Run | Change | First gate that said No | Metric moved | Before | After | Verdict |
|---|---|---|---|---|---|---|
| 1 | [FILL] | [FILL] | [FILL] | [FILL] | [FILL] | [FILL] |
| 2 | [FILL] | [FILL] | [FILL] | [FILL] | [FILL] | [FILL] |

Include at least one fix that did NOT move its metric, and what that said (go up one gate).
Slice by question type: [FILL which segment failed]
Screenshot: MLflow runs comparison [FILL]

---

## Plain-language lines for a product owner (reuse in the post, full version is post 2)
- Found vs buried vs noisy.
- Say counts, not scores: "for 78 of 100 questions the right paper was in the top 5".
- Then what it costs the user, then what you would do.

## Closing [FILL]
Takeaway: the metric is not the message, the decision is. Tease post 2 for product folks.
First comment: link to full write-up and repo.

---

## Visuals and branding
Infographic 1: mental model (Find / Rank / Fit + metric clusters + knobs)
Infographic 2: decision flow (Step 0 ceiling + 4 gates)
Infographic 3 (optional): metric comparison table slide
Branding source: Canva brand kit "AI Personal Brand" (user confirmed this is the Keerthi Labs look).
Sampled from a template in that kit (approximate, confirm before final):
- Background: deep navy #0B1F3A
- Accent: violet #8B5CF6 (highlights, key words)
- Text: white on navy
- Fonts: Manrope (headings, watermark), Open Sans (body)
- Detail: thin blue rule line above the footer/name
Watermark: "Keerthi Labs" at the bottom of every visual
Output: 1080x1350 PNG slides (LinkedIn carousel), built from HTML and exported
Stage colors to keep consistent across visuals: Find = violet, Rank = teal, Fit = amber, fix boxes = red
