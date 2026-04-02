"""
check_parsed.py — 파싱 완료 현황 확인

실행:
    python check_parsed.py           # 전체 요약
    python check_parsed.py --all     # 미파싱 목록 포함
    python check_parsed.py --done    # 파싱 완료 목록만
"""

import json
import pathlib
import argparse

DATA_DIR = "./estimate_data"


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--all",  action="store_true", help="미파싱 목록 포함 출력")
    parser.add_argument("--done", action="store_true", help="파싱 완료 목록만 출력")
    args = parser.parse_args()

    data_root = pathlib.Path(DATA_DIR)
    done, pending = [], []

    for region_dir in sorted(data_root.iterdir()):
        if not region_dir.is_dir():
            continue
        for article_dir in sorted(region_dir.iterdir()):
            if not article_dir.is_dir():
                continue
            jp = article_dir / f"{article_dir.name}.json"
            if not jp.exists():
                continue
            d = json.loads(jp.read_text(encoding="utf-8"))
            aid     = d.get("article_id", article_dir.name)
            region  = d.get("region", "")
            pyeong  = d.get("size_pyeong") or 0
            has_img = bool(d.get("local_images"))

            if d.get("parsed_estimate"):
                total_cost = d["parsed_estimate"].get("total_cost", 0)
                done.append((aid, region, pyeong, total_cost))
            else:
                pending.append((aid, region, pyeong, has_img))

    total = len(done) + len(pending)

    # ── 요약 ──────────────────────────────────────────
    print(f"\n{'='*45}")
    print(f"  파싱 현황 요약")
    print(f"{'='*45}")
    print(f"  전체:      {total:>4}개")
    print(f"  파싱완료:  {len(done):>4}개  ({len(done)/total*100:.1f}%)")
    print(f"  미파싱:    {len(pending):>4}개  ({len(pending)/total*100:.1f}%)")

    # ── 파싱 완료 목록 ────────────────────────────────
    if args.done or args.all:
        print(f"\n{'─'*45}")
        print(f"  ✅ 파싱 완료 ({len(done)}개)")
        print(f"{'─'*45}")
        for aid, region, pyeong, cost in done:
            print(f"  {aid}  {region:4s}  {pyeong:2d}평  {cost:>12,}원")

    # ── 미파싱 목록 ───────────────────────────────────
    if args.all:
        print(f"\n{'─'*45}")
        print(f"  ❌ 미파싱 ({len(pending)}개)")
        print(f"{'─'*45}")
        for aid, region, pyeong, has_img in pending:
            img_mark = "이미지O" if has_img else "이미지X"
            print(f"  {aid}  {region:4s}  {pyeong:2d}평  [{img_mark}]")

    print()


if __name__ == "__main__":
    main()
