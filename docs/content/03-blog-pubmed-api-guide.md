# How to get data out of PubMed: API keys, fetching records and the limits

*Part of the Clinical Evidence QA series. Posted on KeerthiLabs. Code: [REPO_URL]*

PubMed holds over 35 million biomedical citations, and NCBI gives you free programmatic access through a set of web services called the **E-utilities**. I used them to build the data pipeline for a clinical QA system. This is what I wish I'd had on day one: how to get a key, how to fetch different kinds of data, and the limits that matter.

All numbers below come from NCBI and NLM documentation, linked at the end, except where I say they come from my own use.

## The nine tools, and the two you'll use most

All E-utilities share one base URL: `https://eutils.ncbi.nlm.nih.gov/entrez/eutils/`. There are nine tools:

| Tool | What it does |
|---|---|
| **ESearch** | Runs a text query and returns the matching record IDs |
| **EFetch** | Returns full records for a list of IDs |
| ESummary | Returns short document summaries for a list of IDs |
| EPost | Uploads a list of IDs to NCBI's History server for later calls |
| ELink | Finds related records, or links to records in other databases |
| EInfo | Describes a database and its searchable fields |
| ESpell | Suggests spelling corrections for a query |
| ECitMatch | Matches citation strings to PubMed IDs |
| EGQuery | Counts how many results a query gets in each database |

The usual pattern is **search, then fetch**: ESearch gives you IDs, EFetch gives you the records. If you already have PMIDs (from a dataset like BioASQ, as I did), you skip straight to EFetch.

## Getting an API key

You can call the E-utilities without a key, but the rate limit is lower. To get one:

1. Sign in to your NCBI account (free to create).
2. Click your username in the top-right corner and choose **Account settings**.
3. Scroll to **API Key Management**.
4. Click **Create an API Key**.

Treat it like a password. Keep it in a `.env` file that is ignored by git, never in code, and never in a screenshot. Pass it as the `api_key` parameter. NCBI also asks you to include a contact `email` with your requests, so they can reach you if your script misbehaves.

## Fetching data

### Search for IDs

```python
import requests

BASE = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils"

r = requests.get(f"{BASE}/esearch.fcgi", params={
    "db": "pubmed",
    "term": "metformin AND type 2 diabetes[Title/Abstract]",
    "retmax": 20,
    "retmode": "json",
    "api_key": API_KEY,
    "email": EMAIL,
})
ids = r.json()["esearchresult"]["idlist"]
```

`retmax` is how many IDs to return (default 20) and `retstart` is the offset, so you can page through results.

### Fetch full records as XML

```python
r = requests.get(f"{BASE}/efetch.fcgi", params={
    "db": "pubmed",
    "id": ",".join(ids),
    "retmode": "xml",
    "api_key": API_KEY,
    "email": EMAIL,
})
xml_bytes = r.content   # use bytes, not r.text, when you parse it
```

The XML has everything: title, abstract, authors with affiliations, journal, DOI, publication types, MeSH indexing terms, chemicals and keywords. It's the richest format.

### Other formats

For PubMed, EFetch can also return plain text. Set `retmode=text` and choose a `rettype`:

- `abstract`: a human-readable abstract
- `medline`: the MEDLINE tagged format
- `uilist`: just the IDs

Which combinations are allowed varies by database, so check the parameter table in NCBI's docs before assuming.

### Lighter-weight options

If you only need titles, dates and journals for a lot of IDs, **ESummary** is smaller and faster than EFetch. If you need to go from a PubMed article to related articles or to the full text in PubMed Central, that's **ELink**.

### Big result sets: the History server

For a large search, you don't need to download the IDs and send them back. Add `usehistory=y` to ESearch, and NCBI stores the result set and returns a `WebEnv` and a `query_key`. Pass those to EFetch, together with `retstart` and `retmax`, to pull the records in pages. **EPost** does the same for a list of IDs you already have.

## The limits that matter

**Rate limit.** Without an API key you may send up to 3 requests per second. With a key, up to 10 per second. Going over 10 gets you throttled and returns HTTP **429**. If you need more than 10 per second, NLM wants you to write to their help desk with a description of your workflow, example requests, job scale and duration. They say they only make reasonable adjustments.

**Records per request.** The NLM data guide lists EFetch as returning up to 10,000 records per request. In practice, I kept batches much smaller (100 to 200 IDs). A GET request puts the IDs in the URL, and long URLs get rejected, so for big lists use a POST request or the History server. This is a practical choice, not an NCBI rule.

**Search result depth.** The generic documentation lists ESearch as returning up to 100,000 IDs per URL, with `retstart` to go beyond that. [VERIFY: I've also seen sources saying PubMed specifically cuts off paging at 10,000 results. Check this against the current NCBI docs before publishing, and if confirmed, say: for larger sets, split the query, for example by publication date range.]

**Share your key carefully.** NLM's policy says that if you build an app other people use, each person should supply their own key, so users don't share one application's bandwidth.

## Things that bit me or will bite you

**Some IDs never come back.** EFetch can return fewer records than you asked for, with no error. Retracted or invalid IDs are the usual reason. Always compare the IDs you requested with the IDs you received. (All 104 of mine came back, but I log the comparison anyway.)

**A 200 response isn't always data.** NCBI can answer with a success status and an error document. I check that the response actually contains the expected root element (`PubmedArticleSet`) before saving it.

**Rate limiting happens at the edge of your loop.** A script that is "just under 3 per second" on average can spike. Add a delay between requests, and add retries with exponential backoff for 429 and 5xx responses. Retry only those: a 400 or 404 won't fix itself.

**Your API key may not be loaded.** My pipeline ran at the unauthenticated rate because my `.env` file was never read. Log whether a key is set at the start of each run.

**Never trust the abstract field to be one string.** Structured abstracts are split into labelled sections (BACKGROUND, METHODS and so on), and text can contain inline tags such as italics or subscripts. If your parser reads only the first text node, you'll truncate sentences. Read all the text inside the element.

**Parse safely.** XML from the network should be parsed with a library that blocks entity-expansion attacks. In Python, `defusedxml` is a drop-in for the standard parser, and it supports streaming so memory stays flat on big files.

## What you do not get

- **Abstracts, not full text.** PubMed has titles and abstracts. Full text lives in PubMed Central, and only the open-access part of it can be reused freely.
- **Not every record has an abstract.** Older articles, letters and editorials often don't.
- **Licensing varies.** Abstracts have their own copyright. Check the terms before you redistribute them. In this series I publish code and numbers, not abstract text.

## A pattern that worked for me

For anything repeatable, I split the work into two steps:

1. **Download:** fetch in batches, check the response, save the **raw XML** compressed, and record which IDs are done only after the file is on disk.
2. **Parse and load:** read the saved files locally and write to a database.

This way a parser change never requires re-downloading, a crash resumes instead of restarting, and the slow, rate-limited part runs once. The full pipeline is in the repo: [REPO_URL]

## Sources

- NLM, [E-utilities usage policy and rate limits](https://support.nlm.nih.gov/kbArticle/?pn=KA-05510)
- NLM, [How to get an NCBI API key](https://support.nlm.nih.gov/kbArticle/?pn=KA-05317)
- NLM Data Guide, [The 9 E-utilities and associated parameters](https://dataguide.nlm.nih.gov/eutilities/utilities.html)
- NLM Data Guide, [E-utilities and the History server](https://dataguide.nlm.nih.gov/eutilities/history.html)
- NCBI, [E-utilities In-Depth: Parameters, Syntax and More](https://www.ncbi.nlm.nih.gov/books/NBK25499/) (check the current version for details marked VERIFY)
