"""Audio-first Remotion renderer with per-scene content-hash caching."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

from pipeline_ml import video as legacy_video
from pipeline_ml.config import Project

from . import loops, project as proj_mod, schema

# Ensure Node/npm/npx are found even under minimal non-interactive PATH
_NVM_BIN = sorted((Path.home() / ".nvm" / "versions" / "node").glob("*/bin"), reverse=True)


def _remotion_env() -> dict[str, str]:
    env = os.environ.copy()
    extra = [str(p) for p in _NVM_BIN if p.is_dir()]
    if extra:
        env["PATH"] = ":".join(extra) + ":" + env.get("PATH", "")
    return env


def _probe_loop_frames(path: Path, fps: int) -> int:
    """Frames in a loop clip at render fps (for TSX-side seamless looping)."""
    try:
        out = subprocess.run(
            ["ffprobe", "-v", "error", "-show_entries", "format=duration",
             "-of", "json", str(path)],
            capture_output=True, text=True, timeout=30, check=True,
        ).stdout
        dur = float(json.loads(out)["format"]["duration"])
        return max(1, int(round(dur * fps)))
    except Exception:
        return 0


def remotion_root() -> Path:
    for candidate in (
        proj_mod.ROOT / "remotion",
        proj_mod.TOOLCHAIN.parent / "remotion",
    ):
        if (candidate / "package.json").is_file():
            return candidate
    raise FileNotFoundError("Missing remotion/ workspace directory")


def find_browser_executable() -> str | None:
    """Auto-detect local Chromium / headless shell so Remotion runs offline."""
    override = os.environ.get("REMOTION_CHROME_EXECUTABLE", "").strip()
    if override and Path(override).is_file():
        return override
    ms_pw = Path.home() / ".cache" / "ms-playwright"
    if ms_pw.is_dir():
        patterns = (
            "chromium_headless_shell-*/chrome-linux*/headless_shell",
            "chromium_headless_shell-*/chrome-*/chrome-headless-shell",
            "chromium-*/chrome-linux*/chrome",
        )
        for pat in patterns:
            hits = sorted(ms_pw.glob(pat), reverse=True)
            for h in hits:
                if h.is_file() and os.access(h, os.X_OK):
                    return str(h)
    for bin_name in ("chromium", "chromium-browser", "google-chrome"):
        found = shutil.which(bin_name)
        if found:
            return found
    return None


def remotion_available() -> bool:
    try:
        root = remotion_root()
    except FileNotFoundError:
        return False
    return (root / "node_modules" / ".bin" / "remotion").exists() or bool(
        shutil.which("npx", path=_remotion_env().get("PATH"))
    )


def _load_cues_by_scene(proj: Project, lang: str, timeline: dict) -> dict[str, list[dict]]:
    """Map sentence cues into scene-relative timestamps for Remotion SubtitleOverlay."""
    tl_scenes = timeline.get("scenes") or []
    lang_cfg = proj.cfg.get("languages", {}).get(lang) or {}
    cues_rel = lang_cfg.get("sentence_cues")
    if not cues_rel:
        return {}
    cues_path = proj.p(cues_rel)
    if not cues_path.is_file():
        return {}
    lang_speed = float(lang_cfg.get("speed", 1.0))
    by_seg = json.loads(cues_path.read_text(encoding="utf-8"))
    # Scene->segment ids come from project config; the shared timeline only
    # carries per-language cue spans (languages.<lang>.cues: [{id,start,end}]),
    # not a per-scene segments list. Fall back to those spans for seg starts.
    seg_ids_by_scene: dict[str, list[str]] = {}
    for s in proj.cfg.get("scenes") or []:
        if isinstance(s, dict) and s.get("id"):
            seg_ids_by_scene[str(s["id"])] = [
                str(x) for x in ((s.get("segments") or {}).get(lang) or [])
            ]
    lang_cues = ((timeline.get("languages") or {}).get(lang) or {}).get("cues") or []
    cue_span_by_id = {
        str(c["id"]): c
        for c in lang_cues
        if isinstance(c, dict) and c.get("id") is not None
    }
    out: dict[str, list[dict]] = {}
    for sc in tl_scenes:
        sid = sc["id"]
        sc_start = float(sc["start"])
        items: list[dict] = []
        raw_segs = sc.get("segments") or seg_ids_by_scene.get(sid) or []
        for seg in raw_segs:
            if isinstance(seg, dict):
                seg_id = str(seg["id"])
                seg_start = float(
                    seg.get("start", cue_span_by_id.get(seg_id, {}).get("start", sc_start))
                )
            else:
                seg_id = str(seg)
                seg_start = float(cue_span_by_id.get(seg_id, {}).get("start", sc_start))
            for c in by_seg.get(seg_id, []):
                rel_s = max(0.0, seg_start + float(c["start"]) / lang_speed - sc_start)
                rel_e = max(rel_s + 0.1, seg_start + float(c["end"]) / lang_speed - sc_start)
                items.append({"start": round(rel_s, 3), "end": round(rel_e, 3), "text": c["text"]})
        out[sid] = items
    return out


def _default_card_for_scene(
    proj: Project,
    sb: schema.Storyboard | None,
    sc_spec: schema.SceneSpec | None,
    sid: str,
    lang: str,
    index: int,
    has_image: bool,
    *,
    allow_cross_lang_fallback: bool = False,
) -> tuple[str, dict[str, Any]]:
    if sc_spec and sc_spec.card:
        content_map = sc_spec.card.content or {}
        if lang in content_map:
            return sc_spec.card.type, content_map[lang].model_dump()
        if content_map:
            if allow_cross_lang_fallback:
                c = (content_map.get(sb.master) if sb else None) or next(iter(content_map.values()))
                return sc_spec.card.type, c.model_dump()
            avail = ", ".join(sorted(content_map.keys()))
            raise ValueError(
                f"{sid}: card.content missing language {lang!r} (available: {avail}). "
                f"Add '{lang}' content in plan/storyboard.json to prevent cross-language overlays."
            )
    raw_text = ""
    if sc_spec:
        raw_text = sc_spec.text.get(lang) or (
            next(iter(sc_spec.text.values()), "") if allow_cross_lang_fallback else ""
        )
    if index == 0:
        headline = (sb.titles.get(lang) if sb else "") or proj.cfg.get("title") or raw_text
        return "TitleCard", {"kicker": "", "headline": headline, "max_duration_s": 4.0}
    if has_image:
        return "ImageBackdrop", {"caption": ""}
    short = " ".join(raw_text.split())[:60]
    return "QuoteCard", {"quote": short}


def _project_root(proj: Project) -> Path:
    if proj.dir.name == "render" and proj.dir.parent.name == "work":
        return proj.dir.parents[1]
    return proj.dir


def build_language_props(
    proj: Project,
    lang: str,
    timeline: dict[str, Any],
    *,
    staging_dir: Path,
) -> dict[str, Any]:
    """Build validated Remotion EpisodeProps for one language timeline."""
    v = proj.video
    width, height, fps = int(v["width"]), int(v["height"]), int(v["fps"])
    proj_root = _project_root(proj)
    sb_path = proj_root / "plan" / "storyboard.json"
    sb: schema.Storyboard | None = None
    if sb_path.is_file():
        sb = schema.validate_storyboard(proj_mod.read_json(sb_path), strict_overflow=False)
    spec_by_id = {s.id: s for s in sb.scenes} if sb else {}

    tl_scenes = timeline["scenes"]
    gap = float(timeline.get("gap", 0.0))
    cues_by_scene = _load_cues_by_scene(proj, lang, timeline)

    theme_cfg = {**(sb.theme if sb else {}), **(proj.cfg.get("theme") or {})}
    theme = {
        "background": str(theme_cfg.get("background", "#0B0E14")),
        "surface": str(theme_cfg.get("surface", "#131924")),
        "accent": str(theme_cfg.get("accent", "#F5A623")),
        "text": str(theme_cfg.get("text", "#EEF2F7")),
        "muted": str(theme_cfg.get("muted", "#94A3B8")),
        "showSubtitles": bool(theme_cfg.get("show_subtitles", True)),
        "showProgressBar": bool(theme_cfg.get("show_progress_bar", False)),
    }

    staging_dir.mkdir(parents=True, exist_ok=True)
    scenes_props: list[dict[str, Any]] = []
    for idx, tl_sc in enumerate(tl_scenes):
        sid = tl_sc["id"]
        slot = float(tl_sc["slot"]) + (gap if idx < len(tl_scenes) - 1 else 0.0)
        duration_frames = max(1, int(round(slot * fps)))
        sc_spec = spec_by_id.get(sid)
        imgs = legacy_video.scene_images(proj, sid)
        card_type, card_payload = _default_card_for_scene(
            proj, sb, sc_spec, sid, lang, idx, bool(imgs)
        )
        # Bilingual secondary headline (scheme 2): on the designated render
        # language only, echo the secondary language's short card title under
        # the main title. Set `video.secondary_lang` plus optionally
        # `video.secondary_on` (defaults to the project master language;
        # e.g. English-primary pictures with a Chinese secondary line set
        # secondary_on: en while master stays zh for timeline pacing).
        sec_lang = str(v.get("secondary_lang") or "")
        master_lang = str(proj.cfg.get("master") or lang)
        sec_on = str(v.get("secondary_on") or master_lang)
        if (
            sec_lang
            and sec_lang != lang
            and lang == sec_on
            and sc_spec
            and sc_spec.card
        ):
            sec_content = (sc_spec.card.content or {}).get(sec_lang)
            if sec_content is not None:
                sec_text = (
                    sec_content.headline or sec_content.chart_title or sec_content.quote or ""
                )
                main_text = (
                    card_payload.get("headline")
                    or card_payload.get("chart_title")
                    or card_payload.get("quote")
                    or ""
                )
                if sec_text and sec_text != main_text:
                    card_payload["secondary_headline"] = sec_text

        bg_mode = sc_spec.bg_mode if sc_spec else ("image" if imgs else "solid")
        bg_src = ""
        bg_srcs: list[str] = []
        bg_slots: list[dict[str, Any]] = []
        bg_assets_for_hash: list[str] = []
        bg_loop_frames = 0

        if bg_mode == "video_loop":
            local_loop = proj.images_dir / "loops" / f"{sid}.mp4"
            resolved = local_loop if local_loop.is_file() else (
                loops.resolve_loop(
                    sc_spec.loop_asset if sc_spec else "",
                    tag=sc_spec.loop_tag if sc_spec else "",
                )
            )
            if resolved and resolved.is_file():
                rel = Path("loops") / f"{sid}.mp4"
                dst = staging_dir / rel
                dst.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(resolved, dst)
                bg_src = rel.as_posix()
                bg_assets_for_hash.append(f"{resolved.name}:{resolved.stat().st_size}")
                bg_loop_frames = _probe_loop_frames(resolved, fps)
                # Slot-based rendering: animation slot + sentence-aligned image slots.
                slots_cfg = getattr(sc_spec, "slots", None) if sc_spec else None
                if slots_cfg:
                    bg_assets_for_hash.append("slots:" + json.dumps(
                        [[s.get("type"), s.get("start"), s.get("end"), s.get("src")] for s in slots_cfg]))
                    img_idx = 0
                    n_slots = len(slots_cfg)
                    for si, sl in enumerate(slots_cfg):
                        sl_type = sl.get("type", "image")
                        st = float(sl.get("start", 0.0))
                        en = float(sl.get("end", st))
                        sf = max(0, int(round(st * fps)))
                        df = max(1, int(round((en - st) * fps)))
                        if si == n_slots - 1:
                            df = max(1, duration_frames - sf)
                        if sl_type == "animation":
                            slot_rel = bg_src
                            slot_frames = bg_loop_frames
                            slot_src_name = sl.get("src")
                            if slot_src_name:
                                cand = proj.images_dir / "loops" / Path(str(slot_src_name)).name
                                if not cand.is_file():
                                    cand = loops.resolve_loop(str(slot_src_name)) or cand
                                if cand.is_file():
                                    rel_s = Path("loops") / f"{sid}_{cand.name}"
                                    dst_s = staging_dir / rel_s
                                    dst_s.parent.mkdir(parents=True, exist_ok=True)
                                    shutil.copy2(cand, dst_s)
                                    slot_rel = rel_s.as_posix()
                                    slot_frames = _probe_loop_frames(cand, fps)
                                    bg_assets_for_hash.append(f"{cand.name}:{cand.stat().st_size}")
                                else:
                                    bg_assets_for_hash.append(f"MISSING_SLOT_SRC:{slot_src_name}")
                            entry = {"kind": "loop", "src": slot_rel,
                                     "startFrame": sf, "durFrames": df}
                            if slot_frames:
                                entry["loopFrames"] = slot_frames
                            bg_slots.append(entry)
                            continue
                        img_idx += 1
                        img_name = f"slot_{img_idx:02d}.jpg"
                        img_path = proj.images_dir / "final" / sid / img_name
                        if img_path.is_file():
                            rel_img = Path("images") / f"{sid}_{img_name}"
                            dst_img = staging_dir / rel_img
                            dst_img.parent.mkdir(parents=True, exist_ok=True)
                            shutil.copy2(img_path, dst_img)
                            bg_slots.append({"kind": "image", "src": rel_img.as_posix(),
                                             "startFrame": sf, "durFrames": df})
                            bg_assets_for_hash.append(
                                f"{img_name}:{int(img_path.stat().st_mtime)}:{img_path.stat().st_size}")
                        else:
                            bg_slots.append({"kind": "loop", "src": bg_src,
                                             "startFrame": sf, "durFrames": df})
                            bg_assets_for_hash.append(f"MISSING_SLOT:{sid}:{img_idx}")
                    # All-animation slot layouts are valid: each animation slot
                    # carries its own clip (slot "src") or the scene loop.
            else:
                bg_mode = "solid"
        elif bg_mode == "image" and imgs:
            for img in imgs:
                rel = Path("images") / f"{sid}_{img.name}"
                dst = staging_dir / rel
                dst.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(img, dst)
                bg_srcs.append(rel.as_posix())
                bg_assets_for_hash.append(f"{img.name}:{int(img.stat().st_mtime)}:{img.stat().st_size}")
            if bg_srcs:
                bg_src = bg_srcs[0]
        elif bg_mode == "image" and not imgs:
            bg_mode = "solid"

        cues = cues_by_scene.get(sid, [])
        chapter_text = (
            ((getattr(sc_spec, "chapter_titles", None) or {}).get(lang) if sc_spec else None)
            or (sc_spec.chapter if sc_spec and sc_spec.chapter else sid.upper())
        )
        chash = schema.scene_content_hash(
            scene_id=sid,
            lang=lang,
            duration_frames=duration_frames,
            fps=fps,
            width=width,
            height=height,
            card_type=card_type,
            card_payload=card_payload,
            bg_mode=bg_mode,
            bg_assets=bg_assets_for_hash,
            cues=cues,
            theme=theme,
            chapter=chapter_text,
        )
        scenes_props.append({
            "id": sid,
            "chapter": chapter_text,
            "durationInFrames": duration_frames,
            "startSec": float(tl_sc.get("start", 0.0)),
            "cardType": card_type,
            "card": card_payload,
            "bgMode": bg_mode,
            "bgSrc": bg_src,
            "bgSrcs": bg_srcs,
            "bgSlots": bg_slots,
            "motion": bool(v.get("motion", False)),
            "cues": cues,
            "_hash": chash,
        })
        if bg_loop_frames:
            scenes_props[-1]["bgLoopFrames"] = bg_loop_frames

    return {
        "lang": lang,
        "title": (sb.titles.get(lang) if sb else "") or proj.cfg.get("title", proj.name),
        "fps": fps,
        "width": width,
        "height": height,
        "theme": theme,
        "scenes": scenes_props,
    }


def _ensure_bundle(r_root: Path, bundle_dir: Path, public_dir: Path) -> Path:
    """Bundle Remotion once per render pass so scene renders skip webpack startup."""
    env = _remotion_env()
    cmd = [
        "npx", "remotion", "bundle", "src/index.ts",
        "--out-dir", str(bundle_dir),
        "--public-dir", str(public_dir),
    ]
    subprocess.run(cmd, cwd=r_root, env=env, check=True)
    return bundle_dir


def _render_scene_clip(
    r_root: Path,
    bundle_dir: Path,
    staging_dir: Path,
    props: dict[str, Any],
    idx: int,
    sc: dict[str, Any],
    clip: Path,
    chapters: list[str],
    total: int,
    browser: str | None,
    env: dict[str, str],
) -> None:
    """Render one scene clip via a dedicated Remotion subprocess."""
    sc_clean = {k: val for k, val in sc.items() if k != "_hash"}
    clip_props = {
        "lang": props["lang"],
        "fps": props["fps"],
        "width": props["width"],
        "height": props["height"],
        "sceneIndex": idx,
        "totalScenes": total,
        "chapterLabels": chapters,
        "theme": props["theme"],
        "scene": sc_clean,
    }
    cprops_path = staging_dir / f"_scene_{sc['id']}.json"
    proj_mod.write_json(cprops_path, clip_props)
    pending = clip.with_suffix(".pending.mp4")
    cmd = [
        "npx", "remotion", "render", str(bundle_dir), "SceneClip", str(pending),
        f"--props={cprops_path}",
        "--codec=h264",
        "--pixel-format=yuv420p",
        "--muted",
        "--log=error",
    ]
    if browser:
        cmd.append(f"--browser-executable={browser}")
    subprocess.run(cmd, cwd=r_root, env=env, check=True)
    pending.replace(clip)
    print(f"[remotion {props['lang']}] {sc['id']}: rendered {sc['durationInFrames']}f ({sc['cardType']})", flush=True)


def render_language_video(
    proj: Project,
    lang: str,
    timeline: dict[str, Any],
    *,
    audio_path: Path | None = None,
    only_scenes: list[str] | None = None,
) -> dict[str, Any]:
    """Render one language edition using per-scene cached Remotion clips + FFmpeg mux."""
    r_root = remotion_root()
    out_dir = proj.dir / "video"
    cache_dir = out_dir / "remotion_cache"
    staging_dir = proj.dir / f"remotion_public_{lang}"
    bundle_dir = proj.dir / f"remotion_bundle_{lang}"
    cache_dir.mkdir(parents=True, exist_ok=True)
    staging_dir.mkdir(parents=True, exist_ok=True)

    props = build_language_props(proj, lang, timeline, staging_dir=staging_dir)
    props_path = proj.dir / f"remotion_props_{lang}.json"
    proj_mod.write_json(props_path, props)

    scenes = props["scenes"]
    total = len(scenes)
    chapters = [s["chapter"] for s in scenes]
    browser = find_browser_executable()
    env = _remotion_env()

    need_render: list[tuple[int, dict[str, Any], Path]] = []
    clip_paths: list[Path] = []
    for idx, sc in enumerate(scenes):
        clip = cache_dir / f"{lang}_{sc['id']}_{sc['_hash']}.mp4"
        clip_paths.append(clip)
        if only_scenes and sc["id"] not in only_scenes and clip.is_file() and clip.stat().st_size > 0:
            continue
        if not clip.is_file() or clip.stat().st_size == 0 or (only_scenes and sc["id"] in only_scenes):
            need_render.append((idx, sc, clip))

    if need_render:
        _ensure_bundle(r_root, bundle_dir, staging_dir)
        # Scene-level parallelism: each remotion render is an independent subprocess
        # (own Chrome + own pending file), so scenes can render concurrently.
        # Cap workers to keep Chrome instances within RAM/CPU headroom.
        workers = max(1, min(len(need_render), int(os.cpu_count() or 4) // 4))
        if workers == 1:
            todo = list(need_render)
            for idx, sc, clip in todo:
                _render_scene_clip(
                    r_root, bundle_dir, staging_dir, props, idx, sc, clip,
                    chapters, total, browser, env,
                )
        else:
            with ThreadPoolExecutor(max_workers=workers) as pool:
                futs = [
                    pool.submit(
                        _render_scene_clip,
                        r_root, bundle_dir, staging_dir, props, idx, sc, clip,
                        chapters, total, browser, env,
                    )
                    for idx, sc, clip in need_render
                ]
                for f in futs:
                    f.result()
    else:
        print(f"[remotion {lang}] all {total} scenes cached", flush=True)

    lst = out_dir / f"_{lang}_remotion_list.txt"
    lst.write_text("\n".join(f"file '{p.resolve()}'" for p in clip_paths) + "\n", encoding="utf-8")
    silent = out_dir / f"{proj.name}_{lang}_silent.mp4"
    pending_silent = silent.with_suffix(".pending.mp4")
    subprocess.run(
        ["ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", str(lst), "-c", "copy", str(pending_silent)],
        check=True,
    )
    pending_silent.replace(silent)

    final_audio = audio_path or Path(timeline["aligned"])
    out_mp4 = out_dir / f"{proj.name}_{lang}.mp4"
    options = proj.cfg.get("languages", {}).get(lang, {})
    res = legacy_video._mux(
        silent,
        final_audio,
        out_mp4,
        preserve_audio_tail=options.get("preserve_audio_tail", False),
    )
    res["cached_scenes"] = total - len(need_render)
    res["rendered_scenes"] = len(need_render)
    return res
