import json
import time
from pinecone import Pinecone, SchemaBuilder
from clients.hf_embedding_client import EmbeddingClient

# Init
model_article_encoder = "ncbi/MedCPT-Article-Encoder"
embedding_model = EmbeddingClient(model_article_encoder)

required_fields = ["_id", "doi", "text", "embeddings", "year"]
documents = []
with open("../data/pubmed_docs.jsonl", 'r', encoding="utf-8") as file:
    for line in file:
        if line.strip():
            doc = json.loads(line)
            doc["embeddings"] = embedding_model.embed_query(doc['text'])[0].tolist()
            doc = {k: v for k, v in doc.items() if k in required_fields}
            documents.append(doc)

# Init
pc = Pinecone()
index_name = "clinical-qa"

### CREATE INDEX ###
schema = (SchemaBuilder()
          .add_string_field(name="text", full_text_search={})
          .add_dense_vector_field(name="embeddings", dimension=768, metric="dotproduct")
          .build()
          )
if not pc.indexes.exists(name=index_name):
    pc.indexes.create(name=index_name, schema=schema)

while not pc.indexes.describe(name=index_name).status.ready:
    time.sleep(2)

### UPLOAD DOCUMENTS
if pc.indexes.exists(name=index_name):
    index = pc.index(name=index_name)
    index.documents.upsert(namespace="test", documents=documents)
    print(True)

## Query Documents
# Init
model_article_encoder = "ncbi/MedCPT-Article-Encoder"
embedding_model = EmbeddingClient(model_article_encoder)
query = "Myocyte enhancer factor 2 activates promoter sequences of the human"
query_embedding = embedding_model.embed_query(query)[0].tolist()

if pc.indexes.exists(name=index_name):
    index = pc.index(name=index_name)
    result = index.documents.search(namespace="test",
                                    top_k=3,
                                    score_by=[
                                        {"type": "dense_vector",
                                         "fields": ["embeddings"],
                                         "values": query_embedding}
                                    ],
                                    include_fields=["text"],
                                    )
    print(result)

# Sample search results
# SearchDocumentsResponse(matches=3, namespace='test', usage=DocumentSearchUsage(read_units=1, embed_total_tokens=None))
#     [Document(_id='15798210', score=67.298325, ...), Document(_id='11007777', score=63.289196, ...), Document(_id='26354892', score=63.020927, ...)]
#         Document(_id='15798210', score=67.298325, ...)
#         Document(_id='11007777', score=63.289196, ...)
#         Document(_id='26354892', score=63.020927, ...)
