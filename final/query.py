"""33 個點的 2D 座標，直接用歐氏距離比對。"""
import csv
import os
from functools import lru_cache
from pathlib import Path

import mediapipe as mp
import numpy as np
from PIL import Image

HERE = Path(__file__).resolve().parent


@lru_cache(maxsize=1)
def detector():
    # OJ 會提供 POSE_MODEL。在自己的電腦也可以把模型放在程式旁。
    model = Path(os.environ.get("POSE_MODEL", HERE / "pose_landmarker_lite.task"))
    if not model.exists():
        model = HERE.parent.parent / "pose_landmarker_lite.task"
    options = mp.tasks.vision.PoseLandmarkerOptions(
        base_options=mp.tasks.BaseOptions(model_asset_buffer=model.read_bytes()),
        num_poses=1,
    )
    return mp.tasks.vision.PoseLandmarker.create_from_options(options)


def get_pose(image_path):
    with Image.open(image_path) as image:
        rgb = np.asarray(image.convert("RGB"))
    result = detector().detect(mp.Image(image_format=mp.ImageFormat.SRGB, data=rgb))
    if not result.pose_landmarks:
        return []

    # 順序是 x0, y0, x1, y1, ... , x32, y32
    vector = []
    for point in result.pose_landmarks[0]:
        vector.extend([point.x, point.y])
    return vector


@lru_cache(maxsize=1)
def load_features(feature_path):
    names, vectors = [], []
    with open(feature_path, encoding="utf-8-sig", newline="") as file:
        rows = csv.reader(file)
        next(rows)  # 略過標題列
        for row in rows:
            if row[1]:  # 未偵測到人體的圖片不參與比對
                names.append(row[0])
                vectors.append([float(value) for value in row[1:]])
    return names, np.array(vectors)


def query(image_path, feature_path):
    target = get_pose(image_path)
    if not target:
        return []

    names, vectors = load_features(feature_path)
    if not names:
        return []
    distances = np.linalg.norm(vectors - target, axis=1)
    nearest = np.argsort(distances)[:45]
    return [names[i] for i in nearest]


if __name__ == "__main__":
    import sys
    if len(sys.argv) != 2:
        raise SystemExit("請在 query.py 後面加上查詢圖片的路徑")
    print(query(sys.argv[1], HERE / "features.csv"))

