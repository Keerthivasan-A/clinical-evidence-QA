"""Tests for etl/prepare_pinecone_documents.py.

The embedding model is replaced by FakeEncoder, which returns a small,
predictable vector per text and records every batch it was given. So the tests
run offline, never load MedCPT, and can check exactly what was embedded.
"""

import json

import pytest

from etl.prepare_pinecone_documents import prepare_documents, read_jsonl

# Shaped like a real line of data/pubmed_docs.jsonl (fields trimmed for brevity).
ARTICLE = {
    "_id": "10956665",
    "doi": "10.1074/jbc.M006753200",
    "text": "Aspartyl beta-hydroxylase and junctin share exons.",
    "year": 2000,
    "title": "Aspartyl beta-hydroxylase",
    "authors": ["J E Dinchuk", "N L Henderson"],
    "journal": "The Journal of biological chemistry",
    "mesh_terms": ["Animals", "Mice"],
}


class FakeEncoder:
    """Stand-in for HFEmbedingClient / OpenrouterEmbeddingClient.

    embed_documents returns, for each text, [len(text), position in batch]
    as floats, and records each batch of texts it received.
    """

    def __init__(self, convert=None, drop_last=False):
        self.batches = []
        self.convert = convert or (lambda vectors: vectors)
        self.drop_last = drop_last

    def embed_documents(self, texts):
        self.batches.append(list(texts))
        vectors = [[float(len(text)), float(i)] for i, text in enumerate(texts)]
        if self.drop_last:
            vectors = vectors[:-1]
        return self.convert(vectors)


def write_jsonl(path, docs, extra_lines=()):
    lines = [json.dumps(doc) for doc in docs] + list(extra_lines)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def make_docs(n):
    return [{**ARTICLE, "_id": str(i), "text": "x" * (i + 1)} for i in range(n)]


@pytest.fixture
def jsonl(tmp_path):
    """Write documents to a JSONL file in a temp folder; return its path."""
    return lambda docs, extra_lines=(): write_jsonl(tmp_path / "docs.jsonl", docs, extra_lines)


# --------------------------------------------------------------------------- #
# Output shape
# --------------------------------------------------------------------------- #
def test_output_keeps_default_fields_and_adds_embedding(jsonl):
    docs = prepare_documents(jsonl([ARTICLE]), FakeEncoder())

    assert docs == [
        {
            "_id": "10956665",
            "doi": "10.1074/jbc.M006753200",
            "text": ARTICLE["text"],
            "year": 2000,
            "embeddings": [float(len(ARTICLE["text"])), 0.0],
        }
    ]


def test_extra_source_fields_are_dropped(jsonl):
    [doc] = prepare_documents(jsonl([ARTICLE]), FakeEncoder())
    for dropped in ("title", "authors", "journal", "mesh_terms"):
        assert dropped not in doc


def test_field_missing_from_source_is_left_out(jsonl):
    article = {k: v for k, v in ARTICLE.items() if k != "doi"}
    [doc] = prepare_documents(jsonl([article]), FakeEncoder())
    assert "doi" not in doc
    assert set(doc) == {"_id", "text", "year", "embeddings"}


def test_custom_fields_vector_and_text_names(jsonl):
    article = {"_id": "1", "abstract": "an abstract", "journal": "J", "text": "ignored"}

    [doc] = prepare_documents(
        jsonl([article]),
        FakeEncoder(),
        fields=("_id", "abstract", "journal"),
        vector_field="vec",
        text_field="abstract",
    )

    assert doc == {"_id": "1", "abstract": "an abstract", "journal": "J", "vec": [11.0, 0.0]}


def test_output_keeps_file_order(jsonl):
    docs = prepare_documents(jsonl(make_docs(5)), FakeEncoder(), batch_size=2)
    assert [d["_id"] for d in docs] == ["0", "1", "2", "3", "4"]


def test_each_document_gets_its_own_embedding(jsonl):
    docs = prepare_documents(jsonl(make_docs(3)), FakeEncoder(), batch_size=32)
    # FakeEncoder puts len(text) first; texts are "x", "xx", "xxx".
    assert [d["embeddings"][0] for d in docs] == [1.0, 2.0, 3.0]


def test_source_file_is_not_modified(jsonl):
    path = jsonl([ARTICLE])
    before = path.read_text(encoding="utf-8")
    prepare_documents(path, FakeEncoder())
    assert path.read_text(encoding="utf-8") == before


# --------------------------------------------------------------------------- #
# Batching
# --------------------------------------------------------------------------- #
def test_texts_are_embedded_in_batches(jsonl):
    encoder = FakeEncoder()
    prepare_documents(jsonl(make_docs(5)), encoder, batch_size=2)
    assert encoder.batches == [["x", "xx"], ["xxx", "xxxx"], ["xxxxx"]]


def test_single_batch_when_batch_size_is_large(jsonl):
    encoder = FakeEncoder()
    prepare_documents(jsonl(make_docs(3)), encoder, batch_size=32)
    assert len(encoder.batches) == 1


def test_empty_file_returns_empty_list_without_embedding(jsonl):
    encoder = FakeEncoder()
    assert prepare_documents(jsonl([]), encoder) == []
    assert encoder.batches == []


def test_encoder_returning_too_few_vectors_raises(jsonl):
    """Every document must get an embedding; a short encoder result must not be silently dropped."""
    with pytest.raises(ValueError, match="returned 2 vectors for 3 texts"):
        prepare_documents(jsonl(make_docs(3)), FakeEncoder(drop_last=True))


# --------------------------------------------------------------------------- #
# Embedding output types
# --------------------------------------------------------------------------- #
def test_numpy_embeddings_become_plain_lists(jsonl):
    np = pytest.importorskip("numpy")
    encoder = FakeEncoder(convert=lambda vectors: np.array(vectors, dtype=np.float32))

    [doc] = prepare_documents(jsonl([ARTICLE]), encoder)

    assert type(doc["embeddings"]) is list
    assert all(type(value) is float for value in doc["embeddings"])
    json.dumps(doc)  # must be JSON-serialisable for the Pinecone API


def test_torch_embeddings_become_plain_lists(jsonl):
    torch = pytest.importorskip("torch")
    encoder = FakeEncoder(convert=lambda vectors: torch.tensor(vectors))

    [doc] = prepare_documents(jsonl([ARTICLE]), encoder)

    assert type(doc["embeddings"]) is list
    assert all(type(value) is float for value in doc["embeddings"])


def test_list_embeddings_are_kept_as_floats(jsonl):
    """OpenrouterEmbeddingClient returns plain Python lists."""
    encoder = FakeEncoder(convert=lambda vectors: [[int(v) for v in vec] for vec in vectors])
    [doc] = prepare_documents(jsonl([ARTICLE]), encoder)
    assert all(type(value) is float for value in doc["embeddings"])


# --------------------------------------------------------------------------- #
# Validation
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize(
    "fields, missing",
    [(("doi", "text"), "_id"), (("_id", "doi"), "text"), (("doi",), "_id")],
)
def test_fields_must_include_id_and_text(jsonl, fields, missing):
    encoder = FakeEncoder()
    with pytest.raises(ValueError, match=missing):
        prepare_documents(jsonl([ARTICLE]), encoder, fields=fields)
    assert encoder.batches == []


@pytest.mark.parametrize(
    "bad_doc",
    [
        {**ARTICLE, "_id": ""},
        {k: v for k, v in ARTICLE.items() if k != "_id"},
        {**ARTICLE, "text": ""},
        {k: v for k, v in ARTICLE.items() if k != "text"},
    ],
    ids=["empty_id", "no_id", "empty_text", "no_text"],
)
def test_document_without_id_or_text_raises_before_embedding(jsonl, bad_doc):
    encoder = FakeEncoder()
    with pytest.raises(ValueError, match="without '_id' or 'text'"):
        prepare_documents(jsonl([ARTICLE, bad_doc]), encoder)
    assert encoder.batches == [], "nothing should be embedded when the input is invalid"


def test_missing_file_raises(tmp_path):
    with pytest.raises(FileNotFoundError):
        prepare_documents(tmp_path / "missing.jsonl", FakeEncoder())


# --------------------------------------------------------------------------- #
# read_jsonl
# --------------------------------------------------------------------------- #
def test_read_jsonl_skips_blank_lines(jsonl):
    path = jsonl([ARTICLE], extra_lines=["", "   ", json.dumps({"_id": "2", "text": "t"})])
    assert [doc["_id"] for doc in read_jsonl(path)] == ["10956665", "2"]


def test_read_jsonl_reports_bad_line_number(jsonl):
    path = jsonl([ARTICLE], extra_lines=["{not json"])
    with pytest.raises(json.JSONDecodeError, match=r"docs\.jsonl:2:"):
        list(read_jsonl(path))


def test_read_jsonl_handles_non_ascii_text(jsonl):
    article = {**ARTICLE, "text": "β-hydroxylase in Ca²⁺ signalling"}
    [doc] = read_jsonl(jsonl([article]))
    assert doc["text"] == "β-hydroxylase in Ca²⁺ signalling"
