"""Run the ETL pipeline step by step, or all of it, from one place.

The pipeline turns the BioASQ questions into PubMed articles in Postgres and
embedded documents in Pinecone. Each step reads the file the previous step
wrote, so you can stop after any step, inspect the result, and continue later.

    1 questions   BioASQ_raw.json          -> BioASQ_extracted.xlsx
    2 pmids       BioASQ_extracted.xlsx    -> pmids_to_fetch.txt
    3 download    pmids_to_fetch.txt       -> data/raw/batch_XXXX.xml.gz   (NCBI, network)
    4 postgres    data/raw/*.xml.gz        -> Postgres tables              (needs Postgres)
    5 export      Postgres tables          -> pubmed_docs.jsonl
    6 pinecone    pubmed_docs.jsonl        -> Pinecone index               (needs Pinecone, loads a model)

With no options the runner only prints this plan. Nothing runs until you pick
steps. Steps 3 to 6 are safe to rerun: finished work is skipped or overwritten.

Run from the project root:
    uv run python -m etl.run_pipeline                    # show the plan
    uv run python -m etl.run_pipeline --only 1 2         # just steps 1 and 2
    uv run python -m etl.run_pipeline --from 3 --to 5    # steps 3, 4 and 5
    uv run python -m etl.run_pipeline --all              # everything
    uv run python -m etl.run_pipeline --all --all-pmids  # every BioASQ PMID, no sampling
"""
import argparse
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
import dotenv

dotenv.load_dotenv()

import structlog

from logs.logger_config import log_file_for, logged_job, setup_production_logging
from settings import load_env

logger = structlog.get_logger(__name__)

JOB_NAME = "run_pipeline"
DATA_DIR = Path(__file__).parent.parent / "data"


@dataclass(frozen=True)
class RunOptions:
    """Choices that change what a step does.

    Attributes:
        all_pmids: Step 2 takes every BioASQ question instead of sampling.
        namespace: Pinecone namespace for step 6. None keeps the one in
            config/config.yaml.
    """

    all_pmids: bool = False
    namespace: str | None = None


@dataclass(frozen=True)
class Step:
    """One stage of the pipeline.

    Attributes:
        number: Position in the pipeline, starting at 1.
        name: Short name, used in logs and on the command line.
        reads: What the step reads, for the printed plan.
        writes: What the step produces, for the printed plan.
        needs: Outside services the step needs, or an empty string.
        run: Function that does the work.
    """

    number: int
    name: str
    reads: str
    writes: str
    needs: str
    run: Callable[[RunOptions], None]


# Each step imports its own module inside the function. Showing the plan, or
# running steps 1 and 2, then never needs Postgres drivers or the embedding
# model to be installed and loaded.

def _run_questions(options: RunOptions) -> None:
    from etl.extract_bioasq_questions import write_questions_excel
    write_questions_excel(DATA_DIR / "BioASQ_raw.json", DATA_DIR / "BioASQ_extracted.xlsx")


def _run_pmids(options: RunOptions) -> None:
    from etl.extract_bioasq_pmids import N_SAMPLES_PER_GROUP, extract_pmids_file
    extract_pmids_file(n_per_group=None if options.all_pmids else N_SAMPLES_PER_GROUP)


def _run_download(options: RunOptions) -> None:
    from clients.pubmed_api_client import PubMedAPIClient
    from etl.download_pubmed_xml import PubMedDownloader
    PubMedDownloader(PubMedAPIClient()).run()


def _run_postgres(options: RunOptions) -> None:
    from etl.load_pubmed_to_postgres import PubMedPostgresLoader
    PubMedPostgresLoader().run()


def _run_export(options: RunOptions) -> None:
    from etl.export_pubmed_jsonl import PubMedJsonlExporter
    PubMedJsonlExporter().run()


def _run_pinecone(options: RunOptions) -> None:
    from clients.hf_embedding_client import EmbeddingClient
    from clients.pinecone_client import PineconeClient
    from config.config import EMBEDDING_MODEL, PINECONE_INDEX, PINECONE_INDEX_NAMESPACE
    from etl.load_pinecone import INPUT_PATH, load_documents_to_pinecone

    if "query" in EMBEDDING_MODEL.lower():
        raise ValueError(f"{EMBEDDING_MODEL} is a query encoder. Use the article encoder to embed documents.")
    load_documents_to_pinecone(
        INPUT_PATH,
        EmbeddingClient(model_id=EMBEDDING_MODEL),
        PineconeClient(index_name=PINECONE_INDEX, namespace=options.namespace or PINECONE_INDEX_NAMESPACE),
    )


STEPS: tuple[Step, ...] = (
    # Step(1, "questions", "BioASQ_raw.json", "BioASQ_extracted.xlsx", "", _run_questions),
    # Step(2, "pmids", "BioASQ_extracted.xlsx", "pmids_to_fetch.txt", "", _run_pmids),
    # Step(3, "download", "pmids_to_fetch.txt", "raw/batch_XXXX.xml.gz", "internet, NCBI key", _run_download),
    Step(4, "postgres", "raw/*.xml.gz", "Postgres tables", "running Postgres", _run_postgres),
    Step(5, "export", "Postgres tables", "pubmed_docs.jsonl", "running Postgres", _run_export),
    # Step(6, "pinecone", "pubmed_docs.jsonl", "Pinecone index", "Pinecone key, embedding model", _run_pinecone),
)


def format_plan(steps: tuple[Step, ...] = STEPS) -> str:
    """Return the numbered plan as a printable table.

    Args:
        steps: The steps to describe, in order.

    Returns:
        One line per step: number, name, what it reads and writes, what it needs.
    """
    lines = ["ETL steps (data files are in data/):", ""]
    for step in steps:
        needs = f"   needs: {step.needs}" if step.needs else ""
        lines.append(f"  {step.number}  {step.name:<9} {step.reads} -> {step.writes}{needs}")
    return "\n".join(lines)


def select_steps(
        *,
        only: list[int] | None = None,
        first: int | None = None,
        last: int | None = None,
        everything: bool = False,
        steps: tuple[Step, ...] = STEPS,
) -> list[Step]:
    """Pick the steps to run from the command-line choices.

    Args:
        only: Exact step numbers to run, e.g. [1, 2].
        first: First step of a range. Defaults to the first step.
        last: Last step of a range. Defaults to the last step.
        everything: Run every step.
        steps: The available steps, in order.

    Returns:
        The chosen steps, always in pipeline order and without repeats.
        Empty if no choice was made.

    Raises:
        ValueError: If a number is not a step, or first is after last.
    """
    numbers = {step.number for step in steps}
    if only:
        unknown = sorted(set(only) - numbers)
        if unknown:
            raise ValueError(f"No such step: {unknown}. Valid steps are {min(numbers)} to {max(numbers)}.")
        return [step for step in steps if step.number in only]
    if everything:
        return list(steps)
    if first is None and last is None:
        return []
    start = min(numbers) if first is None else first  # not "first or ...": 0 must stay 0 and fail below
    end = max(numbers) if last is None else last
    if not {start, end} <= numbers:
        raise ValueError(f"--from and --to must be between {min(numbers)} and {max(numbers)}.")
    if start > end:
        raise ValueError(f"--from {start} is after --to {end}.")
    return [step for step in steps if start <= step.number <= end]


def run_steps(selected: list[Step], options: RunOptions) -> None:
    """Run the chosen steps in order and stop at the first failure.

    Args:
        selected: Steps to run, in order.
        options: Choices passed on to the steps.

    Raises:
        Exception: Whatever the failing step raised, after logging which step
            it was and which steps already finished.
    """
    finished: list[int] = []
    for step in selected:
        logger.info("step_started", step=step.number, name=step.name)
        start = time.perf_counter()
        try:
            step.run(options)
        except Exception:
            logger.error("step_failed", step=step.number, name=step.name, finished_steps=finished)
            raise
        finished.append(step.number)
        logger.info("step_finished", step=step.number, name=step.name,
                    elapsed_seconds=round(time.perf_counter() - start, 2))


def main() -> None:
    """Parse the command line, show the plan, or run the chosen steps."""
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--only", type=int, nargs="+", metavar="N", help="run exactly these steps")
    parser.add_argument("--from", dest="first", type=int, metavar="N", help="first step of a range")
    parser.add_argument("--to", dest="last", type=int, metavar="N", help="last step of a range")
    parser.add_argument("--all", dest="everything", action="store_true", help="run every step")
    parser.add_argument("--all-pmids", action="store_true",
                        help="step 2 takes every BioASQ PMID instead of sampling 2 questions per type")
    parser.add_argument("--namespace", help="Pinecone namespace for step 6 (default: config/config.yaml)")
    args = parser.parse_args()

    try:
        selected = select_steps(only=args.only, first=args.first, last=args.last, everything=args.everything)
    except ValueError as error:
        parser.error(str(error))

    if not selected:
        print(format_plan())
        print("\nNothing ran. Pick steps with --only, --from/--to or --all. See --help.")
        return

    load_env()  # NCBI, Postgres and Pinecone settings from .env
    with logged_job(JOB_NAME):
        run_steps(selected, RunOptions(all_pmids=args.all_pmids, namespace=args.namespace))


if __name__ == "__main__":
    # setup_production_logging(log_file_for(JOB_NAME))  # once, at the application entry point
    # main()
    # from etl.run_pipeline import RunOptions, run_steps, select_steps

    selected = select_steps(only=[4, 5])  # steps 4 and 5, in pipeline order
    run_steps(selected, RunOptions(all_pmids=False))  # runs them, stops at the first failure
