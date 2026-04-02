# 파싱 정확도 개선 로그

## 개요

인테리어 견적서 이미지를 Claude Vision API(claude-sonnet-4-6)로 파싱하는 과정에서
발생한 문제들과 해결 과정을 기록한 문서.

파싱 결과는 `estimate_data/{지역}/{article_id}/{article_id}.json`의
`parsed_estimate` 필드에 저장된다.

---

## 평가 지표

파싱 품질은 `eval_auto.py`로 측정한다.

| 지표 | 설명 | 목표 |
|---|---|---|
| **내부합산 일치율** | `line_items` 합계 vs `total_cost` (±10% 이내) | ≥ 90% |
| **중복집계 의심률** | 항목합계 > total_cost × 1.3 인 비율 | 0% |
| **size_pyeong 미추출률** | 평수가 0 또는 없는 비율 | ≤ 10% |

---

## 개선 이력

### 1단계 — 기초 파싱 구조 (초기)

**구현 내용**
- Claude Vision API로 이미지를 base64 인코딩 후 전송
- `is_estimate` 플래그로 견적서 여부 판단
- 필드: `code`, `category`, `description`, `unit_price`, `quantity`, `unit`, `amount`

**초기 문제점**
- 요약 테이블과 상세 테이블을 구분하지 못해 두 테이블을 동시에 파싱 → 중복집계 발생
- 부가세 포함 금액을 total_cost로 사용하는 경우 발생
- 단가/금액 열이 뒤바뀌어 읽히는 경우 발생

---

### 2단계 — 이미지 전처리 개선

**문제**: 세로로 긴 견적서 이미지(4000px 이상)는 토큰 한도 초과 또는 하단 내용 누락

**해결**
- 너비 > 1400px이면 비율 유지 축소 (토큰 절약)
- 높이 > 4000px이면 3000px 단위 청크로 분할 처리
- 청크 간 겹침(overlap) 설정으로 행 잘림 방지

```python
SPLIT_HEIGHT_THRESHOLD = 4000
CHUNK_HEIGHT           = 3000
MAX_PARSE_WIDTH        = 1400
```

---

### 3단계 — 프롬프트 개선 (1차)

**추가된 규칙**

1. **요약/상세 테이블 구분 규칙**
   - 상세 테이블(행 30개 이상, 수량·단가 있음)이 있으면 반드시 상세만 파싱
   - 요약 테이블만 있을 때만 요약 테이블 사용

2. **대분류 합계 행 제외 규칙**
   - `소계`, `합계`, `총계`, `공사비합계` 등 집계 행 제외
   - 상세 테이블 내 카테고리 소계 행 제외 (중복집계 방지)

3. **amount / unit_price 구분 규칙**
   - `amount = 단가 × 수량` 검증
   - `unit_price > amount` 이고 `amount × quantity ≈ unit_price` 이면 열 뒤바뀜으로 판단 → 교환

4. **total_cost 선택 우선순위 명시**
   - 1순위: 부가세 제외 합계
   - 2순위: 부가세 포함 합계 / 1.1
   - 부가세 행 금액을 total_cost에 더하지 않도록 명시

---

### 4단계 — 후처리 로직 추가

**문제**: 프롬프트로 지시해도 모델이 집계 행을 포함하는 경우 발생

**해결: `_fix_column_swap()` 함수**
- Case 1 (열 뒤바뀜): `unit_price > amount` 이고 `amount × qty ≈ unit_price` → 교환
- Case 2 (합계가 단가 열에 기입): `unit_price == amount` 이고 `qty > 1` → `unit_price = amount / qty`

**해결: `_remove_aggregate_items()` 함수**
- 1단계: description이 `합계`, `소계`, `총계` 등 키워드 포함 시 제거
- 2단계: `description == category명`인 행 제거 (카테고리 소계 행)
- 3단계: `line_sum > total_cost × 1.1`이면 카테고리 내 `amount ≈ 다른 항목 합`인 행 제거

모든 병합 함수(`_merge_chunk_results`, `merge_parsed_results`)에 적용.

---

### 5단계 — 다중 이미지 처리 전략 개선

**문제 케이스 (article_id: 847760)**
- 2장의 이미지 중 하나(847760_0.jpg)가 다른 프로젝트의 견적서
- 두 이미지 line_items가 무조건 합산되어 항목합계 > total_cost

**기존 동작** (`merge_parsed_results`)
```
모든 is_estimate=True 이미지의 line_items 단순 합산
```

**개선된 동작**
1. 각 이미지의 내부 일관성 계산: `|line_sum - total_cost| / total_cost`
2. **총금액이 다른 이미지가 혼재** → 독립된 견적서로 판단 → 일관성이 가장 높은 단일 이미지만 사용
3. **총금액이 같거나 하나에만 있음** → 동일 견적서 여러 페이지 → 중복 제거 후 병합

```python
totals = {int(r.get("total_cost") or 0) for r in estimate_results}
if len(totals) >= 2:
    best = min(estimate_results, key=_calc_consistency)
    # best 이미지만 사용
```

**결과**: 847760 불일치율 27.7% → 0% (100% 일치)

---

### 6단계 — 청크 병합 중복 제거 키 개선

**문제**: 이미지를 청크로 분할 시 겹침 구간에서 같은 행이 OCR 오차로 다르게 읽힘

**예시 (타일공사 항목 중복)**
- `욕실바닥(300×300): 80,000` ↔ `욕실보닥(300*300): 80,000`
- `욕조인트: 20,000` ↔ `욕조포인트: 20,000`
- `주방벽(300×600): 80,000` ↔ `주방벽(300*600): 80,000`

**기존 중복 제거 키**: `(code, description앞8자)` → OCR 오차로 다른 키 생성 → 중복 통과

**개선된 중복 제거 키**: `(category, amount, unit_price)`
- OCR로 인해 description이 조금씩 달라져도 금액이 같으면 같은 항목으로 판단
- code가 있으면 `(code, category, amount, unit_price)` 로 더 정밀하게 구분

```python
def _chunk_dedup_key(item: dict) -> tuple:
    code   = item.get("code", "")
    cat    = item.get("category", "")
    amt    = int(item.get("amount") or 0)
    unit_p = int(item.get("unit_price") or 0)
    if code:
        return (code, cat, amt, unit_p)
    return (cat, amt, unit_p, item.get("description", "")[:4])
```

**결과**: 847760 line_items 134개 → 117개 (OCR 중복 17항목 제거)

---

### 7단계 — 청크 겹침 크기 조정

| 시도 | 값 | 결과 |
|---|---|---|
| 초기 | 100px | 행 잘림 발생 가능 |
| 1차 수정 | 400px | 겹침 과다 → OCR 중복 대폭 증가 |
| 최종 | 200px | 잘림 방지 + 중복 최소화 균형 |

---

### 8단계 — Python 3.10 호환성 수정

**문제**: `dict | None` 타입 힌트 사용 시 Python 3.10에서 오류 발생

```
TypeError: unsupported operand type(s) for |: 'type' and 'NoneType'
```

**해결**: 파일 상단에 `from __future__ import annotations` 추가

---

### 10단계 — 프롬프트 자기검증 규칙 추가 + 후처리 보강

**문제 케이스 (article_id: 856109)**
- total_cost: 42,970,000 / line_items 합계: 36,288,500 → **오차 15.5%**
- 이미지 내 일부 항목이 파싱에서 누락된 것으로 추정 (약 6.68M 분량)
- `unit_price=7, quantity=22000` 처럼 단가와 수량이 뒤바뀐 항목 발견
  → 기존 규칙 4는 `unit_price > amount` 조건만 검사 → 이 패턴은 통과됨

**해결 1: PARSE_PROMPT에 규칙 6 추가**

모델이 파싱 완료 후 스스로 검증하도록 지시:

```
━━━ 규칙 6: 파싱 후 자기검증 ━━━

1. 합계 검증
   sum(line_items[*].amount) 와 total_cost의 차이가 10% 이상이면
   → 이미지를 처음부터 다시 검토하여 누락된 행을 찾아 추가한다.

2. 단가 이상값 검증
   unit_price < 1000 이고 quantity >= 1000 인 항목은
   → unit_price와 quantity가 뒤바뀐 것으로 판단하고 교환한다.
```

**해결 2: `_fix_column_swap()` Case 3 추가**

```python
# Case 3: unit_price < 1000 이고 quantity >= 1000 → 열 뒤바뀜 의심
if up < 1000 and qty >= 1000 and amt > 0:
    if abs(int(qty) * up - amt) / amt < 0.01:
        item["unit_price"] = int(qty)
        item["quantity"]   = float(up)
```

**해결 3: `_add_consistency_warning()` 함수 추가**

파싱 후 합계 오차가 10% 초과이면 `_parse_warning` 필드를 결과에 추가.
재파싱이 필요한 항목을 자동으로 식별하는 데 활용.

```python
# 파싱 저장 시 경고 출력
[WARN] 합계 불일치: items=36,288,500 total=42,970,000 오차=15.5% -> 재파싱 권장
```

`merge_parsed_results()`, `_merge_chunk_results()`, `process_article()` 모두에 적용.

---

### 9단계 — Windows 터미널 인코딩 수정

**문제**: Windows 터미널(cp949)에서 특수문자(`→`, `—`, `━`) 출력 시 UnicodeEncodeError 발생

```
UnicodeEncodeError: 'cp949' codec can't encode character '\u2014' in position 19
```

**해결**: print 문의 특수문자를 ASCII로 교체
- `—` → `-`
- `→` → `->`
- `━━━` → 제거

---

## 현재 파싱 파이프라인 요약

```
이미지 파일
    ↓
리사이징 (너비 > 1400px → 축소)
    ↓
세로 분할 (높이 > 4000px → 3000px 청크, 200px 겹침)
    ↓
Claude Vision API 호출 (PARSE_PROMPT)
  - 규칙 6: 파싱 후 모델 자기검증 (합계 검증 + 단가 이상값 검증)
    ↓ 청크가 여러 개인 경우
_merge_chunk_results()
  - (category, amount, unit_price) 키로 OCR 중복 제거
  - _fix_column_swap() 적용 (Case 1~3)
  - _remove_aggregate_items() 적용
  - _add_consistency_warning() 적용
    ↓
이미지 여러 장인 경우
merge_parsed_results()
  - 총금액 다름 → 일관성 최고 이미지 선택
  - 총금액 같음 → 중복 제거 병합
  - _fix_column_swap() 적용 (Case 1~3)
  - _remove_aggregate_items() 적용
  - _add_consistency_warning() 적용
    ↓
JSON 저장 (parsed_estimate 필드)
  - _parse_warning 있으면 콘솔 경고 출력 → 재파싱 대상 식별
```

---

## 알려진 한계

| 케이스 | 설명 | 현재 대응 |
|---|---|---|
| OCR 숫자 오독 | 1→7, 0→8 등 숫자 오독 | 미해결 (Vision 모델 한계) |
| 이미지 품질 불량 | 흐릿하거나 기울어진 이미지 | 미해결 |
| 비표준 견적서 양식 | 열 순서가 완전히 다른 경우 | 프롬프트 일부 대응 |
| 카테고리 3개 미만 소계 탐지 | 오탐 방지로 3개 미만은 건드리지 않음 | 부분 미해결 |

---

## 관련 파일

| 파일 | 역할 |
|---|---|
| `parse_estimates.py` | 파싱 실행 (실시간 / 배치) |
| `eval_auto.py` | 파싱 내부 일관성 자동 평가 |
| `eval_golden.py` | 골든셋 기반 파싱 정확도 평가 |
| `check_parsed.py` | 파싱 완료 현황 확인 |
| `eval_data/golden_vision.json` | 20개 수작업 정답 레이블 |
