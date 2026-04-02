"""
eval_rag.py — RAG 검색 품질 평가 (Hit@K / MRR / 평수 편차)

실행:
    python eval_rag.py
    python eval_rag.py --top 3

사전 조건:
    split_rag_testset.py --apply 를 먼저 실행해서 rag_testset.json 생성 필요
    (테스트셋 항목이 ChromaDB에서 제거된 상태여야 leakage 없음)

출력 지표:
    Hit@K  — 상위 K개 결과 안에 정답이 있는 비율 (목표: 0.70 이상)
    MRR    — 정답이 처음 등장하는 순위의 역수 평균 (목표: 0.60 이상)
    평균 평수 편차 — 쿼리 평수 vs 검색 결과 평수 차이
"""

import json
import argparse
import pathlib
import chromadb
from chromadb.utils import embedding_functions
from chroma_client import get_chroma_client

COLLECTION_NAME = "estimates"
EMBED_MODEL     = "paraphrase-multilingual-MiniLM-L12-v2"
TESTSET_FILE    = "./eval_data/rag_testset.json"
DEFAULT_TOP_K   = 5


def evaluate(test_queries: list[dict], top_k: int) -> dict:
    ef = embedding_functions.SentenceTransformerEmbeddingFunction(model_name=EMBED_MODEL)
    client     = get_chroma_client()
    collection = client.get_collection(name=COLLECTION_NAME, embedding_function=ef)

    hits              = 0
    reciprocal_ranks  = []
    size_deviations   = []
    detail_rows       = []

    for q in test_queries:
        results = collection.query(
            query_texts=[q["query"]],
            n_results=top_k,
            include=["metadatas"],
        )
        returned_meta = results["metadatas"][0]
        returned_ids  = [m["article_id"] for m in returned_meta]
        answer_ids    = set(q["정답_article_ids"])

        # Hit@K
        hit = bool(answer_ids & set(returned_ids))
        if hit:
            hits += 1

        # MRR
        rr = 0.0
        for rank, aid in enumerate(returned_ids, 1):
            if aid in answer_ids:
                rr = 1.0 / rank
                break
        reciprocal_ranks.append(rr)

        # 평수 편차
        query_size = q["메타"].get("size_pyeong") or 0
        if query_size:
            for m in returned_meta:
                result_size = int(m.get("size_pyeong") or 0)
                if result_size:
                    size_deviations.append(abs(query_size - result_size))

        detail_rows.append({
            "query_id":     q["query_id"],
            "query":        q["query"],
            "hit":          hit,
            "rr":           round(rr, 4),
            "정답_id":       list(answer_ids)[0],
            "반환순위":      (returned_ids.index(list(answer_ids)[0]) + 1)
                             if list(answer_ids)[0] in returned_ids else "-",
        })

    n       = len(test_queries)
    hit_atk = hits / n
    mrr     = sum(reciprocal_ranks) / n
    avg_dev = sum(size_deviations) / len(size_deviations) if size_deviations else None

    return {
        f"Hit@{top_k}":    round(hit_atk, 4),
        "MRR":             round(mrr, 4),
        "평균_평수_편차":    round(avg_dev, 1) if avg_dev is not None else "-",
        "테스트_쿼리_수":   n,
        "상세":            detail_rows,
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--top", type=int, default=DEFAULT_TOP_K,
                        help=f"상위 K개 검색 결과 (기본: {DEFAULT_TOP_K})")
    args = parser.parse_args()

    testset_path = pathlib.Path(TESTSET_FILE)
    if not testset_path.exists():
        print(f"[ERR] 테스트셋 파일 없음: {TESTSET_FILE}")
        print("  먼저 실행: python split_rag_testset.py --apply")
        return

    test_queries = json.loads(testset_path.read_text(encoding="utf-8"))
    print(f"테스트 쿼리 {len(test_queries)}개 로드\n")

    result = evaluate(test_queries, top_k=args.top)

    print("=" * 55)
    print("  RAG 검색 품질 평가 결과")
    print("=" * 55)
    for k, v in result.items():
        if k == "상세":
            continue
        print(f"  {k}: {v}")

    # 목표치 달성 여부
    print("\n  목표치 달성 여부:")
    top_k = args.top
    hit   = result.get(f"Hit@{top_k}", 0)
    mrr   = result.get("MRR", 0)
    print(f"  {'✅' if hit >= 0.70 else '❌'} Hit@{top_k}: {hit} (목표: ≥0.70)")
    print(f"  {'✅' if mrr >= 0.60 else '❌'} MRR:    {mrr} (목표: ≥0.60)")

    # 실패 사례 출력
    misses = [r for r in result["상세"] if not r["hit"]]
    if misses:
        print(f"\n  [미적중 사례] {len(misses)}건")
        for r in misses[:5]:
            print(f"    {r['query_id']}: {r['query']}")
        if len(misses) > 5:
            print(f"    ... 외 {len(misses) - 5}건")

    print()


if __name__ == "__main__":
    main()
