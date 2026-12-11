"""Prepare PubMed documents for upsert into Pinecone.

Input
-----
A JSONL file written by ``etl/export_pubmed_jsonl.py``: one JSON object per
line, blank lines ignored::

    {"_id": "10956665", "doi": "10.1074/jbc.M006753200",
     "text": "Aspartyl beta-hydroxylase ...", "year": 2000, ...}

Process
-------
1. Read the documents from the JSONL file.
2. Embed each document's ``text`` in batches with the given embedding client
   (e.g. ``HFEmbedingClient("ncbi/MedCPT-Article-Encoder")``).
3. Attach the vector to the document under ``vector_field`` as a plain list of
   floats, and keep only the fields listed in ``fields`` plus the vector.

Output
------
A list of dicts ready for ``PineconeClient.upsert_documents``::

    [{"_id": "10956665", "doi": "10.1074/jbc.M006753200",
      "text": "Aspartyl beta-hydroxylase ...", "year": 2000,
      "embeddings": [0.12, -0.03, ...]},   # 768 floats for MedCPT
     ...]

Example:
    # >>> from clients.hf_embedding_client import HFEmbedingClient
    # >>> encoder = HFEmbedingClient("ncbi/MedCPT-Article-Encoder")
    # >>> docs = prepare_documents("data/pubmed_docs.jsonl", encoder)
"""

import json
from pathlib import Path
from typing import Any, Iterator, Protocol, Sequence

DEFAULT_FIELDS = ("_id", "doi", "text", "year")
DEFAULT_VECTOR_FIELD = "embeddings"


class EmbeddingClient(Protocol):
    """Anything with ``embed_documents(list[str])`` returning one vector per text,
    such as ``HFEmbedingClient`` or ``OpenrouterEmbeddingClient``."""

    def embed_documents(self, texts: list[str]) -> Any: ...


def read_jsonl(path: str | Path) -> Iterator[dict[str, Any]]:
    """Yield one dict per non-blank line of a JSONL file.

    Raises:
        json.JSONDecodeError: If a line is not valid JSON (the message names the line).
    """
    with open(path, "r", encoding="utf-8") as file:
        for line_number, line in enumerate(file, start=1):
            if not line.strip():
                continue
            try:
                yield json.loads(line)
            except json.JSONDecodeError as error:
                raise json.JSONDecodeError(
                    f"{path}:{line_number}: {error.msg}", error.doc, error.pos
                ) from error


def _to_list(vector: Any) -> list[float]:
    """Convert a torch tensor, numpy array or list to a plain list of floats."""
    if hasattr(vector, "tolist"):
        return vector.tolist()
    return [float(value) for value in vector]


def prepare_documents(
        jsonl_path: str | Path,
        embedding_client: EmbeddingClient,
        fields: Sequence[str] = DEFAULT_FIELDS,
        vector_field: str = DEFAULT_VECTOR_FIELD,
        text_field: str = "text",
        batch_size: int = 32,
) -> list[dict[str, Any]]:
    """Read, embed and trim PubMed documents so they can be upserted to Pinecone.

    Args:
        jsonl_path: Path to the PubMed JSONL export (see module docstring).
        embedding_client: Client whose ``embed_documents`` turns a list of
            texts into vectors. Use the article encoder here and the matching
            query encoder at search time.
        fields: Fields to keep from each source document. Must include
            ``"_id"`` (Pinecone's document id) and ``text_field``.
        vector_field: Name of the field the embedding is stored under; must
            match the dense vector field of the index.
        text_field: Field whose text is embedded.
        batch_size: Texts embedded per call to the embedding client.

    Returns:
        One dict per input document, in file order, holding the kept
        ``fields`` plus ``vector_field`` (a list of floats). A field missing
        from a source document is simply left out of its output.

    Raises:
        ValueError: If ``fields`` lacks ``"_id"`` or ``text_field``, a
            document has no ``_id`` or empty text, or the embedding client
            returns a different number of vectors than texts it was given.
    """
    missing = {"_id", text_field} - set(fields)
    if missing:
        raise ValueError(f"fields must include {sorted(missing)}")

    documents = [{k: v for k, v in doc.items() if k in fields} for doc in read_jsonl(jsonl_path)]
    for doc in documents:
        if not doc.get("_id") or not doc.get(text_field):
            raise ValueError(f"Document without '_id' or '{text_field}': {doc.get('_id')!r}")

    for start in range(0, len(documents), batch_size):
        batch = documents[start: start + batch_size]
        embeddings = embedding_client.embed_documents([doc[text_field] for doc in batch])
        if len(embeddings) != len(batch):
            raise ValueError(
                f"Embedding client returned {len(embeddings)} vectors for {len(batch)} texts "
                f"(documents {batch[0]['_id']} to {batch[-1]['_id']})."
            )
        for doc, embedding in zip(batch, embeddings):
            doc[vector_field] = _to_list(embedding)

    return documents
