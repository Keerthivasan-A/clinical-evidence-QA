"""Tests for clients/pinecone_client.py.

Unit tests replace the Pinecone SDK with mocks built by create_autospec from
the real SDK classes, so they run offline, check exactly what the client sends
to the SDK, and fail if the client calls an SDK method or parameter that does
not exist in the installed pinecone version.

The live test at the bottom talks to a real Pinecone project. It is skipped
unless PINECONE_API_KEY and PINECONE_TEST_INDEX are set; it creates that index
(8-dim, dotproduct) if missing, works in a throwaway namespace and empties it
at the end. Never point PINECONE_TEST_INDEX at a production index.
"""

import os
import time
import uuid
from unittest.mock import MagicMock, create_autospec

import pytest
from pinecone.client.documents import Documents
from pinecone.client.indexes import Indexes
from pinecone.errors import NotFoundError
from pinecone.index import Index

import clients.pinecone_client as pinecone_client
from clients.pinecone_client import PineconeClient

DOCS = [
    {"_id": "1", "doi": "10.1/a", "text": "alpha", "year": 2000, "embeddings": [1.0, 0.0]},
    {"_id": "2", "doi": "10.1/b", "text": "beta", "year": 2010, "embeddings": [0.0, 1.0]},
]


RealPinecone = pinecone_client.Pinecone


@pytest.fixture
def sdk(monkeypatch):
    """Replace the Pinecone class with an autospec mock; return the mock SDK instance.

    Every piece is specced from the real SDK class it stands in for:
    Pinecone -> .indexes (Indexes) and .index() (Index) -> .documents (Documents).
    A call with a wrong method name or argument raises, as the real SDK would.
    """
    instance = create_autospec(RealPinecone, instance=True)
    instance.indexes = create_autospec(Indexes, instance=True)
    instance.indexes.exists.return_value = True
    instance.indexes.describe.return_value = MagicMock(name="IndexModel")
    instance.indexes.describe.return_value.status.ready = True

    index_handle = create_autospec(Index, instance=True)
    index_handle.documents = create_autospec(Documents, instance=True)
    instance.index.return_value = index_handle

    factory = create_autospec(RealPinecone, return_value=instance)
    monkeypatch.setattr(pinecone_client, "Pinecone", factory)
    instance.factory = factory
    return instance


@pytest.fixture
def client(sdk):
    return PineconeClient(index_name="test-index", namespace="ns", api_key="key")


# --------------------------------------------------------------------------- #
# Construction
# --------------------------------------------------------------------------- #
def test_init_uses_explicit_api_key(sdk):
    client = PineconeClient(index_name="idx", api_key="explicit")
    sdk.factory.assert_called_once_with(api_key="explicit")
    assert client.namespace == "default"
    assert (client.text_field, client.vector_field) == ("text", "embeddings")


def test_init_reads_api_key_from_env(sdk, monkeypatch):
    monkeypatch.setenv("PINECONE_API_KEY", "from-env")
    PineconeClient(index_name="idx")
    sdk.factory.assert_called_once_with(api_key="from-env")


def test_init_without_api_key_raises(sdk, monkeypatch):
    monkeypatch.delenv("PINECONE_API_KEY", raising=False)
    with pytest.raises(ValueError, match="API key missing"):
        PineconeClient(index_name="idx")


# --------------------------------------------------------------------------- #
# Index management
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize("exists", [True, False])
def test_index_exists(client, sdk, exists):
    sdk.indexes.exists.return_value = exists
    assert client.index_exists() is exists
    sdk.indexes.exists.assert_called_with(name="test-index")


def test_create_index_builds_schema_when_missing(client, sdk):
    sdk.indexes.exists.return_value = False

    client.create_index(dimension=768, metric="dotproduct")

    sdk.indexes.create.assert_called_once()
    kwargs = sdk.indexes.create.call_args.kwargs
    assert kwargs["name"] == "test-index"
    # Compare against the schema the real SchemaBuilder produces for the same fields.
    expected = (
        pinecone_client.SchemaBuilder()
        .add_string_field(name="text", full_text_search={})
        .add_dense_vector_field(name="embeddings", dimension=768, metric="dotproduct")
        .build()
    )
    assert kwargs["schema"] == expected
    sdk.indexes.describe.assert_called_with(name="test-index")


def test_create_index_uses_custom_field_names(sdk):
    sdk.indexes.exists.return_value = False
    client = PineconeClient("idx", api_key="k", text_field="body", vector_field="vec")

    client.create_index(dimension=4, metric="cosine", wait_until_ready=False)

    schema = sdk.indexes.create.call_args.kwargs["schema"]
    expected = (
        pinecone_client.SchemaBuilder()
        .add_string_field(name="body", full_text_search={})
        .add_dense_vector_field(name="vec", dimension=4, metric="cosine")
        .build()
    )
    assert schema == expected


def test_create_index_skips_create_when_index_exists(client, sdk):
    sdk.indexes.exists.return_value = True
    client.create_index()
    sdk.indexes.create.assert_not_called()


def test_create_index_without_wait_does_not_poll(client, sdk):
    sdk.indexes.exists.return_value = False
    client.create_index(wait_until_ready=False)
    sdk.indexes.describe.assert_not_called()


def test_wait_until_ready_polls_until_ready(client, sdk, monkeypatch):
    statuses = [MagicMock(status=MagicMock(ready=r)) for r in (False, False, True)]
    sdk.indexes.describe.side_effect = statuses
    sleeps = []
    monkeypatch.setattr(time, "sleep", sleeps.append)

    client.wait_until_ready(poll_interval=0.5, timeout=60)

    assert sdk.indexes.describe.call_count == 3
    assert sleeps == [0.5, 0.5]


def test_wait_until_ready_times_out(client, sdk, monkeypatch):
    sdk.indexes.describe.return_value.status.ready = False
    clock = iter([0.0, 5.0, 11.0])  # deadline is 0 + 10
    monkeypatch.setattr(time, "monotonic", lambda: next(clock))
    monkeypatch.setattr(time, "sleep", lambda _: None)

    with pytest.raises(TimeoutError, match="test-index"):
        client.wait_until_ready(poll_interval=1, timeout=10)


def test_delete_index_deletes_and_resets_handle(client, sdk):
    _ = client.index  # open and cache the handle
    client.delete_index()
    sdk.indexes.delete.assert_called_once_with(name="test-index")
    assert client._index is None


def test_delete_index_is_noop_when_missing(client, sdk):
    sdk.indexes.exists.return_value = False
    client.delete_index()
    sdk.indexes.delete.assert_not_called()


def test_index_property_opens_once_and_caches(client, sdk):
    first = client.index
    second = client.index
    assert first is second is sdk.index.return_value
    sdk.index.assert_called_once_with(name="test-index")


def test_index_property_raises_when_index_missing(client, sdk):
    sdk.indexes.exists.return_value = False
    with pytest.raises(RuntimeError, match="create_index"):
        _ = client.index


# --------------------------------------------------------------------------- #
# Documents
# --------------------------------------------------------------------------- #
def documents_api(sdk):
    return sdk.index.return_value.documents


def test_upsert_documents_uses_batch_upsert(client, sdk):
    result = client.upsert_documents(iter(DOCS), batch_size=10, show_progress=False)

    documents_api(sdk).batch_upsert.assert_called_once_with(
        namespace="ns", documents=DOCS, batch_size=10, show_progress=False
    )
    assert result is documents_api(sdk).batch_upsert.return_value


def test_upsert_documents_namespace_override(client, sdk):
    client.upsert_documents(DOCS, namespace="other")
    assert documents_api(sdk).batch_upsert.call_args.kwargs["namespace"] == "other"


def test_search_builds_dense_vector_query(client, sdk):
    result = client.search((0.1, 0.2), top_k=3)

    documents_api(sdk).search.assert_called_once_with(
        namespace="ns",
        top_k=3,
        score_by=[{"type": "dense_vector", "fields": ["embeddings"], "values": [0.1, 0.2]}],
        include_fields=["text"],
        filter=None,
    )
    assert result is documents_api(sdk).search.return_value


def test_search_passes_fields_filter_and_namespace(client, sdk):
    client.search(
        [1.0],
        include_fields=("text", "doi"),
        filter={"year": {"$gte": 2015}},
        namespace="other",
    )
    kwargs = documents_api(sdk).search.call_args.kwargs
    assert kwargs["include_fields"] == ["text", "doi"]
    assert kwargs["filter"] == {"year": {"$gte": 2015}}
    assert kwargs["namespace"] == "other"


def test_search_accepts_numpy_vector(client, sdk):
    np = pytest.importorskip("numpy")
    client.search(np.array([0.5, 0.25]))
    values = documents_api(sdk).search.call_args.kwargs["score_by"][0]["values"]
    assert values == [0.5, 0.25]


def test_fetch_documents(client, sdk):
    result = client.fetch_documents(("1", "2"), include_fields=["text"])
    documents_api(sdk).fetch.assert_called_once_with(
        namespace="ns", ids=["1", "2"], include_fields=["text"]
    )
    assert result is documents_api(sdk).fetch.return_value


def test_fetch_documents_defaults_to_all_fields(client, sdk):
    client.fetch_documents(["1"], namespace="other")
    documents_api(sdk).fetch.assert_called_once_with(
        namespace="other", ids=["1"], include_fields=None
    )


def test_delete_documents_by_ids(client, sdk):
    client.delete_documents(ids=("1", "2"))
    documents_api(sdk).delete.assert_called_once_with(
        namespace="ns", ids=["1", "2"], delete_all=False
    )


def test_delete_documents_delete_all(client, sdk):
    client.delete_documents(delete_all=True, namespace="other")
    documents_api(sdk).delete.assert_called_once_with(
        namespace="other", ids=None, delete_all=True
    )


@pytest.mark.parametrize("ids", [None, []])
def test_delete_documents_requires_ids_or_delete_all(client, sdk, ids):
    with pytest.raises(ValueError, match="delete_all"):
        client.delete_documents(ids=ids)
    documents_api(sdk).delete.assert_not_called()


def test_count_documents_reads_namespace_record_count(client, sdk):
    sdk.index.return_value.describe_namespace.return_value.record_count = 104
    assert client.count_documents() == 104
    sdk.index.return_value.describe_namespace.assert_called_once_with(name="ns")


def test_count_documents_treats_missing_count_as_zero(client, sdk):
    sdk.index.return_value.describe_namespace.return_value.record_count = None
    assert client.count_documents(namespace="other") == 0


def test_count_documents_is_zero_for_missing_namespace(client, sdk):
    sdk.index.return_value.describe_namespace.side_effect = NotFoundError("No namespace")
    assert client.count_documents() == 0


def test_list_document_ids_stops_at_limit(client, sdk):
    records = [MagicMock(id=str(i)) for i in range(5)]
    documents_api(sdk).list.return_value = iter(records)

    assert client.list_document_ids(limit=2) == ["0", "1"]
    documents_api(sdk).list.assert_called_once_with(namespace="ns", limit=2)


def test_describe_index(client, sdk):
    assert client.describe_index() is sdk.indexes.describe.return_value
    sdk.indexes.describe.assert_called_with(name="test-index")


def test_fake_sdk_rejects_calls_the_real_sdk_would_reject(sdk):
    """Guards the guard: the autospec fake must refuse unknown methods and arguments."""
    with pytest.raises(TypeError):
        sdk.index().documents.search(namespace="ns", top_k=1, score_by=[], bogus=True)
    with pytest.raises(AttributeError):
        sdk.indexes.no_such_method()


def test_document_calls_fail_when_index_missing(client, sdk):
    sdk.indexes.exists.return_value = False
    with pytest.raises(RuntimeError):
        client.upsert_documents(DOCS)
    with pytest.raises(RuntimeError):
        client.search([1.0])


# --------------------------------------------------------------------------- #
# Live test against a real Pinecone index (opt-in)
# --------------------------------------------------------------------------- #
def _wait_for(condition, timeout=60, interval=2):
    """Poll until condition() is truthy; Pinecone writes are eventually consistent."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        value = condition()
        if value:
            return value
        time.sleep(interval)
    raise AssertionError("condition not met before timeout")


@pytest.mark.skipif(
    not (os.environ.get("PINECONE_API_KEY") and os.environ.get("PINECONE_TEST_INDEX")),
    reason="PINECONE_API_KEY and PINECONE_TEST_INDEX not set",
)
def test_live_round_trip():
    namespace = f"pytest-{uuid.uuid4().hex[:8]}"
    client = PineconeClient(index_name=os.environ["PINECONE_TEST_INDEX"], namespace=namespace)
    client.create_index(dimension=8, metric="dotproduct")
    assert client.index_exists()

    docs = [
        {"_id": str(i), "doi": f"10.0/{i}", "text": f"document {i}", "year": 2000 + i,
         "embeddings": [1.0 if j == i else 0.0 for j in range(8)]}
        for i in range(3)
    ]
    try:
        result = client.upsert_documents(docs, show_progress=False)
        assert not result.has_errors

        def fetched_ids():
            return set(client.fetch_documents(["0", "1", "2"]).documents)

        _wait_for(lambda: fetched_ids() == {"0", "1", "2"})

        def top_match():
            matches = client.search([0, 1.0, 0, 0, 0, 0, 0, 0], top_k=1).matches
            return matches[0] if matches else None

        best = _wait_for(top_match)
        assert best.id == "1"
        assert best.get("text") == "document 1"

        client.delete_documents(ids=["0"])
        _wait_for(lambda: fetched_ids() == {"1", "2"})
    finally:
        client.delete_documents(delete_all=True)
