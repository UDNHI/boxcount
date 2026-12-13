"""彙總：cells.csv（＋overrides.csv）→ 每種數量、圖鑑對照、最終 HTML 報表。

用法：boxcount summarize <存檔資料夾>

人工修正來源（皆在存檔資料夾、皆可選，後者優先）：
    labels.csv     確認頁（boxcount review）產生；只採用 status=confirmed 的格子
    overrides.csv  手寫修正：
    photo,row,col,correct
    IMG_2416.HEIC,4,5,empty        ← 這格其實是空的
    IMG_2402.HEIC,0,3,492-sky      ← 正確的是 492 天空型態（鍵名同圖示檔名；母的加 -female）
    IMG_2410.HEIC,2,0,egg          ← 蛋
row/col 從 0 開始（確認報表滑鼠移到格子上會顯示 r?c?）。

輸出（存檔資料夾的 out/）：
    final_cells.csv     每格最終結果
    species_counts.csv  每種（含型態）數量
    dex_<地區圖鑑>.csv  該遊戲地區圖鑑有／缺（例如 dex_updated-unova.csv）
    dex_national.csv    全國圖鑑有／缺
    report.html         報表
"""
from __future__ import annotations

import argparse
import base64
import csv
import html
import io
import json
import os
from collections import Counter

import numpy as np
from PIL import Image

from .data import load_dex, load_species
from .refs import load_refs
from .workspace import Save

MARGIN_UNSURE = 0.01


def load_overrides(path: str, labels_path: str) -> dict:
    """人工修正：labels.csv（確認頁產生，只取 confirmed）＋ overrides.csv（手寫，優先）。"""
    out = {}
    if os.path.exists(labels_path):
        with open(labels_path, newline="", encoding="utf-8") as f:
            for r in csv.DictReader(f):
                if r.get("status") == "confirmed":
                    out[(r["photo"].strip(), int(r["row"]), int(r["col"]))] = r["label"].strip()
    if os.path.exists(path):
        with open(path, newline="", encoding="utf-8") as f:
            for r in csv.DictReader(f):
                if r.get("photo"):
                    out[(r["photo"].strip(), int(r["row"]), int(r["col"]))] = r["correct"].strip()
    return out


def icon_uri(ref, scale=1) -> str:
    a = np.dstack([ref.rgb, ref.mask * 255]).astype(np.uint8)
    img = Image.fromarray(a, "RGBA")
    if scale != 1:
        img = img.resize((32 * scale, 32 * scale), Image.NEAREST)
    buf = io.BytesIO()
    img.save(buf, "PNG")
    return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode()


def summarize(save: Save):
    out_dir = save.out
    prof = save.profile
    nat_max = prof["national_max"]
    region = prof["regional_dex"]["name"]
    refs = load_refs(save.icon_dir)
    by_key = {r.key: r for r in refs}
    for r in refs:                       # 別名（例如 649-burn → 649）也能用在 overrides
        for a in r.aliases:
            by_key.setdefault(a, r)
    species = load_species(save.ws.data_dir)
    dex = load_dex(save.ws.data_dir, prof["regional_dex"]["pokedex"])
    reg_no = {no: d for d, no in dex}
    overrides = load_overrides(save.overrides, save.labels)

    cells = list(csv.DictReader(open(os.path.join(out_dir, "cells.csv"), encoding="utf-8")))
    seen_keys = set()
    final = []
    bad_over = []
    for c in cells:
        k = (c["photo"], int(c["row"]), int(c["col"]))
        res, src = c["result"], "auto"
        if k in overrides:
            res, src = overrides[k], "override"
            seen_keys.add(k)
            if res != "empty" and res not in by_key:
                bad_over.append((k, res))
                continue
        unsure = c.get("unsure_empty") == "1" or (c["result"] != "empty" and float(c["margin"] or 1) < MARGIN_UNSURE)
        final.append({"photo": c["photo"], "row": c["row"], "col": c["col"], "result": res,
                      "source": src, "unsure": int(unsure and src == "auto")})
    for k in set(overrides) - seen_keys:
        print(f"⚠️ overrides.csv 有一筆對不到任何格子：{k}")
    for k, v in bad_over:
        print(f"⚠️ overrides.csv 的鍵名不認得：{k} → {v}（請用圖示檔名，如 25、201-b、521-female、egg）")

    with open(os.path.join(out_dir, "final_cells.csv"), "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(final[0]))
        w.writeheader()
        w.writerows(final)

    # 數量
    occupied = [r for r in final if r["result"] != "empty"]
    form_count = Counter(by_key[r["result"]].key for r in occupied)
    sp_count = Counter()
    eggs = 0
    for r in occupied:
        ref = by_key[r["result"]]
        if ref.is_egg:
            eggs += 1
        else:
            sp_count[ref.national_no] += 1

    def name(no):
        s = species[no]
        return s["name_zh"], s["name_ja"], s["name_en"]

    with open(os.path.join(out_dir, "species_counts.csv"), "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["national_no", "regional_no", "name_zh", "name_ja", "name_en", "form", "female", "count"])
        for key, n in sorted(form_count.items(), key=lambda kv: (by_key[kv[0]].national_no or 9999, kv[0])):
            ref = by_key[key]
            if ref.is_egg:
                w.writerow(["", "", "蛋", "タマゴ", "Egg", ref.form, "", n])
                continue
            zh, ja, en = name(ref.national_no)
            w.writerow([ref.national_no, reg_no.get(ref.national_no, ""), zh, ja, en,
                        ref.form, int(ref.female), n])

    regional = dex
    for fname, rows_ in ((f"dex_{prof['regional_dex']['pokedex']}.csv", dex),
                         ("dex_national.csv", [(no, no) for no in range(1, nat_max + 1)])):
        with open(os.path.join(out_dir, fname), "w", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            w.writerow(["dex_no", "national_no", "name_zh", "name_ja", "name_en", "have", "count"])
            for d, no in rows_:
                zh, ja, en = name(no)
                w.writerow([d, no, zh, ja, en, int(sp_count[no] > 0), sp_count[no]])

    # 每種的代表圖示（基本型）
    base_ref = {}
    for r in refs:
        if r.national_no and (r.national_no not in base_ref or (r.form == "" and not r.female)):
            if r.national_no not in base_ref or base_ref[r.national_no].form or base_ref[r.national_no].female:
                base_ref[r.national_no] = r

    have_reg = sum(1 for _, no in regional if sp_count[no])
    have_nat = sum(1 for no in range(1, nat_max + 1) if sp_count[no])
    n_unsure = sum(r["unsure"] for r in final)
    photos = sorted({r["photo"] for r in final})

    def tile(no, n=None, missing=False):
        zh, ja, _ = name(no)
        u = reg_no.get(no)
        dex_s = f"#{no}" + (f" / {region} {u:03d}" if u is not None else "")
        cnt = f'<b>×{n}</b>' if n else ""
        return (f'<div class="t{" miss" if missing else ""}"><img src="{icon_uri(base_ref[no], 2)}">'
                f'<div>{html.escape(zh)} {cnt}</div><small>{html.escape(ja)}<br>{dex_s}</small></div>')

    have_tiles = "".join(tile(no, sp_count[no]) for no in sorted(sp_count))
    form_rows = "".join(
        f'<tr><td><img src="{icon_uri(by_key[k])}"></td><td>{"蛋" if by_key[k].is_egg else html.escape(name(by_key[k].national_no)[0])}</td>'
        f'<td>{html.escape(by_key[k].form)}{"♀" if by_key[k].female else ""}</td><td>{n}</td></tr>'
        for k, n in sorted(form_count.items(), key=lambda kv: (by_key[kv[0]].national_no or 9999, kv[0]))
        if by_key[k].form or by_key[k].female or by_key[k].is_egg)
    miss_reg = "".join(tile(no, missing=True) for _, no in regional if not sp_count[no])
    miss_nat = "".join(tile(no, missing=True) for no in range(1, nat_max + 1) if not sp_count[no])
    title = html.escape(f"{save.name}（{prof['name']}）箱子統計")
    zero = [n for d, n in dex if d == 0]
    zero_note = f"（含 #000 {html.escape(name(zero[0])[0])}）" if zero else ""

    doc = f"""<!DOCTYPE html><html lang="zh-Hant"><head><meta charset="utf-8"><title>{title}</title><style>
body{{font-family:-apple-system,"PingFang TC",sans-serif;margin:24px;color:#222;background:#fafafa;max-width:1200px}}
h1{{font-size:22px}} h2{{font-size:17px;margin-top:32px;border-bottom:1px solid #ddd;padding-bottom:4px}}
.kpi{{display:flex;gap:12px;flex-wrap:wrap}} .kpi div{{background:#fff;border:1px solid #ddd;border-radius:8px;padding:10px 16px}}
.kpi b{{display:block;font-size:24px}} .note{{color:#666;font-size:13px;line-height:1.6}}
.grid{{display:flex;flex-wrap:wrap;gap:6px}} .t{{width:104px;background:#fff;border:1px solid #ddd;border-radius:6px;padding:4px;text-align:center;font-size:12px}}
.t img{{image-rendering:pixelated;width:64px}} .t.miss img{{opacity:.35;filter:grayscale(1)}} small{{color:#888}}
table{{border-collapse:collapse;background:#fff}} td{{border:1px solid #ddd;padding:2px 8px}} td img{{image-rendering:pixelated}}
details summary{{cursor:pointer;font-weight:600;margin:8px 0}}
</style></head><body>
<h1>{title}</h1>
<div class="kpi">
<div><b>{len(occupied) - eggs}</b>隻寶可夢</div><div><b>{eggs}</b>顆蛋</div>
<div><b>{len(sp_count)}</b>種</div>
<div><b>{have_reg} / {len(regional)}</b>{region}圖鑑{zero_note}</div>
<div><b>{have_nat} / {nat_max}</b>全國圖鑑</div>
<div><b>{sum(r["source"] != "auto" for r in final)} / {len(final)}</b>格已人工確認</div>
<div><b>{n_unsure}</b>格程式沒把握且未確認</div>
</div>
<p class="note">統計範圍：{len(photos)} 張照片（{len(photos)} 箱）。<b>尚未包含手持隊伍。</b><br>
這裡算的是「箱子裡實際有的種類」，不是遊戲內圖鑑的「見過／捕獲」數字（那個請看遊戲內圖鑑畫面）。<br>
拍照辨識看不出異色、性別（外觀不同的少數除外）、性格與個體值。待確認的格子請到「逐格確認」確認，報表會自動更新。</p>

<h2>擁有的種類（{len(sp_count)} 種，依全國編號）</h2><div class="grid">{have_tiles}</div>
{"<h2>型態／母／蛋 明細</h2><table>" + form_rows + "</table>" if form_rows else ""}
<h2>{region}圖鑑缺少（{len(regional) - have_reg} 種）</h2><div class="grid">{miss_reg}</div>
<details><summary>全國圖鑑缺少（{nat_max - have_nat} 種）— 點開</summary><div class="grid">{miss_nat}</div></details>
</body></html>"""
    with open(os.path.join(out_dir, "report.html"), "w", encoding="utf-8") as f:
        f.write(doc)
    stats = {"photos": len(photos), "cells": len(final), "pokemon": len(occupied) - eggs, "eggs": eggs,
             "species": len(sp_count), "region": region, "regional_have": have_reg,
             "regional_total": len(regional), "national_have": have_nat, "national_max": nat_max,
             "unsure": n_unsure, "confirmed": sum(r["source"] != "auto" for r in final)}
    with open(os.path.join(out_dir, "summary.json"), "w", encoding="utf-8") as f:
        json.dump(stats, f, ensure_ascii=False)
    print(f"寶可夢 {len(occupied) - eggs} 隻、蛋 {eggs}、{len(sp_count)} 種；{region} {have_reg}/{len(regional)}、全國 {have_nat}/{nat_max}；待確認 {n_unsure} 格")
    print(f"→ {os.path.join(out_dir, 'report.html')}")
    return stats


def main(argv=None):
    ap = argparse.ArgumentParser(prog="boxcount summarize", description="統計、圖鑑對照、報表")
    ap.add_argument("save", help="存檔資料夾")
    summarize(Save.open(ap.parse_args(argv).save))
