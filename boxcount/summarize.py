"""彙總：cells.csv（＋overrides.csv）→ 每種數量、圖鑑對照、最終 HTML 報表。

用法：boxcount summarize <存檔資料夾>

人工修正來源（皆在存檔資料夾、皆可選，後者優先）：
    labels.csv     確認頁（boxcount review）產生；只採用 status=confirmed 的格子
    overrides.csv  手寫修正：
    photo,row,col,correct
    IMG_0001.HEIC,4,5,empty        ← 這格其實是空的
    IMG_0002.HEIC,0,3,492-sky      ← 正確的是 492 天空型態（鍵名同圖示檔名；母的加 -female）
    IMG_0003.HEIC,2,0,egg          ← 蛋
row/col 從 0 開始（確認報表滑鼠移到格子上會顯示 r?c?）。

輸出（存檔資料夾的 out/）：
    final_cells.csv     每格最終結果（box_name：使用者取的箱子名稱）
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
from .i18n import get_lang, name_field, strings, t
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


REPORT_TEMPLATE = os.path.join(os.path.dirname(__file__), "static", "report_template.html")


def render_report(title, region, nat_max, regional, final, by_key, base_ref, species, stats, box_names=None) -> str:
    """互動報表：資料（每箱每格、名字、圖示）以 JSON 嵌在頁面裡，搜尋／篩選／統計都在頁面上算。
    單一檔案、不連網，直接用瀏覽器打開也能看。"""
    icons, keys = {}, {}

    def use(ref) -> str:
        if ref.key not in icons:
            icons[ref.key] = icon_uri(ref)
            keys[ref.key] = [ref.national_no or 0, ref.form, int(ref.female), int(ref.is_egg)]
        return ref.key

    base = {no: use(base_ref[no]) for no in range(1, nat_max + 1) if no in base_ref}
    by_photo: dict[str, list] = {}
    for r in final:
        by_photo.setdefault(r["photo"], []).append(r)
    boxes = []
    for ph in sorted(by_photo):
        rows = by_photo[ph]
        R = max(int(r["row"]) for r in rows) + 1
        C = max(int(r["col"]) for r in rows) + 1
        cells = [None] * (R * C)
        for r in rows:
            k = "" if r["result"] == "empty" else use(by_key[r["result"]])
            cells[int(r["row"]) * C + int(r["col"])] = [k, r["unsure"]]
        boxes.append({"photo": ph, "name": (box_names or {}).get(ph, ""), "rows": R, "cols": C, "cells": cells})
    lang = get_lang()
    # 名字：[目前語言, 其他兩種]（搜尋三種都比對）
    order = [name_field(lang)] + [f for f in ("name_zh", "name_ja", "name_en") if f != name_field(lang)]
    data = {"title": title, "region": region, "natMax": nat_max, "lang": lang, "t": strings(("rep.",)),
            "names": {no: [species[no][f] for f in order] for no in range(1, nat_max + 1)},
            "regional": [[d, no] for d, no in regional], "base": base, "keys": keys, "icons": icons,
            "boxes": boxes, "stats": stats}
    js = json.dumps(data, ensure_ascii=False, separators=(",", ":")).replace("<", "\\u003c")
    with open(REPORT_TEMPLATE, encoding="utf-8") as f:
        tpl = f.read()
    return (tpl.replace("__TITLE__", html.escape(title)).replace("__LANG__", lang)
            .replace("__DATA__", js))


def summarize(save: Save):
    out_dir = save.out
    prof = save.profile
    nat_max = prof["national_max"]
    region = save.region_name
    refs = load_refs(save.icon_dir)
    by_key = {r.key: r for r in refs}
    for r in refs:                       # 別名（例如 649-burn → 649）也能用在 overrides
        for a in r.aliases:
            by_key.setdefault(a, r)
    species = load_species()
    dex = load_dex(prof["regional_dex"]["pokedex"])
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
        print(t("sum.unmatched", k=k))
    for k, v in bad_over:
        print(t("sum.bad_key", k=k, v=v))

    box_names = save.box_names()
    with open(os.path.join(out_dir, "final_cells.csv"), "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=[*final[0], "box_name"])
        w.writeheader()
        w.writerows({**r, "box_name": box_names.get(r["photo"], "")} for r in final)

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

    n_confirmed = sum(r["source"] != "auto" for r in final)
    with open(os.path.join(out_dir, "report.html"), "w", encoding="utf-8") as f:
        f.write(render_report(
            title=t("rep.title", save=save.name, game=save.game_name), region=region, nat_max=nat_max, regional=regional,
            final=final, by_key=by_key, base_ref=base_ref, species=species,
            stats={"cells": len(final), "confirmed": n_confirmed, "unsure": n_unsure}, box_names=box_names))
    stats = {"photos": len(photos), "cells": len(final), "pokemon": len(occupied) - eggs, "eggs": eggs,
             "species": len(sp_count), "region": region, "regional_have": have_reg,
             "regional_total": len(regional), "national_have": have_nat, "national_max": nat_max,
             "unsure": n_unsure, "confirmed": sum(r["source"] != "auto" for r in final)}
    with open(os.path.join(out_dir, "summary.json"), "w", encoding="utf-8") as f:
        json.dump(stats, f, ensure_ascii=False)
    print(t("sum.line", pokemon=len(occupied) - eggs, eggs=eggs, species=len(sp_count), region=region,
            rh=have_reg, rt=len(regional), nh=have_nat, nt=nat_max, unsure=n_unsure))
    print(f"→ {os.path.join(out_dir, 'report.html')}")
    return stats


def main(argv=None):
    ap = argparse.ArgumentParser(prog="boxcount summarize", description="統計、圖鑑對照、報表")
    ap.add_argument("save", help="存檔資料夾")
    summarize(Save.open(ap.parse_args(argv).save))
