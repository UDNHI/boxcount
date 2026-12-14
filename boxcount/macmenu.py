"""Mac App 的選單列（螢幕最上面那排）與 Dock 圖示上的進度。

pywebview 內建的選單不能設快捷鍵、換語言時也不會重建，所以整條選單列用 AppKit 自己建：
介面語言改了、卡帶增減、辨識跑完（報表出現）時重建一次。
選單項目的動作在背景執行緒跑（pywebview 的視窗操作會等主執行緒，直接在選單回呼裡呼叫會卡住）。
"""
from __future__ import annotations

import os
import re
import subprocess
import threading
import urllib.parse

import AppKit
import Foundation
from PyObjCTools import AppHelper

from . import __version__
from .i18n import t

APP = "boxcount"
CMD = AppKit.NSEventModifierFlagCommand
SHIFT = AppKit.NSEventModifierFlagShift
OPT = AppKit.NSEventModifierFlagOption
CTRL = AppKit.NSEventModifierFlagControl

_actions: dict[str, object] = {}


class BoxcountMenuTarget(Foundation.NSObject):
    def act_(self, sender):
        fn = _actions.get(sender.representedObject())
        if fn is not None:
            threading.Thread(target=fn, daemon=True).start()


_target = BoxcountMenuTarget.alloc().init()


def _menu(title: str) -> AppKit.NSMenu:
    return AppKit.NSMenu.alloc().initWithTitle_(title)


def _add(menu, title, action=None, key="", mods=CMD, fn=None):
    """action：系統的選擇器（例如 'copy:'）；fn：自己的動作（在背景執行緒跑）。兩個都沒有＝灰掉。"""
    it = AppKit.NSMenuItem.alloc().initWithTitle_action_keyEquivalent_(title, "act:" if fn else action, key)
    if key:
        it.setKeyEquivalentModifierMask_(mods)
    if fn is not None:
        rid = str(len(_actions))
        _actions[rid] = fn
        it.setTarget_(_target)
        it.setRepresentedObject_(rid)
    menu.addItem_(it)
    return it


def _sep(menu):
    menu.addItem_(AppKit.NSMenuItem.separatorItem())


def _top(main, menu):
    it = AppKit.NSMenuItem.alloc().init()
    it.setTitle_(menu.title())
    it.setSubmenu_(menu)
    main.addItem_(it)


class MenuBar:
    def __init__(self, app, window, base_url: str):
        self.app, self.window = app, window
        self.base = base_url if base_url.endswith("/") else base_url + "/"

    # ── 動作（背景執行緒）─────────────────────────────
    def go(self, path: str):
        self.window.load_url(self.base + path)

    def save_url(self, sid: str, sub: str = "") -> str:
        return "#/s/" + urllib.parse.quote(sid, safe="") + sub

    def add_photos(self):
        """目前畫面所在的卡帶（卡帶頁、報表或確認頁都算）→ 打開選照片的視窗。"""
        cur = self.window.get_current_url() or ""
        u = urllib.parse.urlsplit(cur)
        m = re.match(r"/s/([^/]+)", u.fragment) or re.match(r"/s/([^/]+)", u.path)
        if not m:
            self.window.evaluate_js(f"alert({_js(t('menu.pick_save_first'))})")
            return
        self.go(self.save_url(urllib.parse.unquote(m.group(1)), "/add"))

    def open_log(self):
        log = os.path.join(self.app.ws.root, "boxcount.log")
        subprocess.Popen(["open", "-R", log] if os.path.exists(log) else ["open", self.app.ws.root])

    def open_folder(self):
        subprocess.Popen(["open", self.app.ws.root])

    def about(self):
        AppHelper.callAfter(_about)

    # ── 選單列 ───────────────────────────────────────
    def rebuild(self):
        AppHelper.callAfter(self._build)

    def _build(self):
        _actions.clear()
        nsapp = AppKit.NSApplication.sharedApplication()
        main = _menu("")

        m = _menu(APP)
        _add(m, t("menu.about", app=APP), fn=self.about)
        _sep(m)
        services = _menu(t("menu.services"))
        _add(m, t("menu.services")).setSubmenu_(services)
        nsapp.setServicesMenu_(services)
        _sep(m)
        _add(m, t("menu.hide", app=APP), "hide:", "h")
        _add(m, t("menu.hide_others"), "hideOtherApplications:", "h", CMD | OPT)
        _add(m, t("menu.show_all"), "unhideAllApplications:")
        _sep(m)
        _add(m, t("menu.quit", app=APP), "terminate:", "q")
        _top(main, m)

        m = _menu(t("menu.file"))
        _add(m, t("menu.new"), key="n", fn=lambda: self.go("#/new"))
        _add(m, t("menu.photos"), key="o", fn=self.add_photos)
        _sep(m)
        _add(m, t("menu.folder"), key="o", mods=CMD | SHIFT, fn=self.open_folder)
        _sep(m)
        _add(m, t("menu.close"), "performClose:", "w")
        _top(main, m)

        m = _menu(t("menu.edit"))
        _add(m, t("menu.undo"), "undo:", "z")
        _add(m, t("menu.redo"), "redo:", "z", CMD | SHIFT)
        _sep(m)
        _add(m, t("menu.cut"), "cut:", "x")
        _add(m, t("menu.copy"), "copy:", "c")
        _add(m, t("menu.paste"), "paste:", "v")
        _add(m, t("menu.select_all"), "selectAll:", "a")
        _top(main, m)

        m = _menu(t("menu.go"))
        _add(m, t("menu.home"), key="h", mods=CMD | SHIFT, fn=lambda: self.go("#/"))
        saves = self.app.ws.list_saves()
        if saves:
            _sep(m)
        for i, s in enumerate(saves):
            sid = os.path.basename(s.dir)
            has = os.path.exists(os.path.join(s.out, "cells.csv"))
            sub = _menu(s.name)
            _add(sub, t("menu.save_page"), key=str(i + 1) if i < 9 else "",
                 fn=lambda sid=sid: self.go(self.save_url(sid)))
            _add(sub, t("menu.report"), fn=(lambda sid=sid: self.go(f"s/{urllib.parse.quote(sid, safe='')}/report"))
                 if has else None)
            _add(sub, t("menu.review"), fn=(lambda sid=sid: self.go(f"s/{urllib.parse.quote(sid, safe='')}/review"))
                 if has else None)
            _add(m, s.name).setSubmenu_(sub)
        _top(main, m)

        m = _menu(t("menu.window"))
        _add(m, t("menu.minimize"), "performMiniaturize:", "m")
        _add(m, t("menu.zoom"), "performZoom:")
        _sep(m)
        _add(m, t("menu.fullscreen"), "toggleFullScreen:", "f", CMD | CTRL)
        _top(main, m)
        nsapp.setWindowsMenu_(m)

        m = _menu(t("menu.help"))
        _add(m, t("menu.help_item", app=APP), key="?", fn=lambda: self.go("#/help"))
        _sep(m)
        _add(m, t("menu.log"), fn=self.open_log)
        _top(main, m)
        nsapp.setHelpMenu_(m)

        nsapp.setMainMenu_(main)


def _js(s: str) -> str:
    import json
    return json.dumps(s, ensure_ascii=False)


def _about():
    """系統的「關於」視窗，附上授權與資料來源（跟著介面語言）。"""
    style = AppKit.NSMutableParagraphStyle.alloc().init()
    style.setAlignment_(AppKit.NSTextAlignmentCenter)
    credits = Foundation.NSAttributedString.alloc().initWithString_attributes_(
        t("about.credits"), {AppKit.NSFontAttributeName: AppKit.NSFont.systemFontOfSize_(11),
                             AppKit.NSParagraphStyleAttributeName: style,
                             AppKit.NSForegroundColorAttributeName: AppKit.NSColor.labelColor()})
    nsapp = AppKit.NSApplication.sharedApplication()
    nsapp.activateIgnoringOtherApps_(True)
    nsapp.orderFrontStandardAboutPanelWithOptions_({
        "ApplicationName": APP, "ApplicationVersion": __version__, "Version": "", "Credits": credits})


# ── Dock 圖示 ──────────────────────────────────────
def set_badge(text: str) -> None:
    AppHelper.callAfter(lambda: AppKit.NSApplication.sharedApplication().dockTile().setBadgeLabel_(text or None))


def notify_done() -> None:
    """跑完時 App 不在最前面：Dock 圖示跳一下。"""
    def f():
        nsapp = AppKit.NSApplication.sharedApplication()
        if not nsapp.isActive():
            nsapp.requestUserAttention_(AppKit.NSInformationalRequest)
    AppHelper.callAfter(f)
