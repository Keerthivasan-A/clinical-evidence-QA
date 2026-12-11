"""Read-only deployment check of the real Pinecone index the app uses.

Run before (or right after) a deploy to confirm the production index is usable.
These tests only read: they never create, upsert or delete anything.

Skipped unless PINECONE_DEPLOY_INDEX is set. Settings (environment or .env):

    PINECONE_API_KEY            required
    PINECONE_DEPLOY_INDEX       index to check, e.g. clinical-qa
    PINECONE_DEPLOY_NAMESPACE   namespace the app searches (default: test)
    PINECONE_DEPLOY_DIMENSION   expected embedding dimension (default: 768)
    PINECONE_DEPLOY_METRIC      expected similarity metric (default: dotproduct)
    PINECONE_DEPLOY_MIN_DOCS    minimum documents in the namespace (default: 1)

Run:
    PINECONE_DEPLOY_INDEX=clinical-qa uv run pytest tests/pinecone_deploy_check_test.py -v
"""

import os

import pytest

from clients.pinecone_client import PineconeClient

INDEX = os.environ.get("PINECONE_DEPLOY_INDEX")
NAMESPACE = os.environ.get("PINECONE_DEPLOY_NAMESPACE", "test")
DIMENSION = int(os.environ.get("PINECONE_DEPLOY_DIMENSION", "768"))
METRIC = os.environ.get("PINECONE_DEPLOY_METRIC", "dotproduct")
MIN_DOCS = int(os.environ.get("PINECONE_DEPLOY_MIN_DOCS", "1"))

pytestmark = pytest.mark.skipif(
    not (INDEX and os.environ.get("PINECONE_API_KEY")),
    reason="PINECONE_DEPLOY_INDEX and PINECONE_API_KEY not set",
)


@pytest.fixture(scope="module")
def client():
    """One client for the whole module. Construction itself checks the API key."""
    return PineconeClient(index_name=INDEX, namespace=NAMESPACE)


@pytest.fixture(scope="module")
def sample_document(client):
    """The first document in the namespace, with its stored embedding."""
    ids = client.list_document_ids(limit=1)
    if not ids:
        pytest.fail(f"Namespace '{NAMESPACE}' has no documents to sample.")
    documents = client.fetch_documents(ids, include_fields=[client.vector_field]).documents
    return documents[ids[0]]


def test_index_exists_and_is_ready(client):
    assert client.index_exists(), f"Index '{INDEX}' does not exist."
    status = client.describe_index().status
    assert status.ready, f"Index '{INDEX}' is not ready (state: {status.state})."


def test_schema_matches_the_app(client):
    fields = client.describe_index().schema.fields

    assert client.vector_field in fields, (
        f"No '{client.vector_field}' field; index has {sorted(fields)}."
    )
    vector = fields[client.vector_field]
    assert vector.dimension == DIMENSION, (
        f"'{client.vector_field}' has dimension {vector.dimension}, the app embeds {DIMENSION}."
    )
    assert vector.metric == METRIC, (
        f"'{client.vector_field}' uses metric '{vector.metric}', expected '{METRIC}'."
    )

    assert client.text_field in fields, f"No '{client.text_field}' field; index has {sorted(fields)}."
    assert fields[client.text_field].full_text_search is not None, (
        f"'{client.text_field}' is not full-text searchable."
    )


def test_namespace_has_documents(client):
    count = client.count_documents()
    assert count >= MIN_DOCS, (
        f"Namespace '{NAMESPACE}' has {count} documents, expected at least {MIN_DOCS}."
    )


def test_stored_embeddings_have_the_right_dimension(sample_document, client):
    embedding = sample_document.get(client.vector_field)
    assert embedding is not None, f"Document {sample_document.id} has no stored embedding."
    assert len(embedding) == DIMENSION


def test_search_finds_a_document_by_its_own_embedding(sample_document, client):
    """Searching with a document's own vector must return that document first.

    Exercises the real search path (score_by, namespace, response shape)
    without loading an embedding model.
    """
    embedding = sample_document.get(client.vector_field)
    result = client.search(embedding, top_k=3)

    assert result.matches, "Search returned no matches."
    top = result.matches[0]
    assert top.id == sample_document.id, (
        f"Expected {sample_document.id} first, got {[m.id for m in result.matches]}."
    )
    assert top.get(client.text_field), "Top match came back without its text."
