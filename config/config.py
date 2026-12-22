import yaml
from pathlib import Path

parent_dir = Path(__file__).parent.absolute()

with open(parent_dir / "config.yaml", "r") as stream:
    config = yaml.safe_load(stream)

PINECONE_INDEX = config["pinecone_index"]
PINECONE_INDEX_NAMESPACE = config["pinecone_index_namespace"]
EMBEDDING_MODEL = config["embedding_model"]
HF_MODEL_LIST = config["hf_model_list"]
