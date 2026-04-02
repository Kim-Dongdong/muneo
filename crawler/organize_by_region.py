"""
organize_by_region.py — 기존 estimate_data/images/ 데이터를 지역별 폴더로 이동

실행:
    python organize_by_region.py

동작:
    - estimate_data/images/{article_id}/ 폴더 순회
    - JSON 데이터에서 지역 감지 (서울 / 경기 / 인천 / ... / 기타)
    - estimate_data/{지역}/{article_id}/ 로 폴더 이동
    - JSON 내 local_images 경로 자동 업데이트
    - 이동 전 dry-run 미리보기 제공

    이미 옮겨진 폴더가 있으면 건너뜀 (재실행 안전)
"""

import sys
import json
import shutil
import pathlib
from region_utils import detect_region

SOURCE_DIR = "./estimate_data/images"
BASE_DIR   = "./estimate_data"


def update_local_images(data: dict, new_article_dir: pathlib.Path) -> dict:
    """local_images 경로를 새 위치에 맞게 갱신."""
    updated = []
    for old_path in data.get("local_images", []):
        fname = pathlib.Path(old_path).name
        new_path = str(new_article_dir / fname).replace("\\", "/")
        updated.append(new_path)
    data["local_images"] = updated
    return data


def move_article(article_dir: pathlib.Path, region: str, dry_run: bool = False) -> bool:
    dest_region_dir = pathlib.Path(BASE_DIR) / region
    dest_article_dir = dest_region_dir / article_dir.name

    if dest_article_dir.exists():
        print(f"  [SKIP]  이미 이동됨: {region}/{article_dir.name}")
        return True

    if dry_run:
        print(f"  [DRY]   {article_dir.name:>10}  →  {region}/")
        return True

    dest_region_dir.mkdir(parents=True, exist_ok=True)
    shutil.move(str(article_dir), str(dest_article_dir))

    # local_images 경로 갱신
    json_path = dest_article_dir / f"{article_dir.name}.json"
    if json_path.exists():
        data = json.loads(json_path.read_text(encoding="utf-8"))
        data = update_local_images(data, dest_article_dir)
        json_path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")

    print(f"  [MOVE]  {article_dir.name}  →  {region}/")
    return True


def main():
    source = pathlib.Path(SOURCE_DIR)
    if not source.exists():
        print(f"[ERR] 폴더 없음: {SOURCE_DIR}")
        return

    article_dirs = sorted([d for d in source.iterdir() if d.is_dir()])
    if not article_dirs:
        print("[INFO] 이동할 폴더 없음.")
        return

    print(f"[DIR] {len(article_dirs)}개 폴더 감지\n")

    # ── dry-run 먼저 보여주기
    region_counter: dict[str, int] = {}
    plan: list[tuple[pathlib.Path, str]] = []

    for article_dir in article_dirs:
        json_path = article_dir / f"{article_dir.name}.json"
        if not json_path.exists():
            region = "기타"
        else:
            data = json.loads(json_path.read_text(encoding="utf-8"))
            region = detect_region(data)
        plan.append((article_dir, region))
        region_counter[region] = region_counter.get(region, 0) + 1

    print("[ 지역별 분류 미리보기 ]")
    for region, count in sorted(region_counter.items()):
        print(f"  {region:6s}: {count}개")
    print()

    if "--yes" in sys.argv or "-y" in sys.argv:
        confirm = "y"
    else:
        confirm = input("위 계획대로 이동하시겠습니까? (y/N): ").strip().lower()
    if confirm != "y":
        print("취소됨.")
        return

    print()
    moved = skipped = 0
    for article_dir, region in plan:
        result = move_article(article_dir, region, dry_run=False)
        if result:
            moved += 1

    # images/ 폴더가 비었으면 삭제
    remaining = list(source.iterdir())
    if not remaining:
        source.rmdir()
        print(f"\n[OK] {source} 폴더 삭제 (비어있음)")

    print()
    print("=" * 50)
    print(f"[OK] 완료: {moved}개 이동")
    print("=" * 50)


if __name__ == "__main__":
    main()
