"""Ambient BGM mixing, FFmpeg sidechain audio ducking, chapter transition SFX,
and YouTube -14 LUFS loudness normalization."""

from __future__ import annotations

import json
import os
import shlex
import wave
from pathlib import Path

import numpy as np

from pipeline_ml.assemble import dur, loudness, sh
from pipeline_ml.config import Project

__all__ = ["generate_ambient_pad", "mix_track", "mix_project_language"]

_MAX_TRANSITION_CUES = 24
_PAD_FADE_S = 0.5
# Warm minimal pad: fundamental + soft harmonics (110 / 165 / 220 Hz).
_PAD_LAYERS = ((110.0, 0.08), (165.0, 0.05), (220.0, 0.03))


def generate_ambient_pad(out_path: Path, duration_s: float = 30.0,
                         sample_rate: int = 24000) -> Path:
    """Generate a warm, low-volume minimal ambient pad WAV (mono, 16-bit).

    Layered soft sine harmonics with a smooth 0.5 s fade-in/fade-out so the
    file loops cleanly at its boundaries. Written atomically via
    ``.pending.wav`` -> rename.
    """
    if duration_s <= 0:
        raise ValueError(f"duration_s must be > 0: {duration_s}")
    if sample_rate <= 0:
        raise ValueError(f"sample_rate must be > 0: {sample_rate}")

    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    n = max(1, int(round(duration_s * sample_rate)))
    t = np.arange(n, dtype=np.float64) / sample_rate

    pad = np.zeros(n, dtype=np.float64)
    for freq, amp in _PAD_LAYERS:
        pad += amp * np.sin(2.0 * np.pi * freq * t)

    fade = min(n, max(1, int(_PAD_FADE_S * sample_rate)))
    env = np.ones(n, dtype=np.float64)
    env[:fade] = np.linspace(0.0, 1.0, fade)
    env[-fade:] = np.linspace(1.0, 0.0, fade)
    pad *= env

    pcm = (np.clip(pad, -1.0, 1.0) * 32767.0).astype("<i2")

    pending = out_path.with_suffix(".pending.wav")
    with wave.open(str(pending), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sample_rate)
        w.writeframes(pcm.tobytes())
    pending.replace(out_path)
    return out_path


def mix_track(voice_audio: Path, out_audio: Path, *,
              bgm_path: Path | None = None, bgm_db: float = -28.0,
              ducking: bool = True, scene_starts: list[float] | None = None,
              transition_sfx: Path | None = None, transition_db: float = -22.0,
              target_lufs: float = -14.0, true_peak_db: float = -1.5,
              bgm_mode: str = "full", intro_s: float = 8.0,
              outro_s: float = 12.0, fade_s: float = 2.5) -> dict:
    """Mix voice + optional ambient BGM + chapter transition SFX, then
    loudness-normalize to the YouTube target (default -14 LUFS, TP -1.5 dB).

    BGM loops via ``-stream_loop -1`` and is trimmed to the voice duration.
    With ``ducking=True`` the BGM is sidechain-compressed against the voice;
    transition SFX fires once per interior scene boundary (capped at 24).
    Output codec follows the extension (``.m4a`` -> AAC 192k, else MP3/lame
    192k) and the file is written atomically via a ``.pending`` temp + rename.
    """
    voice_audio = Path(voice_audio)
    out_audio = Path(out_audio)
    out_audio.parent.mkdir(parents=True, exist_ok=True)
    total_s = dur(voice_audio)

    ext = out_audio.suffix.lower()
    codec = (["-c:a", "aac", "-b:a", "192k"] if ext == ".m4a"
             else ["-c:a", "libmp3lame", "-b:a", "192k"])

    cmd: list[str] = ["ffmpeg", "-y", "-loglevel", "error",
                      "-i", str(voice_audio)]
    filters: list[str] = [
        "[0:a]aresample=24000,aformat=channel_layouts=mono[voice]",
    ]
    next_input = 1

    bgm_ok = bgm_path is not None and Path(bgm_path).is_file()
    if bgm_ok:
        bgm_path = Path(bgm_path)
        cmd += ["-stream_loop", "-1", "-i", str(bgm_path)]
        envelope = ""
        if bgm_mode == "intro_outro" and total_s > intro_s + outro_s + 2.0:
            t_out = total_s - outro_s
            intro_expr = "0"
            if intro_s > 0.5:
                fi = max(0.5, min(fade_s, intro_s * 0.5))
                intro_expr = f"if(lt(t,{intro_s - fi:.3f}),1,({intro_s:.3f}-t)/{fi:.3f})"
            outro_expr = "0"
            if outro_s > 0.5:
                fo = max(0.5, min(fade_s, outro_s * 0.5))
                outro_expr = (
                    f"if(lt(t,{t_out + fo:.3f}),(t-{t_out:.3f})/{fo:.3f},"
                    f"if(gt(t,{total_s - 1.0:.3f}),({total_s:.3f}-t),1))"
                )
            expr = f"if(lt(t,{intro_s:.3f}),{intro_expr},if(gt(t,{t_out:.3f}),{outro_expr},0))"
            envelope = f",volume='{expr}':eval=frame"
        filters.append(
            f"[{next_input}:a]atrim=0:{total_s:.3f},asetpts=PTS-STARTPTS,"
            f"aresample=24000,aformat=channel_layouts=mono,"
            f"volume={bgm_db}dB{envelope}[bgm_raw]"
        )
        next_input += 1
        if ducking:
            filters.append("[voice]asplit=2[v_sc][v_mix]")
            filters.append(
                "[bgm_raw][v_sc]sidechaincompress=threshold=0.02:ratio=6:"
                "attack=40:release=450:makeup=1[bgm_ducked]"
            )
            filters.append(
                "[v_mix][bgm_ducked]amix=inputs=2:duration=first:normalize=0[mixed]"
            )
        else:
            filters.append(
                "[voice][bgm_raw]amix=inputs=2:duration=first:normalize=0[mixed]"
            )
    else:
        filters.append("[voice]acopy[mixed]")

    final_label = "mixed"
    sfx_ok = transition_sfx is not None and Path(transition_sfx).is_file()
    if sfx_ok and scene_starts:
        bounds = sorted(
            float(t) for t in scene_starts if 0.2 < float(t) < total_s - 0.5
        )[:_MAX_TRANSITION_CUES]
        if bounds:
            sfx_path = Path(transition_sfx)
            cmd += ["-i", str(sfx_path)]
            n_cues = len(bounds)
            src = f"[{next_input}:a]"
            next_input += 1
            if n_cues > 1:
                split_labels = "".join(f"[s{i}]" for i in range(n_cues))
                filters.append(f"{src}asplit={n_cues}{split_labels}")
            mix_parts = ["[mixed]"]
            for i, t in enumerate(bounds):
                ms = int(t * 1000)
                source = f"[s{i}]" if n_cues > 1 else src
                filters.append(
                    f"{source}volume={transition_db}dB,adelay={ms}|{ms}[cue{i}]"
                )
                mix_parts.append(f"[cue{i}]")
            filters.append(
                f"{''.join(mix_parts)}amix=inputs={len(mix_parts)}:"
                "duration=first:normalize=0[mix_sfx]"
            )
            final_label = "mix_sfx"

    filters.append(
        f"[{final_label}]loudnorm=I={target_lufs}:TP={true_peak_db}:LRA=11,apad[norm]"
    )
    cmd += ["-filter_complex", ";".join(filters), "-map", "[norm]",
            *codec, "-t", f"{total_s:.3f}"]

    pending = out_audio.with_name(f".{out_audio.name}.pending{out_audio.suffix}")
    sh(shlex.join(cmd + [str(pending)]))
    pending.replace(out_audio)

    return {
        "audio": str(out_audio),
        "duration_s": round(dur(out_audio), 3),
        "lufs": loudness(out_audio),
        "bgm": str(bgm_path) if (bgm_path and bgm_path.is_file()) else None,
        "ducking": bool(bgm_path and bgm_path.is_file() and ducking),
    }


def mix_project_language(proj: Project, lang: str, timeline_path: Path,
                         out_audio: Path | None = None) -> dict:
    """Mix the finalized audio track for one language of a project.

    Reads the timeline JSON (``aligned`` voice path + ``scenes[].start``
    boundaries), merges ``proj.cfg["audio_mix"]`` with the language-specific
    override block, resolves relative ``bgm`` / ``transition_sfx`` through
    ``proj.p(...)``, and delegates to :func:`mix_track`.
    """
    timeline_path = Path(timeline_path)
    timeline = json.loads(timeline_path.read_text(encoding="utf-8"))
    entry = timeline["languages"][lang] if ("languages" in timeline and lang in timeline["languages"]) else timeline
    voice_audio = Path(entry["aligned"])
    scene_starts = [float(sc["start"]) for sc in timeline.get("scenes", [])
                    if "start" in sc]

    mix_cfg = dict(proj.cfg.get("audio_mix") or {})
    overrides = [
        mix_cfg.get(lang),
        (proj.cfg.get("languages", {}).get(lang, {}) or {}).get("audio_mix"),
    ]
    for override in overrides:
        if isinstance(override, dict):
            mix_cfg.update(override)
    mix_cfg.pop(lang, None)

    def _resolve(key: str) -> Path | None:
        val = mix_cfg.get(key)
        if not val:
            return None
        p = Path(os.path.expanduser(str(val)))
        if p.is_absolute():
            return p
        cand = Path(proj.p(str(val)))
        if cand.exists():
            return cand
        from .project import ROOT
        root_cand = ROOT / str(val)
        return root_cand if root_cand.exists() else cand

    bgm = _resolve("bgm")
    if bgm is None and mix_cfg.get("enabled", True):
        pad = proj.dir / "ambient_pad.wav"
        if not pad.is_file():
            generate_ambient_pad(pad)
        bgm = pad

    if out_audio is None:
        out_audio = proj.lang(lang).segments_dir / f"{proj.name}_{lang}_mix.m4a"

    return mix_track(
        voice_audio,
        Path(out_audio),
        bgm_path=bgm,
        bgm_db=float(mix_cfg.get("bgm_db", -28.0)),
        ducking=bool(mix_cfg.get("ducking", True)),
        scene_starts=scene_starts,
        transition_sfx=_resolve("transition_sfx"),
        transition_db=float(mix_cfg.get("transition_db", -22.0)),
        target_lufs=float(mix_cfg.get("target_lufs", -14.0)),
        true_peak_db=float(mix_cfg.get("true_peak_db", -1.5)),
        bgm_mode=str(mix_cfg.get("bgm_mode", "full")),
        intro_s=float(mix_cfg.get("intro_s", 8.0)),
        outro_s=float(mix_cfg.get("outro_s", 12.0)),
        fade_s=float(mix_cfg.get("fade_s", 2.5)),
    )