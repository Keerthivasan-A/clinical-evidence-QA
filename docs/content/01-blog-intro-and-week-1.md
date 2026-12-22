# Building a clinical evidence QA system in public: week 1, the data layer

*Series: Clinical Evidence QA. Posted on KeerthiLabs. Code: [REPO_URL]*

I'm building a question-answering system for clinical evidence, and I'm doing it in public, one week at a time.

The idea: a clinician or researcher asks a question ("does drug X reduce Y in patients with Z?") and gets an answer with inline citations to PubMed abstracts. When the evidence is weak or missing, the system says so instead of guessing.

That last sentence is the whole point. Anyone can wire an LLM to a vector store and get fluent answers. The hard part is knowing when the answer is not supported, and being able to prove it with numbers. So this project is built evaluation-first:

- Hybrid retrieval: sparse (BM25-style), dense (embeddings) and a fusion of the two
- A cross-encoder reranker on top
- An evaluation set and metrics for faithfulness, citation accuracy and hallucination rate
- A CI pipeline that fails the build when those metrics regress

I'm starting with the least glamorous layer, because every later number depends on it: getting the data in reliably.

## Why I'm doing this publicly

[EDIT: one line about your background.] I want to show how I design and build systems, not just say it. Writing each decision down, including the ones I got wrong, keeps me honest. If something in here is wrong or could be better, tell me.

## The evaluation data: BioASQ

BioASQ-QA is a set of biomedical questions written by domain experts. For each question the experts picked the PubMed articles that answer it and wrote a reference answer. That gives me ready-made test cases: a question, the documents a retriever should find, and the answer a generator should reproduce.

The questions come in four types: yes/no, factoid, list and summary. Each question lists the PubMed IDs (PMIDs) of its gold documents. To test retrieval I need those documents in my own store, so step one is downloading them.

## What I built this week

A four-step pipeline. Each step reads the file the previous step wrote, so any step can be rerun or inspected on its own.

```
BioASQ JSON -> Excel of questions -> list of PMIDs -> raw XML from NCBI -> Postgres
```

1. **Extract questions** from the BioASQ JSON into a spreadsheet: id, type, gold PMIDs.
2. **Sample PMIDs.** Two questions per type, fixed random seed, so the sample is repeatable and small enough to iterate on.
3. **Download** the articles from NCBI's E-utilities in batches and save the raw XML, compressed.
4. **Load** the XML into Postgres through a streaming parser. Tables for articles, authors and MeSH terms.

Current scale is deliberately small: 8 questions, 104 unique articles. I want the pipeline right before I make it big.

### Decision 1: keep the raw XML, parse later

My first version parsed each batch as it arrived and wrote JSON lines. It worked, and I replaced it.

The parser will keep changing. Today it extracts title, abstract, authors and MeSH terms. Later I'll want publication types, chemicals, maybe full author affiliations. If I only keep parsed output, every parser change means downloading everything again, from a source that rate-limits me. So the downloader now saves each response untouched, and a separate step parses it. Re-parsing is a local operation that takes seconds.

The trade-off is disk space and one more step. For a corpus of this size I'll take that every time.

### Decision 2: Postgres as the single store

Retrieval will need keyword search, vector search and the metadata to filter and join. Postgres with `pgvector` can do all three in one place: full-text search with `tsvector`, vectors with HNSW indexes, and hybrid ranking with reciprocal rank fusion. One system to run beats three to keep in sync, at least until the scale proves otherwise.

### Decision 3: make every step safe to rerun

Things fail halfway: a network drop, a rate limit, a bad response. So:

- The downloader records a PMID as done only after its file is safely on disk. Rerunning resumes where it stopped.
- A failed batch doesn't stop the run. Its PMIDs go to a failures file and are retried next time.
- HTTP 429 and 5xx errors are retried with exponential backoff before a batch counts as failed.
- The loader upserts on PMID. Running it twice gives the same database, not duplicates. Each article is replaced together with its authors and MeSH terms in one transaction.

I tested the upsert against a real Postgres, not just a mock, and the row counts stay identical across two loads.

### Decision 4: logs you can actually query

Every script writes JSON log lines to its own file, tagged with a job name and a run id. That sounds like polish, and it paid for itself this week.

## The bug the logs caught

I'd set up an NCBI API key, which raises the rate limit from 3 to 10 requests per second. My downloader's start-up log line includes a field `has_api_key`. When I ran it, the field said `false`.

The key was in my `.env` file, but nothing in the code loaded that file. The pipeline had been quietly running at the slow, unauthenticated rate the whole time. No error, no failure, just a wrong default that nobody would have noticed.

I only caught it because I'd decided to log the configuration the job actually ran with, not the configuration I assumed. That's a habit I want in every part of this system: log what happened, not what you meant to happen.

A couple of other things the tests caught before they reached the data: an empty cell in the questions sheet would have written a blank line into the PMID file, and one script called a pandas method that doesn't exist.

## Where it stands

- 4 ETL steps, documented with a run order and a README per folder
- 87 tests, all offline except one that runs against a real Postgres
- 104 articles downloaded and loaded
- Secrets and connection strings in a `.env` file, with a sample file in the repo

What it does **not** do yet: any retrieval, any embeddings, any answers. This is the foundation. I'm not going to pretend it's more than that.

## Next week

1. Scale the sample up and measure how long a real download takes with the API key.
2. Add Postgres full-text search and build the first sparse baseline.
3. Write the first retrieval metric (recall at k against BioASQ's gold documents), so every later change has a number to beat.

## Also this week

I wrote a separate guide on how to get and use PubMed's API: getting a key, the different ways to fetch data, and the limits that will bite you. [Read it here: ARTICLE_URL_2]

If you work on retrieval, clinical NLP or evaluation, I'd like to hear what you'd do differently. Reply here or find me on LinkedIn: [LINKEDIN_URL]

*Repo: [REPO_URL]*
