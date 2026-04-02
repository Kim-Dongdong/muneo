"""
internal_consistency_check.py — Vision 파싱 결과 내부합산 일치율 자동 검증

크롤러 파이프라인 출력을 검사합니다:
    crawler/estimate_data/{지역}/{article_id}/{article_id}.json
    키: parsed_estimate.total_cost / parsed_estimate.line_items[].amount

실행:
    python internal_consistency_check.py               # 전체 지역
    python internal_consistency_check.py --region 서울  # 특정 지역만
    python internal_consistency_check.py --dir crawler/estimate_data

결과는 eval_log.json에 자동으로 누적 저장됩니다.
"""

import sys
import json
import pathlib
import argparse
from datetime import datetime

# Windows 터미널 한글 출력
if sys.stdout.encoding != "utf-8":
    sys.stdout.reconfigure(encoding="utf-8")

DATA_DIR  = "crawler/estimate_data"
THRESHOLD = 10   # 오차율 허용 기준 (%)
LOG_FILE  = "eval_log.json"


# ══════════════════════════════════════════════════════
# JSON 수집
# ══════════════════════════════════════════════════════

def collect_json_files(data_dir: pathlib.Path, region: str | None) -> list[pathlib.Path]:
    """estimate_data/{지역}/{article_id}/{article_id}.json 목록 반환."""
    files = []
    for region_dir in sorted(data_dir.iterdir()):
        if not region_dir.is_dir():
            continue
        if region and region_dir.name != region:
            continue
        for article_dir in sorted(region_dir.iterdir()):
            if not article_dir.is_dir():
                continue
            json_path = article_dir / f"{article_dir.name}.json"
            if json_path.exists():
                files.append(json_path)
    return files


# ══════════════════════════════════════════════════════
# 단일 파일 검사
# ══════════════════════════════════════════════════════

def check_file(json_path: pathlib.Path) -> dict:
    region = json_path.parent.parent.name
    try:
        data = json.loads(json_path.read_text(encoding="utf-8"))
    except Exception as e:
        return {"file": json_path.name, "region": region, "status": "error", "reason": str(e)}

    parsed = data.get("parsed_estimate")
    if not parsed:
        return {"file": json_path.name, "region": region, "status": "skip", "reason": "parsed_estimate 없음"}

    총금액 = parsed.get("total_cost")
    if not 총금액 or 총금액 == 0:
        return {"file": json_path.name, "region": region, "status": "skip", "reason": "total_cost 없음"}

    항목합계 = sum(
        item.get("amount") or 0
        for item in parsed.get("line_items", [])
        if isinstance(item.get("amount"), (int, float))
    )
    항목수 = len(parsed.get("line_items", []))
    오차율 = abs(총금액 - 항목합계) / 총금액 * 100
    일치 = 오차율 <= THRESHOLD

    return {
        "file":     json_path.name,
        "region":   region,
        "status":   "ok",
        "총금액":   총금액,
        "항목합계": 항목합계,
        "항목수":   항목수,
        "오차율":   round(오차율, 2),
        "일치여부": 일치,
    }


# ══════════════════════════════════════════════════════
# eval_log.json 로깅
# ══════════════════════════════════════════════════════

def save_log(일치율: float, passed: int, total: int, skipped: int, ng_files: list, region: str | None) -> None:
    log_path = pathlib.Path(LOG_FILE)
    log = json.loads(log_path.read_text(encoding="utf-8")) if log_path.exists() else {"runs": []}

    log["runs"].append({
        "날짜":       datetime.now().strftime("%Y-%m-%d %H:%M"),
        "지역":       region or "전체",
        "총_파일수":  total + skipped,
        "검사_가능":  total,
        "일치":       passed,
        "불일치":     total - passed,
        "skip":       skipped,
        "일치율":     round(일치율, 1),
        "불일치_파일": ng_files,
    })

    log_path.write_text(json.dumps(log, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\n로그 저장 완료: {LOG_FILE}  (누적 {len(log['runs'])}회)")


# ══════════════════════════════════════════════════════
# 배치 검사
# ══════════════════════════════════════════════════════

def run_batch(data_dir: str, region: str | None) -> None:
    base = pathlib.Path(data_dir)
    if not base.exists():
        print(f"[ERROR] 경로 없음: {data_dir}")
        return

    json_files = collect_json_files(base, region)
    if not json_files:
        print(f"[WARN] JSON 파일 없음 (지역: {region or '전체'})")
        return

    label = f"{region} 지역" if region else "전체 지역"
    print(f"[DIR] {data_dir}  ({label}, {len(json_files)}개 파일)\n")
    print("-" * 72)

    results = []
    current_region = None
    for json_path in json_files:
        r = check_file(json_path)
        results.append(r)

        # 지역 구분선
        if r["region"] != current_region:
            current_region = r["region"]
            print(f"\n── {current_region} ──")

        if r["status"] == "skip":
            print(f"  [SKIP] {r['file']} - {r['reason']}")
        elif r["status"] == "error":
            print(f"  [ERR]  {r['file']} - {r['reason']}")
        else:
            icon = "[OK]" if r["일치여부"] else "[NG]"
            print(
                f"  {icon}  {r['file']}  "
                f"총금액: {r['총금액']:>12,}원  "
                f"항목합계: {r['항목합계']:>12,}원  "
                f"오차: {r['오차율']:>5}%  "
                f"항목수: {r['항목수']}개"
            )

    # ── 지역별 요약
    print("\n" + "=" * 72)
    from collections import defaultdict
    region_groups: dict[str, list] = defaultdict(list)
    for r in results:
        if r["status"] == "ok":
            region_groups[r["region"]].append(r)

    if not region or len(region_groups) > 1:
        print("[지역별 일치율]")
        for rname, items in sorted(region_groups.items()):
            p = sum(1 for r in items if r["일치여부"])
            print(f"  {rname:6s}: {p}/{len(items)}건  ({p/len(items)*100:.1f}%)")
        print()

    # ── 전체 요약
    valid   = [r for r in results if r["status"] == "ok"]
    passed  = sum(1 for r in valid if r["일치여부"])
    skipped = sum(1 for r in results if r["status"] == "skip")
    errored = sum(1 for r in results if r["status"] == "error")
    ng_list = [r for r in valid if not r["일치여부"]]

    if not valid:
        print("검사 가능한 데이터가 없습니다.")
        return

    일치율 = passed / len(valid) * 100
    icon = "[OK]" if 일치율 >= 90 else "[주의]" if 일치율 >= 70 else "[NG]"
    print(f"{icon}  내부합산 일치율: {일치율:.1f}%  ({passed}/{len(valid)}건)  [목표: 90% 이상]")

    if skipped:
        print(f"       파싱 없음(skip): {skipped}건 — parse_estimates.py 실행 필요")
    if errored:
        print(f"       오류: {errored}건")

    if ng_list:
        print("\n[불일치 목록]")
        for r in ng_list:
            print(f"  - [{r['region']}] {r['file']}  오차: {r['오차율']}%  (총금액: {r['총금액']:,} / 합계: {r['항목합계']:,})")

    print("=" * 72)

    save_log(
        일치율   = 일치율,
        passed   = passed,
        total    = len(valid),
        skipped  = skipped,
        ng_files = [f"[{r['region']}] {r['file']}" for r in ng_list],
        region   = region,
    )


# ══════════════════════════════════════════════════════
# 진입점
# ══════════════════════════════════════════════════════

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Vision 파싱 내부합산 일치율 검사")
    parser.add_argument("--dir",    default=DATA_DIR, help=f"검사할 루트 디렉토리 (기본: {DATA_DIR})")
    parser.add_argument("--region", default=None,     help="특정 지역만 검사 (예: 서울, 경기)")
    args = parser.parse_args()
    run_batch(args.dir, args.region)
