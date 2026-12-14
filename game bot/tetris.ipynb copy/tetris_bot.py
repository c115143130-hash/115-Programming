"""play.tetris.com 自動遊玩範例：畫面辨識、盤面模擬與加權選位。"""

from __future__ import annotations

import json
import os
import time
import ctypes
from ctypes import wintypes
from pathlib import Path

import numpy as np
import pyautogui
from PIL import Image
from pynput import keyboard


ROWS, COLS = 20, 10
GAME_SECONDS = 120.0
START_DELAY = 5
KEY_DELAY = 0.055
SETTLE_DELAY = 0.42
LINE_CLEAR_EXTRA_DELAY = 0.45
PIECE_DETECT_RETRY_SECONDS = 2.7
PIECE_DETECT_RETRY_INTERVAL = 0.08
CONFIG_PATH = Path(__file__).with_name("config.json")
SHAPES: dict[str, list[list[int]]] = {
    "I": [[1, 1, 1, 1]],
    "O": [[1, 1], [1, 1]],
    "T": [[0, 1, 0], [1, 1, 1]],
    "S": [[0, 1, 1], [1, 1, 0]],
    "Z": [[1, 1, 0], [0, 1, 1]],
    "J": [[1, 0, 0], [1, 1, 1]],
    "L": [[0, 0, 1], [1, 1, 1]],
}
STOP_REQUESTED = False


def rotations(shape: list[list[int]]) -> list[list[list[int]]]:
    """Return distinct clockwise rotations of a tetromino."""
    result: list[list[list[int]]] = []
    current = shape
    while current not in result:
        result.append(current)
        current = [list(row) for row in zip(*current[::-1])]
    return result


def fits(board: list[list[int]], shape: list[list[int]], row: int, col: int) -> bool:
    """Check placement bounds and collision; negative rows are not accepted."""
    for r, line in enumerate(shape):
        for c, filled in enumerate(line):
            if filled:
                y, x = row + r, col + c
                if y < 0 or y >= len(board) or x < 0 or x >= len(board[0]) or board[y][x]:
                    return False
    return True


def drop_row(board: list[list[int]], shape: list[list[int]], col: int) -> int | None:
    """Compute the last valid row when hard-dropping a shape in a column."""
    if not fits(board, shape, 0, col):
        return None
    row = 0
    while fits(board, shape, row + 1, col):
        row += 1
    return row


def place_and_clear(
    board: list[list[int]], shape: list[list[int]], row: int, col: int
) -> tuple[list[list[int]], int]:
    """Return a copied board after placement and line clearing, plus lines cleared."""
    result = [line[:] for line in board]
    for r, line in enumerate(shape):
        for c, filled in enumerate(line):
            if filled:
                result[row + r][col + c] = 1
    remaining = [line for line in result if not all(line)]
    cleared = len(result) - len(remaining)
    return [[0] * len(board[0]) for _ in range(cleared)] + remaining, cleared


def count_holes(board: list[list[int]]) -> int:
    """Count empty cells with at least one occupied cell above in the same column."""
    holes = 0
    for col in range(len(board[0])):
        covered = False
        for row in range(len(board)):
            if board[row][col]:
                covered = True
            elif covered:
                holes += 1
    return holes


def board_metrics(board: list[list[int]]) -> tuple[int, int]:
    heights = []
    for col in range(len(board[0])):
        first = next((row for row, line in enumerate(board) if line[col]), len(board))
        heights.append(len(board) - first)
    return sum(heights), sum(abs(heights[i] - heights[i - 1]) for i in range(1, len(heights)))


def choose_move(
    board: list[list[int]], piece: str
) -> tuple[tuple[int, int, int, int], int, int, int, list[list[int]], int] | None:
    """Search all distinct rotations and legal columns using weighted heuristics."""
    best = None
    for turns, shape in enumerate(rotations(SHAPES[piece])):
        for col in range(len(board[0]) - len(shape[0]) + 1):
            row = drop_row(board, shape, col)
            if row is None:
                continue
            after, cleared = place_and_clear(board, shape, row, col)
            total_height, bumpiness = board_metrics(after)
            # Lexicographic priorities ensure line clears always outrank secondary metrics.
            score = (cleared, -count_holes(after), -total_height, -bumpiness)
            candidate = (score, turns, col, row, after, cleared)
            if best is None or candidate[0] > best[0]:
                best = candidate
    return best


def _read_config() -> dict:
    if not CONFIG_PATH.exists():
        raise FileNotFoundError(f"找不到 {CONFIG_PATH}，請先執行 python calibrate.py")
    config = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    board = config.get("board", {})
    if not all(key in board for key in ("left", "top", "right", "bottom")):
        raise ValueError("config.json 缺少完整的 board 座標，請重新校正。")
    if board["right"] <= board["left"] or board["bottom"] <= board["top"]:
        raise ValueError("config.json 棋盤座標無效。")
    if len(config.get("background_rgb", [])) != 3:
        raise ValueError("config.json 缺少 background_rgb，請重新校正。")
    return config


def read_board(image: Image.Image, config: dict) -> list[list[int]]:
    """Sample each grid-cell center and classify pixels against calibrated empty RGB."""
    region = config["board"]
    rgb_image = np.asarray(image.convert("RGB"), dtype=np.int16)
    background = np.asarray(config["background_rgb"], dtype=np.int16)
    tolerance = int(config.get("color_tolerance", 48))
    minimum_rgb_spread = int(config.get("minimum_rgb_spread", 32))
    board = []
    for row in range(ROWS):
        line = []
        for col in range(COLS):
            cx = region["left"] + (col + 0.5) * (region["right"] - region["left"]) / COLS
            cy = region["top"] + (row + 0.5) * (region["bottom"] - region["top"]) / ROWS
            x, y = int(round(cx)), int(round(cy))
            patch = rgb_image[max(0, y - 2):y + 3, max(0, x - 2):x + 3]
            if patch.size == 0:
                raise ValueError("棋盤座標超出截圖範圍，請重新校正。")
            color = np.median(patch.reshape(-1, 3), axis=0)
            distance = float(np.linalg.norm(color - background))
            rgb_spread = int(np.max(color) - np.min(color))
            # Ignore neutral UI overlays such as the gray/white "SINGLE +100"
            # animation text; real tetromino colors in this game are saturated.
            is_colored_block = distance > tolerance and rgb_spread >= minimum_rgb_spread
            line.append(int(is_colored_block))
        board.append(line)
    return board


def identify_piece(actual: list[list[int]], settled: list[list[int]]) -> tuple[str, int, int] | None:
    """Find the active tetromino by subtracting the modeled settled board."""
    cells = [(r, c) for r in range(ROWS) for c in range(COLS) if actual[r][c] and not settled[r][c]]
    return _match_piece_cells(cells)


def _match_piece_cells(cells: list[tuple[int, int]]) -> tuple[str, int, int] | None:
    """Match four board cells against all distinct normalized tetromino rotations."""
    if len(cells) != 4:
        return None
    top, left = min(r for r, _ in cells), min(c for _, c in cells)
    normalized = {(r - top, c - left) for r, c in cells}
    for name, base in SHAPES.items():
        for turns, shape in enumerate(rotations(base)):
            expected = {(r, c) for r, line in enumerate(shape) for c, filled in enumerate(line) if filled}
            if normalized == expected:
                return name, turns, left
    return None


def _connected_cells(
    cells: set[tuple[int, int]], seeds: set[tuple[int, int]]
) -> set[tuple[int, int]]:
    """Return the 4-neighbour connected cells reachable from seeds."""
    connected = set(seeds) & cells
    pending = list(connected)
    while pending:
        row, col = pending.pop()
        for neighbor in ((row - 1, col), (row + 1, col), (row, col - 1), (row, col + 1)):
            if neighbor in cells and neighbor not in connected:
                connected.add(neighbor)
                pending.append(neighbor)
    return connected


def _bottom_connected_cells(cells: set[tuple[int, int]]) -> set[tuple[int, int]]:
    """Find occupied cells connected through edges to the bottom row."""
    bottom_seeds = {(ROWS - 1, col) for col in range(COLS) if (ROWS - 1, col) in cells}
    return _connected_cells(cells, bottom_seeds)


def _components(cells: set[tuple[int, int]]) -> list[set[tuple[int, int]]]:
    """Split cells into 4-neighbour connected components."""
    remaining = set(cells)
    result = []
    while remaining:
        seed = next(iter(remaining))
        component = _connected_cells(remaining, {seed})
        result.append(component)
        remaining.difference_update(component)
    return result


def _board_from_cells(cells: set[tuple[int, int]]) -> list[list[int]]:
    return [[int((row, col) in cells) for col in range(COLS)] for row in range(ROWS)]


def _reconcile_actual_board(
    actual: list[list[int]], settled: list[list[int]], config: dict
) -> tuple[tuple[str, int, int] | None, list[list[int]] | None]:
    """Detect an airborne piece and rebuild settled state from the actual screenshot.

    Bottom-connected components represent landed blocks. Airborne 4-cell components
    are matched to tetrominoes; the uppermost candidate is the active piece, while
    lower ghost outlines and small score-text artifacts are discarded. If no such
    component is available, a valid four-cell difference from the old model is a
    fallback, provided it is not already part of the bottom-connected stack.
    """
    occupied = {
        (row, col)
        for row in range(ROWS)
        for col in range(COLS)
        if actual[row][col]
    }
    grounded = _bottom_connected_cells(occupied)
    airborne = occupied - grounded

    candidates = []
    for component in _components(airborne):
        cells = sorted(component)
        piece = _match_piece_cells(cells)
        if piece is not None:
            candidates.append((min(row for row, _ in cells), min(col for _, col in cells), piece))

    if candidates:
        # The active piece is above its ghost landing preview. If the ghost is also
        # sampled as occupied, choosing the uppermost tetromino avoids that preview.
        candidates.sort(key=lambda candidate: (candidate[0], candidate[1]))
        return candidates[0][2], _board_from_cells(grounded)

    difference = {
        (row, col)
        for row in range(ROWS)
        for col in range(COLS)
        if actual[row][col] and not settled[row][col]
    }
    fallback_piece = _match_piece_cells(sorted(difference))
    if fallback_piece is not None and not difference.issubset(grounded):
        # Remove the recognized moving piece, then discard non-grounded visual
        # artifacts so the modeled board is synchronized to this screenshot.
        remaining = occupied - difference
        corrected = _bottom_connected_cells(remaining)
        return fallback_piece, _board_from_cells(corrected)
    return None, None


def identify_spawn_piece(
    actual: list[list[int]], settled: list[list[int]], config: dict
) -> tuple[str, int, int] | None:
    """Find an airborne tetromino anywhere, independent of the calibrated spawn rows."""
    piece, _corrected_board = _reconcile_actual_board(actual, settled, config)
    return piece


def detect_piece_with_retry(
    settled: list[list[int]],
    config: dict,
    timeout: float = PIECE_DETECT_RETRY_SECONDS,
    interval: float = PIECE_DETECT_RETRY_INTERVAL,
) -> tuple[tuple[str, int, int] | None, list[list[int]] | None, float]:
    """Retry screenshots and return the detected piece plus reconciled settled board."""
    started = time.monotonic()
    announced_retry = False
    while not STOP_REQUESTED:
        actual = read_board(pyautogui.screenshot(), config)
        detected, corrected_board = _reconcile_actual_board(actual, settled, config)
        elapsed = time.monotonic() - started
        if detected is not None:
            return detected, corrected_board, elapsed
        remaining = timeout - elapsed
        if remaining <= 0:
            return None, None, elapsed
        if not announced_retry:
            print(
                f"暫時辨識不到活動方塊，每 {interval:.2f} 秒重試，最多等待 {timeout:.1f} 秒…",
                flush=True,
            )
            announced_retry = True
        time.sleep(min(interval, remaining))
    return None, None, time.monotonic() - started


def show_board(board: list[list[int]]) -> None:
    """Print a 10x20 board using readable occupied/empty symbols."""
    print("   0123456789")
    for row, line in enumerate(board):
        print(f"{row:2} " + "".join("#" if cell else "." for cell in line))


def _on_key_press(key) -> None:
    global STOP_REQUESTED
    if key == keyboard.Key.esc or getattr(key, "char", None) in ("q", "Q"):
        STOP_REQUESTED = True


def _find_game_window() -> tuple[int | None, str | None]:
    """Find a visible browser window whose title identifies the Tetris game."""
    if os.name != "nt":
        return None, None

    user32 = ctypes.WinDLL("user32", use_last_error=True)
    browser_classes = {"Chrome_WidgetWin_1", "MozillaWindowClass", "IEFrame"}
    title_hint = os.environ.get("TETRIS_WINDOW_TITLE", "").strip().casefold()
    candidates: list[tuple[int, str]] = []

    user32.IsWindowVisible.argtypes = [wintypes.HWND]
    user32.IsWindowVisible.restype = wintypes.BOOL
    user32.GetWindowTextLengthW.argtypes = [wintypes.HWND]
    user32.GetWindowTextLengthW.restype = ctypes.c_int
    user32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    user32.GetWindowTextW.restype = ctypes.c_int
    user32.GetClassNameW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    user32.GetClassNameW.restype = ctypes.c_int

    enum_windows_proc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    user32.EnumWindows.argtypes = [enum_windows_proc, wintypes.LPARAM]
    user32.EnumWindows.restype = wintypes.BOOL

    def visit(hwnd: int, _lparam: int) -> bool:
        if not user32.IsWindowVisible(hwnd):
            return True
        title_length = user32.GetWindowTextLengthW(hwnd)
        if title_length <= 0:
            return True
        title_buffer = ctypes.create_unicode_buffer(title_length + 1)
        class_buffer = ctypes.create_unicode_buffer(256)
        user32.GetWindowTextW(hwnd, title_buffer, len(title_buffer))
        user32.GetClassNameW(hwnd, class_buffer, len(class_buffer))
        title = title_buffer.value.strip()
        window_class = class_buffer.value
        normalized_title = title.casefold()
        title_matches = title_hint in normalized_title if title_hint else (
            "tetris" in normalized_title or "play.tetris.com" in normalized_title
        )
        if window_class in browser_classes and title_matches:
            candidates.append((int(hwnd), title))
        return True

    callback = enum_windows_proc(visit)
    user32.EnumWindows(callback, 0)
    return candidates[0] if candidates else (None, None)


def focus_game_window() -> bool:
    """Bring the browser game to the foreground before taking screenshots or sending keys."""
    if os.name != "nt":
        print("自動切換視窗目前只支援 Windows；請先手動聚焦遊戲視窗。", flush=True)
        return False

    hwnd, title = _find_game_window()
    if hwnd is None:
        hint = os.environ.get("TETRIS_WINDOW_TITLE")
        detail = f"目前搜尋標題包含：{hint}" if hint else "請確認遊戲在 Chrome、Edge 或 Firefox 中開啟，且視窗標題含 Tetris。"
        print(f"找不到遊戲瀏覽器視窗，為避免按鍵送到 VS Code 而停止。{detail}", flush=True)
        return False

    user32 = ctypes.WinDLL("user32", use_last_error=True)
    user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
    user32.ShowWindow.restype = wintypes.BOOL
    user32.SetForegroundWindow.argtypes = [wintypes.HWND]
    user32.SetForegroundWindow.restype = wintypes.BOOL
    user32.GetForegroundWindow.restype = wintypes.HWND
    user32.GetAncestor.argtypes = [wintypes.HWND, wintypes.UINT]
    user32.GetAncestor.restype = wintypes.HWND

    def is_game_foreground() -> bool:
        foreground = user32.GetForegroundWindow()
        return bool(foreground and user32.GetAncestor(foreground, 2) == hwnd)  # GA_ROOT

    user32.ShowWindow(hwnd, 9)  # SW_RESTORE：若瀏覽器最小化則還原。
    user32.SetForegroundWindow(hwnd)
    for _ in range(20):
        if is_game_foreground():
            print(f"已切回遊戲視窗：{title}", flush=True)
            return True
        time.sleep(0.05)

    # Windows may reject SetForegroundWindow for a notebook kernel. In the usual
    # VS Code workflow the browser is the previous foreground app, so try Alt+Tab
    # once and verify before allowing any game keys.
    pyautogui.hotkey("alt", "tab")
    for _ in range(20):
        if is_game_foreground():
            print(f"已透過 Alt+Tab 切回遊戲視窗：{title}", flush=True)
            return True
        time.sleep(0.05)

    print(f"無法取得遊戲視窗焦點：{title}。請先手動切回遊戲，再重新執行。", flush=True)
    return False


def _send_move(
    piece: str,
    board: list[list[int]],
    config: dict,
    turns: int,
    current_col: int,
    target_turns: int,
    target_col: int,
    deadline: float,
) -> bool:
    """Rotate/move from observed pose; return False when stopping or out of time."""
    if time.monotonic() >= deadline or STOP_REQUESTED:
        return False
    # Symmetric I/S/Z/O pieces have fewer than four distinct visual orientations.
    orientation_count = len(rotations(SHAPES[piece]))
    delta_turns = (target_turns - turns) % orientation_count
    for _ in range(delta_turns):
        if time.monotonic() >= deadline or STOP_REQUESTED:
            return False
        pyautogui.press("up")
        time.sleep(KEY_DELAY)
    if time.monotonic() >= deadline or STOP_REQUESTED:
        return False
    # Rotation pivots and wall kicks can shift a piece horizontally; re-detect before moving.
    rotated = identify_spawn_piece(read_board(pyautogui.screenshot(), config), board, config)
    if rotated is None or rotated[0] != piece or rotated[1] != target_turns:
        print("旋轉後無法確認方塊方向，停止本局以避免錯誤落子。", flush=True)
        return False
    current_col = rotated[2]
    # Align using the re-detected leftmost column after rotation.
    distance = target_col - current_col
    for _ in range(abs(distance)):
        if time.monotonic() >= deadline or STOP_REQUESTED:
            return False
        pyautogui.press("right" if distance > 0 else "left")
        time.sleep(KEY_DELAY)
    if time.monotonic() >= deadline or STOP_REQUESTED:
        return False
    pyautogui.press("space")
    return True


def _countdown() -> None:
    print(f"{START_DELAY} 秒後開始計時與操作；請確認遊戲已開始且沒有暫停提示。")
    for remaining in range(START_DELAY, 0, -1):
        if STOP_REQUESTED:
            return
        print(f"開始倒數：{remaining}", flush=True)
        time.sleep(1)


def play() -> None:
    global STOP_REQUESTED
    pyautogui.FAILSAFE = True
    STOP_REQUESTED = False
    config = _read_config()
    if not focus_game_window():
        return
    listener = keyboard.Listener(on_press=_on_key_press)
    listener.start()
    print("緊急停止：按 q / Esc，或將滑鼠移至螢幕左上角。", flush=True)
    try:
        _countdown()
        if STOP_REQUESTED:
            print("倒數期間收到停止要求。")
            return
        started = time.monotonic()
        deadline = started + GAME_SECONDS
        board = [[0] * COLS for _ in range(ROWS)]
        while not STOP_REQUESTED and time.monotonic() < deadline:
            detect_timeout = min(
                PIECE_DETECT_RETRY_SECONDS,
                max(0.0, deadline - time.monotonic()),
            )
            detected, observed_board, detect_wait = detect_piece_with_retry(
                board, config, timeout=detect_timeout
            )
            elapsed = min(time.monotonic() - started, GAME_SECONDS)
            remaining = max(0.0, deadline - time.monotonic())
            if detected is None:
                if STOP_REQUESTED:
                    break
                print(
                    f"經過 {elapsed:6.1f}s | 剩餘 {remaining:5.1f}s | 連續 {detect_wait:.1f} 秒無法辨識目前方塊（可能 Game Over），停止。",
                    flush=True,
                )
                break

            if observed_board is not None:
                if observed_board != board:
                    print("偵測到盤面不同步，已依實際截圖重建落地盤面並重新同步。", flush=True)
                board = observed_board

            piece, orientation, current_col = detected
            move = choose_move(board, piece)
            if move is None:
                print(f"經過 {elapsed:6.1f}s | 剩餘 {remaining:5.1f}s | 無合法放置位置，停止。", flush=True)
                break
            score, target_turns, target_col, row, predicted, cleared = move
            decision = f"{piece} 旋轉 {target_turns} 次、移至第 {target_col} 欄、Hard Drop"
            print(f"經過 {elapsed:6.1f}s | 剩餘 {remaining:5.1f}s | {decision} | 消行預估 {cleared} | 評分排序 {score}", flush=True)
            if not _send_move(piece, board, config, orientation, current_col, target_turns, target_col, deadline):
                break
            board = predicted
            settle_wait = SETTLE_DELAY + (LINE_CLEAR_EXTRA_DELAY if cleared > 0 else 0.0)
            if cleared > 0:
                print(f"已消行 {cleared} 列，額外等待 {LINE_CLEAR_EXTRA_DELAY:.2f} 秒完成動畫。", flush=True)
            time.sleep(min(settle_wait, max(0.0, deadline - time.monotonic())))

        elapsed = min(time.monotonic() - locals().get("started", time.monotonic()), GAME_SECONDS)
        final_path = Path(__file__).with_name("final_screen.png")
        pyautogui.screenshot().save(final_path)
        if elapsed >= GAME_SECONDS:
            print("已到 120 秒，停止所有遊戲按鍵。第 2 分鐘畫面顯示分數為最終分數。")
        else:
            print(f"遊戲於 {elapsed:.1f} 秒停止（Game Over、辨識停止或手動中止）。")
        print(f"已保存停止時畫面：{final_path}；請以該畫面遊戲分數作為最終分數。", flush=True)
    finally:
        STOP_REQUESTED = True
        listener.stop()
        listener.join(timeout=1)


def demo() -> None:
    board = [[0] * COLS for _ in range(ROWS)]
    board[-1] = [1, 1, 1, 0, 0, 0, 1, 1, 1, 1]
    move = choose_move(board, "T")
    if move:
        score, turns, col, row, after, cleared = move
        print(f"示範 T：旋轉 {turns} 次、欄 {col}、列 {row}、消行 {cleared}、評分排序 {score}")


if __name__ == "__main__":
    pyautogui.FAILSAFE = True
    try:
        play()
    except (pyautogui.FailSafeException, KeyboardInterrupt):
        STOP_REQUESTED = True
        print("已停止。")
