# eval_data/ — 성능 평가 데이터 폴더

## 파일 목록

| 파일 | 생성 방법 | 용도 |
|---|---|---|
| `rag_testset.json` | `split_rag_testset.py --apply` 자동 생성 | RAG Hit@5 / MRR 측정용 테스트 쿼리 20개 |
| `golden_vision.json` | 팀원이 직접 작성 | Vision 파싱 정확도 측정용 정답 레이블 20개 |
| `eval_log.csv` | `eval_record.py` 자동 누적 | 매 측정 결과 이력 |

---

## rag_testset.json

`split_rag_testset.py --apply` 실행 시 자동 생성됩니다.
**최초 1회만 생성하고 이후 수정하지 않습니다.**
(동일 테스트셋으로 측정해야 시점별 비교가 가능합니다.)

---

## golden_vision.json 작성 방법

### 기본 원칙

- 전체 데이터 중 **파싱 완료 + 이미지 있는 것**에서 20개 선택
- **최초 1회만 작성하고 이후 수정하지 않습니다** (고정 기준점)
- 데이터가 추가되어도 골든셋은 그대로 유지

선택 가능한 article_id 확인:
```bash
python -c "
import json, pathlib
data_root = pathlib.Path('./estimate_data')
for rd in sorted(data_root.iterdir()):
    if not rd.is_dir(): continue
    for ad in sorted(rd.iterdir()):
        if not ad.is_dir(): continue
        jp = ad / f'{ad.name}.json'
        if not jp.exists(): continue
        d = json.loads(jp.read_text(encoding='utf-8'))
        if d.get('parsed_estimate') and d.get('local_images'):
            print(ad.name)
"
```

### 작성 방법

1. 위 목록에서 article_id 20개 선택
2. 해당 견적서 이미지 파일을 직접 열어서 읽기
3. 이미지에서 두 가지를 읽어 입력:
   - **`실제총금액`**: 견적서 하단 합계 행 (부가세 제외)
   - **`카테고리별_소계`**: 이미지 좌측 구분 칸의 카테고리명 + 해당 소계 금액

### JSON 구조

```json
[
  {
    "article_id": "881043",
    "실제총금액": 52640000,
    "카테고리별_소계": {
      "확장공사": 2630000,
      "창호공사": 13910000,
      "도기공사": 770000,
      "타일공사": 4385000,
      "위생공사": 1975000,
      "가구공사": 7560000,
      "전기공사": 1370000,
      "조명공사": 876500,
      "도장공사": 600000,
      "시트공사": 680000,
      "바닥공사": 3780000,
      "도배공사": 970000,
      "목공사": 1207500,
      "철거공사": 2350000,
      "기타공사": 1765000,
      "세내수복공사": 2285000
    },
    "레이블_작성자": "홍길동",
    "레이블_날짜": "2026-03-22"
  }
]
```

### 작성 주의사항

- 카테고리명은 이미지 구분 칸에 적힌 **그대로** 씁니다 (파싱 결과와 매칭에 사용)
- `실제총금액`은 **부가세 제외** 합계를 씁니다
- 카테고리가 없는 견적서는 `카테고리별_소계`를 빈 객체 `{}`로 둬도 됩니다 (총금액만 평가)

### 평가 실행

```bash
python eval_golden.py            # 집계 결과
python eval_golden.py --verbose  # 건별 카테고리 소계 상세
```

| 지표 | 목표 | 설명 |
|---|---|---|
| 총금액 오차율 | 평균 ±5% 이내 | 파싱된 total_cost와 실제 금액 비교 |
| 카테고리 소계 오차율 | 평균 ±10% 이내 | line_items를 카테고리로 묶은 소계와 비교 |
| 카테고리 누락률 | 0% | 이미지에 있는 카테고리가 파싱에서 빠진 비율 |

---

## eval_log.csv

`python eval_record.py --note "변경사항"` 실행 시 자동으로 한 줄씩 추가됩니다.

```
date,data_count,parsed_count,coverage_rate,consistency_rate,
duplicate_rate,size_missing_rate,rag_hit5,rag_mrr,note
```

이력 확인:
```bash
python eval_record.py --show
```
