"""用 PC 畫面中「每箱都一樣」的 UI 做精細對位（ECC）。

粗校正（screen.find_screen 的四角）每張照片誤差可達數個 DS 像素。這裡把粗校正後的
4 倍畫面（1024×768）以 ECC homography 對齊到一張 UI 範本，只用遮罩內的固定 UI：
上方按鈕列、≪ ≫、箱子外框、右側面板、下方按鈕列。箱子內部（壁紙＋圖示）、箱名文字不參與。

範本由 build_template() 產生：先拿一張照片當初始範本，對齊全部照片後取中位數，重複幾輪。
"""
from __future__ import annotations

import cv2
import numpy as np

from .i18n import t

S = 4  # 範本解析度倍率（對應 screen.WARP_SCALE）

# reg：遊戲設定檔的 "register" 區塊
#   exclude：不參與對位的區域（DS 原生座標 x0, y0, x1, y1），例如箱子內部（壁紙＋圖示）、箱名
#   border ：畫面最外圈不用（粗校正誤差、背光暈開）


def ui_mask(reg: dict, scale: float = S) -> np.ndarray:
    W, H = int(256 * scale), int(192 * scale)
    m = np.zeros((H, W), np.uint8)
    b = max(1, int(reg.get("border", 3) * scale))
    m[b:-b, b:-b] = 1
    for x0, y0, x1, y1 in reg.get("exclude", []):
        m[int(y0 * scale):int(y1 * scale), int(x0 * scale):int(x1 * scale)] = 0
    return m


def _prep(img_bgr: np.ndarray, scale: float) -> np.ndarray:
    g = cv2.cvtColor(img_bgr, cv2.COLOR_BGR2GRAY)
    W, H = int(256 * scale), int(192 * scale)
    if g.shape[1] != W:
        g = cv2.resize(g, (W, H), interpolation=cv2.INTER_AREA)
    return g.astype(np.float32)


def _ecc(a, b, m, warp_mat, motion):
    crit = (cv2.TERM_CRITERIA_EPS | cv2.TERM_CRITERIA_COUNT, 200, 1e-6)
    return cv2.findTransformECC(a, b, warp_mat, motion, crit, m, 5)


def _rescale_h(H: np.ndarray, f: float) -> np.ndarray:
    """把「某倍率座標」的 homography 換成「倍率 × f」座標。"""
    S_ = np.diag([f, f, 1]).astype(np.float32)
    return (S_ @ H @ np.linalg.inv(S_)).astype(np.float32)


MAX_SHIFT = 16   # DS 像素：粗校正的誤差只有幾個像素，對位把畫面角落移動超過這個量就是 ECC 跑掉了


def shift(H: np.ndarray) -> float:
    """H 讓畫面四個角移動的最大距離（DS 像素）。"""
    c = np.float32([[0, 0], [256 * S, 0], [256 * S, 192 * S], [0, 192 * S]]).reshape(-1, 1, 2)
    return float(np.abs(cv2.perspectiveTransform(c, H.astype(np.float64)) - c).max() / S)


def _pyramid(warped, template, reg, use_affine: bool) -> tuple[np.ndarray, float]:
    H = np.eye(3, dtype=np.float32)    # 目前倍率 = 4
    cc = -1.0
    if use_affine:   # 0.5× 仿射：容忍較大的偏移與小角度旋轉
        try:
            a, b, m = _prep(template, 0.5), _prep(warped, 0.5), ui_mask(reg, 0.5)
            A = np.eye(2, 3, dtype=np.float32)
            cc, A = _ecc(a, b, m, A, cv2.MOTION_AFFINE)
            H = _rescale_h(np.vstack([A, [0, 0, 1]]).astype(np.float32), 8.0)
        except cv2.error:
            pass
    for sc in (1, 2, 4):
        a, b, m = _prep(template, sc), _prep(warped, sc), ui_mask(reg, sc)
        Hs = _rescale_h(H, sc / 4)
        try:
            cc, Hs = _ecc(a, b, m, Hs, cv2.MOTION_HOMOGRAPHY)
        except cv2.error:
            break
        H = _rescale_h(Hs, 4 / sc)
    return H, float(cc)


def find_homography(warped: np.ndarray, template: np.ndarray, reg: dict) -> tuple[np.ndarray, float]:
    """回傳 H（4 倍座標，ECC 慣例：範本座標 → warped 座標）與最終相關係數。

    coarse-to-fine：先在 0.5× 做仿射，再在 1×、2×、4× 做 homography。
    ECC 偶爾會跑掉（2026-12-13 白版：畫面上方沒有按鈕列、特徵少，一張照片被移動 217 px），
    所以移動量超過 MAX_SHIFT 的結果不採用，改用不含仿射階段的方式再試一次；都不行就回報失敗（cc = -1）。"""
    best = None
    for use_affine in (True, False):
        H, cc = _pyramid(warped, template, reg, use_affine)
        if shift(H) <= MAX_SHIFT and (best is None or cc > best[1]):
            best = (H, cc)
        if best and best[1] >= 0.9:
            break
    if best is None:
        return np.eye(3, dtype=np.float32), -1.0
    return best


def apply(warped: np.ndarray, H: np.ndarray) -> np.ndarray:
    """ECC 的 H 把範本座標映到 warped 座標，所以用 WARP_INVERSE_MAP 取樣。"""
    return cv2.warpPerspective(warped, H, (256 * S, 192 * S),
                               flags=cv2.INTER_CUBIC | cv2.WARP_INVERSE_MAP,
                               borderMode=cv2.BORDER_REPLICATE)


def refine(warped: np.ndarray, template: np.ndarray, reg: dict) -> tuple[np.ndarray, np.ndarray, float]:
    H, cc = find_homography(warped, template, reg)
    return apply(warped, H), H, cc


def build_template(warped_list: list[np.ndarray], reg: dict, init_index: int = 0, rounds: int = 3,
                   verbose: bool = True) -> tuple[np.ndarray, list[float]]:
    tpl = warped_list[init_index]
    for r in range(rounds):
        aligned, ccs = [], []
        for w in warped_list:
            a, _, cc = refine(w, tpl, reg)
            ccs.append(cc)
            if cc >= reg.get("min_cc", 0.8):     # 對位失敗的照片不放進範本，免得把範本弄糊
                aligned.append(a)
        if aligned:
            tpl = np.median(np.stack(aligned), axis=0).astype(np.uint8)
        if verbose:
            print(t("cal.round", r=r + 1, lo=min(ccs), med=float(np.median(ccs))))
    return tpl, ccs


class Locator:
    """用 UI 範本的 SIFT 特徵直接在原照片裡找螢幕（不靠螢幕邊緣）。

    淺色壁紙＋深色下方按鈕列時，找四邊形常把箱子外框誤當成螢幕邊緣；固定 UI
    （≪ ≫、てもちポケモン、✕ 等）的特徵點則不受影響。
    """
    WORK_W = 1600       # 照片縮到這個寬度再找特徵
    MIN_INLIERS = 30

    def __init__(self, template: np.ndarray, reg: dict):
        self.sift = cv2.SIFT_create(4000)
        g = cv2.cvtColor(template, cv2.COLOR_BGR2GRAY)
        self.kp, self.desc = self.sift.detectAndCompute(g, ui_mask(reg) * 255)
        self.size = (g.shape[1], g.shape[0])

    def corners(self, img_bgr: np.ndarray) -> np.ndarray | None:
        if self.desc is None or len(self.kp) < self.MIN_INLIERS:
            return None
        f = self.WORK_W / img_bgr.shape[1]
        small = cv2.resize(img_bgr, None, fx=f, fy=f, interpolation=cv2.INTER_AREA)
        kp, desc = self.sift.detectAndCompute(cv2.cvtColor(small, cv2.COLOR_BGR2GRAY), None)
        if desc is None or len(kp) < 2:
            return None
        good = [m[0] for m in cv2.BFMatcher().knnMatch(self.desc, desc, k=2)
                if len(m) == 2 and m[0].distance < 0.8 * m[1].distance]
        if len(good) < self.MIN_INLIERS:
            return None
        src = np.float32([self.kp[m.queryIdx].pt for m in good])
        dst = np.float32([kp[m.trainIdx].pt for m in good])
        H, inl = cv2.findHomography(src, dst, cv2.RANSAC, 6.0)
        if H is None or int(inl.sum()) < self.MIN_INLIERS:
            return None
        W, Hh = self.size
        c = np.float32([[0, 0], [W, 0], [W, Hh], [0, Hh]]).reshape(-1, 1, 2)
        q = cv2.perspectiveTransform(c, H).reshape(4, 2) / f
        return q.astype(np.float32) if cv2.isContourConvex(q.reshape(-1, 1, 2)) else None
