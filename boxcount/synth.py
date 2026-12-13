"""產生「模擬手機拍 DS 下螢幕」的合成照片，用來在實拍照片到之前驗證流程。

合成畫面只是近似（壁紙、UI 都是假的），格子座標用遊戲設定檔的值。
這只能驗證程式邏輯與對色偏、模糊、透視、次像素錯位的耐受度，不能代表實拍正確率。
不需要任何實拍照片，適合當自動測試。

用法：boxcount synth <新資料夾> [--game b2w2] [-n 6]
     → 建立一個存檔資料夾（photos/*.jpg＋truth.csv），接著：
       boxcount run <資料夾> --no-register && boxcount evaluate <資料夾>
"""
from __future__ import annotations

import argparse
import csv
import os

import cv2
import numpy as np

from .refs import load_refs
from .workspace import Save, cell_origins


def wallpaper(rng) -> np.ndarray:
    base = rng.integers(150, 240, 3).astype(np.float32)
    alt = np.clip(base + rng.integers(-40, 40, 3), 0, 255)
    yy, xx = np.mgrid[0:192, 0:256]
    pat = (((xx // 8) + (yy // 8)) % 2)[..., None].astype(np.float32)
    img = base * (1 - pat) + alt * pat
    img[:24] = rng.integers(110, 200, 3)          # 假的頂部 UI 列（箱名）
    return img.astype(np.uint8)


def compose_screen(refs, grid, rng, empty_p=0.2):
    scr = wallpaper(rng)
    truth = []
    # 依列由上到下貼，讓下一列蓋住上一列（模擬重疊）
    for r, c, x, y in cell_origins(grid):
        if rng.random() < empty_p:
            truth.append((r, c, "empty"))
            continue
        ref = refs[rng.integers(len(refs))]
        # 模擬動畫第二格：隨機上下彈 0~1 px
        by = int(rng.integers(0, 2))
        m = ref.mask.astype(bool)
        ys, xs = np.nonzero(m)
        Y, X = ys + y - by, xs + x
        ok = (Y >= 0) & (Y < 192) & (X >= 0) & (X < 256)
        scr[Y[ok], X[ok]] = ref.rgb[ys[ok], xs[ok]]
        truth.append((r, c, ref.key))
    return scr, truth


def photograph(scr_rgb: np.ndarray, rng) -> np.ndarray:
    """把 256×192 畫面變成一張手機照片：放大、LCD 格線、透視、模糊、色偏、雜訊、JPEG。"""
    k = 6
    big = cv2.resize(scr_rgb, (256 * k, 192 * k), interpolation=cv2.INTER_NEAREST).astype(np.float32)
    lcd = np.ones((192 * k, 256 * k), np.float32)
    lcd[::k, :] = 0.8
    lcd[:, ::k] = 0.8
    big *= lcd[..., None]
    gain = rng.uniform(0.75, 1.1, 3)
    big = np.clip(big * gain + rng.uniform(-10, 15, 3), 0, 255)
    big = 255 * (big / 255) ** rng.uniform(0.85, 1.2)

    W, H = 3000, 3400
    photo = np.full((H, W, 3), 40, np.float32)
    photo += rng.normal(0, 3, photo.shape)
    # 上螢幕（亮的干擾四邊形）與下螢幕
    sw, sh = 256 * k, 192 * k
    top = np.full((sh, sw, 3), 200, np.float32)
    cx, cy = W / 2, H / 2
    def quad(y0):
        j = rng.uniform(-60, 60, (4, 2))
        return np.float32([[cx - 900, y0], [cx + 900, y0], [cx + 900, y0 + 1350], [cx - 900, y0 + 1350]]) + j
    src = np.float32([[0, 0], [sw, 0], [sw, sh], [0, sh]])
    for img, q in ((top, quad(cy - 1650)), (big, quad(cy + 150))):
        M = cv2.getPerspectiveTransform(src, q.astype(np.float32))
        warped = cv2.warpPerspective(img, M, (W, H), flags=cv2.INTER_LINEAR)
        msk = cv2.warpPerspective(np.ones((sh, sw), np.float32), M, (W, H))
        photo = photo * (1 - msk[..., None]) + warped
    photo = cv2.GaussianBlur(photo, (0, 0), rng.uniform(1.0, 2.5))
    photo += rng.normal(0, 4, photo.shape)
    photo = np.clip(photo, 0, 255).astype(np.uint8)
    return cv2.cvtColor(photo, cv2.COLOR_RGB2BGR)


def generate(save: Save, n: int = 3, seed: int = 0) -> None:
    rng = np.random.default_rng(seed)
    refs = load_refs(save.icon_dir)
    grid = save.grid()
    pdir = save.photos
    os.makedirs(pdir, exist_ok=True)
    rows = []
    for i in range(n):
        scr, truth = compose_screen(refs, grid, rng)
        name = f"synth_{i:02d}.jpg"
        cv2.imwrite(os.path.join(pdir, name), photograph(scr, rng), [cv2.IMWRITE_JPEG_QUALITY, 88])
        rows += [{"photo": name, "row": r, "col": c, "truth": t} for r, c, t in truth]
    with open(os.path.join(save.dir, "truth.csv"), "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=["photo", "row", "col", "truth"])
        w.writeheader()
        w.writerows(rows)
    print(f"產生 {n} 張合成照片 → {pdir}")


def main(argv=None):
    ap = argparse.ArgumentParser(prog="boxcount synth", description="產生合成測試照片")
    ap.add_argument("dir", help="要建立的存檔資料夾")
    ap.add_argument("--game", default="b2w2")
    ap.add_argument("-n", type=int, default=3, help="張數")
    ap.add_argument("--seed", type=int, default=0)
    a = ap.parse_args(argv)
    generate(Save.create(a.dir, a.game, "合成測試"), a.n, a.seed)
