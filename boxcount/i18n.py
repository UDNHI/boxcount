"""介面語言：對照表在 boxcount/locales/<語言>.json（扁平的「代號 → 句子」），程式裡只寫代號。

    t("save.n_photos", n=3)      → 「3 張照片」／"3 photos"／「写真3枚」

- 句子裡的 {name} 會換成參數；Python 端可用格式規格（例如 {cc:.3f}）。
- 數量是 1 時，若有「代號_one」就用它（英文單複數）。
- 找不到的代號：先退回繁體中文，再退回代號本身，介面不會因為少翻一句而壞掉。
- 加語言：複製一份 zh-Hant.json 翻譯，再把語言加進 LANGS。
"""
from __future__ import annotations

import json
import os
import sys

LOCALES = os.path.join(os.path.dirname(os.path.abspath(__file__)), "locales")
LANGS = {"zh-Hant": "繁體中文", "en": "English", "ja": "日本語"}
DEFAULT = "zh-Hant"
NAME_FIELD = {"zh-Hant": "name_zh", "en": "name_en", "ja": "name_ja"}   # species.csv 的欄位

_cache: dict[str, dict] = {}
_lang = DEFAULT


def table(lang: str) -> dict:
    if lang not in _cache:
        with open(os.path.join(LOCALES, f"{lang}.json"), encoding="utf-8") as f:
            _cache[lang] = json.load(f)
    return _cache[lang]


def normalize(tag: str | None) -> str | None:
    """系統或瀏覽器的語言標籤 → 支援的語言（zh-TW、zh-Hant-TW、zh-CN 都歸到繁體中文）。"""
    if not tag:
        return None
    tag = tag.replace("_", "-").lower()
    if tag.startswith("zh"):
        return "zh-Hant"
    if tag.startswith("ja"):
        return "ja"
    if tag.startswith("en"):
        return "en"
    return None


def detect() -> str:
    """作業系統的偏好語言；不支援的語言用英文。"""
    tags: list[str] = []
    if sys.platform == "darwin":
        try:
            from Foundation import NSLocale
            tags += [str(x) for x in NSLocale.preferredLanguages()]
        except Exception:   # noqa: BLE001  沒有 pyobjc
            pass
    for var in ("LC_ALL", "LC_MESSAGES", "LANG"):
        if os.environ.get(var):
            tags.append(os.environ[var].split(".")[0])
    if sys.platform == "win32":
        try:
            import ctypes
            import locale
            tags.append(locale.windows_locale.get(ctypes.windll.kernel32.GetUserDefaultUILanguage(), ""))
        except Exception:   # noqa: BLE001
            pass
    for tag in tags:
        if normalize(tag):
            return normalize(tag)
    return "en"


def set_lang(lang: str) -> None:
    global _lang
    if lang not in LANGS:
        raise ValueError(lang)
    _lang = lang


def get_lang() -> str:
    return _lang


def t(key: str, lang: str | None = None, **kw) -> str:
    lang = lang or _lang
    tab, base = table(lang), table(DEFAULT)
    if kw.get("n") == 1 and key + "_one" in tab:
        key = key + "_one"
    s = tab.get(key) or base.get(key) or key
    return s.format(**kw) if kw else s


def strings(prefixes: tuple[str, ...], lang: str | None = None) -> dict:
    """給網頁用的那一部分對照表（缺的句子用繁體中文補）。"""
    lang = lang or _lang
    merged = {**table(DEFAULT), **table(lang)}
    return {k: v for k, v in merged.items() if k.startswith(prefixes)}


def localized(value, lang: str | None = None) -> str:
    """遊戲設定檔裡可翻譯的欄位：字串，或 {"zh-Hant": …, "en": …, "ja": …}。"""
    if isinstance(value, dict):
        lang = lang or _lang
        return value.get(lang) or value.get("en") or value.get(DEFAULT) or next(iter(value.values()))
    return value


def name_field(lang: str | None = None) -> str:
    return NAME_FIELD[lang or _lang]
