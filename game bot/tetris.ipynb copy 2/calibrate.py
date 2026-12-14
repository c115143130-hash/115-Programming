"""用全域 F2 熱鍵取樣棋盤與 NEXT 座標，不建立 GUI 或切換視窗。"""

from __future__ import annotations

from collections import Counter
import ctypes
import json
import os
import statistics
import time
from ctypes import wintypes
from pathlib import Path

import pyautogui


OUTPUT = Path(__file__).with_name("config.json")
ROWS, COLS = 20, 10
VK_F2 = 0x71
VK_ESCAPE = 0x1B
KEY_DOWN_MASK = 0x8000
POLL_INTERVAL = 0.02
STEPS = (
    "10x20 棋盤左上角（格線內緣）",
    "10x20 棋盤右下角（格線內緣）",
    "右側 NEXT 區左上角",
    "右側 NEXT 區右下角",
)


class _CalibrationCancelled(Exception):
    """Raised when the user cancels sampling with Esc."""


def _get_user32():
    """Load the Windows keyboard polling API without creating or focusing windows."""
    if os.name != "nt":
        raise OSError("此背景熱鍵校正工具使用 Windows GetAsyncKeyState。")
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    user32.GetAsyncKeyState.argtypes = [ctypes.c_int]
    user32.GetAsyncKeyState.restype = wintypes.SHORT
    return user32


def _key_is_down(user32, virtual_key: int) -> bool:
    return bool(user32.GetAsyncKeyState(virtual_key) & KEY_DOWN_MASK)


def _wait_for_point(user32, index: int, description: str) -> tuple[int, int]:
    print(
        f"[{index}/4] {description}：將滑鼠移到目標位置後按一次 F2；"
        "放開後才能取下一點。按 Esc 取消。",
        flush=True,
    )
    while True:
        if _key_is_down(user32, VK_ESCAPE):
            raise _CalibrationCancelled
        if _key_is_down(user32, VK_F2):
            position = pyautogui.position()
            point = int(position.x), int(position.y)
            print(f"已取樣第 {index}/4 點：XY = ({point[0]}, {point[1]})", flush=True)
            try:
                import winsound

                winsound.Beep(800, 120)
            except (ImportError, RuntimeError, OSError):
                pass
            # Do not record the same held key repeatedly; wait for key-up first.
            while _key_is_down(user32, VK_F2):
                if _key_is_down(user32, VK_ESCAPE):
                    raise _CalibrationCancelled
                time.sleep(POLL_INTERVAL)
            return point
        time.sleep(POLL_INTERVAL)


def _median_rgb(image, x: int, y: int) -> tuple[int, int, int]:
    patch = image.crop((max(0, x - 2), max(0, y - 2), x + 3, y + 3)).convert("RGB")
    pixels = list(patch.getdata())
    return tuple(
        int(statistics.median(pixel[channel] for pixel in pixels))
        for channel in range(3)
    )


def _sample_background_rgb(board: dict) -> list[int]:
    """Use the most common cell-center RGB in the board, normally the empty-cell color."""
    image = pyautogui.screenshot().convert("RGB")
    left, top, right, bottom = (board[key] for key in ("left", "top", "right", "bottom"))
    cell_width = (right - left) / COLS
    cell_height = (bottom - top) / ROWS
    colors = Counter(
        _median_rgb(
            image,
            round(left + (col + 0.5) * cell_width),
            round(top + (row + 0.5) * cell_height),
        )
        for row in range(ROWS)
        for col in range(COLS)
    )
    return list(colors.most_common(1)[0][0])


def _read_existing_config() -> dict:
    if not OUTPUT.exists():
        return {}
    try:
        data = json.loads(OUTPUT.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, json.JSONDecodeError):
        return {}


def main() -> None:
    """Poll F2 in the background and save four screen points to config.json."""
    if os.name != "nt":
        raise OSError("calibrate.py 的背景 F2 輪詢目前僅支援 Windows。")

    print("背景座標校正：不會建立視窗，也不會切換或移動任何視窗。", flush=True)
    print("請自行點回瀏覽器並按 RESUME，接著依序取樣棋盤與 NEXT 區四角。", flush=True)
    user32 = _get_user32()
    try:
        points = [
            _wait_for_point(user32, index, description)
            for index, description in enumerate(STEPS, start=1)
        ]
    except _CalibrationCancelled:
        print("已取消校正，沒有修改 config.json。", flush=True)
        return

    (left, top), (right, bottom), (next_left, next_top), (next_right, next_bottom) = points
    if right <= left or bottom <= top:
        raise ValueError("棋盤右下角必須位於左上角的右下方。")
    cell_width = (right - left) / COLS
    cell_height = (bottom - top) / ROWS
    if abs(cell_width - cell_height) / max(cell_width, cell_height) > 0.18:
        raise ValueError("棋盤寬高與 10x20 比例不符，請重新取樣格線內緣。")
    if next_right <= next_left or next_bottom <= next_top:
        raise ValueError("NEXT 區右下角必須位於左上角的右下方。")

    existing = _read_existing_config()
    background_rgb = existing.get("background_rgb")
    if not isinstance(background_rgb, list) or len(background_rgb) != 3:
        background_rgb = _sample_background_rgb(
            {"left": left, "top": top, "right": right, "bottom": bottom}
        )

    config = existing
    config.pop("spawn_region", None)
    config.update(
        {
            "board": {
                "left": left,
                "top": top,
                "right": right,
                "bottom": bottom,
                "rows": ROWS,
                "cols": COLS,
            },
            "next_region": {
                "left": next_left,
                "top": next_top,
                "right": next_right,
                "bottom": next_bottom,
            },
            "coordinates_xy": {
                "board_top_left": {"x": left, "y": top},
                "board_bottom_right": {"x": right, "y": bottom},
                "next_top_left": {"x": next_left, "y": next_top},
                "next_bottom_right": {"x": next_right, "y": next_bottom},
            },
            "background_rgb": background_rgb,
        }
    )
    config.setdefault("color_tolerance", 48)
    config.setdefault("minimum_rgb_spread", 32)

    OUTPUT.write_text(json.dumps(config, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print("校正完成，已寫入：", OUTPUT, flush=True)
    for name, point in zip(
        ("board_top_left", "board_bottom_right", "next_top_left", "next_bottom_right"),
        points,
    ):
        print(f"{name}_xy = ({point[0]}, {point[1]})", flush=True)
    print("背景 RGB：", config["background_rgb"], flush=True)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("已取消校正。", flush=True)
