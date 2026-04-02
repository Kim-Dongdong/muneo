# 성능 평가 가이드

## 파이프라인 구조

```
crawler.py  →  parse_estimates.py  →  build_rag.py
                     ↓                      ↓
     estimate_data/images/{id}/{id}.json   chroma_db/
     (parsed_estimate.total_cost,
      parsed_estimate.line_items[])
```

모든 평가는 크롤러 파이프라인 출력(`crawler/estimate_data/images/`)을 기준으로 합니다.

---

## 1. 평가 항목 전체 요약

| 평가 항목 | 방법 | 목표 | 측정 시점 |
|---|---|---|---|
| Vision 파싱 — 내부합산 일치율 | 자동 검증 | 90% 이상 | 매 실행 시 |
| Vision 파싱 — 총금액 오차율 | 골든셋 | ±5% 이내 | 파서 완성 후 |
| Vision 파싱 — 항목 Recall | 골든셋 | 0.85 이상 | 파서 완성 후 |
| 누락 탐지 Precision | 골든셋 | 0.80 이상 | 매 스프린트 |
| 누락 탐지 Recall | 골든셋 | 0.85 이상 | 매 스프린트 |
| RAG 검색 — Hit@5 | 보류 테스트셋 | 0.70 이상 | 벡터 DB 구축 후 |
| RAG 검색 — MRR | 보류 테스트셋 | 0.60 이상 | 벡터 DB 구축 후 |
| 가견적서 오차율 | 실제 총액 비교 | ±20% 이내 | 가견적 기능 완성 후 |
| 사용자 만족도 | 5점 척도 설문 | 4.0 이상 | 최종 테스트 |

> **평가 우선순위**: Vision 파싱 정확도 → 누락 탐지 → RAG 검색 순으로 검증합니다.
> 파서가 이미지를 잘못 읽으면 그 위에 쌓인 모든 평가가 무의미해지기 때문입니다.

---

## 2. Vision 파싱 정확도 평가

### 왜 필요한가

```
이미지 → [Claude Vision] → JSON → [누락탐지] → [RAG]
          ↑ 여기서 숫자/항목을 잘못 읽으면 이후 모든 단계가 오염됨
```

`parse_estimates.py`가 견적서 이미지에서 항목과 금액을 얼마나 정확하게 추출하는지 검증합니다.

크롤러 파이프라인의 JSON 구조:

```json
{
  "article_id": "12345",
  "parsed_estimate": {
    "total_cost": 21800000,
    "line_items": [
      {
        "code": "227",
        "category": "창호공사",
        "description": "ABS도어폼(일반)",
        "unit_price": 150000,
        "quantity": 5.0,
        "unit": "짝",
        "amount": 750000
      }
    ]
  }
}
```

### 2-1. 내부합산 일치율 (자동 검증 — 골든셋 불필요)

골든셋 없이 **지금 당장 자동으로** 검사할 수 있는 지표입니다.
`sum(line_items[i].amount) ≈ total_cost` 인지 확인합니다.

**실행 방법**

```bash
python internal_consistency_check.py
python internal_consistency_check.py --dir crawler/estimate_data/images
```

결과 예시:

```
[DIR] crawler/estimate_data/images  (48개 파일)
----------------------------------------------------------------
  [OK]  12345.json  총금액: 21,800,000원  /  합계: 21,800,000원  /  오차: 0.0%  항목수: 23개
  [NG]  67890.json  총금액: 15,000,000원  /  합계: 12,500,000원  /  오차: 16.7%  항목수: 18개
  ...
================================================================
[OK]  내부합산 일치율: 91.7%  (44/48건)  [목표: 90% 이상]
================================================================
```

**오차가 자주 나는 원인**
- VAT, 공과잡비 등 소계에 없는 항목이 total_cost에 포함된 경우
- 이미지 마지막 페이지의 합계란만 파싱하고 세부 항목이 누락된 경우
- amount가 null인 항목이 많아 합계가 과소 계산되는 경우

### 2-2. 총금액 오차율 (골든셋 필요)

사람이 직접 확인한 실제 총금액과 Claude가 파싱한 `total_cost`를 비교합니다.

**골든셋 구성** — 크롤링된 견적서 중 20개를 직접 이미지 보며 레이블링합니다.

```json
// golden_set_vision.json
[
  {
    "article_id": "12345",
    "실제총금액": 21800000,
    "정답_항목수": 23,
    "레이블_작성자": "팀원A",
    "레이블_날짜": "2026-03-20"
  }
]
```

**계산 코드**

```python
def evaluate_total_cost_accuracy(golden_set: list) -> dict:
    """
    golden_set의 article_id로 해당 JSON을 읽어 total_cost와 비교합니다.
    """
    import json, pathlib
    errors = []
    IMAGES_DIR = pathlib.Path("crawler/estimate_data/images")

    for gold in golden_set:
        aid = gold["article_id"]
        json_path = IMAGES_DIR / aid / f"{aid}.json"
        data = json.loads(json_path.read_text(encoding="utf-8"))
        파싱 = data.get("parsed_estimate", {}).get("total_cost") or 0
        실제 = gold["실제총금액"]
        if 실제 > 0:
            오차율 = abs(실제 - 파싱) / 실제 * 100
            errors.append({"article_id": aid, "오차율": round(오차율, 2), "실제": 실제, "파싱": 파싱})

    avg = sum(e["오차율"] for e in errors) / len(errors) if errors else 0
    return {
        "평균_오차율":   round(avg, 2),
        "5%이내_비율":  round(sum(1 for e in errors if e["오차율"] <= 5) / len(errors), 4),
        "테스트_수":    len(errors),
        "상세":         errors,
    }
```

### 2-3. 항목 Recall (골든셋 필요)

실제 견적서에 있는 항목 중 Claude가 몇 개나 찾아냈는지 측정합니다.
`line_items[i].description` 또는 `line_items[i].category`를 정답과 비교합니다.
골든셋 20개는 고정한 다음, 계속 파싱을 진행하면서 얼마나 성능이 좋아지나 반복해서 테스트하는것.

**골든셋 구성**

```json
// golden_set_vision.json (2-2와 같은 파일에 필드 추가)
[
  {
    "article_id": "12345",
    "실제총금액": 21800000,
    "정답_항목": [
      {"category": "창호공사", "description": "ABS도어폼(일반)"},
      {"category": "타일공사", "description": "욕실 바닥타일"}
    ],
    "레이블_작성자": "팀원A",
    "레이블_날짜": "2026-03-20"
  }
]
```

**계산 코드**

```python
def evaluate_item_recall(golden_set: list) -> dict:
    import json, pathlib
    total_tp, total_fn = 0, 0
    IMAGES_DIR = pathlib.Path("crawler/estimate_data/images")

    for gold in golden_set:
        aid = gold["article_id"]
        json_path = IMAGES_DIR / aid / f"{aid}.json"
        data = json.loads(json_path.read_text(encoding="utf-8"))
        파싱_항목 = data.get("parsed_estimate", {}).get("line_items", [])

        # 파싱된 description/category 텍스트 전체를 하나로 합침
        파싱_텍스트 = " ".join(
            f"{i.get('category','')} {i.get('description','')}"
            for i in 파싱_항목
        )

        for 정답 in gold["정답_항목"]:
            키워드 = 정답["description"][:4]  # 앞 4글자로 부분 매칭
            if 키워드 in 파싱_텍스트:
                total_tp += 1
            else:
                total_fn += 1

    recall = total_tp / (total_tp + total_fn) if (total_tp + total_fn) > 0 else 0
    return {"Recall": round(recall, 4), "TP": total_tp, "FN": total_fn}
```

---

## 3. 누락 탐지 평가 (Precision / Recall)

### 개념 설명

```
실제 견적서에서 "철거비가 누락되어 있다"고 AI가 판단했을 때,

Precision = 맞게 누락이라고 한 것 / AI가 누락이라고 한 전체
            → AI가 누락이라고 한 게 실제로도 누락인가? (정확도)

Recall    = 맞게 누락이라고 한 것 / 실제 누락된 전체
            → 실제로 누락된 것 중에 AI가 몇 개나 잡아냈는가? (탐지율)
```

이 서비스에서는 **Recall이 더 중요**합니다.
누락 항목을 못 잡는 것(Recall 낮음)이 잘못 잡는 것(Precision 낮음)보다 소비자에게 더 큰 피해를 주기 때문입니다.

### 탐지 방식

크롤러 파이프라인에서 누락 탐지는 `line_items[i].description`과 `line_items[i].category`를 기반으로 키워드 매칭합니다.

| 체크 항목 | 탐지 키워드 (description 또는 category 기준) |
|---|---|
| 철거비 | "철거" |
| 폐기물처리비 | "폐기물", "폐기물처리", "쓰레기처리" |
| 사다리차비용 | "사다리차", "양중", "호이스트" |
| 입주청소비 | "입주청소" |
| 부가세명시 | "부가세", "VAT", "V.A.T" |

### 골든셋 구성

크롤링된 견적서 중 **30개**를 직접 이미지 보며 레이블링합니다.

```json
// golden_set_missing.json
[
  {
    "article_id": "12345",
    "정답_누락항목": ["사다리차비용"],
    "정답_포함항목": ["철거비", "폐기물처리비", "입주청소비", "부가세명시"],
    "레이블_작성자": "팀원A",
    "레이블_날짜": "2026-03-20"
  },
  {
    "article_id": "67890",
    "정답_누락항목": ["폐기물처리비", "사다리차비용", "입주청소비"],
    "정답_포함항목": ["철거비", "부가세명시"],
    "레이블_작성자": "팀원B",
    "레이블_날짜": "2026-03-20"
  }
]
```

### 계산 코드

```python
REQUIRED_KEYWORDS = {
    "철거비":      ["철거"],
    "폐기물처리비": ["폐기물", "폐기물처리", "쓰레기처리"],
    "사다리차비용": ["사다리차", "양중", "호이스트"],
    "입주청소비":  ["입주청소"],
    "부가세명시":  ["부가세", "VAT", "V.A.T"],
}


def detect_missing(article_id: str) -> set:
    """
    line_items의 description/category에서 누락 항목을 탐지합니다.
    누락된 항목명 set을 반환합니다.
    """
    import json, pathlib
    json_path = pathlib.Path(f"crawler/estimate_data/images/{article_id}/{article_id}.json")
    data = json.loads(json_path.read_text(encoding="utf-8"))
    line_items = data.get("parsed_estimate", {}).get("line_items", [])

    # description + category 텍스트 전체 합치기
    전체_텍스트 = " ".join(
        f"{i.get('category','')} {i.get('description','')}"
        for i in line_items
    ).replace(" ", "")

    누락 = set()
    for 항목명, keywords in REQUIRED_KEYWORDS.items():
        if not any(kw in 전체_텍스트 for kw in keywords):
            누락.add(항목명)
    return 누락


def evaluate_missing_detection(golden_set: list) -> dict:
    total_tp = total_fp = total_fn = 0

    for gold in golden_set:
        정답_누락 = set(gold["정답_누락항목"])
        AI_누락   = detect_missing(gold["article_id"])

        total_tp += len(정답_누락 & AI_누락)
        total_fp += len(AI_누락 - 정답_누락)
        total_fn += len(정답_누락 - AI_누락)

    precision = total_tp / (total_tp + total_fp) if (total_tp + total_fp) > 0 else 0
    recall    = total_tp / (total_tp + total_fn) if (total_tp + total_fn) > 0 else 0
    f1        = 2 * precision * recall / (precision + recall) if (precision + recall) > 0 else 0

    return {
        "Precision": round(precision, 4),
        "Recall":    round(recall, 4),
        "F1":        round(f1, 4),
        "TP": total_tp, "FP": total_fp, "FN": total_fn,
    }
```

---

## 4. RAG 검색 품질 평가 (Hit@K / MRR)

### 왜 RAGAS가 아닌가

현재 `search_test.py`는 **"유사한 견적 사례를 찾아주는 검색 시스템"** 입니다.
RAGAS는 "질문 → 근거 문서 → 답변 생성"하는 QA 시스템 전용 지표이므로 이 구조에 맞지 않습니다.
대신 검색 시스템에 표준적으로 쓰이는 **Hit@K**와 **MRR**을 사용합니다.

### 지표 개념

**Hit@K (적중률)**
```
K개의 검색 결과 안에 정답이 하나라도 포함되어 있는가?

Hit@5 = (정답이 상위 5개 안에 있는 쿼리 수) / (전체 쿼리 수)

→ 0.70이면: 10번 검색했을 때 7번은 상위 5개 안에 유사한 견적이 있음
```

**MRR (Mean Reciprocal Rank, 평균 역순위)**
```
정답이 몇 번째에 처음 등장하는가?

1등이면 1/1 = 1.00
2등이면 1/2 = 0.50
3등이면 1/3 = 0.33
5등이면 1/5 = 0.20

MRR = 모든 쿼리의 역순위 평균

→ 0.60이면: 평균적으로 1.7번째에 관련 견적이 등장함
```

### 테스트셋 구성 방법

`build_rag.py` 실행 **전에** 미리 빼둔 보류(hold-out) 견적서 **20개**를 테스트셋으로 사용합니다.

```
전략:
  크롤링된 견적서 N개 중 20개를 미리 분리
  → 분리된 20개는 build_rag.py 실행 시 DB에 넣지 않음
  → 이 20개의 request_body_text + size_pyeong으로 쿼리를 구성
  → 유사도 순위를 기반으로 Hit@K, MRR 계산
```

```json
// rag_test_queries.json
[
  {
    "query_id": "q_001",
    "article_id": "12345",
    "query": "24평 아파트 전체 리모델링 샷시 타일 도배 마루",
    "정답_article_ids": ["12345"],
    "메타": {"size_pyeong": 24}
  },
  {
    "query_id": "q_002",
    "article_id": "67890",
    "query": "32평 욕실 타일 도배 바닥 전기 리모델링",
    "정답_article_ids": ["67890"],
    "메타": {"size_pyeong": 32}
  }
]
```

### 계산 코드

```python
import json
import chromadb
from chromadb.utils import embedding_functions

CHROMA_DIR      = "./crawler/chroma_db"
COLLECTION_NAME = "estimates"
EMBED_MODEL     = "paraphrase-multilingual-MiniLM-L12-v2"


def evaluate_rag_search(test_queries: list, top_k: int = 5) -> dict:
    chroma_client = chromadb.PersistentClient(path=CHROMA_DIR)
    ef = embedding_functions.SentenceTransformerEmbeddingFunction(model_name=EMBED_MODEL)
    collection = chroma_client.get_collection(name=COLLECTION_NAME, embedding_function=ef)

    hits = 0
    reciprocal_ranks = []
    size_deviations  = []

    for q in test_queries:
        results = collection.query(
            query_texts=[q["query"]],
            n_results=top_k,
            include=["metadatas"],
        )
        반환된_ids  = [m["article_id"] for m in results["metadatas"][0]]
        반환된_평수 = [int(m.get("size_pyeong", 0)) for m in results["metadatas"][0]]
        정답_ids    = set(q["정답_article_ids"])

        # Hit@K
        if 정답_ids & set(반환된_ids):
            hits += 1

        # MRR
        rr = 0.0
        for rank, aid in enumerate(반환된_ids, 1):
            if aid in 정답_ids:
                rr = 1.0 / rank
                break
        reciprocal_ranks.append(rr)

        # 평수 편차 (보조 지표)
        쿼리_평수 = q["메타"]["size_pyeong"]
        size_deviations.extend(abs(쿼리_평수 - p) for p in 반환된_평수)

    return {
        f"Hit@{top_k}":  round(hits / len(test_queries), 4),
        "MRR":           round(sum(reciprocal_ranks) / len(reciprocal_ranks), 4),
        "평균_평수_편차": round(sum(size_deviations) / len(size_deviations), 1),
        "테스트_쿼리_수": len(test_queries),
    }


if __name__ == "__main__":
    queries = json.loads(open("rag_test_queries.json", encoding="utf-8").read())
    result  = evaluate_rag_search(queries, top_k=5)
    print(result)
    # → {'Hit@5': 0.75, 'MRR': 0.62, '평균_평수_편차': 4.3, '테스트_쿼리_수': 20}
```

---

## 5. 가견적서 정확도 평가

> **가견적 생성 기능 완성 후 적용합니다.** 현재는 평가 설계만 기록합니다.

테스트셋(RAG에서 제외한 20개)의 메타데이터(지역/평수/공종)만 입력해서 가견적서를 생성하고,
실제 `total_cost`와 예측 범위를 비교합니다.

```python
def evaluate_estimate_accuracy(test_set: list) -> dict:
    """
    test_set : rag_test_queries.json의 article_id 목록으로 JSON 로드
    generate_estimate() : 가견적 기능 완성 후 연결
    """
    import json, pathlib
    IMAGES_DIR = pathlib.Path("crawler/estimate_data/images")
    within_range, errors = 0, []

    for q in test_set:
        aid  = q["article_id"]
        data = json.loads((IMAGES_DIR / aid / f"{aid}.json").read_text(encoding="utf-8"))
        실제  = data.get("parsed_estimate", {}).get("total_cost") or 0

        # TODO: 가견적 기능 완성 후 연결
        가견적  = generate_estimate(data)
        예측최소 = 가견적["예상총액_최소"]
        예측최대 = 가견적["예상총액_최대"]

        if 예측최소 <= 실제 <= 예측최대:
            within_range += 1

        예측중간 = (예측최소 + 예측최대) / 2
        errors.append(abs(실제 - 예측중간) / 실제 * 100 if 실제 else 0)

    return {
        "범위내_정확도": round(within_range / len(test_set), 4),
        "평균_오차율":   round(sum(errors) / len(errors), 2),
        "테스트_수":     len(test_set),
    }
```

---

## 6. 평가 기록 양식

매 스프린트마다 아래 표를 채워서 기록합니다.
수치가 올라가는 흐름이 발표의 핵심 근거가 됩니다.

### Vision 파싱 기록

| 측정일 | 데이터 수 | 내부합산 일치율 | 총금액 오차율 | 항목 Recall | 변경사항 |
|---|---|---|---|---|---|
| - | - | - | - | - | 초기 |

### 누락 탐지 기록

| 측정일 | 데이터 수 | Precision | Recall | F1 | 변경사항 |
|---|---|---|---|---|---|
| - | - | - | - | - | 초기 |

### RAG 검색 기록

| 측정일 | DB 데이터 수 | Hit@5 | MRR | 평균 평수 편차 | 변경사항 |
|---|---|---|---|---|---|
| - | - | - | - | - | 초기 |

---

## 7. 성능 개선 전략

### Vision 파싱 — 내부합산 일치율이 낮을 때

1. `internal_consistency_check.py` 실행 → `[NG]` 파일의 원본 이미지 직접 확인, 패턴 파악
2. `parse_estimates.py`의 `PARSE_PROMPT`에 "amount가 없는 항목은 반드시 null 표기" 강조 추가
3. `merge_parsed_results()` 로직 재검토 — 여러 이미지 합산 시 중복 항목 처리

### Vision 파싱 — 항목 Recall이 낮을 때

1. `parse_estimates.py`의 `max_tokens` 증가 (현재 4096 → 8192)
2. 이미지 화질 낮은 경우 업스케일 전처리 추가
3. 페이지가 많은 견적서는 이미지를 나눠서 호출 후 병합

### 누락 탐지 — Recall이 낮을 때

1. `REQUIRED_KEYWORDS` 유사어 보강
   - 사다리차 → "호이스트", "리프트", "고소작업차"
   - 폐기물처리 → "잔재", "건설폐기물"
2. `parse_estimates.py`의 `PARSE_PROMPT`에 필수 항목 명시 추가
3. 골든셋 분석 → 어떤 항목을 자주 놓치는지 패턴 파악

### RAG 검색 — Hit@5가 낮을 때

1. `build_rag.py`의 `build_document()` 개선
   - 현재: `"{size}평\n요청공사: {request_text}"`
   - 개선: `has_*` 플래그를 텍스트로 추가해 임베딩 품질 향상
2. 평수 필터 추가 (`where={"size_pyeong": {"$gte": 평수-5, "$lte": 평수+5}}`)
3. 임베딩 모델 교체 검토 (`ko-sroberta-multitask` 등 한국어 특화 모델)

### RAG 검색 — MRR이 낮을 때

1. 메타데이터 필터 + 벡터 검색 조합한 하이브리드 검색 적용
2. 평수 유사도로 2차 정렬(reranking) 추가
3. `n_results`를 늘려 더 많은 후보 가져온 뒤 필터링
