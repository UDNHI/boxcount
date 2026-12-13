"""用 PC 畫面中「每箱都一樣」的 UI 做精細對位（ECC）。

粗校正（screen.find_screen 的四角）每張照片誤差可達數個 DS 像素。這裡把粗校正後的
4 倍畫面（1024×768）以 ECC homography 對齊到一張 UI 範本，只用遮罩內的固定 UI：
上方按鈕列、≪ ≫、箱子外框、右側面板、下方按鈕列。箱子內部（壁紙＋圖示）、箱名文字不參與。

範本由 build_template() 產生：先拿一張照片當初始範本，對齊全部照片後取中位數，重複幾輪。
"""
from __future__ import annotations

import cv2
import numpy as np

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


def find_homography(warped: np.ndarray, template: np.ndarray, reg: dict) -> tuple[np.ndarray, float]:
    """回傳 H（4 倍座標，ECC 慣例：範本座標 → warped 座標）與最終相關係數。

    coarse-to-fine：先在 0.5× 做仿射（容忍粗校正十幾個 DS 像素的偏移與小角度旋轉），
    再在 1×、2×、4× 做 homography。"""
    H = np.eye(3, dtype=np.float32)    # 目前倍率 = 4
    cc = -1.0
    # 第 0 階段：0.5× 仿射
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
            aligned.append(a)
            ccs.append(cc)
        tpl = np.median(np.stack(aligned), axis=0).astype(np.uint8)
        if verbose:
            print(f"  第 {r + 1} 輪：相關係數 min {min(ccs):.3f} / 中位數 {np.median(ccs):.3f}")
    return tpl, ccs
