"""Embed the PubMed JSONL export and load it into Pinecone.

Reads data/pubmed_docs.jsonl (written by etl.export_pubmed_jsonl), embeds each
document's text with the article encoder, and upserts the result into the
Pinecone index and namespace named in config/config.yaml. The index is created
on the first run.

A document whose _id already exists in the namespace is replaced, so the script
is safe to rerun. A run that fails part-way can simply be started again.

Use the article encoder here and the matching query encoder at search time.
Mixing them up silently ruins retrieval.

The Pinecone key comes from PINECONE_API_KEY in the .env file.

Run from the project root:
    uv run python -m etl.load_pinecone
    uv run python -m etl.load_pinecone --input data/other.jsonl --namespace test
"""
import argparse
import structlog
from pathlib import Path
from settings import load_env
from dataclasses import dataclass
from clients.pinecone_client import PineconeClient
from clients.hf_embedding_client import EmbeddingClient
from etl.prepare_pinecone_documents import prepare_documents
from etl.prepare_pinecone_documents import EmbeddingClient as EmbedderProtocol
from logs.logger_config import log_file_for, logged_job, setup_production_logging
from config.config import EMBEDDING_MODEL, PINECONE_INDEX, PINECONE_INDEX_NAMESPACE

logger = structlog.get_logger(__name__)

DATA_DIR = Path(__file__).parent.parent / "data"
INPUT_PATH = DATA_DIR / "pubmed_docs.jsonl"
JOB_NAME = "load_pinecone"
EMBEDDING_DIMENSION = 768  # MedCPT; must match the index dimension
UPSERT_BATCH_SIZE = 50  # documents per Pinecone request


@dataclass(frozen=True)
class LoadStats:
    """Outcome of one load.

    Attributes:
        documents: Documents read from the JSONL file and embedded.
        upserted: Documents Pinecone accepted.
        count_before: Documents in the namespace before the load.
        count_after: Documents in the namespace after the load.
    """

    documents: int
    upserted: int
    count_before: int
    count_after: int


def load_documents_to_pinecone(
        jsonl_path: Path,
        embedding_client: EmbedderProtocol,
        pinecone_client: PineconeClient,
        *,
        dimension: int = EMBEDDING_DIMENSION,
        batch_size: int = UPSERT_BATCH_SIZE,
) -> LoadStats:
    """Embed the documents in a JSONL file and upsert them into Pinecone.

    Creates the index if it does not exist yet, then embeds every document and
    upserts them in batches. Counts the namespace before and after so the log
    shows what changed.

    Args:
        jsonl_path: JSONL file with one flat PubMed document per line.
        embedding_client: Client whose ``embed_documents`` turns a list of
            texts into vectors. Must be the article encoder.
        pinecone_client: Client for the target index and namespace.
        dimension: Length of the embedding vectors. Used only when the index
            has to be created; must match the embedding model.
        batch_size: Documents sent per Pinecone request.

    Returns:
        A LoadStats with the document counts.

    Raises:
        FileNotFoundError: If ``jsonl_path`` does not exist.
        ValueError: If a document has no ``_id`` or no text (raised while
            preparing the documents, before anything is uploaded).
        RuntimeError: If Pinecone rejected any batch. Every failed batch is
            logged first. The documents that did land stay in the index, and
            a rerun overwrites them, so retrying is safe.
    """
    if not jsonl_path.is_file():
        raise FileNotFoundError(f"{jsonl_path} not found. Run etl.export_pubmed_jsonl first.")

    pinecone_client.create_index(dimension=dimension)
    count_before = pinecone_client.count_documents()
    logger.info(
        "load_started",
        input=str(jsonl_path),
        index=pinecone_client.index_name,
        namespace=pinecone_client.namespace,
        count_before=count_before,
    )

    documents = prepare_documents(jsonl_path, embedding_client)
    logger.info("documents_prepared", documents=len(documents))

    result = pinecone_client.upsert_documents(documents, batch_size=batch_size)
    if result.has_errors:
        for error in result.errors:
            logger.error(
                "batch_failed",
                batch_index=error.batch_index,
                documents=len(error.items),
                error=error.error_message,
            )
        raise RuntimeError(
            f"{result.failed_item_count} of {result.total_item_count} documents failed to upsert. "
            "See the batch_failed lines in the log. Rerunning is safe."
        )

    count_after = pinecone_client.count_documents()
    if count_after < len(documents):
        # Pinecone counts can lag a few seconds behind an upsert, so this is a warning, not an error.
        logger.warning("count_below_expected", expected_at_least=len(documents), count_after=count_after)
    logger.info(
        "load_done",
        documents=len(documents),
        upserted=result.successful_item_count,
        count_before=count_before,
        count_after=count_after,
    )
    return LoadStats(
        documents=len(documents),
        upserted=result.successful_item_count,
        count_before=count_before,
        count_after=count_after,
    )


def main() -> None:
    """Run the loader with the index, namespace and model from config/config.yaml."""
    parser = argparse.ArgumentParser(description="Embed PubMed documents and load them into Pinecone.")
    parser.add_argument("--input", type=Path, default=INPUT_PATH, help="JSONL file to load")
    parser.add_argument("--namespace", default=PINECONE_INDEX_NAMESPACE, help="Pinecone namespace to write to")
    args = parser.parse_args()

    load_env()  # PINECONE_API_KEY from .env
    if "query" in EMBEDDING_MODEL.lower():
        raise ValueError(f"{EMBEDDING_MODEL} is a query encoder. Use the article encoder to embed documents.")

    with logged_job(JOB_NAME):
        load_documents_to_pinecone(
            args.input,
            EmbeddingClient(model_id=EMBEDDING_MODEL),
            PineconeClient(index_name=PINECONE_INDEX, namespace=args.namespace),
        )


if __name__ == "__main__":
    setup_production_logging(log_file_for(JOB_NAME))  # once, at the application entry point
    main()
