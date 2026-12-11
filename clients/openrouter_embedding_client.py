import os
import dotenv
from langchain_openai import OpenAIEmbeddings

dotenv.load_dotenv()


class OpenrouterEmbeddingClient:
    def __init__(self, model_id: str):
        self.model = OpenAIEmbeddings(
            model=model_id,
            base_url="https://openrouter.ai/api/v1",
            api_key=os.environ.get("OPENROUTER_API_KEY", ""),
            check_embedding_ctx_length=False
        )

    def embed_query(self, query):
        embeddings = self.model.embed_query(query)
        return embeddings

    def embed_documents(self, query):
        embeddings = self.model.embed_documents(query)
        return embeddings


if __name__ == "__main__":
    # Example usage
    model_id = "qwen/qwen3-embedding-8b"
    openrouter_embedding_client = OpenrouterEmbeddingClient(model_id=model_id)
    response = openrouter_embedding_client.embed_query(
        "What NFL team won the Super Bowl in the year Justin Bieber was born?")
    print(response)
