"""指令列入口：boxcount <指令> ...

    boxcount                              開啟瀏覽器介面（一般使用者用這個就好）
    boxcount data                         （開發者）從 PokeAPI 重新產生內置的名稱／圖鑑資料
    boxcount init <資料夾> --game b2w2     建立存檔資料夾（照片放進 <資料夾>/photos/）
    boxcount calibrate <資料夾>            第一次用某個遊戲時：建立 UI 範本、量格子
    boxcount run <資料夾>                  辨識
    boxcount review <資料夾>               逐格確認（瀏覽器）
    boxcount summarize <資料夾>            統計＋報表
    boxcount evaluate <資料夾>             正確率（對照 labels.csv）
    boxcount synth <資料夾>                產生合成測試照片
    boxcount games                         列出支援的遊戲
"""
from __future__ import annotations

import argparse
import importlib
import os
import sys

from . import i18n
from .i18n import localized
from .workspace import Save, SetupError, Workspace, list_games, load_profile

MODULES = {"app": "app", "calibrate": "calibrate", "run": "run", "review": "review", "summarize": "summarize",
           "evaluate": "evaluate", "synth": "synth"}


def cmd_init(argv):
    ap = argparse.ArgumentParser(prog="boxcount init", description="建立存檔資料夾")
    ap.add_argument("dir")
    ap.add_argument("--game", required=True, choices=list_games())
    ap.add_argument("--name", help="顯示名稱，例如「白2」")
    a = ap.parse_args(argv)
    s = Save.create(a.dir, a.game, a.name)
    print(f"→ {s.dir}：照片放進 {s.photos}/")
    if not s.calibrated:
        print(f"  {s.game_name} 還沒校正過：放好照片（5 張以上、不同箱子）後先跑 boxcount calibrate {a.dir}")
    else:
        print(f"  {s.game_name} 已校正過，放好照片後直接 boxcount run {a.dir}")


def cmd_data(argv):
    from . import data
    ap = argparse.ArgumentParser(prog="boxcount data",
                                 description="（開發者）從 PokeAPI 重新產生內置的 boxcount/pokeapi/species.csv、dex.csv")
    ap.add_argument("--raw", default=os.path.join("build", "pokeapi-raw"), help="原始 CSV 快取資料夾")
    data.build(ap.parse_args(argv).raw)


def cmd_games(argv):
    for g in list_games():
        p = load_profile(g)
        print(f"  {g:6} {localized(p['name'])}（地區圖鑑：{p['regional_dex']['pokedex']}）")


def _set_language():
    """訊息語言：工作區設定（App 裡選的）優先，否則跟作業系統。"""
    lang = None
    try:
        lang = Workspace.find().config.get("ui", {}).get("lang")
    except Exception:   # noqa: BLE001
        pass
    i18n.set_lang(lang if lang in i18n.LANGS else i18n.detect())


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if argv and argv[0] in ("-h", "--help", "help"):
        print(__doc__)
        return 0
    if not argv or argv[0].startswith("-"):
        argv = ["app", *argv]          # boxcount、boxcount --port 9000 → 瀏覽器介面
    cmd, rest = argv[0], argv[1:]
    _set_language()
    try:
        if cmd == "init":
            cmd_init(rest)
        elif cmd == "data":
            cmd_data(rest)
        elif cmd == "games":
            cmd_games(rest)
        elif cmd in MODULES:
            importlib.import_module(f".{MODULES[cmd]}", __package__).main(rest)
        else:
            print(f"不認得的指令：{cmd}\n{__doc__}")
            return 2
    except SetupError as e:
        print(f"✗ {e}")
        return 1
    return 0
