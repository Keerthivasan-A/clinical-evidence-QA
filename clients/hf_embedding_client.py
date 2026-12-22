import torch
import dotenv
from config.config import HF_MODEL_LIST
from transformers import AutoTokenizer, AutoModel
from sentence_transformers import SentenceTransformer

dotenv.load_dotenv()


class EmbeddingClient:
    def __init__(self, model_id: str):
        self.model_id = model_id
        if self.model_id in HF_MODEL_LIST:
            self.model = AutoModel.from_pretrained(self.model_id)
            self.tokenizer = AutoTokenizer.from_pretrained(self.model_id)
        elif self.model_id == "neuml/pubmedbert-base-embeddings":
            self.model = SentenceTransformer(model_id)

    def embed_query(self, queries: str):
        if self.model_id in HF_MODEL_LIST:
            with torch.no_grad():
                # tokenize the queries
                encoded = self.tokenizer(
                    queries,
                    truncation=True,
                    padding=True,
                    return_tensors='pt',
                    max_length=64,
                )

                # encode the queries (use the [CLS] last hidden states as the representations)
                embeddings = self.model(**encoded).last_hidden_state[:, 0, :]
        elif self.model_id == "neuml/pubmedbert-base-embeddings":
            embeddings = self.model.encode(queries)

        return embeddings

    def embed_documents(self, queries: list):
        if self.model_id in HF_MODEL_LIST:
            with torch.no_grad():
                # tokenize the queries
                encoded = self.tokenizer(
                    queries,
                    truncation=True,
                    padding=True,
                    return_tensors='pt',
                    max_length=64,
                )

                # encode the queries (use the [CLS] last hidden states as the representations)
                embeddings = self.model(**encoded).last_hidden_state[:, 0, :]
        elif self.model_id == "neuml/pubmedbert-base-embeddings":
            embeddings = self.model.encode(queries)

        return embeddings


if __name__ == "__main__":
    model_article_encoder = "ncbi/MedCPT-Article-Encoder"
    model_query_encoder = "ncbi/MedCPT-Query-Encoder"
    queries = [
        "diabetes treatment",
    ]
    medcpt_encoder = EmbeddingClient(model_query_encoder)
    print(medcpt_encoder.embed_query(queries))
