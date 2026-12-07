"""视频：时间轴 × 静态图 → 逐语言成片。

- natural 模式：读 timeline_<lang>.json，每种语言自己的节奏出片（长度可不同）
- scene_slot 模式：读 timeline.json，共用一条画面
只依赖 images/final/<scene>/*.jpg 与 timeline 文件。
"""
from __future__ import annotations

import json
import os
from pathlib import Path

from .assemble import sh
from .config import Project

EXTS = (".jpg", ".jpeg", ".png", ".webp")


def scene_images(proj: Project, scene_id: str) -> list[Path]:
    for d in (proj.images_dir / "final" / scene_id, proj.images_dir / scene_id):
        if d.exists():
            return sorted([p for p in d.iterdir() if not p.name.startswith("._") and p.suffix.lower() in EXTS])
    return []


def _clip(img: Path, dur: float, out: Path, v: dict):
    w, h, fps = v["width"], v["height"], v["fps"]
    vf = (f"scale={w}:{h}:force_original_aspect_ratio=increase,"
          f"crop={w}:{h},format=yuv420p")
    sh(f"ffmpeg -y -loglevel error -loop 1 -t {dur:.3f} -i '{img}' -vf \"{vf}\" "
       f"-r {fps} -c:v libx264 -preset {v['preset']} -crf {v['crf']} -pix_fmt yuv420p '{out}'")


def _montage(proj: Project, scenes: list[dict], gap: float, tag: str) -> Path:
    """按时间轴拼一条无声画面（场景内多图均分时长）。"""
    v = proj.video
    out_dir = proj.dir / "video"
    cache = out_dir / "clips"
    cache.mkdir(parents=True, exist_ok=True)
    parts = []
    for si, sc in enumerate(scenes):
        sid = sc["id"]
        slot = float(sc["slot"]) + (gap if si < len(scenes) - 1 else 0.0)
        imgs = scene_images(proj, sid)
        if not imgs:
            raise SystemExit(f"场景 {sid} 没有图片: {proj.images_dir}/final/{sid}")
        per = slot / len(imgs)
        for k, img in enumerate(imgs):
            d = per if k < len(imgs) - 1 else slot - per * (len(imgs) - 1)
            c = cache / f"{tag}_{sid}_{k:02d}_{d:.3f}s_{v['width']}x{v['height']}_{v['fps']}_{v['preset']}_{v['crf']}.mp4"
            if not c.exists() or not c.stat().st_size or c.stat().st_mtime < img.stat().st_mtime:
                pending = c.with_suffix(".pending.mp4")
                _clip(img, d, pending, v)
                pending.replace(c)
            parts.append(str(c.resolve()))
        print(f"[video {tag}] {sid}: {len(imgs)} 图 / {slot:.1f}s", flush=True)
    lst = out_dir / f"_{tag}_list.txt"
    lst.write_text("\n".join(f"file '{p}'" for p in parts) + "\n")
    silent = out_dir / f"{proj.name}_{tag}_silent.mp4"
    sh(f"ffmpeg -y -loglevel error -f concat -safe 0 -i '{lst}' -c copy '{silent}'")
    return silent


def _mux(silent: Path, audio: Path, out: Path, *, preserve_audio_tail: bool = False) -> dict:
    end_policy = "" if preserve_audio_tail else "-shortest "
    sh(f"ffmpeg -y -loglevel error -i '{silent}' -i '{audio}' -map 0:v:0 -map 1:a:0 "
       f"-c:v copy -c:a aac -b:a 192k {end_policy}-movflags +faststart '{out}'")
    d = float(sh(f"ffprobe -v error -show_entries format=duration -of csv=p=0 '{out}'"))
    sz = os.path.getsize(out) / 1e6
    print(f"[video] {out.name}: {d:.2f}s {sz:.0f}MB")
    return {"file": str(out), "duration_s": round(d, 3), "size_mb": round(sz, 1)}


def run(proj: Project, langs: list[str] | None = None) -> dict:
    langs = langs or list(proj.langs)
    out_dir = proj.dir / "video"
    out_dir.mkdir(exist_ok=True)
    res = {}

    per_lang = {c: proj.dir / f"timeline_{c}.json" for c in langs}
    if proj.timeline_policy == "natural" and all(p.exists() for p in per_lang.values()):
        for code in langs:
            tl = json.loads(per_lang[code].read_text(encoding="utf-8"))
            silent = _montage(proj, tl["scenes"], float(tl.get("gap", 0)), code)
            options = proj.cfg.get("languages", {}).get(code, {})
            res[code] = _mux(silent, Path(tl["aligned"]), out_dir / f"{proj.name}_{code}.mp4",
                             preserve_audio_tail=options.get("preserve_audio_tail", False))
        return res

    # scene_slot：共用画面
    tl = json.loads((proj.dir / "timeline.json").read_text(encoding="utf-8"))
    silent = _montage(proj, tl["scenes"], float(tl.get("gap", 0)), "shared")
    print(f"[video] 共用画面 {silent}")
    for code in langs:
        res[code] = _mux(silent, Path(tl["languages"][code]["aligned"]),
                         out_dir / f"{proj.name}_{code}.mp4")
    return res
