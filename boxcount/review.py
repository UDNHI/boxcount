"""互動式確認頁：逐格確認辨識結果，存成 labels.csv（標準答案）。

用法：
    boxcount review <存檔資料夾>            # 開本機網頁，按「儲存」直接寫入 labels.csv
    boxcount review <存檔資料夾> --static   # 只產生 out/review.html；儲存改為下載 CSV

labels.csv（存檔資料夾內）欄位：
    photo,row,col,label,status,predicted
    label   ：正確答案（icons/old 鍵名，如 25、201-b、521-female、egg；空格為 empty）
    status  ：confirmed（已確認）或 unsure（看不出來，評分時排除）
    predicted：存檔當下程式的辨識結果（僅供參考，評分時以最新的 cells.csv 為準）
只有使用者看過的格子會寫進 labels.csv；沒看過的格子不會被當成正確。
"""
from __future__ import annotations

import argparse
import base64
import csv
import html
import io
import json
import os
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import numpy as np
from PIL import Image

from .data import load_species
from .i18n import get_lang, name_field, strings, t
from .refs import load_refs
from .workspace import Save
LABEL_FIELDS = ["photo", "row", "col", "label", "status", "predicted"]
MARGIN_UNSURE = 0.01


def _b64(img: Image.Image, scale: int = 1) -> str:
    if scale != 1:
        img = img.resize((img.width * scale, img.height * scale), Image.NEAREST)
    buf = io.BytesIO()
    img.save(buf, "PNG")
    return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode()


def load_labels(path: str) -> dict:
    if not os.path.exists(path):
        return {}
    with open(path, newline="", encoding="utf-8") as f:
        return {f'{r["photo"]}|{r["row"]}|{r["col"]}': {"label": r["label"], "status": r["status"]}
                for r in csv.DictReader(f)}


def save_labels(rows: list[dict], path: str) -> int:
    rows = sorted(rows, key=lambda r: (r["photo"], int(r["row"]), int(r["col"])))
    tmp = path + ".tmp"
    with open(tmp, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=LABEL_FIELDS)
        w.writeheader()
        for r in rows:
            w.writerow({k: r.get(k, "") for k in LABEL_FIELDS})
    os.replace(tmp, path)
    return len(rows)


def build_data(save: Save) -> dict:
    out_dir = save.out
    refs = load_refs(save.icon_dir)
    species = load_species()
    lang = get_lang()
    # 主要顯示目前語言的名字，下面小字顯示另一種（中→日、日→英、英→日）；搜尋三種都比對
    main_f = name_field(lang)
    alt_f = {"name_zh": "name_ja", "name_ja": "name_en", "name_en": "name_ja"}[main_f]
    egg = {"name_zh": "蛋", "name_ja": "タマゴ", "name_en": "Egg"}
    ref_list = []
    for r in refs:
        s = egg if r.is_egg else species[r.national_no]
        icon = Image.fromarray(np.dstack([r.rgb, r.mask * 255]).astype(np.uint8), "RGBA")
        ref_list.append({"key": r.key, "no": r.national_no, "form": r.form, "female": r.female,
                         "name": s[main_f], "alt": s[alt_f],
                         "names": [s["name_zh"], s["name_ja"], s["name_en"]], "icon": _b64(icon)})

    boxes: dict[str, list] = {}
    with open(os.path.join(out_dir, "cells.csv"), encoding="utf-8") as f:
        for c in csv.DictReader(f):
            crop_path = os.path.join(out_dir, "cells", f'{os.path.splitext(c["photo"])[0]}_r{c["row"]}c{c["col"]}.png')
            crop = _b64(Image.open(crop_path), 3) if os.path.exists(crop_path) else ""
            pred = c["result"]
            flagged = c.get("unsure_empty") == "1" or (pred != "empty" and float(c.get("margin") or 1) < MARGIN_UNSURE)
            boxes.setdefault(c["photo"], []).append({
                "row": int(c["row"]), "col": int(c["col"]), "crop": crop, "pred": pred,
                "top": [c[f"top{k}"] for k in (1, 2, 3) if c.get(f"top{k}")],
                "flag": flagged,
                "info": t("rev.info", novelty=c.get("novelty"), ncc=c.get("ncc1"), z=c.get("z", ""), margin=c.get("margin")),
            })
    mtime = os.path.getmtime(save.labels) if os.path.exists(save.labels) else 0
    names = save.box_names()
    return {"refs": ref_list, "boxes": [{"photo": p, "name": names.get(p, ""), "cells": cs} for p, cs in boxes.items()],
            "labels": load_labels(save.labels), "labelsMtime": mtime * 1000, "dataset": save.dir,
            "title": save.name, "lang": lang, "t": strings(("rev.",))}


PAGE = r"""<!DOCTYPE html><html lang="__LANG__"><head><meta charset="utf-8"><title>__TITLE__</title><style>
:root{--ok:#2e7d32;--fix:#1565c0;--uns:#888;--flag:#e0a800}
body{font-family:-apple-system,"PingFang TC",sans-serif;margin:0;color:#222;background:#f5f5f5}
header{position:sticky;top:0;z-index:5;background:#fff;border-bottom:1px solid #ddd;padding:10px 20px;display:flex;gap:16px;align-items:center;flex-wrap:wrap}
header h1{font-size:17px;margin:0} #prog{font-size:14px} button{font:inherit;padding:5px 12px;border:1px solid #bbb;border-radius:6px;background:#fff;cursor:pointer}
button.primary{background:#1565c0;color:#fff;border-color:#1565c0} button:hover{filter:brightness(.95)}
main{padding:12px 20px 80px} .help{font-size:13px;color:#555;line-height:1.7;max-width:900px}
.legend span{display:inline-block;padding:1px 8px;border:2px solid #ccc;border-radius:4px;margin-right:6px;background:#fff}
h2{font-size:15px;margin:24px 0 6px;display:flex;gap:10px;align-items:center} h2 small{color:#777;font-weight:normal}
table{border-collapse:separate;border-spacing:5px} td{width:124px;height:178px;vertical-align:top;background:#fff;border:2px solid #ddd;border-radius:6px;padding:4px;text-align:center;font-size:12px;cursor:pointer;position:relative}
td:hover{box-shadow:0 0 0 2px #90caf9} td.flag{border-color:var(--flag);background:#fff8e1}
td.ok{border-color:var(--ok);background:#f1f8f1} td.fix{border-color:var(--fix);background:#e8f1fc} td.uns{border-color:var(--uns);border-style:dashed;background:#eee}
td .crop{display:block;margin:0 auto;width:108px;image-rendering:pixelated} td .ic{width:40px;image-rendering:pixelated;vertical-align:middle}
td .nm{line-height:1.3} td.emptyc .nm{color:#999} td .badge{position:absolute;top:2px;right:4px;font-weight:bold}
td.ok .badge{color:var(--ok)} td.fix .badge{color:var(--fix)} td.uns .badge{color:var(--uns)}
#panel{position:fixed;right:16px;top:70px;width:340px;max-height:calc(100vh - 90px);overflow:auto;background:#fff;border:1px solid #bbb;border-radius:10px;box-shadow:0 6px 24px rgba(0,0,0,.18);padding:12px;display:none;z-index:10}
#panel .crop{width:216px;image-rendering:pixelated;display:block;margin:0 auto 8px} #panel .row{display:flex;gap:6px;flex-wrap:wrap;margin:6px 0}
#panel .cand{display:flex;align-items:center;gap:6px;width:100%;text-align:left} #panel .cand img{width:40px;image-rendering:pixelated}
#panel input{width:100%;box-sizing:border-box;font:inherit;padding:6px;border:1px solid #bbb;border-radius:6px} #res{max-height:260px;overflow:auto}
#panel .info{font-size:11px;color:#888} kbd{font-size:11px;border:1px solid #ccc;border-radius:3px;padding:0 4px;background:#f7f7f7}
button.primary kbd{background:rgba(255,255,255,.25);color:#fff;border-color:rgba(255,255,255,.5)}
body.panel-open main{padding-right:380px}
#modal{position:fixed;inset:0;background:rgba(0,0,0,.35);display:none;align-items:center;justify-content:center;z-index:30}
#modal .box{background:#fff;border-radius:10px;padding:18px 22px;max-width:480px;box-shadow:0 10px 30px rgba(0,0,0,.25);line-height:1.6}
#modal h3{margin:0 0 6px} #modal p{margin:6px 0;font-size:14px} #modal .warnp{color:#b58900}
#modal .mrow{display:flex;flex-direction:column;gap:8px;margin-top:12px} #modal .mrow button{padding:8px 12px}
#toast{position:fixed;bottom:20px;left:50%;transform:translateX(-50%);background:#333;color:#fff;padding:8px 16px;border-radius:6px;display:none;z-index:20}
</style></head><body>
<header>__HOME__<h1>__TITLE__</h1><span id="prog"></span><span style="flex:1"></span>
<button id="onlyFlag"></button><button id="save" class="primary"></button></header>
<main>
<p class="help"><span id="helptext"></span><br>
<span class="legend"><span data-t="rev.lg_none"></span><span style="border-color:var(--flag);background:#fff8e1" data-t="rev.lg_flag"></span><span style="border-color:var(--ok);background:#f1f8f1" data-t="rev.lg_ok"></span><span style="border-color:var(--fix);background:#e8f1fc" data-t="rev.lg_fix"></span><span style="border-style:dashed;background:#eee" data-t="rev.lg_uns"></span></span>
<span id="keys"></span></p>
<div id="boxes"></div></main>
<div id="panel"></div><div id="toast"></div><div id="modal"></div>
<script>
const D = __DATA__;
const T = (k, p = {}) => (D.t[p.n === 1 && D.t[k + '_one'] ? k + '_one' : k] ?? k).replace(/\{(\w+)\}/g, (m, x) => p[x] ?? m);
document.querySelectorAll('[data-t]').forEach(el => { el.textContent = T(el.dataset.t); });
document.getElementById('helptext').innerHTML = T('rev.help');
document.getElementById('keys').innerHTML = T('rev.keys');
document.getElementById('onlyFlag').textContent = T('rev.only_flag');
document.getElementById('save').textContent = T('rev.save');
const SERVED = location.protocol.startsWith('http');
const LSKEY = 'boxcount-labels:' + D.dataset;
const REF = Object.fromEntries(D.refs.map(r => [r.key, r]));
let L = D.labels;   // key -> {label, status}
try { const s = JSON.parse(localStorage.getItem(LSKEY) || 'null'); if (s && s.ts > D.labelsMtime) L = s.labels; } catch (e) {}
let dirty = false, onlyFlag = false, cur = null;
const K = (p, c) => `${p}|${c.row}|${c.col}`;
const esc = s => String(s).replace(/[&<>"]/g, ch => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[ch]));
function nameOf(key) {
  if (key === 'empty') return T('rev.empty');
  const r = REF[key]; if (!r) return key;
  const f = (r.form ? ` (${r.form})` : '') + (r.female ? '♀' : '');
  return (r.no ? `#${r.no} ` : '') + r.name + f;
}
function persist() { dirty = true; localStorage.setItem(LSKEY, JSON.stringify({ts: Date.now(), labels: L})); progress(); }
function state(p, c) {
  const l = L[K(p, c)];
  if (!l) return {cls: c.flag ? 'flag' : '', key: c.pred, badge: ''};
  if (l.status === 'unsure') return {cls: 'uns', key: l.label || c.pred, badge: '?'};
  return l.label === c.pred ? {cls: 'ok', key: l.label, badge: '✓'} : {cls: 'fix', key: l.label, badge: '✎'};
}
function cellHTML(p, c) {
  const s = state(p, c), r = REF[s.key];
  const ic = r ? `<img class="ic" src="${r.icon}">` : '';
  return `<span class="badge">${s.badge}</span><img class="crop" src="${c.crop}">${ic}<div class="nm">${esc(nameOf(s.key))}${r ? `<br><small>${esc(r.alt)}</small>` : ''}</div>`;
}
function render() {
  const out = [];
  D.boxes.forEach((b, bi) => {
    const cells = b.cells.slice().sort((a, z) => a.row - z.row || a.col - z.col);
    let trs = '';
    for (let r = 0; r < 5; r++) {
      trs += '<tr>';
      for (let col = 0; col < 6; col++) {
        const c = cells.find(x => x.row === r && x.col === col);
        if (!c) { trs += '<td></td>'; continue; }
        const s = state(b.photo, c);
        const hide = onlyFlag && !c.flag && !L[K(b.photo, c)] ? ' style="opacity:.25"' : '';
        trs += `<td id="c-${bi}-${r}-${col}" class="${s.cls}${s.key === 'empty' ? ' emptyc' : ''}" data-b="${bi}" data-r="${r}" data-c="${col}" title="r${r}c${col}"${hide}>${cellHTML(b.photo, c)}</td>`;
      }
      trs += '</tr>';
    }
    const done = b.cells.filter(c => L[K(b.photo, c)]).length;
    out.push(`<h2>${b.name ? `${esc(b.name)} <small>${esc(b.photo)}</small>` : esc(b.photo)} <small>${esc(T('rev.box_done', {done, n: b.cells.length}))}</small><button data-all="${bi}">${esc(T('rev.all_ok'))}</button></h2><table>${trs}</table>`);
  });
  document.getElementById('boxes').innerHTML = out.join('');
  progress();
}
function progress() {
  let n = 0, done = 0, fix = 0, uns = 0;
  D.boxes.forEach(b => b.cells.forEach(c => { n++; const l = L[K(b.photo, c)]; if (l) { done++; if (l.status === 'unsure') uns++; else if (l.label !== c.pred) fix++; } }));
  document.getElementById('prog').textContent = T('rev.progress', {done, n, fix, uns}) + (dirty ? T('rev.unsaved') : '');
}
function setLabel(bi, c, label, status) {
  L[K(D.boxes[bi].photo, c)] = {label, status}; persist();
  const td = document.getElementById(`c-${bi}-${c.row}-${c.col}`);
  const s = state(D.boxes[bi].photo, c);
  td.className = s.cls + (s.key === 'empty' ? ' emptyc' : ''); td.innerHTML = cellHTML(D.boxes[bi].photo, c);
  td.style.opacity = '';
  const h = td.closest('table').previousElementSibling.querySelector('small');
  const b = D.boxes[bi]; h.textContent = T('rev.box_done', {done: b.cells.filter(x => L[K(b.photo, x)]).length, n: b.cells.length});
}
function next() {
  if (!cur) return; const {bi, c} = cur; let r = c.row, col = c.col + 1;
  if (col > 5) { col = 0; r++; } let b = bi; if (r > 4) { r = 0; b++; }
  if (b >= D.boxes.length) { closePanel(); return; }
  open(b, D.boxes[b].cells.find(x => x.row === r && x.col === col));
}
function choose(label, status = 'confirmed') { setLabel(cur.bi, cur.c, label, status); next(); }
function open(bi, c) {
  cur = {bi, c}; const p = D.boxes[bi].photo, s = state(p, c);
  const cands = [...new Set(c.top)].map((k, i) => `<button class="cand" data-k="${k}"><kbd>${i + 1}</kbd><img src="${REF[k].icon}">${esc(nameOf(k))}<small>${esc(REF[k].alt)}</small></button>`).join('');
  const P = document.getElementById('panel');
  P.innerHTML = `<div><b>${esc(D.boxes[bi].name || p)}</b>　${esc(T('rev.pos', {r: c.row + 1, c: c.col + 1}))} <button style="float:right" id="x">✕</button></div>
    <img class="crop" src="${c.crop}">
    <div>${esc(T('rev.pred'))}<b>${esc(nameOf(c.pred))}</b>${c.flag ? `<span style="color:#b58900">${esc(T('rev.not_sure'))}</span>` : ''}</div>
    <div class="row"><button class="primary" id="okb"><kbd>Enter</kbd> ${esc(T('rev.ok'))}</button></div>
    <div style="margin-top:8px">${esc(T('rev.cands'))}</div><div class="row">${cands}</div>
    <div class="row"><button id="emp"><kbd>0</kbd> ${esc(T('rev.mark_empty'))}</button><button id="uns"><kbd>?</kbd> ${esc(T('rev.mark_unsure'))}</button><button id="clr">${esc(T('rev.clear'))}</button></div>
    <div style="margin-top:8px">${esc(T('rev.search'))}</div><input id="q" placeholder="${esc(T('rev.search_ph'))}">
    <div id="res"></div><div class="info">${esc(c.info)}　${esc(T('rev.current'))}${esc(nameOf(s.key))}</div>`;
  P.style.display = 'block'; document.body.classList.add('panel-open');
  P.querySelector('#x').onclick = closePanel;
  P.querySelector('#okb').onclick = () => choose(c.pred);
  P.querySelector('#emp').onclick = () => choose('empty');
  P.querySelector('#uns').onclick = () => choose(s.key, 'unsure');
  P.querySelector('#clr').onclick = () => { delete L[K(p, c)]; persist(); render(); open(bi, c); };
  P.querySelectorAll('.cand').forEach(b => b.onclick = () => choose(b.dataset.k));
  const q = P.querySelector('#q'), res = P.querySelector('#res');
  q.oninput = () => {
    const t = q.value.trim().toLowerCase(); if (!t) { res.innerHTML = ''; return; }
    const hits = D.refs.filter(r => String(r.no) === t || r.key.toLowerCase() === t || r.names.some(x => x.toLowerCase().includes(t)) || r.key.toLowerCase().startsWith(t + '-')).slice(0, 40);
    res.innerHTML = hits.map(r => `<button class="cand" data-k="${r.key}"><img src="${r.icon}">${esc(nameOf(r.key))}<small>${esc(r.alt)}</small></button>`).join('') || `<small>${esc(T('rev.not_found'))}</small>`;
    res.querySelectorAll('.cand').forEach(b => b.onclick = () => choose(b.dataset.k));
  };
  document.querySelectorAll('td.cur').forEach(t => t.classList.remove('cur'));
  const td = document.getElementById(`c-${bi}-${c.row}-${c.col}`); td.scrollIntoView({block: 'nearest', behavior: 'smooth'});
  td.style.boxShadow = '0 0 0 3px #1565c0'; setTimeout(() => td.style.boxShadow = '', 900);
}
function closePanel() { document.getElementById('panel').style.display = 'none'; document.body.classList.remove('panel-open'); cur = null; }
document.addEventListener('click', e => {
  const td = e.target.closest('td[data-b]'); if (td) { const bi = +td.dataset.b; open(bi, D.boxes[bi].cells.find(x => x.row === +td.dataset.r && x.col === +td.dataset.c)); return; }
  const all = e.target.closest('button[data-all]');
  if (all) { const bi = +all.dataset.all, b = D.boxes[bi]; b.cells.forEach(c => { if (!L[K(b.photo, c)]) L[K(b.photo, c)] = {label: c.pred, status: 'confirmed'}; }); persist(); render(); }
});
document.addEventListener('keydown', e => {
  if (!cur || e.target.id === 'q') { if (e.key === 'Escape') closePanel(); return; }
  const top = [...new Set(cur.c.top)];
  if (e.key === 'Enter') { e.preventDefault(); choose(cur.c.pred); }
  else if (['1', '2', '3'].includes(e.key) && top[+e.key - 1]) choose(top[+e.key - 1]);
  else if (e.key === '0') choose('empty');
  else if (e.key === '?') choose(state(D.boxes[cur.bi].photo, cur.c).key, 'unsure');
  else if (e.key === 'ArrowRight') next();
  else if (e.key === 'Escape') closePanel();
});
document.getElementById('onlyFlag').onclick = e => { onlyFlag = !onlyFlag; e.target.textContent = T(onlyFlag ? 'rev.show_all' : 'rev.only_flag'); render(); };
function rows() {
  const out = []; D.boxes.forEach(b => b.cells.forEach(c => { const l = L[K(b.photo, c)]; if (l) out.push({photo: b.photo, row: c.row, col: c.col, label: l.label, status: l.status, predicted: c.pred}); })); return out;
}
function toast(t) { const el = document.getElementById('toast'); el.textContent = t; el.style.display = 'block'; setTimeout(() => el.style.display = 'none', 2500); }
function unconfirmed() {
  const out = []; D.boxes.forEach(b => b.cells.forEach(c => { if (!L[K(b.photo, c)]) out.push([b, c]); })); return out;
}
document.getElementById('save').onclick = () => {
  const left = unconfirmed();
  if (!left.length) return doSave();
  const flagged = left.filter(([b, c]) => c.flag).length;
  const M = document.getElementById('modal');
  M.innerHTML = `<div class="box"><h3>${esc(T('rev.m_title', {n: left.length}))}</h3>
    <p>${esc(T('rev.m_p1'))}</p>
    ${flagged ? `<p class="warnp">${esc(T('rev.m_flag', {n: flagged}))}</p>` : ''}
    <p>${esc(T('rev.m_p2'))}</p>
    <div class="mrow"><button class="primary" id="m-all">${esc(T('rev.m_all', {n: left.length}))}</button>
    <button id="m-some">${esc(T('rev.m_some', {n: rows().length}))}</button><button id="m-cancel">${esc(T('rev.m_cancel'))}</button></div></div>`;
  M.style.display = 'flex';
  const close = () => { M.style.display = 'none'; };
  M.querySelector('#m-cancel').onclick = close;
  M.querySelector('#m-some').onclick = () => { close(); doSave(); };
  M.querySelector('#m-all').onclick = () => {
    left.forEach(([b, c]) => { L[K(b.photo, c)] = {label: c.pred, status: 'confirmed'}; });
    persist(); render(); close(); doSave();
  };
  M.onclick = e => { if (e.target === M) close(); };
};
async function doSave() {
  const data = rows();
  if (SERVED) {
    const r = await fetch('save', {method: 'POST', headers: {'Content-Type': 'application/json', 'X-Boxcount': '1'}, body: JSON.stringify(data)});
    const j = await r.json(); if (r.ok) { dirty = false; progress(); toast(T('rev.saved', {n: j.saved})); } else toast(T('rev.save_failed', {err: j.error || r.status}));
  } else {
    const head = 'photo,row,col,label,status,predicted\n';
    const csv = head + data.map(r => [r.photo, r.row, r.col, r.label, r.status, r.predicted].join(',')).join('\n') + '\n';
    const a = document.createElement('a'); a.href = URL.createObjectURL(new Blob([csv], {type: 'text/csv'})); a.download = 'labels.csv'; a.click();
    dirty = false; progress(); toast(T('rev.downloaded'));
  }
}
window.addEventListener('beforeunload', e => { if (dirty && SERVED) { e.preventDefault(); e.returnValue = ''; } });
render();
</script></body></html>"""


def render_page(save: Save, home: str | None = None) -> str:
    data = json.dumps(build_data(save), ensure_ascii=False).replace("</", "<\\/")
    title = html.escape(t("rev.title", name=save.name))
    return (PAGE.replace("__DATA__", data).replace("__TITLE__", title).replace("__LANG__", get_lang())
            .replace("__HOME__", f'<a href="{home}" style="margin-right:8px">{html.escape(t("rev.back"))}</a>' if home else ""))


def apply_labels(save: Save, rows: list[dict]) -> dict:
    """驗證並合併確認頁送來的標記，寫入 labels.csv。"""
    valid_keys = {r.key for r in load_refs(save.icon_dir)} | {"empty"}
    with open(os.path.join(save.out, "cells.csv"), encoding="utf-8") as f:
        cells = {(c["photo"], int(c["row"]), int(c["col"])) for c in csv.DictReader(f)}
    for r in rows:
        if (r["photo"], int(r["row"]), int(r["col"])) not in cells:
            raise ValueError(t("rev.bad_cell", photo=r["photo"], row=r["row"], col=r["col"]))
        if r["label"] not in valid_keys or r["status"] not in ("confirmed", "unsure"):
            raise ValueError(t("rev.bad_label", label=r["label"], status=r["status"]))
    # 合併：保留 labels.csv 中不屬於這次辨識結果的列（例如已刪除的照片）
    old = load_labels(save.labels)
    keep = [{"photo": k.split("|")[0], "row": k.split("|")[1], "col": k.split("|")[2], **v}
            for k, v in old.items()
            if (k.split("|")[0], int(k.split("|")[1]), int(k.split("|")[2])) not in cells]
    total = save_labels(keep + rows, save.labels)
    return {"saved": len(rows), "total": total}


def serve(save: Save, port: int, open_browser: bool = True):
    class H(BaseHTTPRequestHandler):
        def _send(self, code, body: bytes, ctype):
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            if self.path in ("/", "/index.html"):
                self._send(200, render_page(save).encode(), "text/html; charset=utf-8")
            else:
                self._send(404, b"not found", "text/plain")

        def do_POST(self):
            if self.path != "/save":
                return self._send(404, b"{}", "application/json")
            try:
                n = int(self.headers.get("Content-Length", 0))
                res = apply_labels(save, json.loads(self.rfile.read(n)))
                self._send(200, json.dumps(res).encode(), "application/json")
            except Exception as e:   # noqa: BLE001
                self._send(400, json.dumps({"error": str(e)}, ensure_ascii=False).encode(), "application/json")

        def log_message(self, *a):
            pass

    httpd = ThreadingHTTPServer(("127.0.0.1", port), H)
    url = f"http://127.0.0.1:{port}/"
    print(t("rev.cli_url", url=url))
    if open_browser:
        webbrowser.open(url)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass


def main(argv=None):
    ap = argparse.ArgumentParser(prog="boxcount review", description="逐格確認辨識結果")
    ap.add_argument("save", help="存檔資料夾")
    ap.add_argument("--static", action="store_true", help="只產生 review.html（儲存改為下載 CSV）")
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--no-open", action="store_true", help="不自動開瀏覽器")
    a = ap.parse_args(argv)
    save = Save.open(a.save)
    if not a.static:
        serve(save, a.port, not a.no_open)
    else:
        path = os.path.join(save.out, "review.html")
        with open(path, "w", encoding="utf-8") as f:
            f.write(render_page(save))
        print(t("rev.cli_static", path=path))
