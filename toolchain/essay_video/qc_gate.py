"""Deterministic, zero-token pre-mux / pre-export quality gates (Gemini 4 Neon Rule #5).

Every check is pure ffprobe/ffmpeg introspection or a re-read of already-persisted
reports -- no LLM calls, no regeneration, no GPU. Individual checks return
structured {"ok": bool, ...} dicts with actionable retry hints; run_qc_gate
aggregates them per language, stamps work/qc_gate.json, and (optionally) raises
so the export step can refuse to run on a failing project.
"""
from __future__ import annotations

import json
import re
import subprocess
from pathlib import Path

from pipeline_ml import assemble

from . import schema, youtube
from .project import read_json, write_json

# A trailing silence shorter than this is a natural tail pad, not dead air.
TAIL_SILENCE_TOLERANCE_S = 0.6
_TRAILING_EPS_S = 0.05

# v0.2.0 retention & packaging guardrails
MAX_VIDEO_LOOP_RATIO = 0.30
MAX_STATIC_SHOT_S = 8.0
FIRST_30S_MAX_BEAT_S = 5.0
_NORM_STRIP_RE = re.compile(r"[\s\W_]+", re.UNICODE)


def _missing(path: Path) -> dict:
    return {"ok": False, "error": f"file not found: {path}"}


def check_av_sync(mp4_path: Path, *, max_drift_s: float = 0.15) -> dict:
    """Verify an MP4 carries both audio and video streams whose durations match."""
    path = Path(mp4_path)
    if not path.is_file():
        return _missing(path)
    try:
        streams = json.loads(subprocess.check_output(
            ["ffprobe", "-v", "error", "-show_streams", "-of", "json", str(path)]))["streams"]
    except (OSError, subprocess.SubprocessError, ValueError) as exc:
        return {"ok": False, "error": f"ffprobe failed: {exc}"}
    kinds = [s.get("codec_type") for s in streams]
    if "audio" not in kinds or "video" not in kinds:
        return {"ok": False,
                "error": f"missing audio or video stream (found: {sorted(set(map(str, kinds)))})"}
    durations: dict[str, float] = {}
    for stream in streams:
        kind = stream.get("codec_type")
        if kind not in ("audio", "video") or kind in durations:
            continue
        raw = stream.get("duration")
        if raw not in (None, "N/A", ""):
            try:
                durations[kind] = float(raw)
            except (TypeError, ValueError):
                pass
    if len(durations) < 2:
        # Some containers omit per-stream duration; fall back to format duration.
        try:
            fmt = float(subprocess.check_output(
                ["ffprobe", "-v", "error", "-show_entries", "format=duration",
                 "-of", "csv=p=0", str(path)]).strip())
            for kind in ("audio", "video"):
                durations.setdefault(kind, fmt)
        except (OSError, subprocess.SubprocessError, ValueError):
            pass
    if len(durations) < 2:
        return {"ok": False, "error": "stream duration metadata missing for audio or video"}
    drift = abs(durations["audio"] - durations["video"])
    return {
        "ok": drift <= max_drift_s,
        "audio_dur": round(durations["audio"], 3),
        "video_dur": round(durations["video"], 3),
        "drift_s": round(drift, 3),
        "max_drift_s": max_drift_s,
    }


def check_dead_silence(audio_path: Path, *, max_silence_s: float = 2.0, noise_db: float = -50.0) -> dict:
    """Flag interior dead air longer than max_silence_s.

    Uses assemble.silences (ffmpeg silencedetect). A trailing gap at the very end
    shorter than TAIL_SILENCE_TOLERANCE_S is a natural tail pad and is ignored.
    """
    path = Path(audio_path)
    if not path.is_file():
        return _missing(path)
    try:
        duration, gaps = assemble.silences(path, noise_db=noise_db, min_sil=max_silence_s)
    except (OSError, RuntimeError, ValueError) as exc:
        return {"ok": False, "error": f"silencedetect failed: {exc}"}
    dead = []
    for start, end in gaps:
        length = end - start
        trailing = end >= duration - _TRAILING_EPS_S
        if trailing and length < TAIL_SILENCE_TOLERANCE_S:
            continue
        if length > max_silence_s:
            dead.append({"start": round(start, 2), "end": round(end, 2),
                         "length_s": round(length, 2), "trailing": trailing})
    return {
        "ok": not dead,
        "duration_s": round(duration, 3),
        "max_silence_s": max_silence_s,
        "noise_db": noise_db,
        "silences": [[round(s, 2), round(e, 2)] for s, e in gaps],
        "dead_air": dead,
    }


def check_loudness(audio_path: Path, *, target_lufs: float = -14.0, tolerance_lu: float = 3.0) -> dict:
    """Integrated loudness must sit within tolerance of target (default -14 LUFS ±3)."""
    path = Path(audio_path)
    if not path.is_file():
        return _missing(path)
    try:
        lufs = assemble.loudness(path)
    except (OSError, RuntimeError, ValueError) as exc:
        return {"ok": False, "error": f"ebur128 measurement failed: {exc}"}
    if lufs is None:
        return {"ok": False, "error": "could not measure integrated loudness (empty or unreadable audio?)"}
    delta = lufs - target_lufs
    return {
        "ok": abs(delta) <= tolerance_lu,
        "lufs": round(lufs, 1),
        "target_lufs": target_lufs,
        "tolerance_lu": tolerance_lu,
        "delta_lu": round(delta, 1),
    }


def check_speech_reports(root: Path, lang: str, *, min_score: float = 0.80, min_tail: float = 0.55) -> dict:
    """Re-read persisted ASR reports; every weak segment gets an exact TTS retry hint."""
    root = Path(root)
    directory = root / "work" / "speech" / lang
    reports = sorted(directory.glob("*.json")) if directory.is_dir() else []
    if not reports:
        return {"ok": True, "lang": lang, "scanned": 0, "skipped": True, "failed": [],
                "note": f"no ASR reports under work/speech/{lang} (speech step not run yet)"}
    project_id = root.name
    failed = []
    scanned = 0
    for report_path in reports:
        scanned += 1
        try:
            data = read_json(report_path)
        except (OSError, ValueError) as exc:
            failed.append({"segment": report_path.stem, "score": None, "tail_score": None,
                           "error": f"unreadable report: {exc}",
                           "hint": f"videoctl run {project_id} --steps tts --only {lang}/{report_path.stem}"})
            continue
        sid = str(data.get("id") or report_path.stem)
        score = tail = None
        for key, raw in (("score", data.get("score")), ("tail_score", data.get("tail_score"))):
            try:
                value = float(raw) if raw is not None else None
            except (TypeError, ValueError):
                value = None
            if key == "score":
                score = value
            else:
                tail = value
        weak = ((score is not None and score < min_score)
                or (tail is not None and tail < min_tail)
                or data.get("passed") is False)
        if weak:
            failed.append({"segment": sid, "score": score, "tail_score": tail,
                           "hint": f"videoctl run {project_id} --steps tts --only {lang}/{sid}"})
    return {
        "ok": not failed,
        "lang": lang,
        "scanned": scanned,
        "min_score": min_score,
        "min_tail": min_tail,
        "failed": failed,
    }


def _normalize_for_overlap(text: str) -> str:
    return _NORM_STRIP_RE.sub("", str(text or "")).lower()


def _is_title_parroted(title: str, opener: str) -> bool:
    """Detect when the opening sentence verbatim repeats the video title."""
    t_norm = _normalize_for_overlap(title)
    o_norm = _normalize_for_overlap(opener)
    if len(t_norm) < 6 or len(o_norm) < 6:
        return False
    # Exact prefix/substring match against the opening sentence
    first_sent = re.split(r"[。！？.!?]", str(opener or ""), maxsplit=1)[0]
    f_norm = _normalize_for_overlap(first_sent)
    if t_norm in f_norm or (len(f_norm) >= 10 and f_norm in t_norm):
        return True
    # High token/character overlap check for slightly tweaked repeats
    if o_norm.startswith(t_norm[: min(len(t_norm), 14)]):
        return True
    return False


def check_packaging_rules(
    root: Path,
    langs: list[str],
    *,
    max_video_loop_ratio: float = MAX_VIDEO_LOOP_RATIO,
    max_static_shot_s: float = MAX_STATIC_SHOT_S,
) -> dict:
    """Zero-token checks for v0.2.0 retention/packaging rules.

    Hard errors (must fix before export):
    - Card content missing a target language (prevents English titles on Chinese video).
    - Opening scene verbatim repeats the episode title.
    - Title starts with an episode-number prefix like '[EP 5]'.

    Warnings (advisory until pipeline pacing is tuned):
    - High video_loop share (>30% of scenes) or unslotted scenes lacking infographic cards.
    - Static scenes exceeding max_static_shot_s (when timeline files exist).
    """
    root = Path(root)
    sb_path = root / "plan" / "storyboard.json"
    if not sb_path.is_file():
        return {"ok": True, "skipped": True, "errors": [], "warnings": []}
    sb = read_json(sb_path)
    scenes = sb.get("scenes") or []
    titles = sb.get("titles") or {}
    errors: list[str] = []
    warnings: list[str] = []

    for lang in langs:
        title = str(titles.get(lang) or "").strip()
        if title and youtube.has_episode_prefix(title):
            errors.append(
                f"{lang}/title: starts with episode prefix ({title[:30]!r}); move EP number to description/playlist"
            )
        if scenes and title:
            opener = str((scenes[0].get("text") or {}).get(lang) or "").strip()
            if opener and _is_title_parroted(title, opener):
                errors.append(
                    f"{lang}/hook: s01 repeats the title verbatim ({opener[:40]!r}); lead with a concrete tension/question"
                )
        for sc in scenes:
            sid = sc.get("id", "?")
            card = sc.get("card") or {}
            content_map = card.get("content") or {}
            if content_map and lang not in content_map:
                avail = ", ".join(sorted(content_map.keys()))
                errors.append(
                    f"{sid}/{lang}: card.content missing language {lang!r} (available: {avail})"
                )

    if scenes:
        loop_count = sum(1 for sc in scenes if sc.get("bg_mode") == "video_loop")
        loop_ratio = loop_count / len(scenes)
        if loop_ratio > max_video_loop_ratio:
            warnings.append(
                f"visual_mix: video_loop scenes {loop_count}/{len(scenes)} ({loop_ratio:.0%}) "
                f"> target {max_video_loop_ratio:.0%}; prefer infographic cards for abstract concepts"
            )
        info_count = sum(
            1 for sc in scenes
            if ((sc.get("card") or {}).get("type") in schema.INFOGRAPHIC_CARD_TYPES)
        )
        if info_count == 0 and len(scenes) >= 4:
            warnings.append(
                "visual_mix: zero infographic cards (TwoColumnCompare/StatChart/BigNumberCard/QuadrantChart/FlowDiagram)"
            )

    # Check scene durations against pacing target when timeline exists
    for lang in langs:
        tl_path = None
        for cand in (
            root / "work" / "render" / f"timeline_{lang}.json",
            root / f"timeline_{lang}.json",
            root / "work" / "youtube_shared" / "timeline_slot.json",
        ):
            if cand.is_file():
                tl_path = cand
                break
        if tl_path is None:
            continue
        try:
            tl = read_json(tl_path)
        except (OSError, ValueError):
            continue
        spec_by_id = {sc.get("id"): sc for sc in scenes}
        for tl_sc in tl.get("scenes") or []:
            sid = tl_sc.get("id", "")
            slot_s = float(tl_sc.get("slot") or tl_sc.get("duration") or 0.0)
            sc_spec = spec_by_id.get(sid) or {}
            has_slots = bool(sc_spec.get("slots"))
            ctype = (sc_spec.get("card") or {}).get("type", "")
            is_infographic = ctype in schema.INFOGRAPHIC_CARD_TYPES
            if slot_s > max_static_shot_s and not has_slots and not is_infographic:
                card_content = ((sc_spec.get("card") or {}).get("content") or {}).get(lang) or {}
                beats = card_content.get("beats") or []
                if ctype == "TitleCard" and beats:
                    starts = [
                        float(b["at_s"]) if b.get("at_s") is not None else (slot_s * i / len(beats))
                        for i, b in enumerate(beats)
                    ]
                    max_gap = max(
                        (starts[i + 1] if i + 1 < len(starts) else slot_s) - starts[i]
                        for i in range(len(starts))
                    )
                    if max_gap > max_static_shot_s:
                        warnings.append(
                            f"{lang}/{sid}: TitleCard beat gap {max_gap:.1f}s > {max_static_shot_s:.0f}s "
                            f"(add another beat to keep opening pacing brisk)"
                        )
                    continue
                warnings.append(
                    f"{lang}/{sid}: static {sc_spec.get('bg_mode', 'solid')}/{ctype or 'none'} "
                    f"lasts {slot_s:.1f}s > {max_static_shot_s:.0f}s (add slots or an infographic card)"
                )

    return {
        "ok": not errors,
        "errors": errors,
        "warnings": warnings,
    }


def check_storyboard_contract(root: Path, *, max_new_loops: int = 5) -> dict:
    """plan/storyboard.json must still satisfy schema.validate_storyboard (card + loop caps)."""
    root = Path(root)
    path = root / "plan" / "storyboard.json"
    if not path.is_file():
        return {"ok": True, "skipped": True, "note": "no plan/storyboard.json to validate"}
    try:
        raw = read_json(path)
        schema.validate_storyboard(raw, max_new_loops=max_new_loops)
    except Exception as exc:  # pydantic ValidationError and ValueError both land here
        return {"ok": False, "error": str(exc)}
    return {"ok": True, "scenes": len(raw.get("scenes") or []), "max_new_loops": max_new_loops}


def _rendered_video(root: Path, proj, lang: str) -> Path | None:
    """Locate video/<name>_<lang>.mp4 whether proj.dir is the project root or work/render."""
    name = f"{proj.name}_{lang}.mp4"
    for base in (Path(proj.dir) / "video", root / "work" / "render" / "video"):
        candidate = base / name
        if candidate.is_file():
            return candidate
    return None


def _mixed_audio(proj, lang: str) -> Path | None:
    """Locate the mixed or aligned audio for a language."""
    for tl_cand in (Path(proj.dir) / f"timeline_{lang}.json", Path(proj.dir) / "timeline.json"):
        if tl_cand.is_file():
            try:
                tl = json.loads(tl_cand.read_text(encoding="utf-8"))
                entry = tl.get("languages", {}).get(lang, tl)
                mixed = entry.get("mixed")
                if mixed and Path(mixed).is_file():
                    return Path(mixed)
            except Exception:
                pass
    segments = Path(proj.lang(lang).segments_dir)
    for suffix in (f"{proj.name}_{lang}_mix.mp3", f"{proj.name}_{lang}_mix.m4a",
                   f"{proj.name}_{lang}_aligned.mp3", f"{proj.name}_{lang}_final.mp3"):
        candidate = segments / suffix
        if candidate.is_file():
            return candidate
    return None


def run_qc_gate(
    root: Path,
    proj,
    *,
    langs: list[str] | None = None,
    strict_av_s: float = 0.15,
    check_audio_lufs: bool = True,
    max_silence_s: float = 2.0,
    raise_on_fail: bool = False,
) -> dict:
    """Aggregate all gates for a project; stamp work/qc_gate.json.

    proj is a pipeline_ml.config.Project (typically built via __main__.media(root)).
    Returns {"passed", "errors", "warnings", "checks"}; raises ValueError only when
    raise_on_fail=True and the gate did not pass.
    """
    root = Path(root)
    langs = list(langs) if langs else list(proj.langs)
    checks: dict = {}
    errors: list[str] = []
    warnings: list[str] = []

    storyboard = check_storyboard_contract(root)
    checks["storyboard"] = storyboard
    if not storyboard["ok"]:
        errors.append(f"storyboard: {storyboard.get('error')}")

    packaging = check_packaging_rules(root, langs)
    checks["packaging"] = packaging
    errors.extend(packaging.get("errors", []))
    warnings.extend(packaging.get("warnings", []))

    for lang in langs:
        entry: dict = {}
        if lang not in proj.langs:
            entry["ok"] = False
            errors.append(f"{lang}: not a configured language of this project")
            checks[lang] = entry
            continue

        video = _rendered_video(root, proj, lang)
        if video is None:
            entry["av_sync"] = {"ok": True, "skipped": True,
                                "note": f"video/{proj.name}_{lang}.mp4 not rendered yet"}
            warnings.append(f"{lang}: no rendered video yet, av_sync skipped")
        else:
            av = check_av_sync(video, max_drift_s=strict_av_s)
            entry["av_sync"] = av
            if not av["ok"]:
                detail = av.get("error") or (
                    f"audio/video drift {av['drift_s']}s > {strict_av_s}s "
                    f"({av['audio_dur']}s vs {av['video_dur']}s)")
                errors.append(f"{lang}/av_sync: {detail} [{video.name}]")

        audio = _mixed_audio(proj, lang)
        if audio is None:
            skip = {"ok": True, "skipped": True, "note": "no aligned or mixed audio yet"}
            entry["dead_silence"] = dict(skip)
            entry["loudness"] = dict(skip)
            warnings.append(f"{lang}: no aligned/mixed audio yet, silence and loudness skipped")
        else:
            mix_cfg = proj.cfg.get("audio_mix") or {}
            bgm_mode = str(mix_cfg.get("bgm_mode", "full"))
            eff_max_silence = float(mix_cfg.get("max_silence_s", max_silence_s))
            if proj.cfg.get("timeline") == "scene_slot" and bgm_mode != "full":
                eff_max_silence = max(eff_max_silence, 8.5)
            sil = check_dead_silence(audio, max_silence_s=eff_max_silence)
            entry["dead_silence"] = sil
            if not sil["ok"]:
                gaps = "; ".join(f"{g['start']:.1f}-{g['end']:.1f}s ({g['length_s']:.1f}s)"
                                 for g in sil["dead_air"][:3])
                extra = len(sil["dead_air"]) - 3
                detail = f"dead air > {eff_max_silence}s at {gaps}" + (f" (+{extra} more)" if extra > 0 else "")
                errors.append(f"{lang}/dead_silence: {detail} [{audio.name}]")
            if check_audio_lufs:
                loud = check_loudness(audio)
                entry["loudness"] = loud
                if not loud["ok"]:
                    detail = loud.get("error") or (
                        f"{loud['lufs']} LUFS vs target {loud['target_lufs']} "
                        f"±{loud['tolerance_lu']} (delta {loud['delta_lu']:+.1f} LU)")
                    errors.append(f"{lang}/loudness: {detail} [{audio.name}]")

        speech = check_speech_reports(root, lang)
        entry["speech_reports"] = speech
        if speech.get("skipped"):
            warnings.append(f"{lang}: no ASR reports yet (run the speech step before export)")
        for item in speech.get("failed", []):
            if item["score"] is not None:
                detail = f"score={item['score']} tail={item['tail_score']}"
            else:
                detail = item.get("error", "ASR report failed QC")
            errors.append(f"{lang}/speech {item['segment']}: {detail}. Fix: {item['hint']}")
        checks[lang] = entry

    report = {
        "passed": not errors,
        "errors": errors,
        "warnings": warnings,
        "checks": checks,
    }
    report_path = root / "work" / "qc_gate.json"
    write_json(report_path, report)
    print(f"QC_GATE {'PASS' if report['passed'] else 'FAIL'} "
          f"errors={len(errors)} warnings={len(warnings)} -> {report_path}")
    if raise_on_fail and not report["passed"]:
        raise ValueError("QC gate failed:\n  " + "\n".join(errors))
    return report