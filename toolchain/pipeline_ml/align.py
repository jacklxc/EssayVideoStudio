"""时间轴：natural（各语言各自出片）/ scene_slot（场景等长，多音轨单视频）。

natural   — 每种语言按自己节奏，互不等待；写 timeline_<lang>.json
scene_slot— 每场景取各语言最长值，短语言补静音；写 timeline.json（等长，可切音轨）
"""
from __future__ import annotations

import json
import wave
from pathlib import Path

from .assemble import dur, sh
from .config import Project


def _seg_path(proj: Project, lang: str, sid: str) -> Path:
    ls = proj.lang(lang)
    p = ls.segments_dir / "norm" / f"{sid}.mp3"
    return p if p.exists() else ls.segments_dir / f"{sid}.mp3"


def _sr(p: Path) -> int:
    out = sh(f"ffprobe -v error -show_entries stream=sample_rate -of csv=p=0 '{p}'")
    return int(out.splitlines()[0]) if out.strip() else 24000


def _atempo_filter(speed: float) -> str:
    """Build an FFmpeg atempo filter chain for any positive speed factor."""
    factors: list[float] = []
    s = float(speed)
    while s > 2.0:
        factors.append(2.0)
        s /= 2.0
    while s < 0.5:
        factors.append(0.5)
        s /= 0.5
    factors.append(s)
    return ",".join(f"atempo={f:.4f}" for f in factors)


def _wav(proj: Project, lang: str, sid: str, wavd: Path, sr: int, speed: float = 1.0) -> Path:
    src = _seg_path(proj, lang, sid)
    tag = f"_x{speed:.2f}" if abs(speed - 1.0) > 1e-3 else ""
    w = wavd / f"{sid}{tag}.wav"
    if (not w.exists()) or w.stat().st_mtime < src.stat().st_mtime:
        af = f"-af '{_atempo_filter(speed)}' " if tag else ""
        sh(f"ffmpeg -y -loglevel error -i '{src}' {af}-ar {sr} -ac 1 '{w}'")
    return w


def _sil(wavd: Path, seconds: float, sr: int, tag: str) -> Path:
    p = wavd / f"sil_{tag}_{int(round(seconds * 1000))}.wav"
    if not p.exists():
        sh(f"ffmpeg -y -loglevel error -f lavfi -i anullsrc=r={sr}:cl=mono -t {seconds:.3f} "
           f"-ar {sr} -ac 1 '{p}'")
    return p


def _encode(parts: list[Path], out_mp3: Path, target_s: float | None) -> float:
    lst = out_mp3.parent / f"_{out_mp3.stem}_list.txt"
    lst.write_text("\n".join(f"file '{Path(p).resolve()}'" for p in parts) + "\n")
    wav = out_mp3.parent / f"_{out_mp3.stem}.wav"
    sh(f"ffmpeg -y -loglevel error -f concat -safe 0 -i '{lst}' -c copy '{wav}'")
    raw = out_mp3.parent / f"_{out_mp3.stem}_raw.mp3"
    sh(f"ffmpeg -y -loglevel error -i '{wav}' -c:a libmp3lame -b:a 192k '{raw}'")
    if target_s:
        sh(f"ffmpeg -y -loglevel error -i '{raw}' -af apad -t {target_s:.3f} "
           f"-c:a libmp3lame -b:a 192k '{out_mp3}'")
    else:
        sh(f"ffmpeg -y -loglevel error -i '{raw}' -c copy '{out_mp3}'")
    return dur(out_mp3)


def build(proj: Project, langs: list[str] | None = None, speedup: float = 1.0) -> dict:
    if proj.timeline_policy == "natural":
        return build_natural(proj, langs)
    return build_scene_slot(proj, langs, speedup)


def build_natural(proj: Project, langs: list[str] | None = None) -> dict:
    """每语言独立时间轴：场景按自己时长顺序排列，互不等待。"""
    langs = langs or list(proj.langs)
    default_gap = proj.gap
    default_inner = float(proj.cfg.get("gap_inner", 0.5))
    scene_ids = proj.scene_ids()
    result = {"policy": "natural", "gap": default_gap, "gap_inner": default_inner, "languages": {}}

    for lang in langs:
        ls = proj.lang(lang)
        options = proj.cfg.get("languages", {}).get(lang, {})
        gap = float(options.get("gap", default_gap))
        gap_inner = float(options.get("gap_inner", default_inner))
        lang_speed = float(options.get("speed", 1.0))
        edited_dir = proj.p(options["edited_wav"]) if options.get("edited_wav") else None
        edited_rate = None
        wavd = ls.segments_dir / "wav"
        wavd.mkdir(exist_ok=True)
        cur, parts, scenes, cues = 0.0, [], [], []
        for i, sc in enumerate(scene_ids):
            segs = proj.scene_segments(sc, lang)
            if not segs:
                continue
            first_audio = edited_dir / f"{segs[0]}.wav" if edited_dir else _seg_path(proj, lang, segs[0])
            sr = _sr(first_audio)
            start = cur
            sc_seg = []
            for j, sid in enumerate(segs):
                if edited_dir and abs(lang_speed - 1.0) <= 1e-3:
                    w = edited_dir / f"{sid}.wav"
                    with wave.open(str(w), "rb") as audio:
                        edited_rate = edited_rate or audio.getframerate()
                        if (audio.getframerate(), audio.getnchannels(), audio.getsampwidth()) != (edited_rate, 1, 2):
                            raise ValueError(f"{w}: edited audio must use consistent mono PCM16")
                        d = audio.getnframes() / edited_rate
                elif edited_dir:
                    w, d, edited_rate = _seg_wave(proj, lang, sid, wavd, edited_rate, speed=lang_speed)
                else:
                    w = _wav(proj, lang, sid, wavd, sr, speed=lang_speed)
                    d = dur(w)
                parts.append(w)
                cues.append({"start": round(cur, 3), "end": round(cur + d, 3), "id": sid})
                sc_seg.append({"id": sid, "start": round(cur, 3), "end": round(cur + d, 3)})
                cur += d
                if j < len(segs) - 1:
                    parts.append(_sil(wavd, gap_inner, sr, f"in{i}_{j}"))
                    cur += gap_inner
            nxt = gap if i < len(scene_ids) - 1 else 0.0
            if nxt:
                parts.append(_sil(wavd, nxt, sr, f"out{i}"))
            scenes.append({"id": sc, "start": round(start, 3), "slot": round(cur - start, 3),
                           "end": round(cur + nxt, 3), "segments": sc_seg})
            cur += nxt

        out_mp3 = ls.segments_dir / f"{proj.name}_{lang}_aligned.mp3"
        total = _encode(parts, out_mp3, cur)
        result["languages"][lang] = {"aligned": str(out_mp3), "duration_s": round(total, 3),
                                     "cues": cues, "scenes": scenes, "segments": len(cues)}
        (proj.dir / f"timeline_{lang}.json").write_text(json.dumps(
            {"policy": "natural", "gap": gap, "gap_inner": gap_inner, "total_s": round(cur, 3),
             "scenes": scenes, "cues": cues, "aligned": str(out_mp3), "lang": lang},
            ensure_ascii=False, indent=1))
        print(f"[align {lang}] {total:.1f}s ({total/60:.1f} 分钟), {len(cues)} 段 -> {out_mp3}")

    (proj.dir / "timeline.json").write_text(json.dumps(result, ensure_ascii=False, indent=1))
    return result


def _seg_wave(proj: Project, lang: str, sid: str, wavd: Path, sr: int | None, speed: float = 1.0) -> tuple[Path, float, int]:
    """Return (wav_path, duration_s, sample_rate), preferring speech-cleaned edited_wav."""
    options = proj.cfg.get("languages", {}).get(lang, {})
    edited_dir = proj.p(options["edited_wav"]) if options.get("edited_wav") else None
    if edited_dir:
        w = edited_dir / f"{sid}.wav"
        with wave.open(str(w), "rb") as audio:
            rate = audio.getframerate()
            if (audio.getnchannels(), audio.getsampwidth()) != (1, 2):
                raise ValueError(f"{w}: edited audio must use mono PCM16")
            if sr is not None and rate != sr:
                raise ValueError(f"{w}: inconsistent edited sample rate {rate} != {sr}")
            raw_d = audio.getnframes() / rate
        if abs(speed - 1.0) > 1e-3:
            sp_w = wavd / f"{sid}_x{speed:.2f}.wav"
            if (not sp_w.exists()) or sp_w.stat().st_mtime < w.stat().st_mtime:
                sh(f"ffmpeg -y -loglevel error -i '{w}' -af '{_atempo_filter(speed)}' -ar {rate} -ac 1 '{sp_w}'")
            return sp_w, dur(sp_w), rate
        return w, raw_d, rate
    src = _seg_path(proj, lang, sid)
    rate = sr or _sr(src)
    w = _wav(proj, lang, sid, wavd, rate, speed=speed)
    return w, dur(w), rate


def build_scene_slot(proj: Project, langs: list[str] | None = None, speedup: float = 1.0,
                     out_dir: Path | None = None) -> dict:
    """场景等长（YouTube 多语言音轨 / 单视频切音轨用）。"""
    langs = langs or list(proj.langs)
    gap = proj.gap
    default_inner = float(proj.cfg.get("gap_inner", 0.5))
    scene_ids = proj.scene_ids()

    scene_dur, scene_segs = {l: {} for l in langs}, {l: {} for l in langs}
    lang_inner, lang_sr, lang_speed = {}, {}, {}
    for l in langs:
        options = proj.cfg.get("languages", {}).get(l, {})
        lang_inner[l] = float(options.get("gap_inner", default_inner))
        lang_speed[l] = float(options.get("speed", 1.0))
        wavd = proj.lang(l).segments_dir / "wav"
        wavd.mkdir(exist_ok=True)
        sr = None
        for sc in scene_ids:
            segs = proj.scene_segments(sc, l)
            scene_segs[l][sc] = segs
            d_sum = 0.0
            for s in segs:
                _, d_seg, sr = _seg_wave(proj, l, s, wavd, sr, speed=lang_speed[l])
                d_sum += d_seg
            scene_dur[l][sc] = d_sum + lang_inner[l] * max(len(segs) - 1, 0)
        lang_sr[l] = sr or 24000

    slot = {sc: max(scene_dur[l][sc] for l in langs) / speedup for sc in scene_ids}
    timeline, t = [], 0.0
    for i, sc in enumerate(scene_ids):
        nxt = gap if i < len(scene_ids) - 1 else 0.0
        timeline.append({"id": sc, "start": round(t, 3), "slot": round(slot[sc], 3),
                         "end": round(t + slot[sc] + nxt, 3)})
        t += slot[sc] + nxt
    total = round(t, 3)
    out = {"policy": "scene_slot", "gap": gap, "gap_inner": default_inner, "total_s": total,
           "scenes": timeline, "languages": {}}

    for l in langs:
        ls = proj.lang(l)
        wavd = ls.segments_dir / "wav"
        wavd.mkdir(exist_ok=True)
        sr = lang_sr[l]
        inner = lang_inner[l]
        parts, cues, cur = [], [], 0.0
        for i, item in enumerate(timeline):
            sc, slot_d = item["id"], item["slot"]
            segs = scene_segs[l][sc]
            pad = max(slot_d - scene_dur[l][sc], 0.0)
            # Sentence-level alignment: spread the scene's slack across the
            # inter-segment gaps so pauses fall between sentences instead of one
            # dead block at the scene tail (user rule: 把空白放进句子里).
            # Single-segment scenes keep the pad trailing — no internal gap exists.
            n_gaps = len(segs) - 1
            extra = pad / n_gaps if n_gaps > 0 else 0.0
            for j, sid in enumerate(segs):
                w, d, _ = _seg_wave(proj, l, sid, wavd, sr, speed=lang_speed[l])
                parts.append(w)
                cues.append({"start": round(cur, 3), "end": round(cur + d, 3), "id": sid})
                cur += d
                if j < n_gaps:
                    g = inner + extra
                    parts.append(_sil(wavd, g, sr, f"in{i}_{j}"))
                    cur += g
                else:
                    sil_d = (pad if n_gaps == 0 else 0.0) + (gap if i < len(timeline) - 1 else 0.0)
                    if sil_d > 0.02:
                        parts.append(_sil(wavd, sil_d, sr, f"out{i}"))
                        cur += sil_d
        base_dir = out_dir or ls.segments_dir
        base_dir.mkdir(parents=True, exist_ok=True)
        mp3 = base_dir / f"{proj.name}_{l}_aligned_slot.mp3" if out_dir else (ls.segments_dir / f"{proj.name}_{l}_aligned.mp3")
        actual = _encode(parts, mp3, total)
        out["languages"][l] = {"aligned": str(mp3), "duration_s": round(actual, 3),
                               "cues": cues, "segments": len(cues)}
        print(f"[align {l}] {actual:.1f}s (目标 {total:.1f}s) -> {mp3}")

    tl_path = (out_dir / "timeline_slot.json") if out_dir else (proj.dir / "timeline.json")
    tl_path.write_text(json.dumps(out, ensure_ascii=False, indent=1))
    print(f"[align] 共享时间轴 {total:.1f}s ({total/60:.1f} 分钟) -> {tl_path.name}")
    return out


def summary(proj: Project) -> str:
    tl = json.loads((proj.dir / "timeline.json").read_text())
    return f"策略 {tl['policy']}"
