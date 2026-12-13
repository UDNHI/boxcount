"""載入參考圖示資料夾（例如第五世代 icons/old），合併像素完全相同的型態。

檔名慣例（veekun 圖示包）：25.png、201-b.png、egg.png；female/ 子資料夾放母的外觀。
0.png 是「？」佔位圖，排除。"""
from __future__ import annotations

import hashlib
import os
import re
from dataclasses import dataclass, field

import numpy as np
from PIL import Image

from .workspace import SetupError

ALPHA_THRESHOLD = 128


@dataclass
class Ref:
    key: str                  # 代表名稱，例如 "25"、"201-b"、"521-female"、"egg"
    national_no: int | None   # 蛋為 None
    form: str                 # 型態；無則 ""
    female: bool
    rgb: np.ndarray           # 32×32×3 uint8（RGB）
    mask: np.ndarray          # 32×32 uint8，0/1
    aliases: list[str] = field(default_factory=list)  # 同圖的其他檔名

    @property
    def is_egg(self) -> bool:
        return self.national_no is None


_NAME_RE = re.compile(r"^(\d+)(?:-(.+))?$")


def _parse(stem: str, female: bool):
    if stem.startswith("egg"):
        return None, stem, False
    m = _NAME_RE.match(stem)
    no, form = int(m.group(1)), (m.group(2) or "")
    return no, form, female


def load_refs(icon_dir: str, national_max: int | None = None) -> list[Ref]:
    """national_max：給的話會檢查 1～national_max 的圖示是否齊全，缺太多就停下來。"""
    files = []
    for f in sorted(os.listdir(icon_dir)):
        if f.endswith(".png") and f != "0.png":          # 0.png 是「？」佔位圖
            files.append((os.path.join(icon_dir, f), f[:-4], False))
    fdir = os.path.join(icon_dir, "female")
    if os.path.isdir(fdir):
        for f in sorted(os.listdir(fdir)):
            if f.endswith(".png"):
                files.append((os.path.join(fdir, f), f[:-4], True))

    by_hash: dict[str, Ref] = {}
    for path, stem, female in files:
        a = np.array(Image.open(path).convert("RGBA"))
        assert a.shape[:2] == (32, 32), path
        mask = (a[..., 3] >= ALPHA_THRESHOLD).astype(np.uint8)
        rgb = a[..., :3].copy()
        rgb[mask == 0] = 0
        h = hashlib.md5(rgb.tobytes() + mask.tobytes()).hexdigest()
        no, form, fem = _parse(stem, female)
        key = stem + ("-female" if fem else "")
        if h in by_hash:
            r = by_hash[h]
            # 偏好不帶型態名稱的版本當代表（例如 "649" 而不是 "649-burn"）
            if form == "" and r.form != "" and r.national_no == no:
                r.aliases.append(r.key)
                r.key, r.form = key, ""
            else:
                r.aliases.append(key)
            continue
        by_hash[h] = Ref(key, no, form, fem, rgb, mask)
    refs = list(by_hash.values())
    if national_max:
        have = {r.national_no for r in refs} | {int(k.split("-")[0]) for r in refs for k in r.aliases
                                                if k[0].isdigit()}
        missing = [n for n in range(1, national_max + 1) if n not in have]
        if len(missing) > national_max // 10:
            raise SetupError(f"{icon_dir} 只找到 {national_max - len(missing)}/{national_max} 種圖示；"
                             f"資料夾應該是 1.png～{national_max}.png（見 README「準備素材」）")
        if missing:
            print(f"⚠️ 缺 {len(missing)} 種圖示（這些種類認不出來）：{missing[:20]}")
    return refs
