"""評估程式的辨識正確率。

實拍：以 labels.csv（使用者在確認頁看過的格子）為標準答案，比對最新的 out/cells.csv。
    boxcount evaluate <存檔資料夾>
合成：boxcount synth 產生的存檔資料夾附有 truth.csv，會自動改用它。

只計入 status=confirmed 的格子；unsure 與沒看過的格子不算。
注意：調參數用過的資料算出來的正確率會偏高，驗收請用沒參與調整的新照片。
"""
import argparse
import csv
import os
from collections import Counter

from .refs import load_refs
from .workspace import Save


def _canon(icon_dir):
    m = {"empty": "empty"}
    for r in load_refs(icon_dir):
        m[r.key] = r.key
        for a in r.aliases:
            m[a] = r.key
    return m


def evaluate(cells_csv, truth, icon_dir):
    """truth: {(photo,row,col): label}"""
    canon = _canon(icon_dir)
    kinds = Counter()
    errs = []
    for r in csv.DictReader(open(cells_csv, encoding="utf-8")):
        k = (r["photo"], int(r["row"]), int(r["col"]))
        if k not in truth:
            continue
        t, p = canon.get(truth[k], truth[k]), canon.get(r["result"], r["result"])
        if p == t:
            kinds["ok_empty" if t == "empty" else "ok_poke"] += 1
        else:
            kind = ("missed" if p == "empty" else "phantom" if t == "empty" else "wrong_species")
            kinds[kind] += 1
            errs.append((k, t, p, r.get("top2"), r.get("top3")))
    tot = sum(kinds.values())
    ok = kinds["ok_empty"] + kinds["ok_poke"]
    print(f"整體：{ok}/{tot} = {ok / max(tot, 1):.1%}")
    print(f"  有寶可夢的格子認對種類：{kinds['ok_poke']}/{kinds['ok_poke'] + kinds['wrong_species'] + kinds['missed']}")
    print(f"  種類認錯 {kinds['wrong_species']}　有寶可夢卻判成空格 {kinds['missed']}　空格卻判成有 {kinds['phantom']}")
    for k, t, p, t2, t3 in errs:
        print(f"  錯：{k[0]} r{k[1]}c{k[2]}  答案 {t}  程式 {p}" + (f"（第2/3名 {t2}/{t3}）" if p != "empty" else ""))
    return ok, tot


def main(argv=None):
    ap = argparse.ArgumentParser(prog="boxcount evaluate", description="辨識結果 vs. 標準答案")
    ap.add_argument("save", help="存檔資料夾")
    save = Save.open(ap.parse_args(argv).save)
    cells = os.path.join(save.out, "cells.csv")
    synth = os.path.join(save.dir, "truth.csv")
    if os.path.exists(synth):
        truth = {(r["photo"], int(r["row"]), int(r["col"])): r["truth"]
                 for r in csv.DictReader(open(synth, encoding="utf-8"))}
        print(f"合成測試：{len(truth)} 格（truth.csv）")
        return evaluate(cells, truth, save.icon_dir)
    if not os.path.exists(save.labels):
        print("還沒有 labels.csv：先用 boxcount review 確認格子並儲存")
        return None
    truth = {(r["photo"], int(r["row"]), int(r["col"])): r["label"]
             for r in csv.DictReader(open(save.labels, encoding="utf-8")) if r["status"] == "confirmed"}
    print(f"標準答案：{len(truth)} 格（labels.csv 中 status=confirmed）")
    return evaluate(cells, truth, save.icon_dir)
