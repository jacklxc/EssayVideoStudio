"""统一命令行入口。

  python3 -m pipeline_ml tts      -p projects/<name> [--lang en] [--only S03b] [--force]
  python3 -m pipeline_ml qc       -p projects/<name> [--asr]
  python3 -m pipeline_ml assemble -p projects/<name> [--lang en]
  python3 -m pipeline_ml align    -p projects/<name> [--policy scene_slot|natural] [--speedup 1.05]
  python3 -m pipeline_ml subs     -p projects/<name> [--width 42]
  python3 -m pipeline_ml video    -p projects/<name>
  python3 -m pipeline_ml all      -p projects/<name> [--asr]
  python3 -m pipeline_ml verify   -p projects/<name>
"""
from __future__ import annotations

import argparse
import json
import sys

from . import align, assemble, config, qc, subtitle, thumb, tts, video


def cmd_tts(a):
    proj = config.load(a.project)
    return tts.run(proj, a.lang, a.only if a.only else None, force_split=bool(getattr(a, 'split_force', False)))


def cmd_qc(a):
    proj = config.load(a.project)
    return qc.run(proj, a.lang or list(proj.langs), asr=a.asr, ids=a.only)


def cmd_assemble(a):
    proj = config.load(a.project)
    return {l: assemble.run(proj, l) for l in (a.lang or list(proj.langs))}


def cmd_align(a):
    proj = config.load(a.project)
    if a.policy:
        proj.cfg["timeline"] = a.policy
    return align.build(proj, speedup=a.speedup)


def cmd_thumb(a):
    proj = config.load(a.project)
    return thumb.build(proj, a.lang)


def cmd_subs(a):
    proj = config.load(a.project)
    return subtitle.build(proj, a.lang, width=a.width)


def cmd_video(a):
    proj = config.load(a.project)
    return video.run(proj, a.lang)


def cmd_all(a):
    proj = config.load(a.project)
    langs = a.lang or list(proj.langs)
    if not a.skip_tts:
        tts.run(proj, langs)
    if a.asr:
        qc.run(proj, langs, asr=True)
    for l in langs:
        assemble.run(proj, l)
    align.build(proj)
    subtitle.build(proj, langs)
    video.run(proj, langs)
    cmd_verify(a)


def cmd_verify(a):
    proj = config.load(a.project)
    ok = True
    for code in proj.langs:
        per = proj.dir / f"timeline_{code}.json"
        if per.exists():
            tl = json.loads(per.read_text(encoding="utf-8"))
            target = tl["total_s"]
            audio = tl["aligned"]
        else:
            tl = json.loads((proj.dir / "timeline.json").read_text(encoding="utf-8"))
            target = tl["total_s"]
            audio = tl["languages"][code]["aligned"]
        adur = float(assemble.sh(f"ffprobe -v error -show_entries format=duration -of csv=p=0 '{audio}'"))
        d_a = abs(adur - target)
        ok &= d_a < 1.0
        print(f"[{code}] 音轨 {adur:.2f}s / 目标 {target:.2f}s ({target/60:.1f} 分钟) 偏差 {d_a:.2f}s "
              f"{'OK' if d_a < 1.0 else 'DRIFT'}")
        f = proj.dir / "video" / f"{proj.name}_{code}.mp4"
        if not f.exists():
            print(f"[{code}] 视频缺失")
            ok = False
            continue
        vdur = float(assemble.sh(f"ffprobe -v error -show_entries format=duration -of csv=p=0 '{f}'"))
        d_v = abs(vdur - target)
        print(f"[{code}] 视频 {vdur:.2f}s 偏差 {d_v:.2f}s {'OK' if d_v < 1.5 else 'DRIFT'}")
        ok &= d_v < 1.5
        srt = proj.lang(code).segments_dir / f"{proj.name}_{code}.srt"
        if srt.exists():
            n = srt.read_text(encoding="utf-8").count("-->")
            print(f"[{code}] 字幕 {n} 条 -> {srt}")
    print("VERIFY_OK" if ok else "VERIFY_FAIL")
    return 0 if ok else 1


def main(argv=None):
    parent = argparse.ArgumentParser(add_help=False)
    parent.add_argument("-p", "--project", default=None, help="工程目录或 project.yaml")
    p = argparse.ArgumentParser(prog="pipeline_ml", description="多语言有声文章流水线", parents=[parent])
    sub = p.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("tts", parents=[parent]); s.add_argument("--lang", nargs="*"); s.add_argument("--only", nargs="*")
    s.add_argument("--split-force", action="store_true"); s.set_defaults(f=cmd_tts)
    s = sub.add_parser("qc", parents=[parent]); s.add_argument("--lang", nargs="*"); s.add_argument("--asr", action="store_true"); s.add_argument("--only", nargs="*"); s.set_defaults(f=cmd_qc)
    s = sub.add_parser("assemble", parents=[parent]); s.add_argument("--lang", nargs="*"); s.set_defaults(f=cmd_assemble)
    s = sub.add_parser("align", parents=[parent]); s.add_argument("--policy"); s.add_argument("--speedup", type=float, default=1.0); s.set_defaults(f=cmd_align)
    s = sub.add_parser("thumb", parents=[parent]); s.add_argument("--lang", nargs="*"); s.set_defaults(f=cmd_thumb)
    s = sub.add_parser("subs", parents=[parent]); s.add_argument("--lang", nargs="*"); s.add_argument("--width", type=int, default=42); s.set_defaults(f=cmd_subs)
    s = sub.add_parser("video", parents=[parent]); s.add_argument("--lang", nargs="*"); s.set_defaults(f=cmd_video)
    s = sub.add_parser("all", parents=[parent]); s.add_argument("--lang", nargs="*"); s.add_argument("--asr", action="store_true"); s.add_argument("--skip-tts", action="store_true"); s.set_defaults(f=cmd_all)
    s = sub.add_parser("verify", parents=[parent]); s.set_defaults(f=cmd_verify, lang=None)

    a = p.parse_args(argv)
    if not a.project:
        a.project = "."
    for k in ("lang", "only", "policy", "speedup", "width", "asr", "skip_tts", "split_force"):
        if not hasattr(a, k):
            setattr(a, k, None)
    return a.f(a) or 0


if __name__ == "__main__":
    sys.exit(main())
