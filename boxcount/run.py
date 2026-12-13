"""主流程：照片 → 找螢幕 → 校正 → 切格 → 比對 → cells.csv＋除錯圖。

用法：boxcount run <存檔資料夾> [--scale 1|2|4] [--no-register]
"""
from __future__ import annotations

import argparse
import csv
import glob
import os
import shutil
import subprocess
import time

import cv2
import numpy as np

from . import register
from .match import Matcher, classify_occupancy, novelty
from .refs import load_refs
from .screen import draw_debug, find_screen, load_manual_corners, to_native, warp, WARP_SCALE
from .workspace import Save, SetupError, cell_origins

PHOTO_EXT = (".jpg", ".jpeg", ".png", ".heic")


def crop_cell(img: np.ndarray, x: int, y: int, scale: int, pad: int) -> np.ndarray:
    """以 scale 倍座標裁出含 pad 的格子；超出邊界的部分用邊緣像素補。"""
    s = scale
    x0, y0 = (x - pad) * s, (y - pad) * s
    n = (32 + 2 * pad) * s
    padded = cv2.copyMakeBorder(img, n, n, n, n, cv2.BORDER_REPLICATE)
    return padded[y0 + n:y0 + 2 * n, x0 + n:x0 + 2 * n]


def normalize_colors(img: np.ndarray, lo: float = 0.5, hi: float = 99.5) -> np.ndarray:
    """每通道把 lo/hi 百分位拉到 0/255：消除整體色偏與曝光差異。
    圖示的黑色描邊是畫面最暗處，可當黑點；白色/淡色區域當白點。"""
    out = np.empty_like(img)
    for c in range(3):
        a, b = np.percentile(img[..., c], (lo, hi))
        out[..., c] = np.clip((img[..., c].astype(np.float32) - a) * 255.0 / max(b - a, 1), 0, 255)
    return out


def load_image(path: str, out_dir: str):
    """讀照片；HEIC 先轉成 JPG（快取在 out/jpg/，原檔不動）。
    轉檔依序試：pillow-heif（pip install pillow-heif）、macOS 的 sips。"""
    if path.lower().endswith(".heic"):
        jdir = os.path.join(out_dir, "jpg")
        os.makedirs(jdir, exist_ok=True)
        jpg = os.path.join(jdir, os.path.splitext(os.path.basename(path))[0] + ".jpg")
        if not os.path.exists(jpg):
            _heic_to_jpg(path, jpg)
        path = jpg
    return cv2.imread(path)


def _heic_to_jpg(src: str, dst: str) -> None:
    try:
        from pillow_heif import register_heif_opener
        from PIL import Image
        register_heif_opener()
        Image.open(src).convert("RGB").save(dst, quality=95)
        return
    except ImportError:
        pass
    if shutil.which("sips"):
        subprocess.run(["sips", "-s", "format", "jpeg", "-s", "formatOptions", "95",
                        src, "--out", dst], check=True, capture_output=True)
        return
    raise SetupError("讀 HEIC 需要 pillow-heif：pip install pillow-heif（或先把照片轉成 JPG）")


def process_photo(path: str, matcher: Matcher, grid: dict, out_dir: str,
                  template: np.ndarray | None = None, reg: dict | None = None) -> list[dict]:
    name = os.path.basename(path)
    stem = os.path.splitext(name)[0]
    img = load_image(path, out_dir)
    if img is None:
        print(f"  ! 讀不到 {name}（HEIC 請先轉成 JPG）")
        return []
    corners = load_manual_corners(path)
    src = "manual"
    if corners is None:
        corners, src = find_screen(img), "auto"
    if corners is None:
        print(f"  ! {name}：找不到螢幕，請在照片資料夾的 corners.json 手動指定四角")
        return []
    dbg = os.path.join(out_dir, "debug")
    os.makedirs(dbg, exist_ok=True)
    cv2.imwrite(os.path.join(dbg, f"{stem}_corners.jpg"), draw_debug(img, corners))

    warped = warp(img, corners, WARP_SCALE)
    if template is not None:
        aligned, H, cc = register.refine(warped, template, reg)
        if cc >= reg.get("min_cc", 0.8):
            warped, src = aligned, src + "+ui"
        else:
            print(f"  ! {name}：UI 精細對位失敗（相關係數 {cc:.3f}），改用粗校正，結果可能偏移")
    native = to_native(warped)
    cv2.imwrite(os.path.join(dbg, f"{stem}_native.png"), native)
    big = native if matcher.scale == 1 else (
        warped if matcher.scale == WARP_SCALE else
        cv2.resize(warped, (256 * matcher.scale, 192 * matcher.scale), interpolation=cv2.INTER_AREA))
    big_rgb = normalize_colors(cv2.cvtColor(big, cv2.COLOR_BGR2RGB))

    # 除錯圖：格子框
    gv = cv2.resize(native, (1024, 768), interpolation=cv2.INTER_NEAREST)
    native_rgb = normalize_colors(cv2.cvtColor(native, cv2.COLOR_BGR2RGB))
    lab = cv2.copyMakeBorder(cv2.cvtColor(native_rgb, cv2.COLOR_RGB2Lab).astype(np.float32),
                             8, 8, 8, 8, cv2.BORDER_REPLICATE)
    cdir = os.path.join(out_dir, "cells")
    os.makedirs(cdir, exist_ok=True)
    rows, feats = [], []
    for r, c, x, y in cell_origins(grid):
        cv2.rectangle(gv, (x * 4, y * 4), ((x + 32) * 4 - 1, (y + 32) * 4 - 1), (0, 0, 255), 1)
        cell = crop_cell(big_rgb, x, y, matcher.scale, matcher.pad)
        cv2.imwrite(os.path.join(cdir, f"{stem}_r{r}c{c}.png"),
                    cv2.cvtColor(crop_cell(native_rgb, x, y, 1, 2), cv2.COLOR_RGB2BGR))
        cands = matcher.match(cell, top_n=3)
        nv = novelty(lab, x + 8, y + 8)
        feats.append((nv, cands[0].ncc))
        row = {"photo": name, "row": r, "col": c, "corners": src,
               "novelty": round(nv, 3), "ncc1": round(cands[0].ncc, 3)}
        for k, cd in enumerate(cands, 1):
            row[f"top{k}"] = cd.ref.key
            row[f"score{k}"] = round(cd.score, 4)
        row["margin"] = round(cands[1].score - cands[0].score, 4) if len(cands) > 1 else 1
        rows.append(row)
    for row, (occ, unsure, z) in zip(rows, classify_occupancy(feats)):
        row["result"] = row["top1"] if occ else "empty"
        row["unsure_empty"] = int(unsure)
        row["z"] = round(z, 2)
    cv2.imwrite(os.path.join(dbg, f"{stem}_grid.png"), gv)
    return rows


def list_photos(d: str) -> list[str]:
    return sorted(p for p in glob.glob(os.path.join(d, "*")) if p.lower().endswith(PHOTO_EXT))


def run(save: Save, scale: int = 1, no_register: bool = False) -> list[dict]:
    paths = list_photos(save.photos)
    if not paths:
        raise SetupError(f"{save.photos} 裡沒有照片")
    grid = save.grid()
    if not grid.get("verified"):
        print(f"⚠️ {save.profile['name']} 的格子座標還沒用實拍照片量測過，請先跑 boxcount calibrate")
    matcher = Matcher(load_refs(save.icon_dir), scale=scale)
    template = None
    if not no_register:
        template = cv2.imread(save.template_path) if os.path.exists(save.template_path) else None
        if template is None:
            print(f"⚠️ 沒有 UI 範本（{save.template_path}），只做粗校正；請先跑 boxcount calibrate")
    out = save.out
    os.makedirs(out, exist_ok=True)
    all_rows = []
    for p in paths:
        t = time.time()
        rows = process_photo(p, matcher, grid, out, template, save.profile["register"])
        print(f"  {os.path.basename(p)}：{len(rows)} 格，{time.time() - t:.1f}s")
        all_rows += rows
    fields = ["photo", "row", "col", "corners", "result", "unsure_empty", "novelty", "ncc1", "z",
              "top1", "score1", "top2", "score2", "top3", "score3", "margin"]
    with open(os.path.join(out, "cells.csv"), "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader()
        w.writerows(all_rows)
    n = sum(r["result"] != "empty" for r in all_rows)
    print(f"→ {out}/cells.csv：{len(paths)} 張、{n} 格有寶可夢")
    return all_rows


def main(argv=None):
    ap = argparse.ArgumentParser(prog="boxcount run", description="辨識存檔資料夾裡的照片")
    ap.add_argument("save", help="存檔資料夾（含 save.json、photos/）")
    ap.add_argument("--scale", type=int, default=1, choices=(1, 2, 4), help="比對解析度倍率（預設 1）")
    ap.add_argument("--no-register", action="store_true", help="不做 UI 精細對位（合成測試用）")
    a = ap.parse_args(argv)
    run(Save.open(a.save), a.scale, a.no_register)
