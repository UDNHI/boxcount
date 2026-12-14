"""工作區、遊戲設定檔與「一個存檔」資料夾。

工作區（workspace）：放使用者自己準備的素材，不進 git。
    boxcount.toml        設定：圖示資料夾等（往上層資料夾找到第一個就是工作區根目錄）
    icons/...            參考圖示（例如 veekun 圖示包的第五世代 icons/old）
    calibration/<遊戲>/  校正結果：ui_template.png、grid.json（boxcount calibrate 產生）

存檔資料夾（save）：一片卡帶一個，例如 saves/white2/
    save.json            {"game": "b2w2", "name": "白2"}
    photos/              照片（HEIC/JPG/PNG）
    corners.json         手動對位的螢幕四角（網頁上拖的）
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

from .i18n import localized, t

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
        raise SetupError(t("ws.unknown_game", game=game, games=", ".join(list_games())))
    with open(path, encoding="utf-8") as f:
        return json.load(f)


@dataclass
class Workspace:
    root: str
    config: dict = field(default_factory=dict)

    @classmethod
    def at(cls, root: str) -> "Workspace":
        root = os.path.abspath(os.path.expanduser(root))
        p = os.path.join(root, CONFIG_NAME)
        if os.path.exists(p):
            with open(p, "rb") as f:
                return cls(root, tomllib.load(f))
        return cls(root, {})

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

    @property
    def config_path(self) -> str:
        return os.path.join(self.root, CONFIG_NAME)

    def set_config(self, section: str, key: str, value: str) -> None:
        """改一個設定值並寫回 boxcount.toml（只支援「區段 → 字串」這種簡單結構）。"""
        self.config.setdefault(section, {})[key] = value
        os.makedirs(self.root, exist_ok=True)
        lines = ["# boxcount workspace settings (written by boxcount; you can also edit it by hand)"]
        for sec, kv in self.config.items():
            lines.append(f"\n[{sec}]")
            for k, v in kv.items():
                lines.append(f'{k} = "{str(v).replace(chr(92), "/")}"')
        with open(self.config_path, "w", encoding="utf-8") as f:
            f.write("\n".join(lines) + "\n")

    @property
    def saves_dir(self) -> str:
        return self.path("saves")

    def list_saves(self) -> list["Save"]:
        out = []
        if os.path.isdir(self.saves_dir):
            for n in sorted(os.listdir(self.saves_dir)):
                if os.path.exists(os.path.join(self.saves_dir, n, "save.json")):
                    try:
                        out.append(Save.open(os.path.join(self.saves_dir, n)))
                    except SetupError:
                        pass
        return out

    def path(self, p: str) -> str:
        return p if os.path.isabs(p) else os.path.join(self.root, p)

    def icon_dir(self, icon_set: str) -> str:
        p = self.config.get("icons", {}).get(icon_set)
        if not self.config:
            raise SetupError(t("ws.no_config", cfg=CONFIG_NAME, root=self.root))
        if not p:
            raise SetupError(t("ws.no_icons_config", cfg=CONFIG_NAME, icon_set=icon_set))
        p = self.path(p)
        if not os.path.isdir(p):
            raise SetupError(t("ws.no_icon_dir", p=p))
        return p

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
            raise SetupError(t("ws.not_save", d=d))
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
            raise SetupError(t("ws.exists", p=p))
        with open(p, "w", encoding="utf-8") as f:
            json.dump({"game": game, "name": name or os.path.basename(os.path.abspath(d))},
                      f, ensure_ascii=False, indent=2)
        return Save.open(d)

    photos = property(lambda s: os.path.join(s.dir, "photos"))
    out = property(lambda s: os.path.join(s.dir, "out"))
    labels = property(lambda s: os.path.join(s.dir, "labels.csv"))
    overrides = property(lambda s: os.path.join(s.dir, "overrides.csv"))
    corners = property(lambda s: os.path.join(s.dir, "corners.json"))   # 手動指定的螢幕四角
    boxes = property(lambda s: os.path.join(s.dir, "boxes.json"))       # 照片 → 遊戲裡的箱子名稱

    def box_names(self) -> dict[str, str]:
        """使用者取的箱子名稱（照片檔名 → 名稱）。照片檔本身不改名：可能連到使用者原本的照片。"""
        try:
            with open(self.boxes, encoding="utf-8") as f:
                d = json.load(f)
        except (OSError, ValueError):
            return {}
        if not isinstance(d, dict):
            return {}
        return {k: v for k, v in d.items() if isinstance(k, str) and isinstance(v, str) and v}

    def set_box_name(self, photo: str, name: str) -> None:
        names = self.box_names()
        if name:
            names[photo] = name
        elif names.pop(photo, None) is None:
            return
        if not names:
            if os.path.exists(self.boxes):
                os.remove(self.boxes)
            return
        tmp = self.boxes + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(dict(sorted(names.items())), f, ensure_ascii=False, indent=1)
        os.replace(tmp, self.boxes)

    @property
    def game_name(self) -> str:
        """遊戲名稱（目前的介面語言）。"""
        return localized(self.profile["name"])

    @property
    def region_name(self) -> str:
        """地區圖鑑名稱（目前的介面語言），例如 合眾／Unova／イッシュ。"""
        return localized(self.profile["regional_dex"]["name"])

    @property
    def icon_dir(self) -> str:
        return self.ws.icon_dir(self.profile["icons"])

    @property
    def calib_dir(self) -> str:
        return self.ws.calib_dir(self.game)

    @property
    def template_path(self) -> str:
        return os.path.join(self.calib_dir, "ui_template.png")

    @property
    def calibrated(self) -> bool:
        return (os.path.exists(self.template_path)
                and os.path.exists(os.path.join(self.calib_dir, "grid.json")))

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
