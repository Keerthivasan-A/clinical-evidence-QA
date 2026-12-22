# LinkedIn post: week 1 update

(Post the article link in the first comment, not in the post body. LinkedIn tends to show posts with outbound links to fewer people. Add the repo link there too.)

---

My data pipeline ran without my API key. No error. No warning.

I'm building a clinical evidence QA system in public: ask a medical question, get an answer with citations to PubMed abstracts, and a clear "the evidence is weak" when it is.

Week 1 was the data layer. Boring, and everything else depends on it.

I'd set up an NCBI API key to get 10 requests per second instead of 3. My downloader logs the config it actually runs with, and one field said `has_api_key: false`.

The key was in my .env file. Nothing in the code loaded it.

The lesson: log what actually happened, not what you meant to happen.

What else shipped this week:

→ A 4-step ETL: BioASQ questions → PMIDs → raw XML from NCBI → Postgres
→ I keep the raw XML and parse later. My first version wrote parsed JSON, and I replaced it. Parsers change. Re-downloading from a rate-limited API is slow.
→ Every step is safe to rerun: resumable downloads, retries with backoff, upserts that never duplicate
→ 87 tests, including one against a real Postgres

What it can't do yet: any retrieval or answers. 104 articles loaded so far. That's next.

The plan is evaluation-first: hybrid retrieval, reranking, and a CI gate that fails the build when faithfulness or citation accuracy drops.

Full write-up, with the decisions and trade-offs, is in the first comment.

If you've built retrieval or evaluation for clinical text, what would you check first?

#BuildInPublic #RAG #MLOps #DataEngineering #ClinicalNLP

---

## Shorter alternative (if you prefer less detail)

Week 1 of building a clinical evidence QA system in public.

Biggest lesson: my pipeline ran without my API key and never raised an error. A single log field, `has_api_key: false`, gave it away.

Log what happened, not what you meant to happen.

Details, decisions and the repo are in the comments.

What's the quietest bug you've caught through logging?

---

## Teaser for the PubMed guide (post a few days later)

PubMed's API is free, but the first hour with it is confusing.

Which of the nine E-utilities do you need? How do you get an API key? What's the difference between esearch and efetch? Why do some IDs never come back?

I wrote down everything I learned while building a pipeline on it, including the limits that will cost you an afternoon.

Guide in the comments. What did I miss?

#PubMed #NCBI #BuildInPublic
