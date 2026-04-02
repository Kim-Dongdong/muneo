"""
search_test.py — ChromaDB에서 유사 견적 사례 검색

실행:
    python search_test.py
    python search_test.py "32평, 도배 샷시 타일 욕실 리모델링"
    python search_test.py "강서구 25평 전체 리모델링" --top 3

옵션:
    쿼리 문자열  (기본값: "32평, 도배 샷시 타일 욕실 리모델링")
    --top N      반환 결과 수 (기본값: 5)
"""

import sys
import json
import argparse
import chromadb
from chromadb.utils import embedding_functions
from chroma_client import get_chroma_client

# ══════════════════════════════════════════════════════
# 설정
# ══════════════════════════════════════════════════════

COLLECTION_NAME = "estimates"
EMBED_MODEL     = "paraphrase-multilingual-MiniLM-L12-v2"
DEFAULT_QUERY   = "32평, 도배 샷시 타일 욕실 리모델링"
DEFAULT_TOP_K   = 5


# ══════════════════════════════════════════════════════
# 결과 포맷
# ══════════════════════════════════════════════════════

def format_has_flags(meta: dict) -> str:
    """has_* 필드 중 'true'인 것만 모아 표시."""
    labels = {
        "has_창호": "창호",
        "has_도배": "도배",
        "has_타일": "타일",
        "has_가구": "가구",
        "has_욕실": "욕실",
        "has_바닥": "바닥",
        "has_전기": "전기",
        "has_조명": "조명",
    }
    active = [v for k, v in labels.items() if meta.get(k) == "true"]
    return ", ".join(active) if active else "정보 없음"


def format_top_categories(line_items: list[dict], top_n: int = 5) -> str:
    """카테고리별 금액 합산 후 상위 N개 표시."""
    totals: dict[str, int] = {}
    for item in line_items:
        cat = item.get("category") or "기타"
        amount = int(item.get("amount") or 0)
        totals[cat] = totals.get(cat, 0) + amount

    top = sorted(totals.items(), key=lambda x: -x[1])[:top_n]
    return " / ".join(f"{c} {a:,}" for c, a in top) if top else "정보 없음"


def format_result(rank: int, doc: str, meta: dict, distance: float) -> str:
    size    = meta.get("size_pyeong", 0)
    total   = meta.get("total_cost", 0)
    cpp     = meta.get("cost_per_pyeong", 0)
    art_id  = meta.get("article_id", "?")
    similarity = max(0.0, 1.0 - distance)

    try:
        line_items = json.loads(meta.get("line_items_json") or "[]")
    except Exception:
        line_items = []

    # 요청공사 요약 (document 두 번째 줄 이후)
    request_summary = doc.split("요청공사:", 1)[-1].strip()
    request_summary = " ".join(request_summary.split())[:100]

    lines = [
        f"[유사 사례 {rank}]  article_id: {art_id}  |  유사도: {similarity:.3f}",
        f"  평수: {size}평  /  총액: {total:,}원  /  평당단가: {cpp:,}원",
        f"  공사 항목: {format_has_flags(meta)}",
        f"  요청공사: {request_summary}",
        f"  주요 항목: {format_top_categories(line_items)}",
    ]
    if meta.get("image_path"):
        lines.append(f"  대표 이미지: {meta['image_path']}")

    return "\n".join(lines)


# ══════════════════════════════════════════════════════
# 검색
# ══════════════════════════════════════════════════════

def search(query: str, top_k: int = DEFAULT_TOP_K) -> None:
    chroma_client = get_chroma_client()
    ef = embedding_functions.SentenceTransformerEmbeddingFunction(
        model_name=EMBED_MODEL
    )

    try:
        collection = chroma_client.get_collection(
            name=COLLECTION_NAME,
            embedding_function=ef,
        )
    except Exception:
        print(f"[ERR] 컬렉션 '{COLLECTION_NAME}'을 찾을 수 없습니다.")
        print("   먼저 build_rag.py를 실행하세요.")
        return

    total_docs = collection.count()
    actual_k   = min(top_k, total_docs)

    if total_docs == 0:
        print("[ERR] DB가 비어 있습니다. build_rag.py를 먼저 실행하세요.")
        return

    results = collection.query(
        query_texts=[query],
        n_results=actual_k,
        include=["documents", "metadatas", "distances"],
    )

    documents = results["documents"][0]
    metadatas = results["metadatas"][0]
    distances = results["distances"][0]

    print(f"\n[SEARCH] 검색어: {query}")
    print(f"   DB 총 {total_docs}건 중 상위 {actual_k}건\n")
    print("=" * 65)

    for i, (doc, meta, dist) in enumerate(zip(documents, metadatas, distances), 1):
        print(format_result(i, doc, meta, dist))
        print("-" * 65)


# ══════════════════════════════════════════════════════
# 진입점
# ══════════════════════════════════════════════════════

def main():
    parser = argparse.ArgumentParser(description="견적 RAG 검색")
    parser.add_argument("query", nargs="?", default=DEFAULT_QUERY,
                        help="검색 쿼리 (기본값: 32평 리모델링)")
    parser.add_argument("--top", type=int, default=DEFAULT_TOP_K,
                        help=f"반환 결과 수 (기본값: {DEFAULT_TOP_K})")
    args = parser.parse_args()

    search(args.query, args.top)


if __name__ == "__main__":
    main()
