# Pinecone client tests

Guide to the tests for [`clients/pinecone_client.py`](../clients/pinecone_client.py):
[`pinecone_client_test.py`](pinecone_client_test.py) and
[`pinecone_deploy_check_test.py`](pinecone_deploy_check_test.py).

There are three kinds of test:

| Kind | File | Count | Calls real Pinecone? | Runs by default? | What it proves |
|------|------|-------|----------------------|------------------|----------------|
| Unit tests | `pinecone_client_test.py` | 33 | No | Yes | The client calls the Pinecone SDK with the right methods and arguments (checked against the installed SDK's real signatures), and handles errors and edge cases |
| Live round trip | `pinecone_client_test.py` | 1 | Yes: creates, writes, deletes | No, needs `PINECONE_TEST_INDEX` (use `clinical-qa-pytest`) | Create, upsert, fetch, search and delete work end to end against a real **test** index |
| Deploy check | `pinecone_deploy_check_test.py` | 5 | Yes: **read-only** | No, needs `PINECONE_DEPLOY_INDEX` | The production index is there, has the right schema, holds documents, and search returns the expected result |

Which to run when:

![Which Pinecone test to run when](diagrams/pinecone_test_overview.svg)

<sub>Source: [`diagrams/pinecone_test_overview.mmd`](diagrams/pinecone_test_overview.mmd)</sub>

## Running them

Unit tests only (the live test is skipped):

```bash
uv run pytest tests/pinecone_client_test.py -v
```

Deploy check against the production index (read-only). `PINECONE_API_KEY` can come from `.env`:

```bash
PINECONE_DEPLOY_INDEX=clinical-qa uv run pytest tests/pinecone_deploy_check_test.py -v
```

Unit tests plus the live round trip:

```bash
PINECONE_TEST_INDEX=clinical-qa-pytest uv run pytest tests/pinecone_client_test.py -v
```

> Point `PINECONE_TEST_INDEX` at a dedicated test index, never at `clinical-qa`.
> If the index does not exist, the test creates it with **8 dimensions**, which
> is useless for real 768-dim MedCPT vectors.

## How the unit tests work

The unit tests never talk to Pinecone. The `sdk` fixture swaps the `Pinecone`
class inside `clients.pinecone_client` for a fake that records every call.

The fake is built with `create_autospec` from the **real SDK classes**:
`Pinecone`, its `.indexes` (`Indexes`), the index handle from `.index()`
(`Index`) and that handle's `.documents` (`Documents`). So it behaves like the
real SDK's *interface*: calling a method that does not exist raises
`AttributeError`, and passing a wrong or misspelled argument raises
`TypeError`. If a `pinecone` upgrade renames something the client uses, the
unit tests fail. A plain `MagicMock` would accept anything and stay green.

What the fake does **not** reproduce is Pinecone's *behaviour*: return values
are whatever the test sets up. That is what the live round trip and the deploy
check are for.

Each test then:

1. **Arranges** the fake's answers, e.g. "the index does not exist" or "the index becomes ready on the third check".
2. **Acts** by calling one `PineconeClient` method.
3. **Asserts** on what the client sent to the fake SDK (method, arguments, namespace), or on the error it raised.

![How a unit test works: arrange, act, assert against the autospec fake](diagrams/pinecone_unit_test_flow.svg)

<sub>Source: [`diagrams/pinecone_unit_test_flow.mmd`](diagrams/pinecone_unit_test_flow.mmd)</sub>

Fixtures used throughout:

| Fixture | What it gives the test |
|---------|------------------------|
| `sdk` | The autospec fake SDK instance. Defaults: the index exists and reports ready. `sdk.factory` is the fake `Pinecone` class itself, used to check which API key was passed |
| `client` | `PineconeClient(index_name="test-index", namespace="ns", api_key="key")` wired to the fake SDK |

`DOCS` is two tiny documents (`_id` "1" and "2", 2-dim embeddings) used as upsert input.

## What each unit test checks

### Construction (3 tests)

| Test | Scenario | Expected |
|------|----------|----------|
| `test_init_uses_explicit_api_key` | `api_key="explicit"` passed | SDK created with that key; namespace defaults to `"default"`, fields to `text` / `embeddings` |
| `test_init_reads_api_key_from_env` | No key passed, `PINECONE_API_KEY=from-env` | SDK created with `from-env` |
| `test_init_without_api_key_raises` | No key anywhere | `ValueError("...API key missing...")` |

### Index management (12 tests)

| Test | Scenario | Expected |
|------|----------|----------|
| `test_index_exists` (×2: True, False) | SDK says the index does / does not exist | Returns the same bool; asked about `test-index` |
| `test_create_index_builds_schema_when_missing` | Index missing | `indexes.create` called once, with a schema identical to what the real `SchemaBuilder` builds for `text` (full-text) + `embeddings` (768, dotproduct). Then waits for readiness |
| `test_create_index_uses_custom_field_names` | Client built with `text_field="body"`, `vector_field="vec"` | Schema uses `body` and `vec`, with the given dimension and metric |
| `test_create_index_skips_create_when_index_exists` | Index already there | `indexes.create` never called |
| `test_create_index_without_wait_does_not_poll` | `wait_until_ready=False` | `indexes.describe` never called |
| `test_wait_until_ready_polls_until_ready` | Index reports not ready, not ready, ready | 3 status checks, 2 sleeps of `poll_interval` (sleep is faked, so the test is instant) |
| `test_wait_until_ready_times_out` | Never ready; fake clock jumps 0s → 5s → 11s with a 10s timeout | `TimeoutError` naming the index |
| `test_delete_index_deletes_and_resets_handle` | Index exists and its handle is cached | `indexes.delete` called; cached handle cleared |
| `test_delete_index_is_noop_when_missing` | Index missing | `indexes.delete` never called, no error |
| `test_index_property_opens_once_and_caches` | `client.index` read twice | Same object both times; `pc.index()` called only once |
| `test_index_property_raises_when_index_missing` | Index missing | `RuntimeError` telling you to call `create_index()` |

The `create_index` decision path these tests cover:

![create_index decision path](diagrams/pinecone_create_index_flow.svg)

<sub>Source: [`diagrams/pinecone_create_index_flow.mmd`](diagrams/pinecone_create_index_flow.mmd)</sub>

### Documents (12 tests)

| Test | Scenario | Expected SDK call |
|------|----------|-------------------|
| `test_upsert_documents_uses_batch_upsert` | Upsert `DOCS` (given as an iterator), batch size 10 | `documents.batch_upsert(namespace="ns", documents=DOCS, batch_size=10, show_progress=False)`; returns the SDK result unchanged |
| `test_upsert_documents_namespace_override` | `namespace="other"` | Upsert goes to `other`, not the default |
| `test_search_builds_dense_vector_query` | `search((0.1, 0.2), top_k=3)` | `score_by=[{"type": "dense_vector", "fields": ["embeddings"], "values": [0.1, 0.2]}]`, `include_fields=["text"]`, `filter=None` |
| `test_search_passes_fields_filter_and_namespace` | Custom fields, `{"year": {"$gte": 2015}}` filter, namespace | All three passed through unchanged |
| `test_search_accepts_numpy_vector` | Query vector is a numpy array | Sent as a plain list `[0.5, 0.25]` |
| `test_fetch_documents` | Fetch ids `("1", "2")`, fields `["text"]` | `documents.fetch(namespace="ns", ids=["1", "2"], include_fields=["text"])` |
| `test_fetch_documents_defaults_to_all_fields` | No fields given | `include_fields=None`, which means every field |
| `test_delete_documents_by_ids` | Delete ids `("1", "2")` | `documents.delete(namespace="ns", ids=["1", "2"], delete_all=False)` |
| `test_delete_documents_delete_all` | `delete_all=True` | `documents.delete(..., ids=None, delete_all=True)` |
| `test_delete_documents_requires_ids_or_delete_all` (×2: `None`, `[]`) | Neither ids nor `delete_all` | `ValueError`, and **nothing** is deleted. This guards against wiping a namespace by accident |
| `test_document_calls_fail_when_index_missing` | Index missing, then upsert or search | `RuntimeError` instead of a confusing SDK error |

### Read-only helpers (5 tests)

These methods exist for the deploy check.

| Test | Scenario | Expected |
|------|----------|----------|
| `test_describe_index` | `describe_index()` | Returns `indexes.describe(name="test-index")` unchanged |
| `test_count_documents_reads_namespace_record_count` | Namespace reports 104 records | Returns 104; asked via `describe_namespace(name="ns")` |
| `test_count_documents_treats_missing_count_as_zero` | `record_count` is `None` | Returns 0 |
| `test_count_documents_is_zero_for_missing_namespace` | Pinecone raises `NotFoundError` (namespace never written to) | Returns 0 instead of raising |
| `test_list_document_ids_stops_at_limit` | 5 ids available, `limit=2` | `["0", "1"]`, and `limit=2` is passed to `documents.list` |

### The fake itself (1 test)

| Test | Scenario | Expected |
|------|----------|----------|
| `test_fake_sdk_rejects_calls_the_real_sdk_would_reject` | Call `documents.search(..., bogus=True)` and `indexes.no_such_method()` on the fake | `TypeError` and `AttributeError`. If this ever passes silently, the fake has stopped checking signatures and the other tests are weaker than they look |

## The live round trip

`test_live_round_trip` is the only test that proves the client works against
real Pinecone. The unit tests only prove it *sends* what we expect.

It writes into a fresh namespace `pytest-<random 8 hex>`, so it never touches
existing data. It uses 3 documents with 8-dim one-hot embeddings: doc `"i"` has
a `1.0` at position `i`, which makes the expected search winner unambiguous.

Pinecone writes are eventually consistent: a document may not be searchable
straight after upsert. So each check goes through `_wait_for`, which retries
every 2 seconds for up to 60 seconds before failing.

![Live round trip sequence](diagrams/pinecone_live_round_trip.svg)

<sub>Source: [`diagrams/pinecone_live_round_trip.mmd`](diagrams/pinecone_live_round_trip.mmd)</sub>

What it does **not** clean up: the test index itself. It is reused on the next
run, so `create_index` is fast after the first time.

> Verified on 2026-12-11 against `clinical-qa-pytest`: passed in 14 s, and
> afterwards the index held no namespaces, so cleanup worked. An earlier
> version of this test read responses the wrong way (looping over the search
> response, `match["_id"]`). Real responses are not iterable: results are in
> `.matches` (search) and `.documents`, a dict keyed by id (fetch), and fields
> are read with `.id` and `.get(field)`. The test was fixed before its first run.

## The deploy check

[`pinecone_deploy_check_test.py`](pinecone_deploy_check_test.py) checks the
**real index the app uses**, before or right after a deploy. It only reads:
nothing is created, written or deleted, so it is safe to point at production.

Every test in the file is skipped unless `PINECONE_DEPLOY_INDEX` and
`PINECONE_API_KEY` are set. Settings, from the environment or `.env`:

| Variable | Default | Meaning |
|----------|---------|---------|
| `PINECONE_DEPLOY_INDEX` | (none, required) | Index to check, e.g. `clinical-qa` |
| `PINECONE_DEPLOY_NAMESPACE` | `test` | Namespace the app searches |
| `PINECONE_DEPLOY_DIMENSION` | `768` | Expected embedding dimension (MedCPT) |
| `PINECONE_DEPLOY_METRIC` | `dotproduct` | Expected similarity metric |
| `PINECONE_DEPLOY_MIN_DOCS` | `1` | Minimum documents expected in the namespace |

| Test | Checks | Catches |
|------|--------|---------|
| `test_index_exists_and_is_ready` | Index exists and `status.ready` | Wrong index name, index deleted, still initialising |
| `test_schema_matches_the_app` | `embeddings` field is 768-dim `dotproduct`; `text` field is full-text searchable | Index built for another embedding model or metric, renamed fields |
| `test_namespace_has_documents` | Namespace holds at least `MIN_DOCS` documents | Wrong namespace, empty or never-loaded corpus |
| `test_stored_embeddings_have_the_right_dimension` | A sampled document's stored vector has 768 values | Documents upserted with a different model |
| `test_search_finds_a_document_by_its_own_embedding` | Searching with a document's own vector returns that document first, with its text | Broken search path: query format, namespace, response handling |

The search check does not load MedCPT. It takes the first document in the
namespace, reads its stored embedding and searches with it. A working index
must return that same document as the top match. On `clinical-qa` / `test`,
document `10956665` comes back first with score ≈ 82.8, and the next best
scores ≈ 72.9.

![Deploy check sequence](diagrams/pinecone_deploy_check.svg)

<sub>Source: [`diagrams/pinecone_deploy_check.mmd`](diagrams/pinecone_deploy_check.mmd)</sub>

Verified on 2026-12-11: all 5 pass against `clinical-qa` / `test` (104
documents). With deliberately wrong settings (`DIMENSION=384`, a namespace that
does not exist) they fail with readable messages, such as
`'embeddings' has dimension 768, the app embeds 384.` and
`Namespace 'nope-empty' has 0 documents, expected at least 1.`

## What these tests do not cover

- **Real embeddings and retrieval quality.** No test loads MedCPT or checks that a real question finds relevant articles. The deploy check proves search *works*, not that it is *good*. That belongs in the evaluation suite.
- **Pinecone's behaviour in unit tests.** The autospec fake checks method names and arguments, not what Pinecone returns. Response shapes are covered only by the deploy check (read paths) and the live round trip (write paths).
- **`delete_index` against real Pinecone.** It is only unit-tested, on purpose: the live test never deletes an index.
- **Partial upsert failures.** `batch_upsert` reports failed batches in its result instead of raising. The client passes that result back unchanged, and no test simulates a failed batch.
- **`etl/prepare_pinecone_documents.py`.** Tested separately in [`prepare_pinecone_documents_test.py`](prepare_pinecone_documents_test.py), with a fake encoder instead of MedCPT.

## Editing the diagrams

The images in [`diagrams/`](diagrams/) are SVGs generated from the Mermaid
sources (`.mmd`) next to them, so they show in any Markdown viewer. To change a
diagram, edit its `.mmd` file and regenerate the SVG from the project root:

```bash
npx -y @mermaid-js/mermaid-cli -i tests/diagrams/pinecone_deploy_check.mmd -o tests/diagrams/pinecone_deploy_check.svg -b white -c tests/diagrams/mermaid-config.json
```

`mermaid-config.json` turns off HTML labels so the SVG text is plain `<text>`,
which every viewer can draw. The first run downloads mermaid-cli and a headless
Chromium.
