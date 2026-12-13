"""以 Streamlit 與 MediaPipe Tasks PoseLandmarker 偵測圖片中的人體姿態。"""

from __future__ import annotations

from io import BytesIO
from pathlib import Path
from threading import Lock
from urllib.request import urlopen

import mediapipe as mp
import numpy as np
import streamlit as st
from PIL import Image, ImageDraw, ImageOps
from mediapipe.tasks import python
from mediapipe.tasks.python import vision


MODEL_URL = (
    "https://storage.googleapis.com/mediapipe-models/pose_landmarker/"
    "pose_landmarker_lite/float16/1/pose_landmarker_lite.task"
)
MODEL_PATH = Path.home() / ".cache" / "mediapipe" / "pose_landmarker_lite.task"
MIN_VISIBILITY = 0.4

# MediaPipe Pose Landmarker 的 33 點人體骨架連線（landmark index）。
POSE_CONNECTIONS = (
    (0, 1), (1, 2), (2, 3), (3, 7), (0, 4), (4, 5), (5, 6), (6, 8),
    (9, 10), (11, 12),
    (11, 13), (13, 15), (15, 17), (15, 19), (15, 21), (17, 19),
    (12, 14), (14, 16), (16, 18), (16, 20), (16, 22), (18, 20),
    (11, 23), (12, 24), (23, 24),
    (23, 25), (25, 27), (27, 29), (29, 31), (27, 31),
    (24, 26), (26, 28), (28, 30), (30, 32), (28, 32),
)


def download_model() -> Path:
    """將官方 Pose Landmarker 模型快取到使用者目錄。"""
    if MODEL_PATH.is_file() and MODEL_PATH.stat().st_size > 0:
        return MODEL_PATH

    MODEL_PATH.parent.mkdir(parents=True, exist_ok=True)
    with urlopen(MODEL_URL, timeout=60) as response:
        model_bytes = response.read()
    if not model_bytes:
        raise RuntimeError("下載到的模型檔是空的。")

    temporary_path = MODEL_PATH.with_suffix(".task.download")
    temporary_path.write_bytes(model_bytes)
    temporary_path.replace(MODEL_PATH)
    return MODEL_PATH


@st.cache_resource
def get_pose_landmarker() -> tuple[vision.PoseLandmarker, Lock]:
    """建立並快取新版 MediaPipe Tasks 姿態偵測器。"""
    model_path = download_model()
    options = vision.PoseLandmarkerOptions(
        base_options=python.BaseOptions(model_asset_path=str(model_path)),
        running_mode=vision.RunningMode.IMAGE,
        num_poses=5,
        min_pose_detection_confidence=0.5,
        min_pose_presence_confidence=0.5,
    )
    return vision.PoseLandmarker.create_from_options(options), Lock()


def draw_pose(image: Image.Image, pose_landmarks: list) -> Image.Image:
    """將一個人的可見骨架連線及關節點畫在圖片上。"""
    result = image.copy()
    draw = ImageDraw.Draw(result)
    width, height = result.size
    line_width = max(2, round(min(width, height) * 0.006))
    point_radius = max(3, round(min(width, height) * 0.009))

    points = [
        (int(round(landmark.x * (width - 1))), int(round(landmark.y * (height - 1))))
        for landmark in pose_landmarks
    ]
    visible = [
        (getattr(landmark, "visibility", None) or 0.0) >= MIN_VISIBILITY
        for landmark in pose_landmarks
    ]

    for start, end in POSE_CONNECTIONS:
        if visible[start] and visible[end]:
            draw.line((points[start], points[end]), fill=(0, 220, 170), width=line_width)

    for index, point in enumerate(points):
        if visible[index]:
            x, y = point
            draw.ellipse(
                (x - point_radius, y - point_radius, x + point_radius, y + point_radius),
                fill=(255, 90, 90),
                outline=(255, 255, 255),
                width=max(1, line_width // 2),
            )
    return result


def main() -> None:
    st.set_page_config(page_title="人體骨架偵測", page_icon="🧍", layout="wide")
    st.title("人體骨架偵測")
    st.write("載入一張圖片，使用 MediaPipe Pose Landmarker 偵測人體並疊加骨架。")

    uploaded_file = st.file_uploader(
        "載入圖片",
        type=("png", "jpg", "jpeg", "webp"),
        help="選擇 PNG、JPG 或 WebP 圖片。",
    )

    st.divider()
    left_column, right_column = st.columns(2, gap="large")

    with left_column:
        st.subheader("載入的圖片")
    with right_column:
        st.subheader("人體骨架偵測結果")

    if uploaded_file is None:
        left_column.info("請按上方「載入圖片」並選擇一張圖片。")
        right_column.info("偵測後的骨架疊圖會顯示在這裡。")
        return

    try:
        image = ImageOps.exif_transpose(Image.open(BytesIO(uploaded_file.getvalue()))).convert("RGB")
    except Exception as error:
        st.error(f"無法讀取這張圖片：{error}")
        return

    left_column.image(image, caption=uploaded_file.name, use_container_width=True)

    try:
        landmarker, inference_lock = get_pose_landmarker()
        mp_image = mp.Image(image_format=mp.ImageFormat.SRGB, data=np.asarray(image))
        with inference_lock:
            detection_result = landmarker.detect(mp_image)

        detected_poses = detection_result.pose_landmarks
        if detected_poses:
            annotated_image = image.copy()
            for pose in detected_poses:
                annotated_image = draw_pose(annotated_image, pose)
            right_column.image(
                annotated_image,
                caption=f"偵測到 {len(detected_poses)} 個人體姿勢",
                use_container_width=True,
            )
            right_column.success(f"偵測到 {len(detected_poses)} 個人體姿勢。")
        else:
            right_column.image(image, caption="未偵測到人體", use_container_width=True)
            right_column.warning("這張圖片中沒有偵測到人體姿勢。")
    except Exception as error:
        right_column.image(image, caption="原始圖片（偵測未完成）", use_container_width=True)
        st.error(f"姿態偵測失敗：{error}")


if __name__ == "__main__":
    main()
