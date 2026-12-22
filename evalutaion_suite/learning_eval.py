import json
import mlflow
import numpy as np
import pandas as pd
from pathlib import Path
from clients.pinecone_client import PineconeClient
from clients.hf_embedding_client import EmbeddingClient

mlflow.set_tracking_uri("http://127.0.0.1:5000/")
pc_client = PineconeClient(index_name="clinical-qa", namespace="test")


def query_encoder(query, embedding_model):
    query_embedding = embedding_model.embed_query([query])[0].tolist()
    return query_embedding


def precision_at_k(retrieved_pmids: list, expected_pmids: list, k: int) -> float:
    """
    :param retrieved_pmids:
    :param expected_pmids:
    :param k:
    :return:₹
    """
    # Init
    total_docs_found: int = 0

    if retrieved_pmids:
        total_docs_found = len(set(retrieved_pmids).intersection(set(expected_pmids)))
        if total_docs_found > 0:
            return total_docs_found / k
    return 0.0


def recall_at_k(retrieved_pmids: list, expected_pmids: list, k: int) -> float:
    """
    :param retrieved_pmids:
    :param expected_pmids:
    :param k:
    :return:
    """
    # Init
    total_docs_found: int = 0
    total_expected_docs: int = len(expected_pmids) if expected_pmids else 0

    if retrieved_pmids:
        total_docs_found = len(set(expected_pmids).intersection(set(retrieved_pmids)))
        if total_docs_found > 0:
            return total_docs_found / min(k, total_expected_docs)
    return 0.0


def f1_score(precision_value, recall_value) -> float:
    """

    :param precision_value:
    :param recall_Value:
    :return:
    """
    if precision_value and recall_value:
        return 2 * precision_value * recall_value / (precision_value + recall_value)
    return 0.0


def average_precision_at_k(retrieved_pmids: list, expected_pmids: list, k: int) -> float:
    """

    :param retrieved_pmids:
    :param expected_pmids:
    :param k:
    :return:
    """
    if k > 0 and retrieved_pmids:
        precision_matrix = np.array([precision_at_k(retrieved_pmids, expected_pmids, current_k)
                                     for current_k in range(1, k + 1)])
        relevent_matrix = np.array([1 if retrieved_pmid in expected_pmids else 0
                                    for retrieved_pmid in retrieved_pmids])

        precision_matrix = np.array(precision_matrix)
        relevent_matrix = np.array(relevent_matrix)
        r = relevent_matrix.sum()

        ap_at_k = np.dot(precision_matrix, relevent_matrix) / r
        return ap_at_k
    return 0.0


def hit_rate_at_k(retrieved_pmids: list, expected_pmids: list, k: int) -> float:
    # Hit rate @K
    if set(retrieved_pmids).intersection(set(expected_pmids)):
        return 1.0
    return 0.0


def reciprocal_rank_at_k(retrieved_pmids: list, expected_pmids: list, k: int) -> float:
    """

    :param retrieved_pmids:
    :param expected_pmids:
    :param k:
    :return:
    """
    for rank, pmid in enumerate(retrieved_pmids[:k], start=1):
        if pmid in expected_pmids:
            return 1 / rank
    return 0.0


def ndcg_at_k(retrieved_pmids: list, expected_pmids: list, k: int) -> float:
    """
    Calculate Normalized Discounted Cumulative Gain at K.

    :param retrieved_pmids: Ranked list of retrieved PMIDs
    :param expected_pmids: Ground-truth relevant PMIDs
    :param k: Number of top results to evaluate
    :return: nDCG@K (0 to 1)
    """

    if k <= 0 or not expected_pmids:
        return 0.0

    expected_set = set(expected_pmids)

    # 1. Actual relevance gains in retrieval ranking order
    gains = np.array([
        1 if pmid in expected_set else 0
        for pmid in retrieved_pmids[:k]
    ])

    # 2. Calculate discount factors
    ranks = np.arange(1, len(gains) + 1)
    discounts = 1 / np.log2(ranks + 1)

    # 3. Calculate actual DCG
    dcg = np.dot(gains, discounts)

    # 4. Calculate ideal gains
    # Assume all possible relevant documents appear first
    ideal_gains = np.ones(min(k, len(expected_set)))

    # 5. Calculate ideal DCG
    ideal_ranks = np.arange(1, len(ideal_gains) + 1)
    ideal_discounts = 1 / np.log2(ideal_ranks + 1)

    idcg = np.dot(ideal_gains, ideal_discounts)

    # 6. Calculate normalized DCG
    return float(dcg / idcg) if idcg > 0 else 0.0


def bootstrap_ci(input_array: list, n_experiments=10000):
    # Init
    n = len(list)
    sampled_mean = []
    rng = np.random.default_rng(seed=42)

    # Generate 10,000 bootstrap samples of size n and compute their means
    samples = rng.choice(input_array, size=(n_experiments, n), replace=True)
    sample_means = samples.mean(axis=1)

    # 95% confidence interval (2.5th and 97.5th percentiles)
    ci_lower, ci_upper = np.percentile(sample_means, [2.5, 97.5])
    return ci_lower, ci_upper


if __name__ == "__main__":

    parent_dir = Path(__file__).parents[1]
    eval_dataset_path = parent_dir / "data" / "eval_dataset.json"

    with open(eval_dataset_path, "r") as f:
        input_data = json.load(f)

    input_dataset = mlflow.data.from_pandas(pd.DataFrame(input_data),
                                            source=eval_dataset_path,
                                            name="retreived_eval_input_data",
                                            )

    # Init
    embedding_model_name = "ncbi/MedCPT-Query-Encoder"
    embedding_model = EmbeddingClient(embedding_model_name)
    eval_dataset = []
    k = 4  #
    eval_data = {}
    experiment_name = "retrieval_test"
    run_name = f"test_at_{k}"

    mlflow.set_experiment(experiment_name)
    with mlflow.start_run(run_name=run_name):
        # Log k and model values
        mlflow.log_param("k", k)
        mlflow.log_param("embedding_model", embedding_model_name)
        mlflow.log_input(input_dataset, context="retrieval_evalutaion_set")

        for eval_row in input_data:
            # Get the row id and query
            row_id = eval_row.get("id", "")
            query = eval_row.get("input", "")

            if row_id and query:
                # Init eval_data
                eval_data = {}

                # Convert the list of dictionary of PMIDs to a list of PMIDs
                expected_pmids = [value['pmid'] for value in eval_row.get("expected_contents")]
                expected_pmids = list(map(str, expected_pmids))

                # Convert the input query to a embedding for vector search
                query_embeddings = query_encoder(query, embedding_model)

                # Vector search in pinecone and collected the fetched PMIDs
                pc_search_result = pc_client.search(query_embeddings, k)
                retrieved_pmids = [match.id for match in pc_search_result.matches]

                # Store all the data to the dataset
                eval_data['id'] = row_id
                eval_data['query'] = query
                eval_data['expected_pmids'] = expected_pmids
                eval_data['retrieved_pmids'] = retrieved_pmids

                # RR
                eval_data[f'hit_rate_at_{k}'] = hit_rate_at_k(retrieved_pmids, expected_pmids, k)
                eval_data[f'precision_at_{k}'] = precision_at_k(retrieved_pmids, expected_pmids, k)
                eval_data[f'recall_at_{k}'] = recall_at_k(retrieved_pmids, expected_pmids, k)
                eval_data[f'average_precison_at_{k}'] = average_precision_at_k(retrieved_pmids, expected_pmids, k)
                eval_data[f'reciprocal_rank_at_{k}'] = reciprocal_rank_at_k(retrieved_pmids, expected_pmids, k)
                eval_data[f'ndcg_at_{k}'] = ndcg_at_k(retrieved_pmids, expected_pmids, k)

                # Append the metrics
                eval_dataset.append(eval_data)

        eval_data[f'f1_score_at_{k}'] = eval_data[[f'precision_at_{k}', f'recall_at_{k}']].apply(
            lambda x: f1_score(x[0], x[1]))

        # eval_dataset
        df_eval = pd.DataFrame(eval_dataset)
        mlflow.log_table(data=df_eval, artifact_file="eval_records.json")

        # Filter only the valid data
        df_eval_valid = df_eval[df_eval['expected_pmids'].str.len() != 0]

        # Calculate average across all metrics
        df_eval_valid[f'avg_precison_at_{k}'] = df_eval_valid[f'precision_at_{k}'].mean()
        df_eval_valid[f'avg_recall_at_{k}'] = df_eval_valid[f'recall_at_{k}'].mean()
        df_eval_valid[f'avg_f1_score_at_{k}'] = df_eval_valid[f'f1_score_at_{k}'].mean()
        df_eval_valid[f'mean_avg_precision_at_{k}'] = df_eval_valid[f'average_precison_at_{k}'].mean()
        df_eval_valid[f'mean_reciprocal_rank_at_{k}'] = df_eval_valid[f'reciprocal_rank_at_{k}'].mean()
        df_eval_valid[f'avg_ndcg_at_{k}'] = df_eval_valid[f'ndcg_at_{k}'].mean()
        total_hits_across_queries = df_eval_valid[df_eval_valid[f'hit_rate_at_{k}'] == 1]

        # Record the metrics in mlflow
        mlflow.log_metric(f"avg_precison_at_{k}", df_eval_valid[f'avg_precison_at_{k}'].max())
        mlflow.log_metric(f"avg_recall_at_{k}", df_eval_valid[f'avg_recall_at_{k}'].max())
        mlflow.log_metric(f"avg_f1_score_at_{k}", df_eval_valid[f'avg_f1_score_at_{k}'].max())
        mlflow.log_metric(f"mean_avg_precision_at_{k}", df_eval_valid[f'mean_avg_precision_at_{k}'].max())
        mlflow.log_metric(f"mean_reciprocal_rank_at_{k}", df_eval_valid[f'mean_reciprocal_rank_at_{k}'].max())
        mlflow.log_metric(f"avg_ndcg_at_{k}", df_eval_valid[f'avg_ndcg_at_{k}'].max())
        mlflow.log_metric(f"total_atleast_1_hits_across_queries", total_hits_across_queries)

        precision_ci_lower, precision_ci_upper = bootstrap_ci(df_eval_valid[f'precision_at_{k}'].tolist())
        mlflow.log_metric(f"precision_ci_lower", precision_ci_lower)
        mlflow.log_metric(f"precision_ci_upper", precision_ci_upper)
