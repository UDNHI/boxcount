"""工作區、遊戲設定檔與「一個存檔」資料夾。

工作區（workspace）：放使用者自己準備的素材，不進 git。
    boxcount.toml        設定：圖示資料夾等（往上層資料夾找到第一個就是工作區根目錄）
    icons/...            參考圖示（例如 veekun 圖示包的第五世代 icons/old）
    data/                名稱與圖鑑資料（boxcount data 產生）
    calibration/<遊戲>/  校正結果：ui_template.png、grid.json（boxcount calibrate 產生）

存檔資料夾（save）：一片卡帶一個，例如 saves/white2/
    save.json            {"game": "b2w2", "name": "白2"}
    photos/              照片（HEIC/JPG/PNG）；corners.json 可手動指定螢幕四角
    labels.csv           確認頁存下的標準答案
    overrides.csv        手寫修正（可選）
    out/                 程式產出

遊戲設定檔（boxcount/games/<id>.json）：格子座標、對位遮罩、地區圖鑑等，隨程式發佈。
"""
from __future__ import annotations

import json
import os
import tomllib
from dataclasses import dataclass, field

PKG = os.path.dirname(os.path.abspath(__file__))
GAMES_DIR = os.path.join(PKG, "games")
CONFIG_NAME = "boxcount.toml"


class SetupError(Exception):
    """使用者需要先準備某樣東西（訊息會直接顯示給使用者）。"""


def list_games() -> list[str]:
    return sorted(f[:-5] for f in os.listdir(GAMES_DIR) if f.endswith(".json"))


def load_profile(game: str) -> dict:
    path = os.path.join(GAMES_DIR, f"{game}.json")
    if not os.path.exists(path):
        raise SetupError(f"不認得遊戲「{game}」；可用：{', '.join(list_games())}")
    with open(path, encoding="utf-8") as f:
        return json.load(f)


@dataclass
class Workspace:
    root: str
    config: dict = field(default_factory=dict)

    @classmethod
    def find(cls, start: str | None = None) -> "Workspace":
        """從 start（存檔資料夾）往上找 boxcount.toml；找不到再從目前目錄往上找。"""
        for s in filter(None, (start, os.getcwd())):
            d = os.path.abspath(s)
            while True:
                p = os.path.join(d, CONFIG_NAME)
                if os.path.exists(p):
                    with open(p, "rb") as f:
                        return cls(d, tomllib.load(f))
                parent = os.path.dirname(d)
                if parent == d:
                    break
                d = parent
        return cls(os.path.abspath(os.getcwd()), {})

    def path(self, p: str) -> str:
        return p if os.path.isabs(p) else os.path.join(self.root, p)

    def icon_dir(self, icon_set: str) -> str:
        p = self.config.get("icons", {}).get(icon_set)
        if not p:
            raise SetupError(f"{CONFIG_NAME} 沒有設定 [icons] {icon_set} 的資料夾（見 README「準備素材」）")
        p = self.path(p)
        if not os.path.isdir(p):
            raise SetupError(f"找不到圖示資料夾 {p}")
        return p

    @property
    def data_dir(self) -> str:
        return self.path(self.config.get("data", {}).get("dir", "data"))

    def calib_dir(self, game: str) -> str:
        return self.path(os.path.join(self.config.get("calibration", {}).get("dir", "calibration"), game))


@dataclass
class Save:
    dir: str
    game: str
    name: str
    ws: Workspace
    profile: dict

    @classmethod
    def open(cls, d: str) -> "Save":
        d = os.path.abspath(d)
        p = os.path.join(d, "save.json")
        if not os.path.exists(p):
            raise SetupError(f"{d} 不是存檔資料夾（沒有 save.json）；先用 boxcount init 建立")
        with open(p, encoding="utf-8") as f:
            meta = json.load(f)
        return cls(d, meta["game"], meta.get("name", os.path.basename(d)),
                   Workspace.find(d), load_profile(meta["game"]))

    @staticmethod
    def create(d: str, game: str, name: str | None = None) -> "Save":
        load_profile(game)
        os.makedirs(os.path.join(d, "photos"), exist_ok=True)
        p = os.path.join(d, "save.json")
        if os.path.exists(p):
            raise SetupError(f"{p} 已存在")
        with open(p, "w", encoding="utf-8") as f:
            json.dump({"game": game, "name": name or os.path.basename(os.path.abspath(d))},
                      f, ensure_ascii=False, indent=2)
        return Save.open(d)

    photos = property(lambda s: os.path.join(s.dir, "photos"))
    out = property(lambda s: os.path.join(s.dir, "out"))
    labels = property(lambda s: os.path.join(s.dir, "labels.csv"))
    overrides = property(lambda s: os.path.join(s.dir, "overrides.csv"))

    @property
    def icon_dir(self) -> str:
        return self.ws.icon_dir(self.profile["icons"])

    @property
    def calib_dir(self) -> str:
        return self.ws.calib_dir(self.game)

    @property
    def template_path(self) -> str:
        return os.path.join(self.calib_dir, "ui_template.png")

    def grid(self) -> dict:
        """校正結果優先，否則用設定檔的預設值。"""
        g = dict(self.profile["grid"])
        p = os.path.join(self.calib_dir, "grid.json")
        if os.path.exists(p):
            with open(p, encoding="utf-8") as f:
                g.update(json.load(f))
                g["verified"] = True
        return g


def cell_origins(g: dict) -> list[tuple[int, int, int, int]]:
    """回傳 [(row, col, x, y)]，x,y 為該格 32×32 圖示框左上角（DS 原生座標）。"""
    return [(r, c, g["origin_x"] + c * g["pitch_x"], g["origin_y"] + r * g["pitch_y"])
            for r in range(g["rows"]) for c in range(g["cols"])]
