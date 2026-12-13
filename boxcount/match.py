"""格子 vs. 參考圖示的帶遮罩彩色比對。

流程（每格）：
1. 第一輪：對每張參考圖做 TM_CCOEFF_NORMED（帶 alpha 遮罩），在 ±pad 像素內找最佳位置。
   CCOEFF_NORMED 會扣掉平均值、除以標準差，因此對亮度與對比的整體變化不敏感。
2. 第二輪：取前 K 名，在其最佳位置做「每通道 gain/offset 最小平方擬合」後算殘差
   （吸收照片色偏），再加上「遮罩外出現描邊暗像素」的懲罰，避免小圖示吻合大圖示的一部分。
3. 依第二輪分數排序，輸出 top-N。

scale：比對所用的解析度倍率。1 = DS 原生 256×192；4 = 1024×768（參考圖以 nearest 放大）。
"""
from __future__ import annotations

from dataclasses import dataclass

import cv2
import numpy as np

from .refs import Ref

DARK_LEVEL = 70          # 灰階低於此值視為描邊（黑色外框）
TOP_K = 12
GAIN_MIN, GAIN_MAX = 0.4, 1.6   # 色彩正規化後，每通道 gain 應接近 1


@dataclass
class Candidate:
    ref: Ref
    ncc: float           # 第一輪相關係數（越高越好）
    resid: float         # 色彩擬合後的正規化 RMSE（0~1，越低越好）
    stray: float         # 遮罩外暗像素比例（越低越好）
    score: float         # 綜合分數（越低越好）
    dx: int
    dy: int


class Matcher:
    def __init__(self, refs: list[Ref], scale: int = 1, pad: int = 2):
        self.refs = refs
        self.scale = scale
        self.pad = pad
        s = scale
        self.tpl = []
        for r in refs:
            rgb = cv2.resize(r.rgb, (32 * s, 32 * s), interpolation=cv2.INTER_NEAREST)
            m = cv2.resize(r.mask, (32 * s, 32 * s), interpolation=cv2.INTER_NEAREST)
            # 遮罩外圍一圈（給 stray 懲罰用）：遮罩外、且在圖示 32×32 範圍內
            outside = (m == 0).astype(np.uint8)
            self.tpl.append((rgb.astype(np.float32), m, m.astype(np.float32), outside))

    @property
    def cell_size(self) -> int:
        return (32 + 2 * self.pad) * self.scale

    def match(self, cell: np.ndarray, top_n: int = 3) -> list[Candidate]:
        """cell：RGB uint8，大小 cell_size×cell_size（格子四周各多 pad 個 DS 像素）。"""
        s = self.scale
        assert cell.shape[:2] == (self.cell_size, self.cell_size), cell.shape
        cf = cell.astype(np.float32)
        gray = cv2.cvtColor(cell, cv2.COLOR_RGB2GRAY)
        dark = (gray < DARK_LEVEL).astype(np.float32)

        first = []
        for i, (rgb, m, mf, _) in enumerate(self.tpl):
            r = cv2.matchTemplate(cf, rgb, cv2.TM_CCOEFF_NORMED, mask=m)
            r = np.nan_to_num(r, nan=-1.0, posinf=-1.0, neginf=-1.0)
            _, mx, _, loc = cv2.minMaxLoc(r)
            first.append((mx, i, loc))
        first.sort(key=lambda t: -t[0])

        out = []
        n = 32 * s
        for ncc, i, (x, y) in first[:TOP_K]:
            rgb, m, mf, outside = self.tpl[i]
            patch = cf[y:y + n, x:x + n]
            sel = m.astype(bool)
            resid = 0.0
            for c in range(3):
                a = rgb[..., c][sel]
                b = patch[..., c][sel]
                # 每通道 b ≈ gain·a + offset。gain 必須限制在合理範圍，否則 gain→0
                # 會把圖示「擬合」成一片純色，平坦的壁紙反而得到最低殘差。
                va = a.var()
                gain = float(((a - a.mean()) * (b - b.mean())).mean() / va) if va > 1e-6 else 1.0
                gain = min(max(gain, GAIN_MIN), GAIN_MAX)
                off = b.mean() - gain * a.mean()
                resid += float(np.mean((gain * a + off - b) ** 2))
            resid = np.sqrt(resid / 3) / 255.0
            dpatch = dark[y:y + n, x:x + n]
            stray = float((dpatch * outside).sum() / max(1.0, dark.sum()))
            # stray 只記錄、不計分：第五世代描邊不是黑色，且第一列上方是深色箱名條，
            # 實拍時這個懲罰會誤殺正確答案（2026-12-11：沙鈴仙人掌被判成阿爾宙斯）。
            score = resid + 0.05 * (1 - ncc)
            out.append(Candidate(self.refs[i], float(ncc), resid, stray, score,
                                 x // s - self.pad, y // s - self.pad))
        out.sort(key=lambda c: c.score)
        return out[:top_n]


def novelty(lab: np.ndarray, x: int, y: int, dist: float = 25.0,
            claimed: np.ndarray | None = None) -> float:
    """格子內出現「壁紙沒有的顏色」的比例。

    lab：整張畫面的 Lab（float32，已色彩正規化）；x, y：格子 32×32 框左上角。
    壁紙顏色取自格子外框的左、右、下三條帶（上方可能是上一列的腳或箱名條），用 k-means 取 6 色；
    再看格子中央有多少像素離每個壁紙色都超過 dist。花紋壁紙、暗角都由格子自己周圍取樣吸收。
    弱點：寶可夢顏色跟壁紙相近時（例如灰色寶可夢配灰色壁紙）會偏低 → 由比對分數補。
    claimed：與 lab 同尺寸的 bool 圖，標出「已被鄰格寶可夢圖示佔走」的像素；這些像素不計入，
    避免大型圖示（翅膀、尾巴）伸進空格被當成有寶可夢。"""
    H, W = lab.shape[:2]
    y0, y1, x0, x1 = max(0, y - 2), min(H, y + 34), max(0, x - 2), min(W, x + 34)
    P = lab[y0:y1, x0:x1]
    ring = np.concatenate([P[:, :3].reshape(-1, 3), P[:, -3:].reshape(-1, 3),
                           P[-3:, :].reshape(-1, 3)]).astype(np.float32)
    _, _, cent = cv2.kmeans(ring, 6, None,
                            (cv2.TERM_CRITERIA_EPS + cv2.TERM_CRITERIA_MAX_ITER, 20, 1), 2,
                            cv2.KMEANS_PP_CENTERS)
    core = lab[y + 10:y + 31, x + 5:x + 27].reshape(-1, 3)
    d = np.min(np.linalg.norm(core[:, None, :] - cent[None], axis=2), axis=1)
    novel = d > dist
    if claimed is not None:
        free = ~claimed[y + 10:y + 31, x + 5:x + 27].reshape(-1)
        novel = novel & free
        return float(novel.sum() / max(1, free.sum()))
    return float(np.mean(novel))


# 空格判斷門檻
# 2026-12-11 以 15 箱實拍調整：比對分數改用「相對同一箱空格分數分佈的 z 分數」，
# 因為空格多時，空格自己的比對分數範圍很寬（0.17～0.46），固定加 0.10 會誤判。
NOVELTY_STRONG = 0.20   # 顏色差異 ≥ 20% → 有寶可夢
NOVELTY_WEAK = 0.08     # 顏色差異 ≥ 8%，且比對分數 z ≥ Z_WEAK → 有寶可夢
Z_WEAK = 2.0            # （壁紙大圖案如星星尖角，顏色差異可達 15%，但比對分數不會高）
Z_STRONG = 5.0          # 比對分數 z ≥ 5 → 有寶可夢（跟壁紙同色的寶可夢：齒輪兒 z=9.2；空格最高約 4.3）
NOVELTY_EMPTY = 0.05    # 顏色差異 < 5% 的格子用來估空格的比對分數分佈
MAD_FLOOR = 0.02        # 分佈寬度下限，避免空格太少時 z 爆大
UNSURE_V = 0.03         # 顏色差異離門檻在此範圍內 → 待確認
UNSURE_Z = 1.0          # z 離門檻在此範圍內 → 待確認
# 第一名的比對分數（絕對值）：跟壁紙顏色接近的寶可夢（百變怪、橡實果）顏色差異很小、z 也不夠，
# 但圖示本身比對得很好。白2＋白 600 格實拍：真正空格最高 0.48，被判成空格的寶可夢 0.55～0.57。
NCC_OCC = 0.52          # ≥ 這個值 → 有寶可夢（跟上面的規則意見不同時標待確認）
NCC_UNSURE = 0.45       # 判成空格但分數 ≥ 這個值 → 待確認


def classify_occupancy(feats: list[tuple[float, float]]) -> list[tuple[bool, bool, float]]:
    """feats：同一箱每格的 (novelty, 第一名 ncc)。回傳每格 (有寶可夢?, 需人工確認?, z)。"""
    e = np.array([n for v, n in feats if v < NOVELTY_EMPTY])
    if len(e) >= 3:
        med = float(np.median(e))
        mad = max(MAD_FLOOR, float(np.median(np.abs(e - med))) * 1.4826)
    else:   # 幾乎全滿的箱子：用典型值
        med, mad = 0.28, 0.05
    out = []
    for v, n in feats:
        z = (n - med) / mad
        occ = v >= NOVELTY_STRONG or (v >= NOVELTY_WEAK and z >= Z_WEAK) or z >= Z_STRONG
        clear = (v >= NOVELTY_STRONG + UNSURE_V) or z >= Z_STRONG + UNSURE_Z \
            or (v >= NOVELTY_WEAK + UNSURE_V and z >= Z_WEAK + UNSURE_Z) \
            or (v < NOVELTY_WEAK - UNSURE_V and z < Z_STRONG - UNSURE_Z) \
            or (v < NOVELTY_STRONG - UNSURE_V and z < Z_WEAK - UNSURE_Z)
        if not occ and n >= NCC_OCC:
            occ, clear = True, False
        elif not occ and n >= NCC_UNSURE:
            clear = False
        out.append((occ, not clear, z))
    return out
