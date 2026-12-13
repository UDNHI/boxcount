"""指令列入口：boxcount <指令> ...

    boxcount data                         下載名稱／圖鑑資料到工作區 data/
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
import sys

from .workspace import Save, SetupError, Workspace, list_games, load_profile

MODULES = {"calibrate": "calibrate", "run": "run", "review": "review", "summarize": "summarize",
           "evaluate": "evaluate", "synth": "synth"}


def cmd_init(argv):
    ap = argparse.ArgumentParser(prog="boxcount init", description="建立存檔資料夾")
    ap.add_argument("dir")
    ap.add_argument("--game", required=True, choices=list_games())
    ap.add_argument("--name", help="顯示名稱，例如「白2」")
    a = ap.parse_args(argv)
    s = Save.create(a.dir, a.game, a.name)
    print(f"→ {s.dir}：照片放進 {s.photos}/")
    if not s.grid().get("verified"):
        print(f"  {s.profile['name']} 還沒校正過：放好照片後先跑 boxcount calibrate {a.dir}")


def cmd_data(argv):
    from . import data
    ap = argparse.ArgumentParser(prog="boxcount data", description="產生 data/species.csv、dex.csv")
    ap.parse_args(argv)
    data.build(Workspace.find().data_dir)


def cmd_games(argv):
    for g in list_games():
        p = load_profile(g)
        print(f"  {g:6} {p['name']}（地區圖鑑：{p['regional_dex']['pokedex']}）")


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if not argv or argv[0] in ("-h", "--help"):
        print(__doc__)
        return 0
    cmd, rest = argv[0], argv[1:]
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
