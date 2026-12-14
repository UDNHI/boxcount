"""打包成 App 時的入口：雙擊開啟。

開本機服務，介面直接顯示在 App 自己的視窗裡（pywebview：Mac 用系統的 WebKit、Windows 用 Edge WebView2），
不另外開瀏覽器。關掉視窗就結束。選照片、選圖示資料夾用系統的開檔視窗，伺服器直接從原處複製。

工作區：環境變數 BOXCOUNT_WORKSPACE，沒有就用 文件/boxcount（舊版的 ~/boxcount 已有資料時沿用）。
App 沒有終端機視窗，訊息寫到工作區的 boxcount.log（使用者回報問題時可以附上）。
"""
from __future__ import annotations

import os
import subprocess
import sys
import threading
import time
import traceback
import webbrowser

from . import __version__
from .app import default_workspace, ensure_workspace, find_running, make_server
from .run import PHOTO_EXT
from .workspace import Workspace
from .i18n import t

LOG_NAME = "boxcount.log"
LOG_MAX = 2 * 1024 * 1024


def _workspace() -> Workspace:
    return Workspace.at(os.environ.get("BOXCOUNT_WORKSPACE") or default_workspace())


def _redirect_output(ws: Workspace) -> None:
    """App 沒有終端機：print 改寫到 boxcount.log（太大就重新開始）。"""
    os.makedirs(ws.root, exist_ok=True)
    path = os.path.join(ws.root, LOG_NAME)
    if os.path.exists(path) and os.path.getsize(path) > LOG_MAX:
        os.replace(path, path + ".old")
    f = open(path, "a", encoding="utf-8", buffering=1)
    f.write(f"\n=== boxcount {__version__} 啟動 {time.strftime('%Y-%m-%d %H:%M:%S')} ===\n")
    sys.stdout = sys.stderr = f


def open_folder(path: str) -> None:
    if sys.platform == "darwin":
        subprocess.Popen(["open", path])
    elif sys.platform == "win32":
        os.startfile(path)   # noqa: S606
    else:
        subprocess.Popen(["xdg-open", path])


class NativeApi:
    """網頁裡用 window.pywebview.api.<名稱>() 呼叫：系統的開檔視窗。"""

    def __init__(self):
        self.window = None

    def pick_folder(self):
        import webview
        r = self.window.create_file_dialog(webview.FileDialog.FOLDER)
        return r[0] if r else None

    def pick_photos(self):
        import webview
        exts = ";".join(f"*{e};*{e.upper()}" for e in PHOTO_EXT)
        r = self.window.create_file_dialog(webview.FileDialog.OPEN, allow_multiple=True,
                                           file_types=(f"{t('app.photo_filter')} ({exts})",))
        return list(r) if r else []


def _watch_jobs(app, window, bar) -> None:
    """辨識進度顯示在視窗標題與 Dock 圖示（Mac）；跑完清掉、Dock 圖示跳一下、選單的「看報表」打開。"""
    mac = bar is not None
    if mac:
        from .macmenu import notify_done, set_badge
    last, was_running = None, False
    while True:
        j = app.job
        running = bool(j and j.state == "running")
        if running:
            if j.phase == "calibrate":
                cur = ("…", t("app.title_calibrating"))
            else:
                cur = (f"{j.done}/{j.total}", t("app.title_progress", done=j.done, total=j.total))
            if cur != last:
                if mac:
                    set_badge(cur[0])
                window.set_title(f"boxcount — {cur[1]}")
                last = cur
        elif was_running:
            if mac:
                set_badge("")
                notify_done()
                bar.rebuild()
            window.set_title("boxcount")
            last = None
        was_running = running
        time.sleep(0.5)


def _browser_fallback(url: str, httpd) -> None:
    """沒有 pywebview（從原始碼執行又沒裝）：改用瀏覽器，Ctrl+C 結束。"""
    print(f"沒有 pywebview，改用瀏覽器：{url}")
    webbrowser.open(url)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass


def main() -> None:
    ws = _workspace()
    if getattr(sys, "frozen", False) or sys.stdout is None:
        _redirect_output(ws)
    ensure_workspace(ws)

    app = httpd = None
    url = find_running(ws)
    if url:
        print(f"已經在執行：{url}")
    else:
        app, httpd, url = make_server(ws)
        app.native = True        # 允許「從本機路徑複製照片／圖示」（系統開檔視窗選的）
        print(f"工作區：{ws.root}　網址：{url}")

    try:
        import webview
    except ImportError:
        if httpd is None:
            webbrowser.open(url)
        else:
            _browser_fallback(url, httpd)
        return

    if httpd is not None:
        threading.Thread(target=httpd.serve_forever, daemon=True).start()

    webview.settings["OPEN_EXTERNAL_LINKS_IN_BROWSER"] = False   # 「看報表」也開在 App 裡
    api = NativeApi()
    window = webview.create_window("boxcount", url, js_api=api, width=1100, height=820,
                                   min_size=(760, 560), text_select=True)
    api.window = window

    def on_closing():
        # 在關窗前同步呼叫：辨識跑到一半才跳「確定要結束嗎？」（文字見下面 localization）
        window.confirm_close = bool(app and app.job and app.job.state == "running")
    window.events.closing += on_closing
    window.events.loaded += lambda: print(f"視窗載入：{window.get_current_url()}")

    bar = None
    if sys.platform == "darwin" and app is not None:
        try:
            from .macmenu import MenuBar
            bar = MenuBar(app, window, url)
            app.on_change = bar.rebuild
        except Exception:   # noqa: BLE001  沒有選單列也能用
            traceback.print_exc()

    def on_start():
        if bar is not None:
            bar.rebuild()          # 換掉 pywebview 預設的選單列
        if app is not None:
            threading.Thread(target=_watch_jobs, args=(app, window, bar), daemon=True).start()

    try:
        # 結束確認的文字：用啟動時的介面語言（pywebview 只在啟動時讀一次）
        webview.start(on_start, localization={"global.quitConfirmation": t("app.quit_confirm"),
                                    "global.quit": t("app.quit"), "global.cancel": t("ui.cancel")})
    finally:
        if httpd is not None:
            httpd.shutdown()
        print("結束")


def run() -> None:
    try:
        main()
    except Exception:   # noqa: BLE001
        traceback.print_exc()
        raise


if __name__ == "__main__":
    run()
