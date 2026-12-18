#!/usr/bin/env python3
"""AutoCut VO -> Premiere Pro

Pemakaian:
    python autocut.py                      # jalankan semua langkah dengan config.yaml
    python autocut.py -c proyekA.yaml      # pakai config lain
    python autocut.py --step index         # hanya indeks footage
    python autocut.py --reindex            # paksa analisis ulang semua footage
    python autocut.py --retranscribe       # paksa transkrip ulang VO
    python autocut.py --step test_ai       # tes koneksi AI (teks + gambar), mis. untuk router Classai
"""
import argparse
import os
import sys

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")
os.environ.setdefault("HF_HUB_DISABLE_PROGRESS_BARS", "1")
import warnings  # noqa: E402
warnings.filterwarnings("ignore", module="huggingface_hub")

from autocut_lib import __version__, providers  # noqa: E402
from autocut_lib.beats import build_beats  # noqa: E402
from autocut_lib.config import load_config  # noqa: E402
from autocut_lib.export_xml import export  # noqa: E402
from autocut_lib.indexer import index_footage  # noqa: E402
from autocut_lib.planner import plan  # noqa: E402
from autocut_lib.report import write_report  # noqa: E402
from autocut_lib.transcribe import transcribe  # noqa: E402
from autocut_lib.util import Timer, log  # noqa: E402


def main():
    ap = argparse.ArgumentParser(description="AutoCut: rough cut B-roll otomatis dari VO untuk Premiere Pro")
    ap.add_argument("-c", "--config", default="config.yaml")
    ap.add_argument("--step", choices=["all", "index", "transcribe", "learn", "learn_edit", "test_ai"], default="all")
    ap.add_argument("--storyboard", default="", help="storyboard.json -> Mode Shorts")
    ap.add_argument("--prproj", default="", help="project hasil editan (untuk --step learn_edit)")
    ap.add_argument("--reindex", action="store_true")
    ap.add_argument("--retranscribe", action="store_true")
    ap.add_argument("--revise", default="", help="revisi hasil terakhir dengan kalimat, mis. \"hapus transisi T1\"")
    ap.add_argument("--revise-apply", action="store_true", help="terapkan revisi yang menunggu (hasil --revise)")
    ap.add_argument("--yes", action="store_true", help="dengan --revise: langsung terapkan tanpa konfirmasi")
    ap.add_argument("--revert", default="", help="buat versi revisi baru dari isi revN, mis. --revert 2")
    ap.add_argument("--preview", nargs="?", const="latest", default="",
                    help="buat preview MP4 tanpa Premiere (versi terbaru, atau nomor rev: --preview 2)")
    args = ap.parse_args()

    log(f"=== AutoCut v{__version__} ===")
    if args.step == "test_ai":
        from autocut_lib.aitest import run_test
        cfg = load_config(args.config, need_project=False)
        log("\n[Tes AI] Koneksi teks dan gambar")
        run_test(cfg, log)
        return
    if args.step == "learn_edit":
        from autocut_lib.learn import learn_edit
        cfg = load_config(args.config, need_project=False)
        log("\n[Belajar] Mempelajari hasil editan kamu dari rough cut AutoCut")
        with Timer("learn_edit"):
            learn_edit(cfg, os.path.abspath(args.prproj))
        _finish(cfg)
        log("\nSELESAI BELAJAR!")
        return
    if args.step == "learn":
        from autocut_lib.learn import learn
        cfg = load_config(args.config, need_project=False)
        log("\n[Belajar] Mempelajari gaya editing dari video-video kamu")
        with Timer("learn"):
            learn(cfg)
        _finish(cfg)
        log("\nSELESAI BELAJAR!")
        return
    cfg = load_config(args.config)
    if args.preview:
        from autocut_lib.preview import cli as preview_cli
        preview_cli(cfg, None if args.preview == "latest" else int(str(args.preview).lower().lstrip("rev")))
        return _finish(cfg)
    if args.revise or args.revise_apply or args.revert:
        from autocut_lib.revisi import cli as revise_cli
        revise_cli(cfg, args.revise, apply_now=args.yes or args.revise_apply and not args.revise,
                   apply_pending=args.revise_apply and not args.revise, revert_to=args.revert or None)
        return _finish(cfg)
    sb = None
    sb_path = os.path.abspath(args.storyboard) if args.storyboard else cfg["project"].get("storyboard")
    if sb_path:
        from autocut_lib.storyboard import apply_shorts_settings, load_storyboard
        sb = load_storyboard(sb_path)
        from autocut_lib.grafis import apply_to_storyboard
        from autocut_lib.util import warn
        g_errs = apply_to_storyboard(cfg, sb, warn)
        if g_errs:
            raise SystemExit("[X] graphic di storyboard bermasalah:\n    - " + "\n    - ".join(g_errs))
        apply_shorts_settings(cfg, sb)
        log(f"MODE SHORTS - storyboard: {os.path.basename(sb_path)} ({len(sb['rows'])} baris)")
        if cfg["graphics"].get("enabled"):
            for r in sb["rows"]:
                if r.get("graphic"):
                    g = r["graphic"]
                    log(f"    Grafis {r['id']}: {g['type']}" + (" (dari onscreen_text)" if g.get("converted") else ""))

    log("\n[1/5] Indeks footage")
    with Timer("index"):
        index = index_footage(cfg, force=args.reindex)
    from autocut_lib.revisi import filter_blocked
    filter_blocked(cfg, index)
    if args.step == "index":
        return _finish(cfg)

    log("\n[2/5] Transkrip VO")
    with Timer("transcribe"):
        tr = transcribe(cfg, force=args.retranscribe)
    if args.step == "transcribe":
        return _finish(cfg)

    if sb:
        log("\n[3/5] Mencocokkan storyboard ke VO & memecah jadi shot")
        from autocut_lib.storyboard import build_storyboard_beats
        beats, _anchors = build_storyboard_beats(cfg, tr, sb)
    else:
        _apply_tempo(cfg, index)
        log("\n[3/5] Memecah VO menjadi shot")
        beats = build_beats(cfg, tr)

    log("\n[4/5] Mencocokkan VO dengan footage")
    _extra = None
    with Timer("plan"):
        if sb:
            from autocut_lib.shorts_planner import plan_shorts
            shots, clipmap, _extra = plan_shorts(cfg, beats, index, sb)
        else:
            shots, clipmap = plan(cfg, beats, index)

    gfx = gfx_all = sugg = None
    if sb and cfg["graphics"].get("enabled"):
        if cfg["graphics"].get("ai_suggest"):
            sugg = _suggest_graphics(cfg, sb, sb_path, tr, _anchors, beats)
        gfx_all, gfx = _schedule_graphics(cfg, sb, tr, beats, _anchors, clipmap, shots)

    trans = sfx_rows = None
    if (cfg.get("transitions") or {}).get("enabled"):
        trans = _plan_transitions(cfg, shots, beats, tr, sb, gfx_all, clipmap)
    if (cfg.get("sfx") or {}).get("enabled") and (trans or gfx_all):
        sfx_rows = _place_sfx(cfg, tr, trans, gfx_all)

    caps = None
    if sb and (cfg.get("captions") or {}).get("enabled"):
        from autocut_lib.captions import build as build_captions
        from autocut_lib.export_xml import resolve_format
        log("\n[Subtitle] Subtitle per kata")
        cw, ch, cfps = resolve_format(cfg, list(clipmap.values()))
        caps = build_captions(cfg, tr, cw, ch, cfps, sb["hook_sec"], gfx_all, cfg["project"]["output_dir"],
                              cfg["project"].get("sequence_name") or "AutoCut")

    log("\n[5/5] Menulis XML untuk Premiere")
    xml_path = export(cfg, shots, clipmap, tr, beats, _extra if sb else None, graphics=gfx, transitions=trans,
                      captions=caps)
    lines, total = providers.USAGE.report(cfg["prices"])
    rep = write_report(cfg, shots, lines, total, xml_path, _extra if sb else None, beats if sb else None,
                       graphics=gfx_all, suggestions=sugg, transitions=trans, sfx=sfx_rows, captions=caps)
    from autocut_lib.revisi import save_state
    save_state(cfg, mode="shorts" if sb else "long", sb_path=sb_path if sb else None, shots=shots,
               clipmap=clipmap, extra=_extra if sb else None, beats=beats, graphics=gfx_all, transitions=trans,
               sfx_rows=sfx_rows, xml_path=xml_path, captions=caps)
    from autocut_lib.preview import auto_after
    pv = auto_after(cfg, cfg["project"]["output_dir"], 1)
    _finish(cfg)
    log("\nSELESAI!")
    log(f"  XML     : {xml_path}")
    log(f"  Laporan : {rep}")
    if pv:
        log(f"  Preview : {pv}")
    log("  Di Premiere: File > Import > pilih file XML di atas.")


def _suggest_graphics(cfg, sb, sb_path, tr, anchors, beats):
    """Langkah 6 SPEC-grafis: usulan grafis AI untuk baris tanpa graphic -> storyboard.suggested.json."""
    import json
    from autocut_lib.config import out_path
    from autocut_lib.usulan import suggest, suggested_storyboard
    from autocut_lib.util import write_json
    log("\n[+] Usulan grafis oleh AI")
    items = suggest(cfg, sb, tr, anchors, beats)
    path = out_path(cfg, "storyboard.suggested.json")
    doc = suggested_storyboard(sb_path, items)
    write_json(path, doc)
    for x in items:
        d = x["graphic"]["data"]
        log(f"    {x['row']:4s} {x['graphic']['type']:12s} {json.dumps(d, ensure_ascii=False)}  "
            f"(yakin {x['confidence']:.0%})")
    return {"items": items, "path": path, "doc": doc}


def _plan_transitions(cfg, shots, beats, tr, sb, graphics, clipmap):
    """Transisi video dari folder aset (transisi.py). Hasil: transitions_plan.json."""
    from autocut_lib.config import out_path
    from autocut_lib.export_xml import resolve_format
    from autocut_lib.transisi import plan as plan_transitions
    from autocut_lib.util import write_json
    w, h, _ = resolve_format(cfg, list(clipmap.values()))
    log("\n[+] Transisi")
    items = plan_transitions(cfg, shots, beats, tr, sb, graphics, h > w)
    _write_transitions(cfg, items)
    return items


def _write_transitions(cfg, items):
    from autocut_lib.config import out_path
    from autocut_lib.util import write_json
    write_json(out_path(cfg, "transitions_plan.json"),
               [{k: ({kk: vv for kk, vv in v.items() if kk != "info"} if k == "sfx" else v)
                 for k, v in x.items() if k != "asset"} for x in items])


def _place_sfx(cfg, tr, trans, graphics):
    """Tahap 2-3 SFX: nada & energi VO, SFX transisi dan grafis. Hasil: sfx_plan.json."""
    from autocut_lib import sfx
    from autocut_lib.config import out_path
    from autocut_lib.util import write_json
    log("\n[+] Sound effect")
    sfx.assess(cfg, tr, trans, graphics)
    if trans:
        sfx.for_transitions(cfg, trans)
        _write_transitions(cfg, trans)
    if graphics:
        sfx.for_graphics(cfg, graphics)
    rows = []
    for x in trans or []:
        if x.get("sfx"):
            rows.append({"at": x["time"], "for": f"transisi {x['category']}", "tone": x.get("tone"),
                         "energy": x.get("energy"), **{k: v for k, v in x["sfx"].items() if k != "info"}})
    for g in graphics or []:
        if g.get("sfx"):
            rows.append({"at": g["sfx"]["key"], "for": f"{g['row']} {g['type']}", "tone": g.get("tone"),
                         "energy": g.get("energy"), **{k: v for k, v in g["sfx"].items() if k != "info"}})
    rows.sort(key=lambda r: r["at"])
    write_json(out_path(cfg, "sfx_plan.json"), rows)
    return rows


def _schedule_graphics(cfg, sb, tr, beats, anchors, clipmap, shots=None):
    """Langkah 3 SPEC-grafis: waktu muncul dari trigger_word + aturan gaya. Hasil: graphics_plan.json."""
    from autocut_lib.config import out_path
    from autocut_lib.export_xml import resolve_format
    from autocut_lib.grafis import schedule
    from autocut_lib.util import warn, write_json
    w, h, fps = resolve_format(cfg, list(clipmap.values()))
    log("\n[+] Jadwal grafis")
    items = schedule(sb, tr, beats, anchors, fps, h > w, warn)
    for x in items:
        when = "" if x["status"] == "dibatalkan" else f"{x['start']:6.2f}-{x['end']:6.2f} dtk"
        log(f"    {x['row']:4s} {x['type']:12s} {when:18s} {x['status']}" + (f" ({x['note']})" if x["note"] else ""))
    kept = sum(1 for x in items if x["status"] != "dibatalkan")
    log(f"    {kept} dari {len(items)} grafis dijadwalkan")
    if kept and shots and cfg["graphics"].get("keyword_auto_place"):
        from autocut_lib.kwplace import place, place_labels
        place(cfg, items, shots, clipmap, w, h, cfg["project"]["output_dir"])
        place_labels(cfg, items, shots, clipmap, w, h, cfg["project"]["output_dir"])
    done = []
    if kept:
        from autocut_lib.motion import MotionError, render_graphics
        log("    Render grafis (ProRes 4444 + alpha):")
        try:
            with Timer("graphics"):
                done = render_graphics(cfg, items, w, h, fps, cfg["project"]["output_dir"])
        except MotionError as e:
            warn(f"Grafis tidak dirender: {e} -> XML tetap dibuat dengan marker teks saja")
    write_json(out_path(cfg, "graphics_plan.json"), items)
    return items, done


def _apply_tempo(cfg, index):
    st = cfg.get("style", {})
    if not (st.get("enabled", True) and st.get("use_tempo", True)):
        return
    from autocut_lib.export_xml import resolve_format
    from autocut_lib.learn import load_style
    style, _ = load_style(cfg)
    w, h, _ = resolve_format(cfg, list(index["clips"].values()))
    o = "v" if h > w else "h"
    from autocut_lib.templates import get_template
    tid = cfg["project"].get("template") or ""
    tp = get_template(cfg, tid) if tid and tid != "full" else None
    if tp and tp.get("tempo"):
        t = tp["tempo"]
        log(f"\n    Tempo template '{tp['name']}'")
    elif style and style.get("tempo"):
        t = style["tempo"].get(o) or next(iter(style["tempo"].values()))
    else:
        return
    smin = round(max(0.7, t["p25"] * 0.9), 2)
    smax = round(max(smin + 0.6, min(8.0, t["p75"] * 1.15)), 2)
    cfg["sequence"]["min_shot"], cfg["sequence"]["max_shot"] = smin, smax
    log(f"\n    Tempo mengikuti gaya kamu: shot {smin}-{smax} dtk (median video lama {t['median']} dtk)")


def _finish(cfg):
    lines, total = providers.USAGE.report(cfg["prices"])
    if lines:
        log("\nPemakaian AI sesi ini:")
        for ln in lines:
            log(ln)
        if total:
            log(f"    TOTAL estimasi: ~${total:.4f}")


if __name__ == "__main__":
    main()
