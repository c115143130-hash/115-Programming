"""以全螢幕點選校正 10x20 棋盤、活動方塊生成區與空格背景色。"""

from __future__ import annotations

import json
import os
import queue
import statistics
import tkinter as tk
import ctypes
from ctypes import wintypes
from pathlib import Path

import pyautogui
from pynput import keyboard, mouse
from tetris_bot import focus_game_window


OUTPUT = Path(__file__).with_name("config.json")
STEPS = [
    "點選 10x20 棋盤左上角（格線內緣）",
    "點選 10x20 棋盤右下角（格線內緣）",
    "點選目前落下方塊生成區左上角",
    "點選目前落下方塊生成區右下角",
    "點選棋盤中一個空格中心以校正背景 RGB（可按 Enter 略過）",
]


def sample_color(x: int, y: int) -> list[int]:
    """以小區域中位數降低格線或截圖雜訊的影響。"""
    image = pyautogui.screenshot(region=(max(0, x - 2), max(0, y - 2), 5, 5)).convert("RGB")
    pixels = list(image.getdata())
    return [int(statistics.median(pixel[channel] for pixel in pixels)) for channel in range(3)]


def _show_overlay_without_activating(root: tk.Tk) -> None:
    """Show the click overlay without taking keyboard focus from the game window."""
    if os.name != "nt":
        root.deiconify()
        root.lift()
        return

    root.update_idletasks()
    widget_hwnd = wintypes.HWND(root.winfo_id())
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    user32.GetAncestor.argtypes = [wintypes.HWND, wintypes.UINT]
    user32.GetAncestor.restype = wintypes.HWND
    hwnd = user32.GetAncestor(widget_hwnd, 2) or widget_hwnd  # GA_ROOT
    get_window_long = getattr(user32, "GetWindowLongPtrW", None) or user32.GetWindowLongW
    set_window_long = getattr(user32, "SetWindowLongPtrW", None) or user32.SetWindowLongW
    get_window_long.argtypes = [wintypes.HWND, ctypes.c_int]
    get_window_long.restype = ctypes.c_ssize_t
    set_window_long.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_ssize_t]
    set_window_long.restype = ctypes.c_ssize_t
    user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
    user32.ShowWindow.restype = wintypes.BOOL
    user32.SetWindowPos.argtypes = [
        wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int,
        ctypes.c_int, ctypes.c_int, wintypes.UINT,
    ]
    user32.SetWindowPos.restype = wintypes.BOOL

    exstyle = get_window_long(hwnd, -20)  # GWL_EXSTYLE
    exstyle |= 0x08000000 | 0x00000080  # WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW
    set_window_long(hwnd, -20, exstyle)
    # HWND_TOPMOST, SWP_NOSIZE | SWP_NOMOVE | SWP_NOACTIVATE | SWP_SHOWWINDOW
    user32.SetWindowPos(hwnd, wintypes.HWND(-1), 0, 0, 0, 0, 0x0001 | 0x0002 | 0x0010 | 0x0040)
    user32.ShowWindow(hwnd, 4)  # SW_SHOWNOACTIVATE


def collect_points() -> list[tuple[int, int]]:
    points: list[tuple[int, int]] = []
    events: queue.Queue[tuple[str, object]] = queue.Queue()
    root = tk.Tk()
    root.withdraw()
    root.overrideredirect(True)
    root.attributes("-fullscreen", True)
    root.attributes("-topmost", True)
    root.attributes("-alpha", 0.28)
    root.configure(bg="#18202a")
    canvas = tk.Canvas(root, bg="#18202a", highlightthickness=0, cursor="crosshair")
    canvas.pack(fill="both", expand=True)
    label = tk.Label(
        root, text="", font=("Microsoft JhengHei UI", 20, "bold"),
        fg="white", bg="#18202a", padx=18, pady=12,
    )
    label.place(relx=0.5, rely=0.08, anchor="n")
    cancelled = False
    finished = False

    def show_step() -> None:
        if len(points) < len(STEPS):
            hint = "點擊記錄座標；按 Esc 取消校正"
            if len(points) == 4:
                hint += "；按 Enter 使用棋盤左下格取樣背景色"
            label.config(text=f"{STEPS[len(points)]}\n{hint}")
        else:
            label.config(text="校正點已完成，正在儲存…")

    def on_click(x: int, y: int, button: mouse.Button, pressed: bool) -> None:
        if pressed and button == mouse.Button.left:
            events.put(("click", (int(x), int(y))))

    def on_press(key: keyboard.Key | keyboard.KeyCode) -> None:
        if key in (keyboard.Key.esc, keyboard.Key.enter):
            events.put(("key", key))

    def poll_events() -> None:
        nonlocal cancelled, finished
        while not events.empty():
            event_type, value = events.get()
            if event_type == "key" and value == keyboard.Key.esc:
                cancelled = True
                finished = True
                root.quit()
                return
            if event_type == "key" and value == keyboard.Key.enter and len(points) == 4:
                finished = True
                root.quit()
                return
            if event_type == "click":
                points.append(value)  # type: ignore[arg-type]
                if len(points) == 5:
                    finished = True
                    root.quit()
                    return
                show_step()
        if not finished:
            root.after(25, poll_events)

    show_step()
    _show_overlay_without_activating(root)
    mouse_listener = mouse.Listener(on_click=on_click, suppress=True)
    keyboard_listener = keyboard.Listener(on_press=on_press, suppress=True)
    mouse_listener.start()
    keyboard_listener.start()
    root.after(25, poll_events)
    try:
        root.mainloop()
    finally:
        mouse_listener.stop()
        keyboard_listener.stop()
        mouse_listener.join(timeout=1)
        keyboard_listener.join(timeout=1)
        root.destroy()
    if cancelled:
        raise KeyboardInterrupt("使用者取消校正")
    return points


def main() -> None:
    pyautogui.FAILSAFE = True
    print("請先將 play.tetris.com 開在可見的新遊戲畫面。")
    print("校正時依序點選棋盤兩角、活動方塊生成區兩角；空格取樣可選填。")
    if not focus_game_window():
        print("無法聚焦遊戲視窗，取消校正以避免遊戲因失焦而暫停。")
        return
    points = collect_points()
    if len(points) < 4:
        raise ValueError("需要棋盤與活動方塊生成區的左上角、右下角共四個座標。")

    (left, top), (right, bottom), (spawn_left, spawn_top), (spawn_right, spawn_bottom) = points[:4]
    if right <= left or bottom <= top:
        raise ValueError("棋盤右下角必須位於左上角的右下方，請重新校正。")
    cell_width = (right - left) / 10
    cell_height = (bottom - top) / 20
    if abs(cell_width - cell_height) / max(cell_width, cell_height) > 0.18:
        raise ValueError("棋盤寬高與 10x20 比例不符，請確認點在棋盤格線內緣。")
    if spawn_right <= spawn_left or spawn_bottom <= spawn_top:
        raise ValueError("活動方塊生成區右下角必須位於左上角的右下方。")
    if not (left <= spawn_left < spawn_right <= right and top <= spawn_top < spawn_bottom <= bottom):
        raise ValueError("活動方塊生成區必須位於棋盤範圍內，請重新校正。")

    if len(points) >= 5:
        empty_x, empty_y = points[4]
    else:
        empty_x = round(left + cell_width * 0.5)
        empty_y = round(bottom - cell_height * 0.5)

    config = {
        "board": {"left": left, "top": top, "right": right, "bottom": bottom, "rows": 20, "cols": 10},
        "spawn_region": {"left": spawn_left, "top": spawn_top, "right": spawn_right, "bottom": spawn_bottom},
        "background_rgb": sample_color(empty_x, empty_y),
        "color_tolerance": 48,
        "minimum_rgb_spread": 32,
    }

    OUTPUT.write_text(json.dumps(config, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"校正完成：{OUTPUT}")
    print(f"棋盤：({left}, {top}) 到 ({right}, {bottom})；空格背景 RGB：{config['background_rgb']}")
    print(f"活動方塊生成區：({spawn_left}, {spawn_top}) 到 ({spawn_right}, {spawn_bottom})")
    if len(points) == 4:
        print("背景色取自棋盤左下格；若該格不是空格，請重新校正並點選一個空格中心。")


if __name__ == "__main__":
    try:
        main()
    except (KeyboardInterrupt, pyautogui.FailSafeException):
        print("已取消校正。")
