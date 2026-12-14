"""主流程：照片 → 找螢幕 → 校正 → 切格 → 比對 → cells.csv＋除錯圖。

用法：boxcount run <存檔資料夾> [--scale 1|2|4] [--no-register]
"""
from __future__ import annotations

import argparse
import csv
import glob
import json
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
from .i18n import t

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
    raise SetupError(t("run.need_heif"))


def grid_view(native: np.ndarray, grid: dict, scale: int = 4) -> np.ndarray:
    """放大的畫面＋每格一個「間距大小、置中」的紅框和中心十字：十字應該落在寶可夢圖示中央。"""
    big = cv2.resize(native, (256 * scale, 192 * scale), interpolation=cv2.INTER_NEAREST)
    hx, hy = grid["pitch_x"] / 2, grid["pitch_y"] / 2
    for _, _, x, y in cell_origins(grid):
        cx, cy = x + 16, y + 16
        cv2.rectangle(big, (int((cx - hx) * scale), int((cy - hy) * scale)),
                      (int((cx + hx) * scale) - 1, int((cy + hy) * scale) - 1), (40, 40, 230), max(1, scale // 2))
        cv2.drawMarker(big, (cx * scale, cy * scale), (0, 230, 255), cv2.MARKER_CROSS, 3 * scale, max(1, scale // 2))
    return big


def process_photo(path: str, matcher: Matcher, grid: dict, out_dir: str,
                  template: np.ndarray | None = None, reg: dict | None = None,
                  locator: "register.Locator | None" = None, corners_file: str | None = None,
                  meta: dict | None = None) -> list[dict]:
    """meta（若給）會填入這張照片的對位狀態：src、cc、ok、corners（原照片座標）、w、h。"""
    name = os.path.basename(path)
    stem = os.path.splitext(name)[0]
    img = load_image(path, out_dir)
    if img is None:
        print(t("run.cannot_read", name=name))
        return []
    if meta is not None:
        meta.update(w=img.shape[1], h=img.shape[0], src="none", cc=None, ok=False, corners=None)
    manual = load_manual_corners(path, corners_file)
    if manual is not None:
        tries = [(manual, "manual")]
    else:
        # 有範本時先用 UI 特徵找螢幕；不行再用螢幕邊緣找四邊形
        tries = [(locator.corners(img) if locator else None, "tpl"), (None, "auto")]
    best = None    # (cc, corners, src, warped)
    for corners, src in tries:
        if src == "auto":
            if best is not None and best[0] >= 0.9:
                break
            corners = find_screen(img)
        if corners is None:
            continue
        warped = warp(img, corners, WARP_SCALE)
        cc = -1.0
        if template is not None:
            aligned, _, cc = register.refine(warped, template, reg)
            if cc >= reg.get("min_cc", 0.8):
                warped, src = aligned, src + "+ui"
        if best is None or cc > best[0]:
            best = (cc, corners, src, warped)
    if best is None:
        print(t("run.no_screen", name=name))
        return []
    cc, corners, src, warped = best
    ok = template is None or src.endswith("+ui")
    if not ok:
        print(t("run.ui_failed", name=name, cc=cc))
    if meta is not None:
        meta.update(src=src, cc=round(float(cc), 4) if template is not None else None, ok=bool(ok),
                    corners=[[round(float(x), 1), round(float(y), 1)] for x, y in corners])
    dbg = os.path.join(out_dir, "debug")
    os.makedirs(dbg, exist_ok=True)
    cv2.imwrite(os.path.join(dbg, f"{stem}_corners.jpg"), draw_debug(img, corners))
    native = to_native(warped)
    cv2.imwrite(os.path.join(dbg, f"{stem}_native.png"), native)
    big = native if matcher.scale == 1 else (
        warped if matcher.scale == WARP_SCALE else
        cv2.resize(warped, (256 * matcher.scale, 192 * matcher.scale), interpolation=cv2.INTER_AREA))
    big_rgb = normalize_colors(cv2.cvtColor(big, cv2.COLOR_BGR2RGB))

    gv = grid_view(native, grid)        # 網頁上看的格子檢查圖
    native_rgb = normalize_colors(cv2.cvtColor(native, cv2.COLOR_BGR2RGB))
    lab = cv2.copyMakeBorder(cv2.cvtColor(native_rgb, cv2.COLOR_RGB2Lab).astype(np.float32),
                             8, 8, 8, 8, cv2.BORDER_REPLICATE)
    cdir = os.path.join(out_dir, "cells")
    os.makedirs(cdir, exist_ok=True)
    rows, feats = [], []
    for r, c, x, y in cell_origins(grid):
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
    cv2.imwrite(os.path.join(dbg, f"{stem}_grid.jpg"), gv, [cv2.IMWRITE_JPEG_QUALITY, 90])
    cv2.imwrite(os.path.join(dbg, f"{stem}_thumb.jpg"), cv2.resize(gv, (384, 288), interpolation=cv2.INTER_AREA),
                [cv2.IMWRITE_JPEG_QUALITY, 85])
    return rows


def list_photos(d: str) -> list[str]:
    return sorted(p for p in glob.glob(os.path.join(d, "*")) if p.lower().endswith(PHOTO_EXT))


FIELDS = ["photo", "row", "col", "corners", "result", "unsure_empty", "novelty", "ncc1", "z",
          "top1", "score1", "top2", "score2", "top3", "score3", "margin"]


def load_photo_status(save: Save) -> dict:
    p = os.path.join(save.out, "photos.json")
    if not os.path.exists(p):
        return {}
    with open(p, encoding="utf-8") as f:
        return json.load(f)


def run(save: Save, scale: int = 1, no_register: bool = False, only: list[str] | None = None,
        on_photo=None) -> list[dict]:
    """辨識照片寫出 cells.csv。only：只重跑這幾張（其他照片沿用上次的結果）。on_photo：每辨識完一張呼叫一次（進度）。"""
    paths = list_photos(save.photos)
    if not paths:
        raise SetupError(t("run.no_photos", dir=save.photos))
    out = save.out
    cells_csv = os.path.join(out, "cells.csv")
    kept: dict[str, list[dict]] = {}
    status = {}
    if only is not None:
        names = {os.path.basename(p) for p in paths}
        if not set(only) <= names:
            raise SetupError(t("run.missing", names=", ".join(sorted(set(only) - names))))
        if os.path.exists(cells_csv):
            with open(cells_csv, encoding="utf-8") as f:
                for r in csv.DictReader(f):
                    if r["photo"] not in only:
                        kept.setdefault(r["photo"], []).append(r)
        status = load_photo_status(save)
    grid = save.grid()
    template = None
    if not no_register:
        if not save.calibrated:
            raise SetupError(t("run.not_calibrated", game=save.game_name, dir=save.dir, calib=save.calib_dir))
        template = cv2.imread(save.template_path)
    locator = register.Locator(template, save.profile["register"]) if template is not None else None
    matcher = Matcher(load_refs(save.icon_dir, save.profile["national_max"]), scale=scale)
    os.makedirs(out, exist_ok=True)
    all_rows = []
    for p in paths:
        name = os.path.basename(p)
        if only is not None and name not in only:
            all_rows += kept.get(name, [])
            continue
        t0 = time.time()
        meta: dict = {}
        rows = process_photo(p, matcher, grid, out, template, save.profile["register"], locator,
                             save.corners, meta)
        status[name] = meta
        print(t("run.photo_line", name=name, n=len(rows), s=time.time() - t0))
        if on_photo:
            on_photo()
        all_rows += rows
    status = {k: v for k, v in status.items() if k in {os.path.basename(p) for p in paths}}
    with open(cells_csv, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=FIELDS)
        w.writeheader()
        w.writerows(all_rows)
    with open(os.path.join(out, "photos.json"), "w", encoding="utf-8") as f:
        json.dump(status, f, ensure_ascii=False, indent=1)
    n = sum(r["result"] != "empty" for r in all_rows)
    print(t("run.done", csv=cells_csv, photos=len(paths), n=n))
    bad = [k for k, v in status.items() if not v.get("ok")]
    if bad:
        print(t("run.bad", n=len(bad), names=", ".join(bad)))
    return all_rows


def main(argv=None):
    ap = argparse.ArgumentParser(prog="boxcount run", description="辨識存檔資料夾裡的照片")
    ap.add_argument("save", help="存檔資料夾（含 save.json、photos/）")
    ap.add_argument("--scale", type=int, default=1, choices=(1, 2, 4), help="比對解析度倍率（預設 1）")
    ap.add_argument("--no-register", action="store_true", help="不做 UI 精細對位（合成測試用）")
    a = ap.parse_args(argv)
    run(Save.open(a.save), a.scale, a.no_register)
