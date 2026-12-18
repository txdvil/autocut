"""Laporan HTML untuk mengecek hasil pencocokan sebelum/ sesudah import ke Premiere."""
import html
import os
from urllib.parse import quote

from .config import out_path



def _zoom(s_):
    return f" · zoom {s_['zoom']} pelan" if s_.get("zoom") else ""

def _src(thumb, base):
    if not thumb or not os.path.exists(thumb):
        return ""
    try:
        return quote(os.path.relpath(thumb, base).replace("\\", "/"))
    except ValueError:  # beda drive di Windows
        return "file:///" + quote(os.path.abspath(thumb).replace("\\", "/"), safe="/:")


def _u(s):
    u = s.get("usable")
    if u is None:
        return ""
    col = "#8fe3b8" if u >= 0.6 else ("#e3c48f" if u >= 0.4 else "#ff8f8f")
    return f' <span class="t" style="color:{col}">kelayakan {u:.2f}</span>'


def _tc(s):
    m, s = divmod(s, 60)
    return f"{int(m):02d}:{s:05.2f}"


def _tag(s_):
    if s_.get("how") == "klip sama, bagian lain":
        return "<span class='tag lanjut'>lanjutan</span>"
    if s_["from_ai"]:
        return "<span class='tag AI'>AI</span>"
    return "<span class='tag cadangan'>cadangan</span>"


def _shorts_body(cfg, shots, extra, beats, base):
    """Mode Shorts: daftar footage yang belum ada di paling atas, lalu tabel per beat (urut waktu)."""
    e = html.escape
    miss = extra.get("missing", [])
    if miss:
        items = "".join(
            f"<li><b>{e(m['storyboard'])}</b>{' <span class=opt>opsional</span>' if m['optional'] else ''} "
            f"<span class=t>({', '.join(m['beats'])})</span><br>{e(m['need'])}"
            + (f"<br><span class=t>{e(m['note'])}</span>" if m.get("note") else "") + "</li>" for m in miss)
        top = f"<div class=miss><h2>Footage yang belum ada ({len(miss)})</h2><ul>{items}</ul></div>"
    else:
        top = "<div class=ok>✓ Semua baris storyboard terisi footage.</div>"
    by_beat = {}
    for s_ in shots:
        for bid in s_.get("beats") or [s_["beat"]]:
            by_beat[bid] = s_
    gaps = {g["beat"]: g for g in extra.get("gaps", [])}
    rows, last_sb, shown = [], None, set()
    for b in beats:
        sb_cell = ""
        if b["storyboard"] != last_sb:
            last_sb = b["storyboard"]
            sb_cell = (f"<b>{e(b['storyboard'])}</b>{' <span class=must>must</span>' if b['must_have'] else ''}"
                       f"<div class=ost>{e(b['onscreen_text'])}</div><span class=d>{e(b['shot'])}</span>")
        vo = f"<span class=t>{_tc(b['start'])}</span> {e(b['text'])}"
        if b["id"] in gaps:
            g = gaps[b["id"]]
            right = f"<div class=gap>KOSONG — {e(g['need'])}</div>"
            img = ""
        else:
            s_ = by_beat.get(b["id"])
            if s_ is None:
                continue
            if s_["beat"] in shown:
                right = f"<span class=t>(lanjutan shot {e(s_['beat'])}, diperpanjang)</span>"
                img = ""
            else:
                shown.add(s_["beat"])
                src = _src(s_.get("thumb"), base)
                img = f'<img src="{src}">' if src else ""
                crop = s_.get("crop_x") or "center"
                sx = s_.get("subject_x")
                right = (f"<b>{e(s_['rel'])}</b> <span class=t>{s_['src_in']:.1f}-{s_['src_out']:.1f} dtk</span>"
                         + _tag(s_) +
                         f"{_u(s_)}<br><span class=t>crop: {crop}{f' ({sx:.2f})' if sx is not None else ''} · {e(s_.get('how', ''))}"
                         f"{' · hook' if s_.get('hook') else ''}{' · gerak' if s_.get('moving') else ''}"
                         + _zoom(s_) + "</span>"
                         f"<br><span class=d>{e(s_['desc'])}</span>"
                         + (f"<br><span class=why>Alasan: {e(s_.get('reason', ''))}</span>" if s_.get("reason") else "")
                         + (f"<br><span class=t>Pembagian klip: {e(s_['alloc'])}</span>" if s_.get("alloc") else ""))
        rows.append(f"<tr><td class=sb>{sb_cell}</td><td class=vo>{vo}</td><td>{img}</td><td>{right}</td></tr>")
    head = "<tr><th>Storyboard / teks layar</th><th>VO</th><th></th><th>Klip</th></tr>"
    return top, f"<table>{head}{''.join(rows)}</table>"


STATUS_CLS = {"ok": "AI", "digeser": "lanjut", "dibatalkan": "cadangan", "kata pemicu tidak ketemu": "cadangan"}


def _graphics_body(items, base):
    """Bagian "Grafis" (SPEC-grafis bagian 8): tabel jadwal + pratinjau PNG frame ke-6."""
    e = html.escape
    if not items:
        return "<h2 class=gh>Grafis</h2><div class=t>Tidak ada grafis di storyboard.</div>"
    from .grafis import marker_text
    rows = []
    for x in items:
        src = _src(x.get("png"), base)
        img = f'<img class=gp src="{src}">' if src else ""
        when = ("—" if x["status"] == "dibatalkan" else
                f"{_tc(x['start'])} – {_tc(x['end'])}<br><span class=t>{x['dur']:.2f} dtk · frame "
                f"{x['start_frame']}–{x['end_frame']}</span>")
        trig = e(x.get("trigger_word") or "")
        if trig and x.get("trigger_at") is not None:
            trig += f"<br><span class=t>diucapkan {_tc(x['trigger_at'])}</span>"
        st = x["status"]
        status = f"<span class='tag {STATUS_CLS.get(st, 'cadangan')}'>{e(st)}</span>"
        if x.get("render_error"):
            status += "<br><span class=gap>gagal dirender</span>"
        notes = [n for n in (x.get("note"), x.get("render_error")) if n]
        av = x.get("angka_vo")
        if av:
            notes.append(("✓ " if av == "cocok" else "⚠ ") + "angka vs VO: " + av)
        if x.get("converted"):
            notes.append("dari onscreen_text")
        if x.get("data_ref"):
            notes.append("data dari " + x["data_ref"])
        clip = f"<br><span class=t>{e(x['clip'])}</span>" if x.get("clip") else ""
        rows.append(f"<tr><td>{img}</td><td><b>{e(x['row'])}</b></td><td>{e(x['type'])}{clip}<div class=ost>"
                    f"{e(marker_text(x).split('] ', 1)[-1])}</div></td><td>{when}</td><td>{trig}</td>"
                    f"<td>{status}<br><span class=t>{e(' · '.join(notes))}</span></td></tr>")
    kept = sum(1 for x in items if x["status"] != "dibatalkan")
    head = ("<tr><th>Frame ke-6</th><th>Baris</th><th>Tipe / teks</th><th>Waktu</th><th>Kata pemicu</th>"
            "<th>Status</th></tr>")
    return (f"<h2 class=gh>Grafis ({kept} dari {len(items)} dipakai)</h2>"
            f"<table class=gt>{head}{''.join(rows)}</table>")


def _captions_body(items, base):
    """Bagian "Subtitle per kata": jumlah klip/kata + contoh frame tiap klip."""
    e = html.escape
    if not items:
        return "<h2 class=gh>Subtitle per kata</h2><div class=t>Subtitle tidak dirender (lihat log).</div>"
    n = sum(len(x.get("words") or []) for x in items)
    cells = []
    for x in items:
        img = _src(x.get("png"), base)
        ws = " ".join(u["text"] for u in x.get("words") or [])
        pic = f'<img class=gp src="{img}">' if img else ""
        cells.append(f"<td style='width:150px'>{pic}"
                     f"<span class=t>{e(x['row'])} · {_tc(x['start'])} · {x['dur']:.1f} dtk"
                     + (f" · ⚠ {e(x['render_error'])}" if x.get("render_error") else "")
                     + f"</span><br><span class=d>{e(ws[:160])}</span></td>")
    rows = "".join("<tr>" + "".join(cells[i:i + 4]) + "</tr>" for i in range(0, len(cells), 4))
    return (f"<h2 class=gh>Subtitle per kata ({len(items)} klip, {n} tampilan)</h2>"
            f"<table class=gt>{rows}</table>")


def _transitions_body(items):
    """Bagian "Transisi": waktu, jenis, file, alasan pilihan."""
    e = html.escape
    if not items:
        return "<h2 class=gh>Transisi</h2><div class=t>Tidak ada titik yang cocok untuk transisi.</div>"
    rows = []
    for x in items:
        a = x.get("asset") or {}
        cover = "menutup penuh" if x.get("full") else f"aksen (tutupan maks {a.get('peak', 0):.0f}%)"
        rows.append(f"<tr><td>{_tc(x['time'])}<br><span class=t>{x['start']:.2f}–{x['end']:.2f} dtk</span></td>"
                    f"<td><b>{e(x.get('row') or '')}</b></td><td>{e(x['category'])}</td>"
                    f"<td>{e(os.path.basename(x['file']))}<br><span class=t>{e(cover)}</span></td>"
                    f"<td><span class=t>{e(x['reason'])}</span></td>"
                    + (f"<td>{e(os.path.basename(x['sfx']['file']))}<br><span class=t>{x['sfx']['gain_db']:+.1f} dB · "
                       f"{e(x['sfx']['reason'])}</span></td>" if x.get("sfx") else "<td></td>") + "</tr>")
    head = "<tr><th>Titik potong</th><th>Baris</th><th>Jenis</th><th>File</th><th>Alasan</th><th>SFX</th></tr>"
    return f"<h2 class=gh>Transisi ({len(items)})</h2><table class=gt>{head}{''.join(rows)}</table>"


def _sfx_body(rows):
    """Bagian "Sound effect": semua SFX (transisi + grafis) dengan nada/energi VO dan alasannya."""
    e = html.escape
    if not rows:
        return "<h2 class=gh>Sound effect</h2><div class=t>Tidak ada SFX yang cocok di folder aset.</div>"
    tr = []
    for r in rows:
        en = "" if r.get("energy") is None else f" · energi {r['energy']:+.0f} dB"
        tr.append(f"<tr><td>{_tc(r['at'])}</td><td>{e(r['for'])}</td><td>{e(r.get('tone') or '')}"
                  f"<span class=t>{e(en)}</span></td><td>{e(os.path.basename(r['file']))}<br><span class=t>"
                  f"{r['gain_db']:+.1f} dB</span></td><td><span class=t>{e(r['reason'])}</span></td></tr>")
    head = "<tr><th>Puncak</th><th>Untuk</th><th>Nada VO</th><th>File</th><th>Alasan</th></tr>"
    return f"<h2 class=gh>Sound effect ({len(rows)})</h2><table class=gt>{head}{''.join(tr)}</table>"


def _suggest_body(sugg):
    """Usulan AI yang belum disetujui (SPEC-grafis bagian 5 & 8): centang lalu unduh storyboard baru."""
    import json
    e = html.escape
    items = sugg["items"]
    if not items:
        return "<h2 class=gh>Usulan grafis AI</h2><div class=t>Tidak ada usulan.</div>"
    from .grafis import marker_text
    rows = []
    for x in items:
        g = x["graphic"]
        rows.append(f"<tr><td><input type=checkbox class=us data-row='{e(x['row'])}' checked></td>"
                    f"<td><b>{e(x['row'])}</b></td><td>{e(g['type'])}<div class=ost>"
                    f"{e(marker_text(g).split('] ', 1)[-1])}</div></td><td>{e(g.get('trigger_word', ''))}</td>"
                    f"<td>{x['confidence']:.0%}</td><td class=t>{e(x['reason'])}</td></tr>")
    doc = json.dumps(sugg["doc"], ensure_ascii=False).replace("</", "<\\/")
    js = """<script>
const SUGG_DOC = %s;
function unduhStoryboard() {
  const on = new Set([...document.querySelectorAll('input.us')].filter(c => c.checked).map(c => c.dataset.row));
  const doc = JSON.parse(JSON.stringify(SUGG_DOC));
  for (const r of doc.storyboard || []) {
    if (r.graphic && r.graphic._usulan) {
      if (on.has(String(r.id))) delete r.graphic._usulan; else delete r.graphic;
    }
  }
  const a = document.createElement('a');
  a.href = URL.createObjectURL(new Blob([JSON.stringify(doc, null, 2)], {type: 'application/json'}));
  a.download = 'storyboard.disetujui.json';
  a.click();
}
</script>""" % doc
    return (f"<h2 class=gh>Usulan grafis AI ({len(items)}, belum disetujui)</h2>"
            "<div class=t>Usulan tidak dirender. Centang yang disetujui, klik tombol, lalu pakai file hasil "
            "unduhan sebagai storyboard dan jalankan ulang. Angka diambil dari VO, bukan dari AI. "
            f"Semua usulan juga ada di {e(sugg['path'])}.</div>"
            "<table class=gt><tr><th></th><th>Baris</th><th>Tipe / teks</th><th>Kata pemicu</th><th>Yakin</th>"
            f"<th>Alasan</th></tr>{''.join(rows)}</table>"
            "<button class=btn onclick='unduhStoryboard()'>Unduh storyboard dengan usulan tercentang</button>"
            + js)


def write_report(cfg, shots, usage_lines, total_cost, xml_path, extra=None, beats=None, graphics=None,
                 suggestions=None, transitions=None, sfx=None, note=None, captions=None):
    base = cfg["project"]["output_dir"]
    rows = []
    for i, s in enumerate(shots, 1):
        img = _src(s.get("thumb"), base)
        tag = "AI" if s["from_ai"] else "cadangan"
        rows.append(f"""<tr>
<td class=n>{i}<br><span class=t>{_tc(s['rec_in'])}</span></td>
<td class=vo>{html.escape(s['text'])}</td>
<td>{f'<img src="{img}">' if img else ''}</td>
<td><b>{html.escape(s['rel'])}</b> <span class=t>{s['src_in']:.1f}-{s['src_out']:.1f} dtk</span>
<span class="tag {tag}">{tag}</span>{_u(s)}<span class=t>{_zoom(s)}</span><br><span class=d>{html.escape(s['desc'])}</span></td></tr>""")
    usage = "<br>".join(html.escape(x.strip()) for x in usage_lines) or "-"
    doc = f"""<!DOCTYPE html><html lang=id><head><meta charset=utf-8>
<title>AutoCut - {html.escape(cfg['project'].get('sequence_name', ''))}</title>
<style>
body{{font:14px/1.45 system-ui,Segoe UI,sans-serif;margin:24px;background:#16171b;color:#e7e7ea}}
h1{{font-size:20px;margin:0 0 4px}} .meta{{color:#9a9aa3;margin-bottom:18px}}
table{{border-collapse:collapse;width:100%}} td{{border-top:1px solid #2b2c33;padding:8px;vertical-align:top}}
td.n{{width:60px;color:#9a9aa3}} td.vo{{width:32%;font-size:15px}}
img{{width:220px;max-height:200px;object-fit:cover;border-radius:6px;display:block}}
.lanjut{{background:#1f344d;color:#9fc3ff}} .t{{color:#9a9aa3;font-size:12px}}
.d{{color:#b9b9c2;font-size:13px}} .tag{{font-size:11px;padding:1px 6px;border-radius:9px;margin-left:6px}}
.AI{{background:#1f4d3a;color:#8fe3b8}} .cadangan{{background:#4d3a1f;color:#e3c48f}}
.miss{{background:#3a1f22;border:1px solid #6b2c33;border-radius:10px;padding:12px 18px;margin:0 0 18px}}
.miss h2{{margin:0 0 8px;font-size:16px;color:#ffb3b3}} .miss li{{margin:6px 0}}
.ok{{background:#16321f;border:1px solid #23503b;border-radius:10px;padding:10px 16px;margin:0 0 18px;color:#8fe3b8}}
.opt{{font-size:11px;background:#33343c;padding:1px 6px;border-radius:9px;color:#b9b9c2}}
.must{{font-size:11px;background:#4d1f2a;padding:1px 6px;border-radius:9px;color:#ffb3c0}}
.ost{{font-weight:800;font-size:15px;color:#fff;margin:4px 0}} td.sb{{width:24%}}
.gh{{font-size:16px;margin:22px 0 8px}} .btn{{background:#FF8A3D;color:#16171b;border:0;border-radius:8px;
padding:8px 14px;font-weight:700;cursor:pointer;margin:-14px 0 26px}} .gt{{margin-bottom:26px}}
img.gp{{width:150px;max-height:none;object-fit:contain;background:#55606a;border-radius:6px}}
.gap{{color:#ff9f9f;font-weight:600}} .why{{color:#9fc3ff;font-size:12.5px}} th{{text-align:left;color:#9a9aa3;font-weight:600;padding:6px 8px}}
</style></head><body>
<h1>AutoCut: {html.escape(cfg['project'].get('sequence_name', ''))}</h1>
<div class=meta>{len(shots)} shot &middot; XML: {html.escape(xml_path)}<br>Pemakaian AI: {usage}
{f'<br>Estimasi biaya total sesi ini: ~${total_cost:.4f}' if total_cost else ''}</div>
{{BODY}}</body></html>"""
    if extra is not None and beats is not None:
        top, table = _shorts_body(cfg, shots, extra, beats, base)
        if suggestions is not None:
            table = _suggest_body(suggestions) + table
        if graphics is not None:
            table = _graphics_body(graphics, base) + table
        if sfx is not None:
            table = _sfx_body(sfx) + table
        if transitions is not None:
            table = _transitions_body(transitions) + table
        if captions is not None:
            table = _captions_body(captions, base) + table
        doc = doc.replace("<div class=meta>", top + "<div class=meta>Mode Shorts &middot; ", 1).replace("{BODY}", table)
    else:
        trs = (_transitions_body(transitions) if transitions is not None else "") + \
            (_sfx_body(sfx) if sfx is not None else "")
        doc = doc.replace("{BODY}", f"{trs}<table>{''.join(rows)}</table>")
    if note:
        doc = doc.replace("<div class=meta>", f"<div class=rev>{note}</div><div class=meta>", 1).replace(
            "</style>", ".rev{background:#1f344d;color:#cfe0ff;padding:10px 14px;border-radius:8px;margin:8px 0 14px}"
            " .rev li{margin:2px 0}</style>", 1)
    path = out_path(cfg, "laporan.html")
    with open(path, "w", encoding="utf-8") as f:
        f.write(doc)
    return path
