"""瀏覽器介面：boxcount（不加參數）或 boxcount app。

只在本機 127.0.0.1 開服務。所有操作（準備圖示、新增卡帶、上傳照片、校正＋辨識、逐格確認、報表）
都在網頁上完成；資料照樣存在工作區資料夾裡，指令列工具也能讀。

會改資料的請求（POST/PUT）都要帶 X-Boxcount 標頭：瀏覽器不允許其他網站自行加這個標頭，
可避免別的網頁偷偷對本機服務送出請求。
"""
from __future__ import annotations

import argparse
import contextlib
import csv
import io
import json
import os
import re
import shutil
import sys
import threading
import time
import traceback
import urllib.parse
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from . import __version__, i18n, review
from .i18n import t
from .refs import load_refs
from .run import PHOTO_EXT, list_photos, load_photo_status
from .workspace import Save, SetupError, Workspace, list_games, load_profile

STATIC = os.path.join(os.path.dirname(os.path.abspath(__file__)), "static")


def default_workspace() -> str:
    """預設工作區：文件/boxcount。
    早期版本用 ~/boxcount：那裡已經有資料、文件裡還沒有 boxcount 時，繼續用舊的（不會讓資料「不見」）。"""
    home = os.path.expanduser("~")
    new, old = os.path.join(home, "Documents", "boxcount"), os.path.join(home, "boxcount")
    if not os.path.exists(new) and os.path.isfile(os.path.join(old, "boxcount.toml")):
        return old
    return new

ICON_UPLOAD = os.path.join("icons", ".upload")
ICON_DEST = os.path.join("icons", "gen5")
PREVIEW_W = 1600
NAME_RE = re.compile(r"^[^/\\:*?\"<>|\x00-\x1f]{1,60}$")
ICON_FILE_RE = re.compile(r"^(\d+(-[a-z0-9-]+)?|egg(-[a-z0-9-]+)?)\.png$")


# ── 背景工作（一次只跑一個） ─────────────────────────────────────────────

# 介面上可以點的外部網址（App 視窗裡會交給系統瀏覽器開）
LINKS = {"https://veekun.com/dex/downloads"}

class Job:
    def __init__(self, kind: str, save_id: str | None, total: int = 0):
        self.kind, self.save_id, self.total = kind, save_id, total
        self.state, self.lines, self.done, self.error = "running", [], 0, None
        self.phase = None        # "calibrate"／"recognize"：畫面顯示哪一種進度
        self.started = time.time()

    def tick(self):
        self.done += 1

    def to_dict(self):
        return {"kind": self.kind, "save": self.save_id, "state": self.state, "phase": self.phase,
                "lines": self.lines[-12:],
                "done": self.done, "total": self.total, "error": self.error,
                "elapsed": round(time.time() - self.started)}


class _Tee(io.TextIOBase):
    """把背景工作的 print 收進 Job（同時照樣印到終端機）。"""

    def __init__(self, job: Job, real):
        self.job, self.real, self.buf = job, real, ""

    def write(self, s):
        self.real.write(s)
        self.buf += s
        while "\n" in self.buf:
            line, self.buf = self.buf.split("\n", 1)
            if line.strip():
                self.job.lines.append(line.strip())
        return len(s)

    def flush(self):
        self.real.flush()


class App:
    def __init__(self, ws: Workspace):
        self.ws = ws
        self.job: Job | None = None
        self.lock = threading.Lock()
        self._refs_cache: dict = {}
        self.native = False      # App 視窗（launcher）裡執行：可以從本機路徑複製檔案
        lang = self.ws.config.get("ui", {}).get("lang")
        i18n.set_lang(lang if lang in i18n.LANGS else i18n.detect())
        self.on_change = None    # App 視窗：卡帶、語言改變時重建選單列（launcher 設定）

    def changed(self) -> None:
        if self.on_change:
            try:
                self.on_change()
            except Exception as e:   # noqa: BLE001  選單出錯不影響操作
                print(f"menu: {e}")

    def set_language(self, lang: str) -> None:
        if lang not in i18n.LANGS:
            raise SetupError(t("app.bad_lang"))
        self.ws.set_config("ui", "lang", lang)
        i18n.set_lang(lang)
        self.changed()

    # ── 狀態 ──
    def setup_state(self) -> dict:
        icons_ok, icons_msg, icons_error = False, t("app.no_icons"), False
        try:
            d = self.ws.icon_dir("gen5")
            refs = self.refs(d)
            icons_ok, icons_msg = True, t("app.icons_count", n=len(refs), dir=d)
        except SetupError as e:
            if self.ws.config.get("icons", {}).get("gen5"):
                icons_msg, icons_error = str(e), True
        return {"icons": icons_ok, "icons_msg": icons_msg, "icons_error": icons_error}

    def refs(self, icon_dir: str):
        key = (icon_dir, os.path.getmtime(icon_dir))
        if key not in self._refs_cache:
            self._refs_cache = {key: load_refs(icon_dir, 649)}
        return self._refs_cache[key]

    def save(self, sid: str) -> Save:
        if not NAME_RE.match(sid) or sid in (".", ".."):
            raise SetupError(t("app.bad_save_name"))
        d = os.path.join(self.ws.saves_dir, sid)
        return Save.open(d)

    def save_summary(self, s: Save) -> dict:
        sid = os.path.basename(s.dir)
        photos = [os.path.basename(p) for p in list_photos(s.photos)] if os.path.isdir(s.photos) else []
        summ = None
        p = os.path.join(s.out, "summary.json")
        if os.path.exists(p) and os.path.exists(os.path.join(s.out, "cells.csv")):
            with open(p, encoding="utf-8") as f:
                summ = json.load(f)
        cells_t = os.path.getmtime(os.path.join(s.out, "cells.csv")) if os.path.exists(os.path.join(s.out, "cells.csv")) else 0
        newest_photo = max((os.path.getmtime(os.path.join(s.photos, n)) for n in photos), default=0)
        done_photos = set()
        if cells_t:
            with open(os.path.join(s.out, "cells.csv"), encoding="utf-8") as f:
                done_photos = {r["photo"] for r in csv.DictReader(f)}
        status = load_photo_status(s) if cells_t else {}
        manual = self.manual_corners(s)
        return {"id": sid, "name": s.name, "game": s.game, "game_name": s.game_name, "region": s.region_name,
                "status": {n: {"ok": v.get("ok", True), "manual": n in manual}
                           for n, v in status.items() if n in done_photos},
                "calibrated": s.calibrated, "photos": photos, "summary": summ,
                "stale": bool(photos) and (set(photos) != done_photos or newest_photo > cells_t),
                "thumbs": {n: self._debug_urls(s, sid, n) for n in photos if n in done_photos},
                "box_names": {n: v for n, v in s.box_names().items() if n in photos}}

    @staticmethod
    def _debug_urls(s: Save, sid: str, name: str) -> dict:
        """縮圖與放大圖（帶格子框）；舊版辨識結果沒有就用原生畫面。網址帶修改時間，重跑後瀏覽器才會換圖。"""
        stem = os.path.splitext(name)[0]
        base = f"/s/{urllib.parse.quote(sid)}/file/out/debug/"
        d = os.path.join(s.out, "debug")

        def url(*cands):
            for c in cands:
                p = os.path.join(d, c)
                if os.path.exists(p):
                    return f"{base}{urllib.parse.quote(c)}?t={int(os.path.getmtime(p))}"
            return None
        return {"small": url(f"{stem}_thumb.jpg", f"{stem}_native.png"),
                "big": url(f"{stem}_grid.jpg", f"{stem}_native.png")}

    def accuracy(self, s: Save) -> dict | None:
        from .evaluate import evaluate
        if not (os.path.exists(s.labels) and os.path.exists(os.path.join(s.out, "cells.csv"))):
            return None
        with open(s.labels, encoding="utf-8") as f:
            truth = {(r["photo"], int(r["row"]), int(r["col"])): r["label"]
                     for r in csv.DictReader(f) if r["status"] == "confirmed"}
        if not truth:
            return None
        with contextlib.redirect_stdout(io.StringIO()):
            ok, tot = evaluate(os.path.join(s.out, "cells.csv"), truth, s.icon_dir)
        return {"ok": ok, "total": tot}

    # ── 工作 ──
    def start(self, kind: str, save_id: str | None, fn, total: int = 0) -> Job:
        with self.lock:
            if self.job and self.job.state == "running":
                raise SetupError(t("app.busy"))
            job = self.job = Job(kind, save_id, total)

        def runner():
            real = sys.stdout
            sys.stdout = _Tee(job, real)
            try:
                fn(job)
                job.state = "done"
            except SetupError as e:
                job.state, job.error = "error", str(e)
            except Exception as e:   # noqa: BLE001
                traceback.print_exc(file=real)
                job.state, job.error = "error", t("app.internal_error", e=e)
            finally:
                sys.stdout = real
        threading.Thread(target=runner, daemon=True).start()
        return job

    def process(self, s: Save, recalibrate: bool = False) -> Job:
        from .calibrate import calibrate
        from .run import run
        from .summarize import summarize
        n = len(list_photos(s.photos))
        if n == 0:
            raise SetupError(t("app.no_photos"))
        need_cal = recalibrate or not s.calibrated

        def fn(job: Job):
            if need_cal:
                job.phase = "calibrate"
                print(t("app.calibrating", game=s.game_name))
                calibrate(s)
            job.phase = "recognize"
            print(t("app.recognizing"))
            run(s, on_photo=job.tick)
            summarize(s)
        return self.start("process", os.path.basename(s.dir), fn, total=n)

    # ── 手動對位 ──
    @staticmethod
    def manual_corners(s: Save) -> dict:
        if not os.path.exists(s.corners):
            return {}
        with open(s.corners, encoding="utf-8") as f:
            return json.load(f)

    def photo_path(self, s: Save, name: str) -> str:
        name = os.path.basename(name)
        p = os.path.join(s.photos, name)
        if not name.lower().endswith(PHOTO_EXT) or not os.path.isfile(p):
            raise SetupError(t("app.photo_not_found", name=name))
        return p

    def preview(self, s: Save, name: str) -> str:
        """給拖四角用的縮小版原照片（寬 PREVIEW_W），快取在 out/preview/。座標比例 = 原寬 / PREVIEW_W。"""
        import cv2
        from .run import load_image
        p = self.photo_path(s, name)
        d = os.path.join(s.out, "preview")
        os.makedirs(d, exist_ok=True)
        jpg = os.path.join(d, os.path.splitext(name)[0] + ".jpg")
        if not os.path.exists(jpg) or os.path.getmtime(jpg) < os.path.getmtime(p):
            img = load_image(p, s.out)
            if img is None:
                raise SetupError(t("app.cannot_read", name=name))
            f = min(1.0, PREVIEW_W / img.shape[1])
            small = cv2.resize(img, None, fx=f, fy=f, interpolation=cv2.INTER_AREA)
            cv2.imwrite(jpg, small, [cv2.IMWRITE_JPEG_QUALITY, 88])
            meta = {"w": img.shape[1], "h": img.shape[0]}
            with open(jpg + ".json", "w") as fh:
                json.dump(meta, fh)
        return jpg

    def photo_info(self, s: Save, name: str) -> dict:
        jpg = self.preview(s, name)
        with open(jpg + ".json") as fh:
            size = json.load(fh)
        st = load_photo_status(s).get(name, {})
        manual = self.manual_corners(s).get(name)
        return {"name": name, "w": size["w"], "h": size["h"], "manual": manual is not None,
                "corners": manual or st.get("corners"), "ok": st.get("ok"), "src": st.get("src"),
                "cc": st.get("cc"), "calibrated": s.calibrated}

    def set_corners(self, s: Save, name: str, corners) -> Job | None:
        self.photo_path(s, name)
        if self.job and self.job.state == "running":
            raise SetupError(t("app.busy"))
        cur = self.manual_corners(s)
        if corners is None:
            cur.pop(name, None)
        else:
            info = self.photo_info(s, name)
            W, H = info["w"], info["h"]
            try:
                pts = [[float(x), float(y)] for x, y in corners]
            except (TypeError, ValueError):
                raise SetupError(t("app.corners_format"))
            if len(pts) != 4 or not all(-0.1 * W <= x <= 1.1 * W and -0.1 * H <= y <= 1.1 * H for x, y in pts):
                raise SetupError(t("app.corners_range"))
            import cv2
            import numpy as np
            if not cv2.isContourConvex(np.float32(pts).reshape(-1, 1, 2)) or \
                    cv2.contourArea(np.float32(pts)) < 0.02 * W * H:
                raise SetupError(t("app.corners_shape"))
            cur[name] = [[round(x, 1), round(y, 1)] for x, y in pts]
        if cur:
            with open(s.corners, "w", encoding="utf-8") as f:
                json.dump(cur, f, ensure_ascii=False, indent=1)
        elif os.path.exists(s.corners):
            os.remove(s.corners)
        if not (s.calibrated and os.path.exists(os.path.join(s.out, "cells.csv"))):
            return None        # 還沒辨識過：等使用者按「開始辨識」
        from .run import run
        from .summarize import summarize

        def fn(job: Job):
            job.phase = "recognize"
            print(t("app.recognizing"))
            run(s, only=[name], on_photo=job.tick)
            summarize(s)
        return self.start("process", os.path.basename(s.dir), fn, total=1)

    @staticmethod
    def _find_icon_set(top: str) -> tuple[int, str] | None:
        """找出第五世代圖示那一層（1.png～649.png、32×32）。回傳 (種數, 資料夾)。"""
        from PIL import Image
        best, seen = None, 0
        for root, dirs, files in os.walk(top):
            dirs[:] = [d for d in dirs if not d.startswith(".")]
            seen += 1
            if seen > 5000:          # 選到太大的資料夾（例如整個家目錄）就別找了
                break
            nums = {int(f[:-4]) for f in files if re.fullmatch(r"\d+\.png", f) and 1 <= int(f[:-4]) <= 649}
            if len(nums) < 580:
                continue
            with Image.open(os.path.join(root, f"{min(nums)}.png")) as im:
                if im.size != (32, 32):
                    continue
            if best is None or len(nums) > best[0]:
                best = (len(nums), root)
        return best

    def _install_icons(self, src: str, move: bool) -> dict:
        dest = self.ws.path(ICON_DEST)
        if os.path.exists(dest):
            shutil.rmtree(dest)
        if move:
            shutil.move(src, dest)
        else:
            shutil.copytree(src, dest, ignore=lambda d, names: [
                n for n in names if not os.path.isdir(os.path.join(d, n)) and not ICON_FILE_RE.match(n.lower())])
        self.ws.set_config("icons", "gen5", ICON_DEST.replace(os.sep, "/"))
        return {"count": len(self.refs(dest))}

    def finish_icons(self) -> dict:
        """網頁上傳的圖示資料夾：找出第五世代那一層，搬到 icons/gen5。"""
        up = self.ws.path(ICON_UPLOAD)
        best = self._find_icon_set(up)
        if best is None:
            raise SetupError(t("app.no_icon_set"))
        r = self._install_icons(best[1], move=True)
        shutil.rmtree(up, ignore_errors=True)
        return {**r, "species": best[0]}

    def icons_from_path(self, path: str) -> dict:
        """App 用系統開檔視窗選的資料夾：直接從原處複製（原資料夾不動）。"""
        if not path or not os.path.isdir(path):
            raise SetupError(t("app.no_folder"))
        best = self._find_icon_set(path)
        if best is None:
            raise SetupError(t("app.no_icon_set"))
        return {**self._install_icons(best[1], move=False), "species": best[0]}

    def photos_from_paths(self, s: Save, paths: list) -> dict:
        os.makedirs(s.photos, exist_ok=True)
        added, skipped = [], []
        for p in paths if isinstance(paths, list) else []:
            name = os.path.basename(str(p))
            if not name.lower().endswith(PHOTO_EXT) or not NAME_RE.match(name) or not os.path.isfile(p):
                skipped.append(name)
                continue
            shutil.copy2(p, os.path.join(s.photos, name))
            added.append(name)
        return {"added": added, "skipped": skipped}

    def rename_box(self, s: Save, photo: str, name) -> dict:
        """幫照片取遊戲裡的箱子名稱（空字串＝拿掉名稱）。報表、CSV 馬上跟著更新（不用重新辨識）。"""
        photo = os.path.basename(self.photo_path(s, photo))
        name = "".join(ch for ch in " ".join(str(name or "").split()) if ch.isprintable())   # 換行、Tab 變空白
        if len(name) > 40:
            raise SetupError(t("app.box_name_long"))
        with self.lock:      # 拿著鎖：重產報表時不會剛好開始新的辨識
            s.set_box_name(photo, name)
            # 有工作在跑時不動輸出（會吃掉它的訊息）：打開報表時發現名稱比報表新會再重產
            if not (self.job and self.job.state == "running"):
                if os.path.exists(os.path.join(s.out, "cells.csv")):
                    from .summarize import summarize
                    with contextlib.redirect_stdout(io.StringIO()):
                        summarize(s)
        return {"name": name}

    def remove_photo(self, s: Save, name: str) -> dict:
        """移除一張照片：照片移到垃圾桶（可以放回），這張的辨識結果、快取、手動對位、確認過的答案一起刪掉，
        其他照片的結果不動、不用重跑，報表直接更新。"""
        p = self.photo_path(s, name)
        name = os.path.basename(p)
        if self.job and self.job.state == "running":
            raise SetupError(t("app.busy"))
        # 照片資料夾若是連到別處（例如指到使用者原本的照片），移走就會動到原始照片：不做
        if os.path.islink(s.photos) or os.path.islink(p) or \
                not os.path.realpath(p).startswith(os.path.realpath(s.dir) + os.sep):
            raise SetupError(t("app.linked_photos"))
        where = _trash(p, os.path.join(s.dir, "removed"))

        stem = os.path.splitext(name)[0]
        files = [os.path.join(s.out, "debug", stem + suf)
                 for suf in ("_corners.jpg", "_grid.jpg", "_grid.png", "_native.png", "_thumb.jpg")]
        files += [os.path.join(s.out, "jpg", stem + ".jpg"),
                  os.path.join(s.out, "preview", stem + ".jpg"), os.path.join(s.out, "preview", stem + ".jpg.json")]
        cdir = os.path.join(s.out, "cells")
        if os.path.isdir(cdir):
            cell_re = re.compile(re.escape(stem) + r"_r\d+c\d+\.png$")
            files += [os.path.join(cdir, f) for f in os.listdir(cdir) if cell_re.match(f)]
        for f in files:
            if os.path.isfile(f):
                os.remove(f)

        def drop_rows(path):
            if not os.path.exists(path):
                return None
            with open(path, newline="", encoding="utf-8") as f:
                rd = csv.DictReader(f)
                fields, rows = rd.fieldnames, list(rd)
            keep = [r for r in rows if r.get("photo") != name]
            if len(keep) != len(rows):
                with open(path, "w", newline="", encoding="utf-8") as f:
                    w = csv.DictWriter(f, fieldnames=fields)
                    w.writeheader()
                    w.writerows(keep)
            return keep

        drop_rows(s.labels)
        s.set_box_name(name, "")
        cur = self.manual_corners(s)
        if cur.pop(name, None) is not None:
            if cur:
                with open(s.corners, "w", encoding="utf-8") as f:
                    json.dump(cur, f, ensure_ascii=False, indent=1)
            else:
                os.remove(s.corners)
        pj = os.path.join(s.out, "photos.json")
        if os.path.exists(pj):
            with open(pj, encoding="utf-8") as f:
                st = json.load(f)
            if st.pop(name, None) is not None:
                with open(pj, "w", encoding="utf-8") as f:
                    json.dump(st, f, ensure_ascii=False, indent=1)
        left = drop_rows(os.path.join(s.out, "cells.csv"))
        if left:
            from .summarize import summarize
            with contextlib.redirect_stdout(io.StringIO()):
                summarize(s)
        elif left is not None:
            # 最後一張也移掉了：清掉整份結果，卡帶回到「還沒有照片」
            for f in os.listdir(s.out):
                if f.endswith((".csv", ".json", ".html")):
                    os.remove(os.path.join(s.out, f))
        self.changed()       # 全部移掉時報表沒了：選單的「看報表」要灰掉
        return {"removed": name, "trash": where == "trash"}


def _trash(path: str, fallback_dir: str) -> str:
    """移到系統的垃圾桶（使用者可以從垃圾桶放回）。不行的話（非 Mac、或系統不給）移到 fallback_dir。"""
    if sys.platform == "darwin":
        try:
            from Foundation import NSFileManager, NSURL
            ok, _, _ = NSFileManager.defaultManager().trashItemAtURL_resultingItemURL_error_(
                NSURL.fileURLWithPath_(path), None, None)
            if ok:
                return "trash"
        except Exception:   # noqa: BLE001  沒有 pyobjc（從原始碼裝、沒裝 app 套件）
            pass
    os.makedirs(fallback_dir, exist_ok=True)
    base, ext = os.path.splitext(os.path.basename(path))
    dst, i = os.path.join(fallback_dir, base + ext), 1
    while os.path.exists(dst):
        dst, i = os.path.join(fallback_dir, f"{base} ({i}){ext}"), i + 1
    shutil.move(path, dst)
    return "folder"


# ── HTTP ─────────────────────────────────────────────────────────────

def make_handler(app: App):
    class H(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, *a):
            pass

        def _send(self, code, body: bytes, ctype="application/json; charset=utf-8", extra=None):
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            for k, v in (extra or {}).items():
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(body)

        def _json(self, obj, code=200):
            self._send(code, json.dumps(obj, ensure_ascii=False).encode())

        def _file(self, path, ctype=None):
            if not os.path.isfile(path):
                return self._send(404, b"not found", "text/plain")
            ext = os.path.splitext(path)[1].lower()
            ctype = ctype or {".png": "image/png", ".jpg": "image/jpeg", ".html": "text/html; charset=utf-8",
                              ".css": "text/css", ".js": "text/javascript"}.get(ext, "application/octet-stream")
            with open(path, "rb") as f:
                self._send(200, f.read(), ctype)

        def _body(self) -> bytes:
            """一定要把請求內容讀完再回應：連線會被重複使用，沒讀完的內容會打亂下一個請求。"""
            if not hasattr(self, "_raw"):
                n = int(self.headers.get("Content-Length", 0))
                if n > 50 * 1024 * 1024:
                    self.close_connection = True
                    raise SetupError(t("app.too_big"))
                self._raw = self.rfile.read(n)
            return self._raw

        def _parts(self):
            u = urllib.parse.urlsplit(self.path)
            return [urllib.parse.unquote(p) for p in u.path.split("/") if p]

        def _guard(self) -> bool:
            self.__dict__.pop("_raw", None)      # 同一條連線的 handler 會重複使用
            self._body()
            if self.headers.get("X-Boxcount") != "1":
                self._json({"error": "forbidden"}, 403)
                return False
            return True

        def _safe_join(self, base, rel_parts):
            if any(x in ("..", ".", "") for x in rel_parts):
                raise SetupError(t("app.bad_path"))
            p = os.path.realpath(os.path.join(base, *rel_parts))
            if not p.startswith(os.path.realpath(base) + os.sep):
                raise SetupError(t("app.bad_path"))
            return p

        def handle_errors(fn):
            def w(self):
                try:
                    fn(self)
                except SetupError as e:
                    self._json({"error": str(e)}, 400)
                except Exception as e:   # noqa: BLE001
                    traceback.print_exc()
                    self._json({"error": t("app.internal_error", e=e)}, 500)
            return w

        @handle_errors
        def do_GET(self):
            p = self._parts()
            if not p or p == ["index.html"]:
                return self._file(os.path.join(STATIC, "app.html"))
            if p[0] == "static" and len(p) == 2:
                return self._file(os.path.join(STATIC, os.path.basename(p[1])))
            if p == ["api", "state"]:
                return self._json({
                    "version": __version__, "workspace": app.ws.root, "setup": app.setup_state(),
                    "lang": i18n.get_lang(), "langs": i18n.LANGS,
                    "games": [{"id": g, "name": i18n.localized(load_profile(g)["name"]),
                               "calibrated": os.path.exists(os.path.join(app.ws.calib_dir(g), "grid.json"))}
                              for g in list_games()],
                    "saves": [app.save_summary(s) for s in app.ws.list_saves()],
                    "job": app.job.to_dict() if app.job else None, "native": app.native})
            if p == ["api", "i18n"]:
                return self._json({"lang": i18n.get_lang(), "langs": i18n.LANGS,
                                   "t": i18n.strings(("ui.", "home.", "setup.", "job.", "save.", "rm.", "lb.", "ed.", "help."))})
            if p == ["api", "job"]:
                return self._json(app.job.to_dict() if app.job else None)
            if p[0] == "api" and len(p) == 5 and p[1] == "saves" and p[3] == "photo":
                return self._json(app.photo_info(app.save(p[2]), p[4]))
            if p[0] == "api" and len(p) == 3 and p[1] == "saves":
                s = app.save(p[2])
                d = app.save_summary(s)
                d["accuracy"] = app.accuracy(s)
                return self._json(d)
            if p[0] == "calib" and len(p) == 3:
                if p[1] not in list_games():
                    raise SetupError(t("app.unknown_game"))
                return self._file(os.path.join(app.ws.calib_dir(p[1]), os.path.basename(p[2])))
            if p[0] == "s" and len(p) >= 3:
                s = app.save(p[1])
                if p[2] == "review":
                    html = review.render_page(s, home=f"/#/s/{urllib.parse.quote(p[1])}")
                    return self._send(200, html.encode(), "text/html; charset=utf-8")
                if p[2] == "preview" and len(p) == 4:
                    return self._file(app.preview(s, p[3]), "image/jpeg")
                if p[2] == "report":
                    rp = os.path.join(s.out, "report.html")
                    from .summarize import REPORT_TEMPLATE, summarize
                    if os.path.isfile(rp) and os.path.exists(os.path.join(s.out, "cells.csv")):
                        with open(rp, encoding="utf-8") as f:
                            m = re.search(r'<html lang="([^"]+)"', f.read(400))
                        if os.path.getmtime(rp) < max(os.path.getmtime(REPORT_TEMPLATE),
                                                      os.path.getmtime(s.boxes) if os.path.exists(s.boxes) else 0) or \
                                not m or m.group(1) != i18n.get_lang():
                            # 舊版或別的語言產生的報表：重新產生（不用重新辨識）
                            with contextlib.redirect_stdout(io.StringIO()):
                                summarize(s)
                    if not os.path.isfile(rp):
                        return self._send(404, b"not found", "text/plain")
                    with open(rp, encoding="utf-8") as f:
                        html = f.read()
                    back = (f'<div style="font:14px -apple-system,sans-serif;padding:10px 16px;background:#f3f4f6;'
                            f'border-bottom:1px solid #e5e7eb"><a href="/#/s/{urllib.parse.quote(p[1])}">{t("rep.back")}</a></div>')
                    html = re.sub(r"(<body[^>]*>)", lambda m: m.group(1) + back, html, count=1)
                    return self._send(200, html.encode(), "text/html; charset=utf-8")
                if p[2] == "file" and len(p) > 3 and p[3] == "out":
                    return self._file(self._safe_join(s.out, p[4:]))
            self._send(404, b"not found", "text/plain")

        @handle_errors
        def do_PUT(self):
            if not self._guard():
                return
            p = self._parts()
            if p[:3] == ["api", "setup", "icons"] and len(p) > 3:
                rel = p[3:]
                if any(x in ("..", ".", "") for x in rel) or not ICON_FILE_RE.match(rel[-1].lower()):
                    return self._json({"skipped": True})
                dst = os.path.join(app.ws.path(ICON_UPLOAD), *rel)
                os.makedirs(os.path.dirname(dst), exist_ok=True)
                with open(dst, "wb") as f:
                    f.write(self._body())
                return self._json({"ok": True})
            if p[0] == "api" and len(p) == 5 and p[1] == "saves" and p[3] == "photos":
                s = app.save(p[2])
                name = os.path.basename(p[4])
                if not name.lower().endswith(PHOTO_EXT) or not NAME_RE.match(name):
                    raise SetupError(t("app.bad_file", name=name))
                os.makedirs(s.photos, exist_ok=True)
                with open(os.path.join(s.photos, name), "wb") as f:
                    f.write(self._body())
                return self._json({"ok": True})
            self._json({"error": "not found"}, 404)

        @handle_errors
        def do_POST(self):
            if not self._guard():
                return
            p = self._parts()
            body = self._body()
            if p == ["api", "setup", "icons", "begin"]:
                shutil.rmtree(app.ws.path(ICON_UPLOAD), ignore_errors=True)
                return self._json({"ok": True})
            if p == ["api", "setup", "icons", "finish"]:
                return self._json(app.finish_icons())
            if p == ["api", "lang"]:
                app.set_language(json.loads(body or b"{}").get("lang"))
                return self._json({"lang": i18n.get_lang()})
            if p == ["api", "open-folder"]:
                from .launcher import open_folder
                open_folder(app.ws.root)
                return self._json({"ok": True})
            if p == ["api", "setup", "icons", "from-path"]:
                if not app.native:
                    raise SetupError(t("app.native_only"))
                return self._json(app.icons_from_path(json.loads(body or b"{}").get("path")))
            if p[0] == "api" and len(p) == 5 and p[1] == "saves" and p[3:] == ["photos", "from-paths"]:
                if not app.native:
                    raise SetupError(t("app.native_only"))
                return self._json(app.photos_from_paths(app.save(p[2]), json.loads(body or b"{}").get("paths")))
            if p == ["api", "saves"]:
                req = json.loads(body or b"{}")
                name = (req.get("name") or "").strip()
                if not NAME_RE.match(name) or name in (".", ".."):
                    raise SetupError(t("app.bad_name"))
                if req.get("game") not in list_games():
                    raise SetupError(t("app.pick_game"))
                d = os.path.join(app.ws.saves_dir, name)
                if os.path.exists(d):
                    raise SetupError(t("app.save_exists", name=name))
                Save.create(d, req["game"], name)
                app.changed()
                return self._json({"id": name})
            if p[0] == "api" and len(p) == 4 and p[1] == "saves" and p[3] in ("process", "recalibrate"):
                s = app.save(p[2])
                job = app.process(s, recalibrate=p[3] == "recalibrate")
                return self._json(job.to_dict())
            if p[0] == "api" and len(p) == 6 and p[1] == "saves" and p[3] == "photos" and p[5] == "rename":
                return self._json(app.rename_box(app.save(p[2]), p[4], json.loads(body or b"{}").get("name")))
            if p == ["api", "open-link"]:
                # App 視窗裡的外部連結：用系統的瀏覽器開（只開固定的幾個網址）
                url = json.loads(body or b"{}").get("url")
                if url not in LINKS:
                    raise SetupError(t("app.bad_path"))
                from .launcher import open_folder
                open_folder(url)       # macOS 的 open／Windows 的 startfile 也能開網址
                return self._json({"ok": True})
            if p[0] == "api" and len(p) == 6 and p[1] == "saves" and p[3] == "photos" and p[5] == "remove":
                return self._json(app.remove_photo(app.save(p[2]), p[4]))
            if p[0] == "api" and len(p) == 5 and p[1] == "saves" and p[3] == "corners":
                req = json.loads(body or b"{}")
                job = app.set_corners(app.save(p[2]), p[4], req.get("corners"))
                return self._json({"ok": True, "job": job.to_dict() if job else None})
            if p[0] == "s" and len(p) == 3 and p[2] == "save":
                s = app.save(p[1])
                res = review.apply_labels(s, json.loads(body))
                from .summarize import summarize
                with contextlib.redirect_stdout(io.StringIO()):
                    summarize(s)
                return self._json(res)
            self._json({"error": "not found"}, 404)

    return H


class _Server(ThreadingHTTPServer):
    daemon_threads = True

    def server_bind(self):
        # 原版會對 127.0.0.1 做反向 DNS 查詢（getfqdn）：打包成 App 時會卡住，
        # 新版 macOS 還可能因此跳出「尋找區域網路裝置」的權限詢問。只開在本機，用不到。
        import socketserver
        socketserver.TCPServer.server_bind(self)
        self.server_name, self.server_port = self.server_address[:2]


def make_server(ws: Workspace, port: int = 8765) -> tuple[App, "_Server", str]:
    """在 port～port+19 找一個空的連接埠開服務（還沒開始收請求）。"""
    app = App(ws)
    for p in range(port, port + 20):
        try:
            httpd = _Server(("127.0.0.1", p), make_handler(app))
            break
        except OSError:
            continue
    else:
        raise SetupError(t("app.ports_busy", a=port, b=port + 19))
    return app, httpd, f"http://127.0.0.1:{httpd.server_address[1]}/"


def find_running(ws: Workspace, port: int = 8765) -> str | None:
    """同一個工作區已經有 boxcount 在跑 → 回傳它的網址。"""
    import urllib.request
    for p in range(port, port + 20):
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{p}/api/state", timeout=0.5) as r:
                d = json.load(r)
        except Exception:   # noqa: BLE001
            continue
        if isinstance(d, dict) and d.get("workspace") == ws.root:
            return f"http://127.0.0.1:{p}/"
    return None


def ensure_workspace(ws: Workspace) -> None:
    if not os.path.exists(ws.config_path):
        ws.set_config("calibration", "dir", "calibration")   # 建立 boxcount.toml，讓存檔資料夾找得到工作區


def serve(ws: Workspace, port: int = 8765, open_browser: bool = True):
    _, httpd, url = make_server(ws, port)
    print(t("app.cli_ws", v=__version__, ws=ws.root))
    print(t("app.cli_url", url=url))
    if open_browser:
        webbrowser.open(url)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass


def main(argv=None):
    ap = argparse.ArgumentParser(prog="boxcount app", description="開啟瀏覽器介面")
    ap.add_argument("--workspace", help=f"工作區資料夾（預設：目前資料夾往上找 boxcount.toml，找不到用 {default_workspace()}）")
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--no-open", action="store_true", help="不自動開瀏覽器")
    a = ap.parse_args(argv)
    if a.workspace:
        ws = Workspace.at(a.workspace)
    else:
        ws = Workspace.find()
        if not ws.config:
            ws = Workspace.at(default_workspace())
    ensure_workspace(ws)
    serve(ws, a.port, not a.no_open)
