import torch
import dotenv
from transformers import AutoTokenizer, AutoModel
from sentence_transformers import SentenceTransformer

dotenv.load_dotenv()


class HFEmbedingClient:
    def __init__(self, model_id: str):
        self.model_id = model_id

    def __init__(self, hf_model_id: str):
        self.model_id = hf_model_id
        if self.model_id in ["ncbi/MedCPT-Article-Encoder", "ncbi/MedCPT-Query-Encoder"]:
            self.model = AutoModel.from_pretrained("ncbi/MedCPT-Article-Encoder")
            self.tokenizer = AutoTokenizer.from_pretrained("ncbi/MedCPT-Article-Encoder")
        elif self.model_id == "neuml/pubmedbert-base-embeddings":
            self.model = SentenceTransformer(hf_model_id)

    def embed_query(self, queries: str):
        if self.model_id in ["ncbi/MedCPT-Article-Encoder", "ncbi/MedCPT-Query-Encoder"]:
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
        if self.model_id in ["ncbi/MedCPT-Article-Encoder", "ncbi/MedCPT-Query-Encoder"]:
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
    medcpt_encoder = HFEmbedingClient(model_query_encoder)
    print(medcpt_encoder.embed_query(queries))
