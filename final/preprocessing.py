"""讀取學生圖庫，每張圖寫一列，並產生 OJ 上傳檔。"""
import csv
import sys
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

from query import get_pose

HERE = Path(__file__).resolve().parent
IMAGES = HERE.parent / "Data Set" / "Yoga-82-Pose-Search-Dataset" / "student" / "images"


def preprocess(folder):
    images = sorted(folder.glob("*.jpg"))
    if not images:
        raise SystemExit(f"找不到 JPG 圖片，請確認資料夾：{folder}")

    columns = ["filename"]
    for i in range(33):
        columns.extend([f"x{i}", f"y{i}"])

    missing = 0
    with open(HERE / "features.csv", "w", encoding="utf-8", newline="") as file:
        writer = csv.writer(file)
        writer.writerow(columns)
        for count, image in enumerate(images, 1):
            vector = get_pose(image)
            if not vector:
                missing += 1
                vector = [""] * 66
            writer.writerow([image.name] + vector)
            if count % 250 == 0 or count == len(images):
                print(f"{count}/{len(images)}，未偵測到人體 {missing} 張", flush=True)

    with ZipFile(HERE / "submission.zip", "w", ZIP_DEFLATED) as package:
        package.write(HERE / "query.py", "query.py")
        package.write(HERE / "features.csv", "features.csv")


if __name__ == "__main__":
    preprocess(Path(sys.argv[1]) if len(sys.argv) > 1 else IMAGES)

