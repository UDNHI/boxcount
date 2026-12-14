"""校正：用某個遊戲的實拍照片，自動產生 UI 範本與格子座標。

每個遊戲只要做一次（換一台手機、拍法差很多時可以重做），結果存在工作區的
calibration/<遊戲>/：
    ui_template.png  精細對位用的 UI 範本（所有照片對齊後取中位數）
    grid.json        格子原點與間距
    grid_check.png   檢查圖：格子框疊在幾張照片上，請目視確認框有對準圖示

用法：boxcount calibrate <存檔資料夾> [--grid-only]

照片建議：不同箱子（壁紙、寶可夢不同）至少 5 張，箱子越滿越好。
"""
from __future__ import annotations

import argparse
import json
import os
import time

import cv2
import numpy as np

from . import register
from .refs import load_refs
from .run import list_photos, load_image, normalize_colors
from .screen import WARP_SCALE, find_screen, load_manual_corners, to_native, warp
from .workspace import Save, SetupError, cell_origins

PITCH_RANGE = range(20, 33)     # 格子間距搜尋範圍（DS 像素）
MAX_GRID_PHOTOS = 8
MIN_GRID_SCORE = 0.2            # 白2 實拍約 0.4；低於這個值代表沒找到格子


def _warp_all(save: Save, paths: list[str]) -> tuple[list[str], list[np.ndarray]]:
    names, warped = [], []
    for p in paths:
        img = load_image(p, save.out)
        if img is None:
            continue
        c = load_manual_corners(p, save.corners)
        if c is None:
            c = find_screen(img)
        if c is None:
            print(f"  ! {os.path.basename(p)}：找不到螢幕，略過（可在網頁上手動對位）")
            continue
        names.append(os.path.basename(p))
        warped.append(warp(img, c, WARP_SCALE))
    return names, warped


def build_template(names, warped, reg, tries: int = 3) -> np.ndarray:
    """先拿一張當初始範本、對齊全部照片後取中位數；初始照片不好時換一張再試。"""
    min_cc = reg.get("min_cc", 0.8)
    best = None
    for init in range(min(tries, len(warped))):
        print(f"  以 {names[init]} 為初始範本")
        tpl, ccs = register.build_template(warped, reg, init_index=init)
        ok = sum(c >= min_cc for c in ccs)
        if best is None or (ok, np.median(ccs)) > (best[0], np.median(best[2])):
            best = (ok, tpl, ccs)
        if ok == len(warped):
            break
    ok, tpl, ccs = best
    for n, c in zip(names, ccs):
        if c < min_cc:
            print(f"  ! {n}：對位相關係數 {c:.3f} < {min_cc}，這張照片可能拍歪或反光")
    print(f"  範本完成：{ok}/{len(warped)} 張對位成功")
    return tpl


def best_match_map(native_rgb: np.ndarray, refs) -> np.ndarray:
    """畫面上每個位置「最像某個圖示」的程度（所有參考圖示的帶遮罩相關係數取最大）。"""
    f = native_rgb.astype(np.float32)
    best = None
    for r in refs:
        if r.is_egg:
            continue
        m = cv2.matchTemplate(f, r.rgb.astype(np.float32), cv2.TM_CCOEFF_NORMED, mask=r.mask)
        m = np.nan_to_num(m, nan=-1.0, posinf=-1.0, neginf=-1.0)
        best = m if best is None else np.maximum(best, m)
    return cv2.dilate(best, np.ones((3, 3), np.uint8))     # 容忍 ±1 px


def change_weight(natives: list[np.ndarray]) -> np.ndarray:
    """每個 32×32 窗格「照片之間變化多大」，0～1。

    箱子內部每箱都不同（壁紙、寶可夢），固定 UI 每箱都一樣。只看像不像圖示時，
    UI 上的按鈕、文字也會有中等分數，讓「整排往上挪到箱名條」的錯誤位置分數接近正確答案；
    乘上這個權重就能把 UI 區域壓下去。"""
    g = np.stack([cv2.cvtColor(n, cv2.COLOR_BGR2GRAY).astype(np.float32) for n in natives])
    sd = cv2.boxFilter(g.std(0), -1, (32, 32), normalize=True, anchor=(0, 0))
    sd = sd[:192 - 31, :256 - 31]
    return np.clip(sd / max(float(np.percentile(sd, 90)), 1e-3), 0, 1)


def search_grid(maps: list[np.ndarray], cols: int, rows: int) -> list[tuple[float, dict]]:
    """窮舉原點與間距，分數 = 所有照片、所有格子的平均「像圖示程度」。回傳前幾名。"""
    H, W = maps[0].shape
    stack = np.stack(maps)                      # (n, H, W)
    results = []
    # 箱子的格子是正方形（第五世代實拍：24×24）：橫豎間距分開找只會多一個出錯的方向
    for p in PITCH_RANGE:
        px = py = p
        nx, ny = W - (cols - 1) * px, H - (rows - 1) * py
        if nx <= 0 or ny <= 0:
            continue
        acc = np.zeros((ny, nx), np.float32)
        for r in range(rows):
            for c in range(cols):
                acc += stack[:, r * py:r * py + ny, c * px:c * px + nx].mean(0)
        acc /= rows * cols
        oy, ox = np.unravel_index(int(acc.argmax()), acc.shape)
        results.append((float(acc[oy, ox]), {"origin_x": int(ox), "origin_y": int(oy),
                                             "pitch_x": px, "pitch_y": py}))
    results.sort(key=lambda t: -t[0])
    # 去掉彼此只差 1 px 的重複
    uniq = []
    for s, g in results:
        if all(max(abs(g[k] - u[1][k]) for k in g) > 1 for u in uniq):
            uniq.append((s, g))
    return uniq[:5]


def draw_check(natives: list[np.ndarray], grid: dict, n: int = 4) -> np.ndarray:
    tiles = []
    for nat in natives[:n]:
        big = cv2.resize(nat, (768, 576), interpolation=cv2.INTER_NEAREST)
        hx, hy = grid["pitch_x"] / 2, grid["pitch_y"] / 2
        for _, _, x, y in cell_origins(grid):      # 每格畫成「間距大小、置中」的框，比 32×32 好看
            cx, cy = x + 16, y + 16
            cv2.rectangle(big, (int((cx - hx) * 3), int((cy - hy) * 3)),
                          (int((cx + hx) * 3) - 1, int((cy + hy) * 3) - 1), (0, 0, 255), 1)
            cv2.drawMarker(big, (cx * 3, cy * 3), (0, 255, 255), cv2.MARKER_CROSS, 8, 1)
        tiles.append(big)
    while len(tiles) % 2:
        tiles.append(np.zeros_like(tiles[0]))
    return np.vstack([np.hstack(tiles[i:i + 2]) for i in range(0, len(tiles), 2)])


def calibrate(save: Save, grid_only: bool = False) -> dict:
    reg = save.profile["register"]
    g0 = save.profile["grid"]
    paths = list_photos(save.photos)
    if len(paths) < 3:
        raise SetupError(f"{save.photos} 至少要有 3 張照片（建議 5 張以上、不同箱子）")
    refs = load_refs(save.icon_dir, save.profile["national_max"])   # 先檢查圖示，免得跑一分鐘才出錯
    os.makedirs(save.calib_dir, exist_ok=True)
    t0 = time.time()
    print(f"1/3 找螢幕、透視校正（{len(paths)} 張）")
    names, warped = _warp_all(save, paths)

    if grid_only and os.path.exists(save.template_path):
        tpl = cv2.imread(save.template_path)
        print(f"2/3 沿用既有 UI 範本 {save.template_path}")
    else:
        print("2/3 建立 UI 範本")
        tpl = build_template(names, warped, reg)

    print("3/3 搜尋格子座標")
    natives = []
    locator = None
    for name, w in zip(names, warped):
        a, _, cc = register.refine(w, tpl, reg)
        if cc < reg.get("min_cc", 0.8):
            # 用螢幕邊緣找的四角不準（例如淺色壁紙）：改用剛建好的 UI 範本在原照片裡找螢幕
            locator = locator or register.Locator(tpl, reg)
            img = load_image(os.path.join(save.photos, name), save.out)
            q = locator.corners(img) if img is not None else None
            if q is not None:
                a, _, cc = register.refine(warp(img, q, WARP_SCALE), tpl, reg)
        if cc >= reg.get("min_cc", 0.8):
            natives.append(to_native(a))
        else:
            print(f"  ! {name}：對位失敗，不用來量格子")
    if len(natives) < 2:
        raise SetupError(f"只有 {len(natives)} 張照片對位成功，無法量測格子。請多放幾張不同箱子的照片"
                         "（建議 5 張以上），拍的時候正面、整個螢幕入鏡、避免反光")
    use = natives[:MAX_GRID_PHOTOS]
    maps = [best_match_map(normalize_colors(cv2.cvtColor(n, cv2.COLOR_BGR2RGB)), refs) for n in use]
    if len(natives) >= 3:        # 張數太少時「照片之間的變化」沒有意義
        w = change_weight(natives)
        maps = [m * w for m in maps]
    top = search_grid(maps, g0["cols"], g0["rows"])
    score, best = top[0]
    if score < MIN_GRID_SCORE:
        raise SetupError(f"找不到可信的格子位置（分數 {score:.2f}）。請多放幾張不同箱子、寶可夢多一點的照片再試；"
                         "這次的校正結果沒有存下來")
    cv2.imwrite(save.template_path, tpl)
    grid = {**best, "cols": g0["cols"], "rows": g0["rows"],
            "score": round(score, 4), "photos": len(use),
            "runner_up": [{**g, "score": round(s, 4)} for s, g in top[1:3]]}
    with open(os.path.join(save.calib_dir, "grid.json"), "w", encoding="utf-8") as f:
        json.dump(grid, f, ensure_ascii=False, indent=1)
    check = os.path.join(save.calib_dir, "grid_check.png")
    cv2.imwrite(check, draw_check(natives, grid))

    print(f"  格子：原點 ({best['origin_x']}, {best['origin_y']})、間距 {best['pitch_x']}×{best['pitch_y']}"
          f"，分數 {score:.3f}")
    for s, g in top[1:3]:
        print(f"    次佳：原點 ({g['origin_x']}, {g['origin_y']})、間距 {g['pitch_x']}×{g['pitch_y']}，分數 {s:.3f}")
    if len(top) > 1 and score - top[1][0] < 0.02:
        print("  ⚠️ 第一名跟次佳很接近，請一定要看檢查圖；照片多拍幾箱、箱子越滿越準")
    d = {k: (best[k], g0[k]) for k in ("origin_x", "origin_y", "pitch_x", "pitch_y")}
    if any(a != b for a, b in d.values()):
        print(f"  （跟設定檔預設值不同：{ {k: v for k, v in d.items() if v[0] != v[1]} }）")
    print(f"→ {save.calib_dir}（{time.time() - t0:.0f}s）\n  請打開 {check} 確認紅框有框住圖示")
    return grid


def main(argv=None):
    ap = argparse.ArgumentParser(prog="boxcount calibrate", description="從實拍照片建立 UI 範本與格子座標")
    ap.add_argument("save", help="存檔資料夾（用它的照片校正它的遊戲）")
    ap.add_argument("--grid-only", action="store_true", help="沿用既有 UI 範本，只重新量格子")
    a = ap.parse_args(argv)
    calibrate(Save.open(a.save), a.grid_only)
