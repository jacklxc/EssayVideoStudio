"""Ken Burns 渲染 -> 拼接 -> 混音"""
from __future__ import annotations

import subprocess
from pathlib import Path

from . import timeline
from .config import Project

IMG_EXT = (".jpg", ".jpeg", ".png", ".webp")


def _kenburns(img: Path, dur: float, out: Path, w: int, h: int, fps: int,
             zoom: float, crf: int, preset: str, idx: int, motion: bool = True):
    """单图 -> 一段视频。motion=False 时整段静止（无 Ken Burns，彻底避免抖动）。"""
    big_w, big_h = w * 2, h * 2
    if not motion:
        vf = (f"scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h},"
              f"format=yuv420p")
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error",
                        "-loop", "1", "-t", f"{dur:.3f}", "-i", str(img),
                        "-vf", vf,
                        "-c:v", "libx264", "-preset", preset, "-crf", str(crf),
                        "-g", str(fps * 2), "-pix_fmt", "yuv420p", str(out)], check=True)
        return
    frames = max(int(dur * fps), 2)
    mode = idx % 4

    if mode in (2, 3):  # 平移：zoom 恒定；行程不足时自动加大 zoom
        min_zoom = (2.4 * frames) / (w * 2)
        z = max(1 + zoom, 1 + min(min_zoom, 0.5))
        zexpr = f"{z:.6f}"
        xexpr = (f"(iw-iw/{z:.6f})*min(on/{frames},1)" if mode == 2
                 else f"(iw-iw/{z:.6f})*(1-min(on/{frames},1))")
        xexpr = f"2*trunc(({xexpr})/2)"   # 取偶数避免半像素
        yexpr = "ih/2-(ih/zoom/2)"
    else:               # 推近 / 拉远：中心锚定
        zmax = 1 + max(zoom, 0.12)
        zspan = f"{zmax - 1:.8f}"
        if mode == 0:
            zexpr = f"min(1+{zspan}*on/{frames},{zmax:.6f})"
        else:
            zexpr = f"max({zmax:.6f}-{zspan}*on/{frames},1.0)"
        xexpr = "iw/2-(iw/zoom/2)"
        yexpr = "ih/2-(ih/zoom/2)"

    vf = (f"scale={big_w}:{big_h}:force_original_aspect_ratio=increase,crop={big_w}:{big_h},"
          f"zoompan=z='{zexpr}':x='{xexpr}':y='{yexpr}':"
          f"d={frames}:s={w}x{h}:fps={fps},format=yuv420p")
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(img),
                    "-vf", vf, "-t", f"{dur:.3f}",
                    "-c:v", "libx264", "-preset", preset, "-crf", str(crf),
                    "-g", str(fps * 2), "-pix_fmt", "yuv420p", str(out)], check=True)


def build_plan(proj: Project) -> list[dict]:
    plan = []
    for sc in timeline.scenes(proj):
        d = proj.final_dir / sc["id"]
        imgs = sorted([p for p in d.iterdir() if p.suffix.lower() in IMG_EXT]) if d.is_dir() else []
        if not imgs:
            continue
        scene = proj.scene(sc["id"])
        shots = scene.shots if scene else []
        if shots and len(shots) == len(imgs):   # 镜头级时长
            t = sc["start"]
            durs = [s.dur if s.dur else sc["dur"] / len(imgs) for s in shots]
            short = sc["dur"] - sum(durs)
            if abs(short) > 0.05:               # 补齐与场景时长的差额（如段间空白）
                durs[-1] = max(0.5, durs[-1] + short)
            for im, dur in zip(imgs, durs):
                plan.append({"scene": sc["id"], "img": im, "dur": dur, "t0": t})
                t += dur
        else:                                    # 均分
            per = sc["dur"] / len(imgs)
            for i, im in enumerate(imgs):
                plan.append({"scene": sc["id"], "img": im, "dur": per, "t0": sc["start"] + i * per})
    return plan


def probe(proj: Project):
    scs = timeline.scenes(proj)
    _, total = timeline.segment_times(proj)
    print(f"音频总长 {total:.1f}s ({total/60:.2f} 分钟)")
    print(f"{'scene':8}{'start':>8}{'dur':>8}  图片")
    for sc in scs:
        d = proj.final_dir / sc["id"]
        imgs = sorted([p for p in d.iterdir() if p.suffix.lower() in IMG_EXT]) if d.is_dir() else []
        label = ", ".join(p.name for p in imgs) if imgs else "— 缺图"
        print(f"{sc['id']:8}{sc['start']:8.1f}{sc['dur']:8.1f}  {label}")
    for p in timeline.check_gaps(proj):
        print("  ⚠ " + p)


def run(proj: Project, preview: bool = False, allow_missing: bool = False,
        name: str | None = None):
    v = proj.get("video", {})
    w, h = (1280, 720) if preview else (int(v.get("width", 1920)), int(v.get("height", 1080)))
    fps = int(v.get("fps", 30))
    zoom = float(v.get("kenburns_zoom", 0.10))
    motion = bool(v.get("motion", True))   # motion: false → 纯静态画面，零动画
    crf = int(v.get("crf", 18))
    preset = str(v.get("preset", "medium"))

    plan = build_plan(proj)
    if not allow_missing:
        have = {p["scene"] for p in plan}
        missing = [s.id for s in proj.scenes if s.id not in have]
        if missing:
            raise SystemExit(f"这些场景缺图: {missing}（先用 pick 落地，或加 --allow-missing 测试）")

    tmp = proj.video_dir / "_tmp"
    tmp.mkdir(parents=True, exist_ok=True)
    clips = []
    for i, p in enumerate(plan):
        # 缓存键必须包含时长/分辨率/fps/运动模式，否则改了参数仍会复用旧片段
        key = f"{i:03d}_{p['scene']}_{p['dur']:.2f}s_{w}x{h}_{fps}fps_{'' if motion else 'static'}"
        out = tmp / f"{key}.mp4"
        if not out.exists() or out.stat().st_mtime < p["img"].stat().st_mtime:
            print(f"[{i+1}/{len(plan)}] {p['scene']} {p['img'].name} {p['dur']:.1f}s")
            _kenburns(p["img"], p["dur"], out, w, h, fps, zoom, crf, preset, i,
                      motion=motion)
        clips.append(out)

    lst = tmp / "list.txt"
    lst.write_text("".join(f"file '{c.resolve()}'\n" for c in clips))
    joined = tmp / "joined.mp4"
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-safe", "0",
                    "-i", str(lst), "-c", "copy", str(joined)], check=True)

    proj.video_dir.mkdir(parents=True, exist_ok=True)
    outname = name or proj.get("output_name") or f"{proj.name}_video"
    final = proj.video_dir / f"{outname}{'_preview' if preview else ''}.mp4"
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error",
                    "-i", str(joined), "-i", str(proj.audio),
                    "-map", "0:v:0", "-map", "1:a:0",
                    "-c:v", "copy", "-c:a", "aac", "-b:a", "192k",
                    "-shortest", "-movflags", "+faststart", str(final)], check=True)
    dur = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                          "-of", "csv=p=0", str(final)], capture_output=True, text=True).stdout.strip()
    print(f"\nOK -> {final} ({float(dur):.1f}s {w}x{h})")
    return str(final)
