"""在照片中找 DS 下螢幕的四角並做透視校正。

校正過的遊戲會先用 register.Locator（拿 UI 範本做特徵點比對）找螢幕；這裡是沒有範本時（例如第一次校正）
的備用做法：亮度門檻與 Canny 邊緣兩種方式都試，取最像 4:3 螢幕的四邊形。
DS 上下兩個螢幕都可能被找到：優先挑「位置在下面」的那個（若照片只拍下螢幕則只有一個）。
自動偵測失敗時，可在網頁介面拖四個角，或在存檔資料夾的 corners.json 手動指定四角：
    {"IMG_0001.jpg": [[x_tl, y_tl], [x_tr, y_tr], [x_br, y_br], [x_bl, y_bl]]}
"""
from __future__ import annotations

import json
import os

import cv2
import numpy as np

NATIVE_W, NATIVE_H = 256, 192
WARP_SCALE = 4


def order_corners(pts: np.ndarray) -> np.ndarray:
    """回傳順序：左上、右上、右下、左下。"""
    pts = np.asarray(pts, dtype=np.float32).reshape(4, 2)
    s = pts.sum(1)
    d = pts[:, 1] - pts[:, 0]
    return np.array([pts[s.argmin()], pts[d.argmin()], pts[s.argmax()], pts[d.argmax()]],
                    dtype=np.float32)


def _quad_candidates(gray_small: np.ndarray) -> list[np.ndarray]:
    edges_list = []
    blur = cv2.bilateralFilter(gray_small, 11, 17, 17)
    edges_list.append(cv2.Canny(blur, 30, 200))
    _, th = cv2.threshold(blur, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    edges_list.append(th)
    quads = []
    for e in edges_list:
        cnts, _ = cv2.findContours(e, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)
        for c in sorted(cnts, key=cv2.contourArea, reverse=True)[:15]:
            # 用凸包：螢幕四角的圓角、光暈會讓原輪廓近似不出剛好 4 點
            hull = cv2.convexHull(c)
            peri = cv2.arcLength(hull, True)
            for eps in (0.01, 0.015, 0.02, 0.03, 0.045, 0.06, 0.08):
                approx = cv2.approxPolyDP(hull, eps * peri, True)
                if len(approx) == 4 and cv2.isContourConvex(approx):
                    quads.append(approx.reshape(4, 2).astype(np.float32))
                    break
                if len(approx) < 4:
                    break
    return quads


def _aspect_ok(q: np.ndarray, img_area: float) -> bool:
    tl, tr, br, bl = q
    w = (np.linalg.norm(tr - tl) + np.linalg.norm(br - bl)) / 2
    h = (np.linalg.norm(bl - tl) + np.linalg.norm(br - tr)) / 2
    if h == 0:
        return False
    return 1.15 < w / h < 1.55 and w * h > 0.04 * img_area


def find_screen(img_bgr: np.ndarray) -> np.ndarray | None:
    """回傳原圖座標的四角（左上、右上、右下、左下），找不到回傳 None。"""
    H = img_bgr.shape[0]
    ratio = H / 500.0
    small = cv2.resize(img_bgr, (int(img_bgr.shape[1] / ratio), 500))
    gray = cv2.cvtColor(small, cv2.COLOR_BGR2GRAY)
    area = gray.shape[0] * gray.shape[1]
    quads = [order_corners(q) for q in _quad_candidates(gray)]
    quads = [q for q in quads if _aspect_ok(q, area)]
    if not quads:
        return None
    # 去掉幾乎重疊的重複四邊形，然後挑面積最大的前兩個中「較下面」的那個
    uniq: list[np.ndarray] = []
    for q in sorted(quads, key=lambda q: -cv2.contourArea(q)):
        if all(np.abs(q - u).max() > 10 for u in uniq):
            uniq.append(q)
    top = uniq[:2]
    if len(top) == 2:
        a0, a1 = (cv2.contourArea(q) for q in top)
        if min(a0, a1) / max(a0, a1) > 0.7:   # 兩個大小相近 → 上下螢幕，取下面的
            top = [max(top, key=lambda q: q[:, 1].mean())]
    q = top[0] * ratio
    # 次像素微調
    g_full = cv2.cvtColor(img_bgr, cv2.COLOR_BGR2GRAY)
    win = max(3, int(ratio * 2))
    q = cv2.cornerSubPix(g_full, q.reshape(-1, 1, 2).copy(), (win, win), (-1, -1),
                         (cv2.TERM_CRITERIA_EPS + cv2.TERM_CRITERIA_MAX_ITER, 40, 0.01))
    return order_corners(q.reshape(4, 2))


def load_manual_corners(photo_path: str, corners_file: str | None = None) -> np.ndarray | None:
    """手動指定的四角：先看存檔資料夾的 corners.json（網頁介面存的），再看照片資料夾的（舊做法）。"""
    name = os.path.basename(photo_path)
    for path in (corners_file, os.path.join(os.path.dirname(photo_path), "corners.json")):
        if not path or not os.path.exists(path):
            continue
        with open(path, encoding="utf-8") as f:
            v = json.load(f).get(name)
        if v:
            return order_corners(np.array(v, dtype=np.float32))
    return None


def warp(img_bgr: np.ndarray, corners: np.ndarray, scale: int = WARP_SCALE) -> np.ndarray:
    """校正成 (256×scale)×(192×scale)。四角視為螢幕最外側像素的外緣。"""
    W, H = NATIVE_W * scale, NATIVE_H * scale
    dst = np.array([[0, 0], [W, 0], [W, H], [0, H]], dtype=np.float32)
    M = cv2.getPerspectiveTransform(corners, dst)
    return cv2.warpPerspective(img_bgr, M, (W, H), flags=cv2.INTER_CUBIC,
                               borderMode=cv2.BORDER_REPLICATE)


def to_native(warped: np.ndarray) -> np.ndarray:
    return cv2.resize(warped, (NATIVE_W, NATIVE_H), interpolation=cv2.INTER_AREA)


def draw_debug(img_bgr: np.ndarray, corners: np.ndarray) -> np.ndarray:
    out = img_bgr.copy()
    t = max(2, img_bgr.shape[0] // 300)
    cv2.polylines(out, [corners.astype(np.int32)], True, (0, 0, 255), t)
    for i, p in enumerate(corners):
        cv2.circle(out, tuple(int(v) for v in p), t * 4, (0, 255, 255), -1)
        cv2.putText(out, "TL TR BR BL".split()[i], tuple(int(v) + 10 for v in p),
                    cv2.FONT_HERSHEY_SIMPLEX, t * 0.6, (0, 255, 255), t)
    return out
