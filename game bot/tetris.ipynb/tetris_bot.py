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
KEY_DELAY = 0.02
ROTATION_KEY_DELAY = 0.04
ROTATION_RENDER_DELAY = 0.045
ROTATION_CONFIRM_RETRIES = 3
ROTATION_RETRY_INTERVAL = 0.04
HARD_DROP_HOLD = 0.03
DROP_WAIT_NO_CLEAR = 0.15
DROP_WAIT_CLEAR = 0.5
DROP_CONFIRM_INTERVAL = 0.02
DROP_REPRESS_INTERVAL = 0.4
PIECE_DETECT_RETRY_SECONDS = 2.7
PIECE_DETECT_RETRY_INTERVAL = 0.02
LOOKAHEAD_DISCOUNT = 0.78
DANGER_HEIGHT = 5
ENABLE_NEXT_LOOKAHEAD = False
VERBOSE_LOG = False
CONFIG_PATH = Path(__file__).with_name("config.json")
NEXT_COLORS: dict[str, tuple[int, int, int]] = {
    "I": (0, 221, 242),
    "J": (0, 106, 254),
    "L": (254, 127, 0),
    "O": (255, 233, 2),
    "S": (8, 216, 10),
    "T": (171, 46, 204),
    "Z": (228, 33, 11),
}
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

pyautogui.PAUSE = 0.04
pyautogui.MINIMUM_DURATION = 0
pyautogui.MINIMUM_SLEEP = 0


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


LINE_CLEAR_REWARDS = {0: 0.0, 1: 100.0, 2: 360.0, 3: 700.0, 4: 1150.0}
EL_TETRIS_WEIGHTS = {
    "landing_height": -4.5,
    "aggregate_height": -1.8,
    "holes": -120.0,
    "blockades": -18.0,
    "bumpiness": -2.5,
    "row_transitions": -1.4,
    "column_transitions": -2.4,
    "well_sums": -1.2,
}


def board_profile(
    board: list[list[int]],
) -> tuple[list[int], int, int, int, int, int, int, int, int]:
    """Return height, hole, transition, blockade, and well features for El-Tetris."""
    heights = []
    holes = 0
    blockades = 0
    for col in range(len(board[0])):
        first = next((row for row, line in enumerate(board) if line[col]), len(board))
        heights.append(len(board) - first)
        blocks_above = 0
        for row in range(len(board)):
            if board[row][col]:
                blocks_above += 1
            elif blocks_above:
                holes += 1
                blockades += blocks_above
    total_height = sum(heights)
    bumpiness = sum(abs(heights[i] - heights[i - 1]) for i in range(1, len(heights)))
    row_transitions = 0
    for line in board:
        previous = 1  # The left wall is occupied.
        for cell in line:
            if cell != previous:
                row_transitions += 1
            previous = cell
        if not previous:
            row_transitions += 1  # The right wall is occupied.

    column_transitions = 0
    for col in range(len(board[0])):
        previous = 1  # The ceiling is treated as occupied.
        for row in range(len(board)):
            cell = board[row][col]
            if cell != previous:
                column_transitions += 1
            previous = cell
        if not previous:
            column_transitions += 1  # The floor is occupied.

    well_sums = 0
    for col in range(len(board[0])):
        well_depth = 0
        for row in range(len(board)):
            wall_or_left = col == 0 or bool(board[row][col - 1])
            wall_or_right = col == len(board[0]) - 1 or bool(board[row][col + 1])
            if not board[row][col] and wall_or_left and wall_or_right:
                well_depth += 1
                well_sums += well_depth
            else:
                well_depth = 0

    return (
        heights,
        total_height,
        bumpiness,
        holes,
        blockades,
        max(heights, default=0),
        row_transitions,
        column_transitions,
        well_sums,
    )


def count_holes(board: list[list[int]]) -> int:
    return board_profile(board)[3]


def count_blockades(board: list[list[int]]) -> int:
    return board_profile(board)[4]


def board_metrics(board: list[list[int]]) -> tuple[int, int]:
    """Keep the original public aggregate-height/bumpiness helper interface."""
    _, total_height, bumpiness, _, _, _, _, _, _ = board_profile(board)
    return total_height, bumpiness


def evaluate_board(
    board: list[list[int]],
    cleared: int = 0,
    previous_max_height: int | None = None,
    landing_height: float = 0.0,
) -> float:
    """El-Tetris-style score: clear rows, keep low and flat, reject holes."""
    (
        _,
        aggregate,
        bumpiness,
        holes,
        blockades,
        max_height,
        row_transitions,
        column_transitions,
        well_sums,
    ) = board_profile(board)
    risk_height = max(max_height, previous_max_height or 0)
    danger = max(0, risk_height - DANGER_HEIGHT)
    height_overflow = max(0, max_height - DANGER_HEIGHT)

    clear_reward = LINE_CLEAR_REWARDS.get(cleared, 0.0)
    clear_reward *= 1.0 + min(1.5, 0.12 * danger)

    # Above the preferred five-row stack, reinforce line clears and lower landings.
    previous_height = previous_max_height if previous_max_height is not None else max_height
    height_reduction = max(0, previous_height - max_height)
    return (
        clear_reward
        + height_reduction * (6.0 + 2.0 * danger)
        + EL_TETRIS_WEIGHTS["landing_height"] * landing_height
        + EL_TETRIS_WEIGHTS["aggregate_height"] * aggregate
        + EL_TETRIS_WEIGHTS["holes"] * holes * (1.0 + 0.12 * danger)
        + EL_TETRIS_WEIGHTS["blockades"] * blockades * (1.0 + 0.12 * danger)
        + EL_TETRIS_WEIGHTS["bumpiness"] * bumpiness
        + EL_TETRIS_WEIGHTS["row_transitions"] * row_transitions
        + EL_TETRIS_WEIGHTS["column_transitions"] * column_transitions
        + EL_TETRIS_WEIGHTS["well_sums"] * well_sums
        - 18.0 * height_overflow**2
    )


def _enumerate_moves(
    board: list[list[int]], piece: str
) -> list[tuple[int, int, int, list[list[int]], int]]:
    moves = []
    for turns, shape in enumerate(rotations(SHAPES[piece])):
        for col in range(len(board[0]) - len(shape[0]) + 1):
            row = drop_row(board, shape, col)
            if row is None:
                continue
            after, cleared = place_and_clear(board, shape, row, col)
            moves.append((turns, col, row, after, cleared))
    return moves


def choose_move(
    board: list[list[int]], piece: str, next_piece: str | None = None
) -> tuple[tuple[float, int, int, int, int], int, int, int, list[list[int]], int] | None:
    """Pick a stable 1-step placement; NEXT lookahead is opt-in and disabled by default."""
    moves = _enumerate_moves(board, piece)
    if not moves:
        return None

    orientations = rotations(SHAPES[piece])
    previous_max_height = board_profile(board)[5]
    best = None
    best_value = float("-inf")
    for turns, col, row, after, cleared in moves:
        after_metrics = board_profile(after)
        after_max_height = after_metrics[5]
        landing_height = ROWS - (row + len(orientations[turns]) / 2.0)
        value = evaluate_board(after, cleared, previous_max_height, landing_height)
        if ENABLE_NEXT_LOOKAHEAD and next_piece in SHAPES:
            next_moves = _enumerate_moves(after, next_piece)
            if next_moves:
                next_orientations = rotations(SHAPES[next_piece])
                future_value = max(
                    evaluate_board(
                        next_after,
                        next_cleared,
                        after_max_height,
                        ROWS - (next_row + len(next_orientations[next_turns]) / 2.0),
                    )
                    for next_turns, _, next_row, next_after, next_cleared in next_moves
                )
                value += LOOKAHEAD_DISCOUNT * future_value
            else:
                # Penalize placements that leave no legal placement for the previewed piece.
                value -= 2500.0 + 100.0 * after_max_height

        _, aggregate, bumpiness, holes, _, max_height, _, _, _ = after_metrics
        diagnostic_score = (round(value, 2), -holes, -aggregate, -bumpiness, -max_height)
        if value > best_value:
            best_value = value
            best = (diagnostic_score, turns, col, row, after, cleared)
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


def capture_game_region(
    config: dict, include_next: bool | None = None
) -> tuple[Image.Image, tuple[int, int]]:
    """Capture only the bounding rectangle containing the board and optional NEXT area."""
    regions = [config["board"]]
    if include_next is None:
        include_next = ENABLE_NEXT_LOOKAHEAD
    next_region = config.get("next_region")
    if include_next and next_region and all(
        key in next_region for key in ("left", "top", "right", "bottom")
    ):
        regions.append(next_region)
    left = min(int(region["left"]) for region in regions)
    top = min(int(region["top"]) for region in regions)
    right = max(int(region["right"]) for region in regions)
    bottom = max(int(region["bottom"]) for region in regions)
    image = pyautogui.screenshot(region=(left, top, right - left, bottom - top))
    return image, (left, top)


def read_board(
    image: Image.Image, config: dict, origin: tuple[int, int] = (0, 0)
) -> list[list[int]]:
    """Sample cell centers from a full-screen image or a cropped game-region image."""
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
            x, y = int(round(cx - origin[0])), int(round(cy - origin[1]))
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


def read_next_piece(
    image: Image.Image,
    config: dict,
    origin: tuple[int, int] = (0, 0),
    chroma_distance: float = 0.30,
) -> str | None:
    """Identify NEXT by normalized RGB chroma, tolerant of dark preview rendering."""
    region = config.get("next_region")
    if not region:
        return None
    rgb_image = np.asarray(image.convert("RGB"), dtype=np.int16)
    left = max(0, int(region["left"] - origin[0]))
    top = max(0, int(region["top"] - origin[1]))
    right = min(rgb_image.shape[1], int(region["right"] - origin[0]))
    bottom = min(rgb_image.shape[0], int(region["bottom"] - origin[1]))
    if right <= left or bottom <= top:
        return None
    pixels = rgb_image[top:bottom, left:right].reshape(-1, 3).astype(np.float32)
    brightness = np.max(pixels, axis=1)
    spread = brightness - np.min(pixels, axis=1)
    valid_pixels = (brightness >= 28) & (spread >= brightness * 0.20)
    chroma = pixels / np.maximum(brightness[:, None], 1.0)
    votes = {}
    for name, target in NEXT_COLORS.items():
        target_rgb = np.asarray(target, dtype=np.float32)
        target_chroma = target_rgb / np.max(target_rgb)
        delta = chroma - target_chroma
        distance_squared = np.sum(delta * delta, axis=1)
        votes[name] = int(
            np.count_nonzero(valid_pixels & (distance_squared <= chroma_distance**2))
        )
    ordered = sorted(votes.items(), key=lambda item: item[1], reverse=True)
    if ordered[0][1] < 24 or ordered[0][1] < ordered[1][1] * 1.25:
        return None
    return ordered[0][0]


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
) -> tuple[
    tuple[str, int, int] | None,
    list[list[int]] | None,
    Image.Image | None,
    tuple[int, int],
    float,
]:
    """Poll cropped screenshots until a piece appears; return its frame for NEXT parsing."""
    started = time.monotonic()
    last_image = None
    origin = (0, 0)
    while not STOP_REQUESTED:
        last_image, origin = capture_game_region(config)
        actual = read_board(last_image, config, origin)
        detected, corrected_board = _reconcile_actual_board(actual, settled, config)
        elapsed = time.monotonic() - started
        if detected is not None:
            return detected, corrected_board, last_image, origin, elapsed
        remaining = timeout - elapsed
        if remaining <= 0:
            return None, None, last_image, origin, elapsed
        time.sleep(min(interval, remaining))
    return None, None, last_image, origin, time.monotonic() - started


def _grounded_board_from_actual(actual: list[list[int]]) -> list[list[int]]:
    occupied = {
        (row, col)
        for row in range(ROWS)
        for col in range(COLS)
        if actual[row][col]
    }
    return _board_from_cells(_bottom_connected_cells(occupied))


def _press_hard_drop() -> None:
    """Hold Space long enough for the browser to register one reliable hard drop."""
    pyautogui.keyDown("space")
    time.sleep(HARD_DROP_HOLD)
    pyautogui.keyUp("space")


def wait_for_drop_transition(
    previous_board: list[list[int]],
    predicted_board: list[list[int]],
    config: dict,
    cleared: int,
    deadline: float,
) -> tuple[bool, list[list[int]]]:
    """Do not detect another piece until the dropped piece joins the grounded board.

    A missing transition causes a guarded Space retry while the old airborne piece
    is still detectable. If no airborne piece appears for the normal detection
    timeout, the caller can treat it as Game Over.
    """
    initial_wait = DROP_WAIT_CLEAR if cleared > 0 else DROP_WAIT_NO_CLEAR
    time.sleep(min(initial_wait, max(0.0, deadline - time.monotonic())))
    no_airborne_since = None
    last_drop_retry = time.monotonic()
    latest_grounded = previous_board

    while not STOP_REQUESTED and time.monotonic() < deadline:
        image, origin = capture_game_region(config)
        actual = read_board(image, config, origin)
        latest_grounded = _grounded_board_from_actual(actual)
        if latest_grounded == predicted_board or latest_grounded != previous_board:
            return True, latest_grounded

        now = time.monotonic()
        active = identify_spawn_piece(actual, previous_board, config)
        if active is None:
            if no_airborne_since is None:
                no_airborne_since = now
            elif now - no_airborne_since >= PIECE_DETECT_RETRY_SECONDS:
                return False, latest_grounded
        else:
            no_airborne_since = None
            if now - last_drop_retry >= DROP_REPRESS_INTERVAL:
                if VERBOSE_LOG:
                    print("Hard Drop 尚未落地確認，重送 Space。", flush=True)
                _press_hard_drop()
                last_drop_retry = time.monotonic()

        time.sleep(min(DROP_CONFIRM_INTERVAL, max(0.0, deadline - time.monotonic())))

    return False, latest_grounded


def show_board(board: list[list[int]]) -> None:
    """Print a 10x20 board using readable occupied/empty symbols."""
    print("   0123456789")
    for row, line in enumerate(board):
        print(f"{row:2} " + "".join("#" if cell else "." for cell in line))


def _on_key_press(key) -> None:
    global STOP_REQUESTED
    if key == keyboard.Key.esc or getattr(key, "char", None) in ("q", "Q"):
        STOP_REQUESTED = True


def _is_tetris_browser_window(title: str, window_class: str) -> bool:
    """Reject VS Code/Electron notebook windows and accept browser game windows."""
    if window_class not in {"Chrome_WidgetWin_1", "MozillaWindowClass", "IEFrame"}:
        return False
    normalized_title = title.casefold()
    if "visual studio code" in normalized_title or "tetris.ipynb" in normalized_title:
        return False
    return "play the official tetris" in normalized_title or "play.tetris.com" in normalized_title or "tetris" in normalized_title


def _find_game_window() -> tuple[int | None, str | None]:
    """Find a visible browser window whose title identifies the Tetris game."""
    if os.name != "nt":
        return None, None

    user32 = ctypes.WinDLL("user32", use_last_error=True)
    browser_classes = {"Chrome_WidgetWin_1", "MozillaWindowClass", "IEFrame"}
    title_hint = os.environ.get("TETRIS_WINDOW_TITLE", "").strip().casefold()
    candidates: list[tuple[int, int, str]] = []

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
        if title_hint:
            title_matches = title_hint in normalized_title
            is_editor = "visual studio code" in normalized_title or "tetris.ipynb" in normalized_title
            title_matches = title_matches and not is_editor and window_class in browser_classes
        else:
            title_matches = _is_tetris_browser_window(title, window_class)
        if title_matches:
            priority = 0 if "play the official tetris" in normalized_title else 1
            candidates.append((priority, int(hwnd), title))
        return True

    callback = enum_windows_proc(visit)
    user32.EnumWindows(callback, 0)
    if not candidates:
        return None, None
    _, hwnd, title = min(candidates, key=lambda candidate: candidate[0])
    return hwnd, title


def focus_game_window(config: dict | None = None) -> bool:
    """Focus the game without changing a visible window's position or size."""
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
    user32.IsIconic.argtypes = [wintypes.HWND]
    user32.IsIconic.restype = wintypes.BOOL
    user32.SetForegroundWindow.argtypes = [wintypes.HWND]
    user32.SetForegroundWindow.restype = wintypes.BOOL
    user32.GetForegroundWindow.restype = wintypes.HWND
    user32.GetAncestor.argtypes = [wintypes.HWND, wintypes.UINT]
    user32.GetAncestor.restype = wintypes.HWND

    def is_game_foreground() -> bool:
        foreground = user32.GetForegroundWindow()
        return bool(foreground and user32.GetAncestor(foreground, 2) == hwnd)  # GA_ROOT

    # Restore only a genuinely minimized browser; never restore a normal window.
    if user32.IsIconic(hwnd):
        user32.ShowWindow(hwnd, 9)  # SW_RESTORE
    user32.SetForegroundWindow(hwnd)
    for _ in range(20):
        if is_game_foreground():
            print(f"已切回遊戲視窗：{title}", flush=True)
            return True
        time.sleep(0.05)

    # If Windows blocks foreground activation, click a safe point inside the
    # calibrated board. This focuses the existing browser window without resizing it.
    if config is not None:
        board = config["board"]
        center_x = round((board["left"] + board["right"]) / 2)
        center_y = round((board["top"] + board["bottom"]) / 2)
        pyautogui.click(center_x, center_y)
        for _ in range(20):
            if is_game_foreground():
                print(f"已點擊棋盤並取得遊戲焦點：{title}", flush=True)
                return True
            time.sleep(0.05)

    print(f"無法取得遊戲視窗焦點：{title}。請先手動切回遊戲，再重新執行。", flush=True)
    return False


def _estimate_rotated_left_col(piece: str, turns: int, col: int, target_turns: int) -> int:
    """Estimate the bounding-box shift around the piece center if pixels lag."""
    orientations = rotations(SHAPES[piece])
    old_width = len(orientations[turns][0])
    new_width = len(orientations[target_turns][0])
    shift = (old_width - new_width) / 2.0
    rounded_shift = int(shift + 0.5) if shift >= 0 else int(shift - 0.5)
    return col + rounded_shift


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
        time.sleep(ROTATION_KEY_DELAY)
    if time.monotonic() >= deadline or STOP_REQUESTED:
        return False
    rotated = None
    confirmed = delta_turns == 0
    if delta_turns:
        # Allow the browser to render the final turn, then retry a few cropped captures.
        time.sleep(ROTATION_RENDER_DELAY)
        for attempt in range(ROTATION_CONFIRM_RETRIES):
            image, origin = capture_game_region(config)
            observed = identify_spawn_piece(read_board(image, config, origin), board, config)
            if observed is not None and observed[0] == piece:
                rotated = observed
                if observed[1] == target_turns:
                    confirmed = True
                    break
            if attempt + 1 < ROTATION_CONFIRM_RETRIES:
                time.sleep(ROTATION_RETRY_INTERVAL)

    if not confirmed and VERBOSE_LOG:
        print("旋轉方向未能確認，仍以目前位置估算並繼續移動/Hard Drop。", flush=True)
    if rotated is not None and rotated[0] == piece:
        # Even if the expected orientation was not visible, use the observed column.
        current_col = rotated[2]
    elif delta_turns:
        current_col = _estimate_rotated_left_col(piece, turns, current_col, target_turns)

    # Align using the re-detected leftmost column after rotation.
    distance = target_col - current_col
    for _ in range(abs(distance)):
        if time.monotonic() >= deadline or STOP_REQUESTED:
            return False
        pyautogui.press("right" if distance > 0 else "left")
        time.sleep(KEY_DELAY)
    if time.monotonic() >= deadline or STOP_REQUESTED:
        return False
    _press_hard_drop()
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
    if not focus_game_window(config):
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
            detected, observed_board, image, origin, detect_wait = detect_piece_with_retry(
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
                    if VERBOSE_LOG:
                        print("盤面不同步，已由實際截圖重新同步。", flush=True)
                board = observed_board

            piece, orientation, current_col = detected
            next_piece = (
                read_next_piece(image, config, origin)
                if ENABLE_NEXT_LOOKAHEAD and image is not None
                else None
            )
            move = choose_move(board, piece, next_piece)
            if move is None:
                print("無合法放置位置，停止。", flush=True)
                break
            score, target_turns, target_col, row, predicted, cleared = move
            print(
                f"{piece} / 目標旋轉 {target_turns} 次、欄 {target_col} / 預估消行 {cleared}",
                flush=True,
            )
            if not _send_move(piece, board, config, orientation, current_col, target_turns, target_col, deadline):
                break
            landed, board = wait_for_drop_transition(
                board, predicted, config, cleared, deadline
            )
            if not landed:
                if STOP_REQUESTED:
                    break
                print("2.7 秒內沒有空中方塊且未確認落地，停止遊戲。", flush=True)
                break
            if board != predicted and VERBOSE_LOG:
                print("落地盤面與預測不同，已同步至實際截圖。", flush=True)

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
