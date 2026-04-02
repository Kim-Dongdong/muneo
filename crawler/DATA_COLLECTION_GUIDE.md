# 데이터 수집 및 신뢰성 평가 전체 가이드

> 크롤링부터 가견적 동작까지 전체 과정을 단계별로 설명합니다.
> 각 단계에서 무엇을 확인하고, 실패하면 어떻게 대응하는지를 포함합니다.

---

## 전체 흐름

```
ROUND 1~N 반복 (데이터 목표 달성까지)
┌─────────────────────────────────────────────────────────────┐
│                                                             │
│  크롤링 → 정리 → 파싱 ──→ 품질 평가 ──→ 목표 미달?         │
│                            (eval_auto)       │              │
│                                              └── 재파싱 ──┐ │
│                                                            │ │
│                            목표 달성 ──────────────────────┘ │
└─────────────────────────────────────────────────────────────┘
         │
         ▼
DB 구축 → 테스트셋 분리 → RAG 평가 → 목표 미달? → 튜닝 → 반복
         │
         ▼
가견적 테스트 → 최종 평가 기록
```

---

## STEP 1 — 크롤링

```bash
python crawler.py
```

**확인할 것**
- 콘솔에 수집 건수 출력 확인
- `estimate_data/{지역}/{article_id}/` 폴더 생성 여부

**문제 상황 대응**

| 증상 | 원인 | 조치 |
|---|---|---|
| body_text 비어있음 | iframe 진입 실패 | SLEEP_SEC 늘리기 (1.5 → 2.0) |
| 이미지 0개 | 이미지 필터링 과다 | `NOISE_KEYWORDS` 확인 |
| 수집이 너무 적음 | 한 업체만 크롤링 | 다른 업체 member_hash 추가 |

**데이터 목표**

| 단계 | 수집 목표 | 비고 |
|---|---|---|
| 1차 | 100개 | 파싱 품질 검증 시작 |
| 2차 | 200개 | RAG 동작 최소 요건 |
| 3차 | 300개 이상 | ±20% 가견적 목표 |

---

## STEP 2 — 불량 데이터 정리

```bash
# 먼저 dry-run으로 확인
python cleanup_bad_data.py

# 목록 확인 후 실제 삭제
python cleanup_bad_data.py --delete
```

**삭제 기준**
- JSON 없는 폴더 (이미지만 존재)
- `body_text` 비어있는 폴더 (iframe 실패)
- 이미지 URL은 있는데 실제 이미지 파일 없는 폴더

---

## STEP 3 — size_pyeong 보완

```bash
python fix_size_pyeong.py           # 보완 가능 건수 확인
python fix_size_pyeong.py --apply   # 실제 저장
```

`body_text`에서 평수를 못 찾은 경우 `request_body_text`와 `post_title`에서 추가 추출합니다.

---

## STEP 4 — 파싱 전 1차 품질 측정

파싱 실행 전에 현재 상태를 기록합니다.

```bash
python eval_record.py --note "크롤링 1차 완료 (N개)"
```

**이 시점 기대값**

| 지표 | 예상값 |
|---|---|
| parsed_estimate 보유율 | 0% (아직 파싱 전) |
| size_pyeong 미추출률 | 확인 필요 |
| 내부합산 일치율 | 측정 불가 |

---

## STEP 5 — 이미지 파싱

```bash
# ANTHROPIC_API_KEY 환경변수 필요
python parse_estimates.py
```

**소요 시간 예상**

| 데이터 수 | 예상 시간 |
|---|---|
| 100개 | 약 20~30분 |
| 300개 | 약 60~90분 |

이미 파싱된 항목은 자동 skip되므로 중단 후 재실행해도 안전합니다.

---

## STEP 6 — 파싱 후 품질 평가 (핵심)

```bash
python eval_auto.py
python eval_record.py --note "파싱 1차 완료"
```

### 판정 기준

```
내부합산 일치율 90% 이상  → STEP 7로 진행
내부합산 일치율 90% 미만  → 아래 패턴 확인 후 재파싱
```

### 불일치 패턴별 대응

**패턴 A — 중복집계 (항목합계 > 총금액 × 1.3)**
```
원인: 대분류 합계 행 + 소분류 개별 항목이 모두 포함됨
대응: parse_estimates.py 프롬프트 확인
      → "대분류 합계 행 제외" 규칙이 제대로 적용되는지 확인
      → python parse_estimates.py --reparse --id {article_id}  로 1건 테스트
```

**패턴 B — 파싱 누락 (항목합계 < 총금액 × 0.5)**
```
원인: 이미지가 너무 조밀해서 Claude가 일부만 읽음
      또는 요약 테이블만 읽고 상세 테이블 미파싱
대응: 해당 이미지 직접 열어서 확인
      → 이미지가 극도로 복잡한 경우 → 해당 건은 불량 처리
      → 요약 테이블 문제인 경우 → --reparse 후 재확인
```

**패턴 C — 일반 불일치 (오차 10~50%)**
```
원인: 숫자 인식 오류 (1,435,400 → 14,354 등 단위 오인식)
대응: max_tokens 늘리기 또는 이미지 해상도 확인
```

### 재파싱 루프

```bash
# 1건만 먼저 테스트
python parse_estimates.py --reparse --id {문제_article_id}

# 결과 확인 후 전체 재파싱
python parse_estimates.py --reparse

# 재평가
python eval_auto.py
python eval_record.py --note "프롬프트 수정 후 재파싱"
```

### 목표치 미달 시 중단 기준

아래 조건이면 데이터를 더 수집하고 다시 시도합니다.

```
파싱 완료 건수 < 50개  →  크롤링 추가 후 재시도
내부합산 일치율 < 50%  →  프롬프트 수정 필요 (STEP 5 재검토)
```

---

## STEP 7 — 골든셋 구축 (20개 수작업)

파싱 품질이 어느 정도 안정된 후 1회 수행합니다.

```bash
# 템플릿 열기
eval_data/golden_vision.json
```

**작성 방법**
1. `estimate_data/` 폴더에서 이미지가 있는 article_id 20개 선택
2. 이미지 파일을 직접 열어서 확인
3. 실제 총금액과 항목명을 직접 입력

```json
[
  {
    "article_id": "877065",
    "실제총금액": 40100000,
    "정답_항목명": ["기존바닥철거", "전기공사", "도배공사", "강마루시공"],
    "레이블_작성자": "홍길동",
    "레이블_날짜": "2026-04-01"
  }
]
```

**골든셋 평가 지표**

| 지표 | 계산 | 목표 |
|---|---|---|
| 총금액 오차율 | `abs(실제 - 파싱) / 실제 × 100` | 평균 5% 이내 |
| 항목 Recall | 파싱에서 찾은 정답 항목 수 / 전체 정답 항목 수 | 0.85 이상 |

> 골든셋은 한 번 구축하면 변경하지 않습니다.
> 이후 측정 시 항상 같은 20개로 비교해야 개선 여부를 알 수 있습니다.

---

## STEP 8 — 벡터 DB 구축

```bash
# 기존 DB 삭제 후 재구축 (region, cost_* 필드 포함)
rm -rf chroma_db
python build_rag.py
```

**확인할 것**
- 몇 개가 삽입됐는지 콘솔 출력 확인
- `파싱 없음 skip` 건수가 너무 많으면 파싱 재실행 필요

---

## STEP 9 — RAG 테스트셋 분리 (최초 1회)

**DB 구축 직후, 아직 검색 테스트 전에 실행합니다.**

```bash
# dry-run 확인
python split_rag_testset.py

# 실제 분리 (20개 DB에서 제거 + eval_data/rag_testset.json 저장)
python split_rag_testset.py --apply
```

> ⚠️ 이후 데이터가 추가되거나 DB를 재구축해도 `rag_testset.json`은 수정하지 않습니다.

---

## STEP 10 — RAG 품질 평가

```bash
python eval_rag.py
python eval_record.py --note "DB 구축 완료 (N개)"
```

**판정 기준**

```
Hit@5 ≥ 0.70  →  STEP 11로 진행
Hit@5 < 0.70  →  아래 개선 시도
```

**개선 방법**

| 증상 | 원인 | 조치 |
|---|---|---|
| Hit@5 낮음 | 임베딩 쿼리 품질 부족 | `build_rag.py`의 `build_document()` 개선 |
| MRR 낮음 | 정답이 뒤쪽에 등장 | `SIZE_RANGE` 축소 (7 → 5) |
| 평수 편차 큼 | 평수 필터 느슨함 | `estimate_engine.py`의 `SIZE_RANGE` 축소 |
| 사례 수 부족 | 데이터 절대량 부족 | 크롤링 추가 후 DB 재구축 |

---

## STEP 11 — 가견적 테스트

```bash
# 샘플 입력으로 테스트
python estimate_engine.py

# 직접 입력
python estimate_engine.py --input user_input.json
```

**결과에서 확인할 것**
- `참고_사례_수` 가 5건 이상인가
- 총 견적 범위가 실제 시세와 비슷한가
- 공종별 단가 범위가 표시되는가

---

## 반복 주기별 평가 기록

크롤링을 추가하거나 코드를 변경할 때마다 기록합니다.

```bash
python eval_record.py --note "변경 내용"
python eval_record.py --show   # 전체 이력 확인
```

**기록 시점 예시**

| 시점 | `--note` 예시 |
|---|---|
| 크롤링 추가 후 | `"데이터 100개 추가"` |
| 파싱 재실행 후 | `"프롬프트 v2 적용 후 재파싱"` |
| DB 재구축 후 | `"build_rag 재구축 (200개)"` |
| RAG 파라미터 변경 후 | `"SIZE_RANGE 7→5"` |

---

## 이상적인 수치 변화 예시

```
측정일       데이터  일치율  Hit@5   MRR   비고
──────────────────────────────────────────────────────
2026-03-21     37   37%     -       -    초기 (파싱 품질 불량)
2026-03-28    100   65%     -       -    데이터 추가 + 프롬프트 v2
2026-04-04    200   88%   0.55    0.48   DB 구축 (1차)
2026-04-11    300   91%   0.71    0.63   데이터 300개 달성 ✅
──────────────────────────────────────────────────────
목표          300+  90%+  0.70+   0.60+
```

---

## 체크리스트

### 파싱 품질 달성 전

- [ ] `eval_auto.py` 실행 → 내부합산 일치율 90% 이상
- [ ] `eval_auto.py` 실행 → 중복집계 의심률 0%
- [ ] `eval_auto.py` 실행 → size_pyeong 미추출률 10% 이하
- [ ] `golden_vision.json` 작성 (20개) → 총금액 오차율 5% 이내

### RAG 구축 후

- [ ] `split_rag_testset.py --apply` 실행 (최초 1회)
- [ ] `eval_rag.py` 실행 → Hit@5 ≥ 0.70
- [ ] `eval_rag.py` 실행 → MRR ≥ 0.60

### 가견적 기능 완성 후

- [ ] 테스트셋 20개로 가견적 생성 → 범위 내 적중률 70% 이상
- [ ] 평균 오차율 ±20% 이내

---

## 파일 및 폴더 구조

```
crawler/
├── estimate_data/          ← 수집 데이터
│   ├── 서울/
│   ├── 경기/
│   └── 기타/
├── chroma_db/              ← 벡터 DB (자동 생성)
├── eval_data/              ← 평가 데이터
│   ├── README.md
│   ├── rag_testset.json    ← RAG 테스트셋 (자동 생성)
│   ├── golden_vision.json  ← Vision 골든셋 (수작업)
│   └── eval_log.csv        ← 평가 이력 (자동 누적)
├── crawler.py
├── cleanup_bad_data.py
├── fix_size_pyeong.py
├── parse_estimates.py
├── build_rag.py
├── estimate_engine.py
├── eval_auto.py
├── eval_record.py
├── split_rag_testset.py
├── eval_rag.py
└── SYSTEM_OVERVIEW.md
```
