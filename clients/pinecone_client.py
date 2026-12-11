"""Pinecone client for the clinical-evidence-QA document index.

Wraps the Pinecone SDK (>= 10.3, documents API) behind a small class that knows
one index: it can create the index, upsert prepared documents, search them by a
dense query vector, fetch and delete them.

Documents are prepared for upsert by
``etl.prepare_pinecone_documents.prepare_documents``; see that module for the
document shape.

Example:
    # >>> from clients.pinecone_client import PineconeClient
    # >>> pc = PineconeClient(index_name="clinical-qa", namespace="test")
    # >>> pc.create_index(dimension=768, metric="dotproduct")
    # >>> pc.upsert_documents(documents)
    # >>> result = pc.search(query_embedding, top_k=3)
    # >>> [(m.id, m.score) for m in result.matches]
    [('15798210', 67.29), ('11007777', 63.28), ('26354892', 63.02)]
"""

import os
import time
from typing import Any, Mapping, Sequence

import dotenv
from pinecone import Pinecone, SchemaBuilder
from pinecone.errors import NotFoundError

dotenv.load_dotenv()

DEFAULT_TEXT_FIELD = "text"
DEFAULT_VECTOR_FIELD = "embeddings"


class PineconeClient:
    """Client for one Pinecone index holding PubMed documents.

    Args:
        index_name: Name of the Pinecone index, e.g. ``"clinical-qa"``.
        namespace: Default namespace used by every method that takes an
            optional ``namespace`` argument.
        api_key: Pinecone API key. Defaults to the ``PINECONE_API_KEY``
            environment variable (also read from ``.env``).
        text_field: Name of the full-text-searchable string field.
        vector_field: Name of the dense vector field holding the embeddings.

    Raises:
        ValueError: If no API key is given and ``PINECONE_API_KEY`` is unset.
    """

    def __init__(
            self,
            index_name: str,
            namespace: str = "default",
            api_key: str | None = None,
            text_field: str = DEFAULT_TEXT_FIELD,
            vector_field: str = DEFAULT_VECTOR_FIELD,
    ):
        api_key = api_key or os.environ.get("PINECONE_API_KEY")
        if not api_key:
            raise ValueError("Pinecone API key missing: pass api_key or set PINECONE_API_KEY.")

        self.pc = Pinecone(api_key=api_key)
        self.index_name = index_name
        self.namespace = namespace
        self.text_field = text_field
        self.vector_field = vector_field
        self._index = None

    # ------------------------------------------------------------------ #
    # Index management
    # ------------------------------------------------------------------ #
    def index_exists(self) -> bool:
        """Return True if the index exists in the Pinecone project."""
        return self.pc.indexes.exists(name=self.index_name)

    def create_index(
            self,
            dimension: int = 768,
            metric: str = "dotproduct",
            wait_until_ready: bool = True,
            poll_interval: float = 2.0,
            timeout: float = 300.0,
    ) -> None:
        """Create the index if it does not exist yet.

        The index schema has two fields:

        * ``text_field``   - string, full-text searchable.
        * ``vector_field`` - dense vector of ``dimension`` floats scored with ``metric``.

        Any other field on an upserted document (``_id``, ``doi``, ``year``...)
        is stored as-is and can be returned or filtered on.

        Args:
            dimension: Length of the embedding vectors (768 for MedCPT).
            metric: ``"dotproduct"``, ``"cosine"`` or ``"Euclidean"``. MedCPT
                is trained for dot product.
            wait_until_ready: Block until the index reports ready.
            poll_interval: Seconds between readiness checks.
            timeout: Seconds to wait for readiness before raising.

        Raises:
            TimeoutError: If the index is not ready within ``timeout`` seconds.
        """
        if not self.index_exists():
            schema = (
                SchemaBuilder()
                .add_string_field(name=self.text_field, full_text_search={})
                .add_dense_vector_field(name=self.vector_field, dimension=dimension, metric=metric)
                .build()
            )
            self.pc.indexes.create(name=self.index_name, schema=schema)

        if wait_until_ready:
            self.wait_until_ready(poll_interval=poll_interval, timeout=timeout)

    def wait_until_ready(self, poll_interval: float = 2.0, timeout: float = 300.0) -> None:
        """Poll the index status until it is ready.

        Raises:
            TimeoutError: If the index is not ready within ``timeout`` seconds.
        """
        deadline = time.monotonic() + timeout
        while not self.pc.indexes.describe(name=self.index_name).status.ready:
            if time.monotonic() > deadline:
                raise TimeoutError(f"Index '{self.index_name}' not ready after {timeout}s.")
            time.sleep(poll_interval)

    def delete_index(self) -> None:
        """Delete the whole index. Irreversible: all namespaces and documents are lost."""
        if self.index_exists():
            self.pc.indexes.delete(name=self.index_name)
        self._index = None

    @property
    def index(self):
        """The Pinecone index handle, opened lazily on first use.

        Raises:
            RuntimeError: If the index does not exist (call ``create_index`` first).
        """
        if self._index is None:
            if not self.index_exists():
                raise RuntimeError(
                    f"Index '{self.index_name}' does not exist; call create_index() first."
                )
            self._index = self.pc.index(name=self.index_name)
        return self._index

    # ------------------------------------------------------------------ #
    # Documents
    # ------------------------------------------------------------------ #
    def upsert_documents(
            self,
            documents: Sequence[Mapping[str, Any]],
            namespace: str | None = None,
            batch_size: int = 50,
            show_progress: bool = True,
    ):
        """Insert or overwrite documents in the index.

        Args:
            documents: Documents as produced by ``prepare_documents``. Each is a
                dict with a unique ``"_id"``, the ``text_field`` string, the
                ``vector_field`` list of floats and any extra metadata::

                    {"_id": "10956665", "doi": "10.1074/jbc.M006753200",
                     "text": "Aspartyl beta-hydroxylase ...", "year": 2000,
                     "embeddings": [0.12, -0.03, ...]}   # 768 floats

                A document whose ``_id`` already exists is replaced.
            namespace: Target namespace; defaults to ``self.namespace``.
            batch_size: Documents per request. Batches are sent in parallel.
            show_progress: Show a progress bar while uploading.

        Returns:
            The SDK's ``BatchResult``. Failed batches do not raise: check
            ``result.has_errors`` and retry ``result.failed_items``.
        """
        return self.index.documents.batch_upsert(
            namespace=namespace or self.namespace,
            documents=list(documents),
            batch_size=batch_size,
            show_progress=show_progress,
        )

    def search(
            self,
            query_embedding: Sequence[float],
            top_k: int = 5,
            include_fields: Sequence[str] | None = None,
            filter: Mapping[str, Any] | None = None,
            namespace: str | None = None,
    ):
        """Find the documents whose embeddings score highest against a query vector.

        Args:
            query_embedding: Dense query vector, same dimension as the index
                (embed the query with the matching query encoder, e.g.
                ``ncbi/MedCPT-Query-Encoder``). A torch/numpy vector must be
                converted with ``.tolist()`` first.
            top_k: Number of matches to return.
            include_fields: Fields to return with each match. Defaults to
                ``[text_field]``; pass ``["*"]`` for every stored field.
            filter: Optional metadata filter, e.g. ``{"year": {"$gte": 2015}}``.
            namespace: Namespace to search; defaults to ``self.namespace``.

        Returns:
            ``SearchDocumentsResponse``. Its ``.matches`` list holds the
            documents, the best first (the response itself is not iterable).
            Each match has ``.id``, ``.score`` and the requested fields via
            ``.get(field)``::

                result.matches
                [Document(_id='15798210', score=67.298325, ...),
                 Document(_id='11007777', score=63.289196, ...)]
                result.matches[0].id, result.matches[0].get("text")
        """
        return self.index.documents.search(
            namespace=namespace or self.namespace,
            top_k=top_k,
            score_by=[
                {
                    "type": "dense_vector",
                    "fields": [self.vector_field],
                    "values": list(query_embedding),
                }
            ],
            include_fields=list(include_fields or [self.text_field]),
            filter=filter,
        )

    def fetch_documents(
            self,
            ids: Sequence[str],
            include_fields: Sequence[str] | None = None,
            namespace: str | None = None,
    ):
        """Fetch documents by ``_id``.

        Args:
            ids: Document ids (PubMed PMIDs), e.g. ``["15798210"]``.
            include_fields: Fields to return; defaults to every field.
            namespace: Namespace to read; defaults to ``self.namespace``.

        Returns:
            ``FetchDocumentsResponse``. Its ``.documents`` is a dict of
            ``_id -> Document`` holding the documents found; missing ids are
            left out. Read a field with ``document.get(field)``.
        """
        return self.index.documents.fetch(
            namespace=namespace or self.namespace,
            ids=list(ids),
            include_fields=list(include_fields) if include_fields else None,
        )

    def delete_documents(
            self,
            ids: Sequence[str] | None = None,
            delete_all: bool = False,
            namespace: str | None = None,
    ):
        """Delete documents by id, or every document in the namespace.

        Args:
            ids: Document ids to delete.
            delete_all: Delete every document in the namespace instead.
            namespace: Namespace to delete from; defaults to ``self.namespace``.

        Raises:
            ValueError: If neither ``ids`` nor ``delete_all`` is given.
        """
        if not ids and not delete_all:
            raise ValueError("Pass ids to delete, or delete_all=True.")
        return self.index.documents.delete(
            namespace=namespace or self.namespace,
            ids=list(ids) if ids else None,
            delete_all=delete_all,
        )

    # ------------------------------------------------------------------ #
    # Read-only inspection (used by the deployment check)
    # ------------------------------------------------------------------ #
    def describe_index(self):
        """Return the index description from Pinecone.

        Returns:
            ``IndexModel`` with ``.status.ready``, ``.status.state`` and
            ``.schema.fields``, a dict of field name -> field config::

                {"text": StringField(full_text_search=..., ...),
                 "embeddings": DenseVectorField(dimension=768, metric="dotproduct")}
        """
        return self.pc.indexes.describe(name=self.index_name)

    def count_documents(self, namespace: str | None = None) -> int:
        """Return the number of documents stored in a namespace.

        Args:
            namespace: Namespace to count; defaults to ``self.namespace``.

        Returns:
            The document count; 0 if the namespace does not exist (Pinecone
            creates a namespace on its first upsert).
        """
        try:
            description = self.index.describe_namespace(name=namespace or self.namespace)
        except NotFoundError:
            return 0
        return int(description.record_count or 0)

    def list_document_ids(self, limit: int = 10, namespace: str | None = None) -> list[str]:
        """Return up to ``limit`` document ids from a namespace, sorted by id.

        Args:
            limit: Maximum number of ids to return.
            namespace: Namespace to list; defaults to ``self.namespace``.
        """
        ids = []
        for record in self.index.documents.list(namespace=namespace or self.namespace, limit=limit):
            ids.append(record.id)
            if len(ids) >= limit:
                break
        return ids


if __name__ == "__main__":
    # End-to-end example: prepare, upsert and search the test namespace.
    from clients.hf_embedding_client import HFEmbedingClient
    from etl.prepare_pinecone_documents import prepare_documents

    # article_encoder = HFEmbedingClient("ncbi/MedCPT-Article-Encoder")
    # documents = prepare_documents("data/pubmed_docs.jsonl", article_encoder)
    #
    client = PineconeClient(index_name="clinical-qa", namespace="test")
    # client.create_index(dimension=768, metric="dotproduct")
    # print(client.upsert_documents(documents))

    query_encoder = HFEmbedingClient("ncbi/MedCPT-Query-Encoder")
    query = "Myocyte enhancer factor 2 activates promoter sequences of the human"
    query_embedding = query_encoder.embed_query([query])[0].tolist()
    for match in client.search(query_embedding, top_k=3).matches:
        print(match.id, match.score)
