"""名稱與圖鑑資料：內置在程式裡（boxcount/pokeapi/），使用者不用下載。

species.csv：national_no,name_en,name_ja,name_zh（全國 1～最大編號）
dex.csv    ：pokedex,dex_no,national_no（只收支援的遊戲用到的地區圖鑑，pokedex 用 PokeAPI 的識別名，如 updated-unova）

資料來自 PokeAPI（BSD-3-Clause，見 boxcount/pokeapi/NOTICE.txt）。
開發者新增遊戲或語言時，用 `boxcount data` 重新產生：原始 CSV 從 GitHub PokeAPI/pokeapi 下載到
build/pokeapi-raw/（不進 git），整理後寫回 boxcount/pokeapi/。
"""
from __future__ import annotations

import csv
import json
import os
import urllib.request

BUNDLED = os.path.join(os.path.dirname(os.path.abspath(__file__)), "pokeapi")
RAW = ["pokedexes.csv", "pokemon_dex_numbers.csv", "pokemon_species_names.csv", "languages.csv"]
URL = "https://raw.githubusercontent.com/PokeAPI/pokeapi/master/data/v2/csv/"
LANG = {"name_en": "en", "name_ja": "ja", "name_zh": "zh-hant"}   # languages.csv 的 identifier
NATIONAL_MAX = 649   # 目前支援的遊戲最多到第五世代


def _read(d, name):
    with open(os.path.join(d, name), newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def _used_pokedexes() -> set[str]:
    games = os.path.join(os.path.dirname(os.path.abspath(__file__)), "games")
    out = set()
    for f in os.listdir(games):
        if f.endswith(".json"):
            with open(os.path.join(games, f), encoding="utf-8") as fh:
                out.add(json.load(fh)["regional_dex"]["pokedex"])
    return out


def build(raw_dir: str, out_dir: str = BUNDLED, national_max: int = NATIONAL_MAX) -> None:
    """開發者用：從 PokeAPI 原始 CSV 重新產生內置資料。"""
    os.makedirs(raw_dir, exist_ok=True)
    os.makedirs(out_dir, exist_ok=True)
    data_dir = raw_dir
    for n in RAW:
        p = os.path.join(data_dir, n)
        if not os.path.exists(p):
            print(f"  下載 {n}")
            urllib.request.urlretrieve(URL + n, p)
    lang_id = {r["identifier"]: r["id"] for r in _read(data_dir, "languages.csv")}
    want = {lang_id[v]: k for k, v in LANG.items()}
    names: dict[int, dict] = {}
    for r in _read(data_dir, "pokemon_species_names.csv"):
        no = int(r["pokemon_species_id"])
        if no <= national_max and r["local_language_id"] in want:
            names.setdefault(no, {})[want[r["local_language_id"]]] = r["name"]
    missing = [no for no in range(1, national_max + 1) if len(names.get(no, {})) < len(LANG)]
    if missing:
        print(f"⚠️ 有 {len(missing)} 種缺名稱：{missing[:10]}…")
    with open(os.path.join(out_dir, "species.csv"), "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["national_no", *LANG])
        for no in range(1, national_max + 1):
            w.writerow([no, *(names.get(no, {}).get(k, "") for k in LANG)])

    dex_name = {r["id"]: r["identifier"] for r in _read(data_dir, "pokedexes.csv")}
    used = _used_pokedexes()
    rows = sorted((dex_name[r["pokedex_id"]], int(r["pokedex_number"]), int(r["species_id"]))
                  for r in _read(data_dir, "pokemon_dex_numbers.csv")
                  if int(r["species_id"]) <= national_max and dex_name[r["pokedex_id"]] in used)
    missing_dex = used - {r[0] for r in rows}
    if missing_dex:
        raise SystemExit(f"PokeAPI 裡找不到地區圖鑑：{sorted(missing_dex)}")
    with open(os.path.join(out_dir, "dex.csv"), "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["pokedex", "dex_no", "national_no"])
        w.writerows(rows)
    print(f"→ {out_dir}/species.csv（{national_max} 種）、dex.csv（{len(rows)} 筆）")


def load_species() -> dict[int, dict]:
    return {int(r["national_no"]): r for r in _read(BUNDLED, "species.csv")}


def load_dex(pokedex: str) -> list[tuple[int, int]]:
    """回傳 [(地區編號, 全國編號)]，依地區編號排序。"""
    rows = [(int(r["dex_no"]), int(r["national_no"])) for r in _read(BUNDLED, "dex.csv")
            if r["pokedex"] == pokedex]
    if not rows:
        raise ValueError(f"內置的 dex.csv 裡沒有圖鑑「{pokedex}」：請用 boxcount data 重新產生")
    return sorted(rows)
