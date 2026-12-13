"""名稱與圖鑑資料：從 PokeAPI 的 CSV 產生 data/species.csv、data/dex.csv。

species.csv：national_no,name_en,name_ja,name_zh（全國 1～最大編號）
dex.csv    ：pokedex,dex_no,national_no（各地區圖鑑，pokedex 用 PokeAPI 的識別名，如 updated-unova）
原始 CSV 不在 data/ 時會從 GitHub PokeAPI/pokeapi 下載。
"""
from __future__ import annotations

import csv
import os
import urllib.request

RAW = ["pokedexes.csv", "pokemon_dex_numbers.csv", "pokemon_species_names.csv", "languages.csv"]
URL = "https://raw.githubusercontent.com/PokeAPI/pokeapi/master/data/v2/csv/"
LANG = {"name_en": "en", "name_ja": "ja", "name_zh": "zh-hant"}   # languages.csv 的 identifier
NATIONAL_MAX = 649   # 目前支援的遊戲最多到第五世代


def _read(d, name):
    with open(os.path.join(d, name), newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def build(data_dir: str, national_max: int = NATIONAL_MAX) -> None:
    os.makedirs(data_dir, exist_ok=True)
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
    with open(os.path.join(data_dir, "species.csv"), "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["national_no", *LANG])
        for no in range(1, national_max + 1):
            w.writerow([no, *(names.get(no, {}).get(k, "") for k in LANG)])

    dex_name = {r["id"]: r["identifier"] for r in _read(data_dir, "pokedexes.csv")}
    rows = sorted((dex_name[r["pokedex_id"]], int(r["pokedex_number"]), int(r["species_id"]))
                  for r in _read(data_dir, "pokemon_dex_numbers.csv")
                  if int(r["species_id"]) <= national_max and dex_name[r["pokedex_id"]] != "national")
    with open(os.path.join(data_dir, "dex.csv"), "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["pokedex", "dex_no", "national_no"])
        w.writerows(rows)
    print(f"→ {data_dir}/species.csv（{national_max} 種）、dex.csv（{len(rows)} 筆）")


def load_species(data_dir: str) -> dict[int, dict]:
    p = os.path.join(data_dir, "species.csv")
    if not os.path.exists(p) or not os.path.exists(os.path.join(data_dir, "dex.csv")):
        from .workspace import SetupError
        raise SetupError(f"缺少名稱資料：先跑 boxcount data（會寫到 {data_dir}）")
    return {int(r["national_no"]): r for r in _read(data_dir, "species.csv")}


def load_dex(data_dir: str, pokedex: str) -> list[tuple[int, int]]:
    """回傳 [(地區編號, 全國編號)]，依地區編號排序。"""
    rows = [(int(r["dex_no"]), int(r["national_no"])) for r in _read(data_dir, "dex.csv")
            if r["pokedex"] == pokedex]
    if not rows:
        from .workspace import SetupError
        raise SetupError(f"dex.csv 裡沒有圖鑑「{pokedex}」")
    return sorted(rows)
