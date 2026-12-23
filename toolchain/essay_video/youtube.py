"""YouTube thumbnail customization and standalone / multi-language audio track exports."""
from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path

import yaml
from PIL import Image

from pipeline_ml import align, subtitle, thumb, video
from . import audio_mix, project as proj_mod, remotion_render

ISO_639_2 = {"zh": "zho", "en": "eng", "ja": "jpn", "ko": "kor"}
EP_PREFIX_RE = re.compile(r"^\s*(?:\[\s*(?:EP|E)\.?\s*\d+\s*\]|(?:EP|E)\.?\s*\d+\s*[:：\-|·]|第\s*\d+\s*[期集话]\s*[:：\-|·]?)\s*", re.IGNORECASE)


def has_episode_prefix(title: str) -> bool:
    """Return True if a title starts with clutter like '[EP 5]' or 'EP3:'."""
    return bool(EP_PREFIX_RE.match(str(title or "")))


def _atomic_copy(src: Path, dst: Path) -> Path:
    dst.parent.mkdir(parents=True, exist_ok=True)
    pending = dst.with_name(f".{dst.name}.pending")
    shutil.copy2(src, pending)
    pending.replace(dst)
    return dst


def _transcode_m4a(src: Path, dst: Path) -> Path:
    dst.parent.mkdir(parents=True, exist_ok=True)
    pending = dst.with_name(f".{dst.name}.pending.m4a")
    subprocess.run(
        ["ffmpeg", "-y", "-v", "error", "-i", str(src), "-vn",
         "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", str(pending)],
        check=True,
    )
    pending.replace(dst)
    return dst


def _transcode_mp3(src: Path, dst: Path) -> Path:
    dst.parent.mkdir(parents=True, exist_ok=True)
    pending = dst.with_name(f".{dst.name}.pending.mp3")
    subprocess.run(
        ["ffmpeg", "-y", "-v", "error", "-i", str(src), "-vn",
         "-c:a", "libmp3lame", "-q:a", "2", str(pending)],
        check=True,
    )
    pending.replace(dst)
    return dst


def _probe_duration(path: Path) -> float:
    out = subprocess.check_output(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(path)],
        text=True,
    ).strip()
    return float(out)


def primary_upload_lang(proj, langs: list[str] | None = None) -> str:
    """Return the original-track language for YouTube multi-language audio (default: project master, e.g. zh)."""
    targets = langs or list(proj.langs)
    yt_cfg = proj.cfg.get("youtube") or {}
    configured = str(yt_cfg.get("primary_lang") or yt_cfg.get("base_lang") or "").strip()
    if configured and configured in targets:
        return configured
    master = str(getattr(proj, "master", "") or proj.cfg.get("master") or "").strip()
    if master and master in targets:
        return master
    return targets[0]


def picture_upload_lang(proj, langs: list[str] | None = None) -> str:
    """Language of the shared picture/slides (default: the original-track language).

    Set `youtube.picture_lang` to decouple picture from audio — e.g. a
    Chinese original track with icon-level English slides for multilingual
    readability (`primary_lang: zh`, `picture_lang: en`).
    """
    targets = langs or list(proj.langs)
    yt_cfg = proj.cfg.get("youtube") or {}
    configured = str(yt_cfg.get("picture_lang") or "").strip()
    if configured and configured in targets:
        return configured
    return primary_upload_lang(proj, targets)


def render_thumbnails(
    root: Path,
    proj,
    langs: list[str] | None = None,
    *,
    background: str = "",
    title: str = "",
    kicker: str = "",
    footer: str = "",
    title_size: int | None = None,
    font: str = "",
    layout: str = "",
    highlight: str = "",
    export_to_deliverables: bool = True,
) -> dict[str, str]:
    """Customize thumb settings (optional), render 1280x720 covers, and export."""
    targets = langs or list(proj.langs)
    overrides = {
        k: v for k, v in (
            ("background", background),
            ("title", title),
            ("kicker", kicker),
            ("footer", footer),
            ("title_size", title_size),
            ("font", font),
            ("layout", layout),
            ("highlight", highlight),
        ) if v not in ("", None)
    }
    if overrides:
        cfg_path = root / "project.yaml"
        raw = yaml.safe_load(cfg_path.read_text(encoding="utf-8"))
        for code in targets:
            lang_cfg = raw.setdefault("languages", {}).setdefault(code, {})
            t_cfg = lang_cfg.setdefault("thumb", {})
            t_cfg.update(overrides)
            proj.cfg.setdefault("languages", {}).setdefault(code, {}).setdefault("thumb", {}).update(overrides)
        pending = cfg_path.with_name(".project.yaml.pending")
        pending.write_text(yaml.safe_dump(raw, allow_unicode=True, sort_keys=False), encoding="utf-8")
        pending.replace(cfg_path)

    built = thumb.build(proj, targets)
    for code, img_path in built.items():
        p = Path(img_path)
        with Image.open(p) as im:
            if im.size != (1280, 720):
                raise ValueError(f"{code} 封面尺寸应为 1280x720，实际 {im.size}")
            im.verify()
        if export_to_deliverables:
            _atomic_copy(p, root / "deliverables" / f"{proj.name}_{code}_thumb.jpg")
    return built


def export_tracks(
    root: Path,
    proj,
    *,
    mode: str = "natural",
    langs: list[str] | None = None,
    speedup: float = 1.0,
    include_multitrack: bool = False,
) -> dict:
    """Export YouTube-ready standalone audio tracks or aligned multi-language audio deliverables."""
    targets = langs or list(proj.langs)
    summary: dict = {"natural": {}, "shared": {}}

    if mode in ("natural", "both"):
        missing_tl = [c for c in targets if not (proj.dir / f"timeline_{c}.json").is_file()]
        if missing_tl:
            align.build_natural(proj, missing_tl)
        out_dir = root / "deliverables" / "audio_tracks"
        out_dir.mkdir(parents=True, exist_ok=True)
        for code in targets:
            tl = json.loads((proj.dir / f"timeline_{code}.json").read_text(encoding="utf-8"))
            src_mp3 = Path(tl["aligned"])
            dst_mp3 = _atomic_copy(src_mp3, out_dir / f"{proj.name}_{code}.mp3")
            dst_m4a = _transcode_m4a(src_mp3, out_dir / f"{proj.name}_{code}.m4a")
            summary["natural"][code] = {
                "mp3": str(dst_mp3),
                "m4a": str(dst_m4a),
                "duration_s": round(_probe_duration(dst_m4a), 3),
            }
        print(f"TRACKS_NATURAL {out_dir}")

    if mode in ("shared", "both"):
        work_dir = root / "work" / "youtube_shared"
        tl_data = align.build_scene_slot(proj, targets, speedup=speedup, out_dir=work_dir)
        tl_path = work_dir / "timeline_slot.json"
        out_dir = root / "deliverables" / "youtube_multitrack"
        out_dir.mkdir(parents=True, exist_ok=True)

        mix_enabled = bool((proj.cfg.get("audio_mix") or {}).get("enabled"))
        total_s = float(tl_data["total_s"])
        tracks_m4a: list[tuple[str, Path]] = []

        for code in targets:
            src_mp3 = Path(tl_data["languages"][code]["aligned"])
            dst_mp3 = out_dir / f"{proj.name}_{code}_track.mp3"
            dst_m4a = out_dir / f"{proj.name}_{code}_track.m4a"
            if mix_enabled:
                mix_out = work_dir / f"{proj.name}_{code}_mix.m4a"
                mix_res = audio_mix.mix_project_language(proj, code, tl_path, out_audio=mix_out)
                tl_data["languages"][code]["mixed"] = mix_res["audio"]
                _atomic_copy(Path(mix_res["audio"]), dst_m4a)
                _transcode_mp3(Path(mix_res["audio"]), dst_mp3)
            else:
                _atomic_copy(src_mp3, dst_mp3)
                _transcode_m4a(src_mp3, dst_m4a)
            dur_m4a = _probe_duration(dst_m4a)
            if abs(dur_m4a - total_s) > 0.35:
                raise ValueError(f"{code} 共享音轨时长偏差过大：{dur_m4a:.2f}s vs {total_s:.2f}s")
            tracks_m4a.append((code, dst_m4a))
            summary["shared"][code] = {
                "mp3": str(dst_mp3),
                "m4a": str(dst_m4a),
                "duration_s": round(dur_m4a, 3),
                "mixed": mix_enabled,
            }
        if mix_enabled:
            proj_mod.write_json(tl_path, tl_data)

        base_lang = primary_upload_lang(proj, targets)
        picture_lang = picture_upload_lang(proj, targets)
        if proj.cfg.get("renderer", "still") == "remotion" and remotion_render.remotion_available():
            base_tl_view = {
                "scenes": tl_data["scenes"],
                "gap": tl_data.get("gap", 0),
                **tl_data["languages"][picture_lang],
            }
            base_audio_for_render = Path(
                base_tl_view.get("mixed") or base_tl_view["aligned"]
            )
            remotion_render.render_language_video(
                proj, picture_lang, base_tl_view, audio_path=base_audio_for_render
            )
            silent = proj.dir / "video" / f"{proj.name}_{picture_lang}_silent.mp4"
        else:
            silent = video._montage(proj, tl_data["scenes"], float(tl_data.get("gap", 0)), "yt_shared")

        subtitle.build(proj, targets, timeline_path=tl_path, out_dir=out_dir)

        base_audio = dict(tracks_m4a).get(base_lang) or Path(tl_data["languages"][base_lang]["aligned"])
        # Store the multi-language-audio base video once in deliverables/ to avoid an identical *_shared_*.mp4 duplicate.
        base_mp4 = root / "deliverables" / f"{proj.name}_{base_lang}.mp4"
        base_mp4.parent.mkdir(parents=True, exist_ok=True)
        video._mux(silent, base_audio, base_mp4)
        summary["shared"]["base_lang"] = base_lang
        if picture_lang != base_lang:
            summary["shared"]["picture_lang"] = picture_lang
        summary["shared"]["shared_video"] = str(base_mp4)

        if include_multitrack:
            multi_mp4 = out_dir / f"{proj.name}_multitrack.mp4"
            pending_mp4 = multi_mp4.with_name(f".{multi_mp4.name}.pending.mp4")
            cmd = ["ffmpeg", "-y", "-v", "error", "-i", str(silent)]
            for _, m4a in tracks_m4a:
                cmd.extend(["-i", str(m4a)])
            cmd.extend(["-map", "0:v:0"])
            for idx, (code, _) in enumerate(tracks_m4a, 1):
                cmd.extend(["-map", f"{idx}:a:0", f"-metadata:s:a:{idx - 1}", f"language={ISO_639_2.get(code, code)}"])
            cmd.extend(["-c:v", "copy", "-c:a", "copy", "-shortest", "-movflags", "+faststart", str(pending_mp4)])
            subprocess.run(cmd, check=True)
            pending_mp4.replace(multi_mp4)
            summary["shared"]["multitrack_video"] = str(multi_mp4)
        print(f"TRACKS_SHARED {out_dir}")

    return summary


def _format_chapter_ts(sec: float) -> str:
    total = max(0, int(round(sec)))
    h, rem = divmod(total, 3600)
    m, s = divmod(rem, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m:02d}:{s:02d}"


def _upload_checklist(root: Path, proj) -> list[str]:
    """Procedural YouTube upload checklist generated from the deliverables on disk."""
    d = root / "deliverables"
    multi = d / "youtube_multitrack"
    tracks = d / "audio_tracks"
    base_lang = primary_upload_lang(proj)
    deliverable_base = d / f"{proj.name}_{base_lang}.mp4"
    legacy_shared = multi / f"{proj.name}_shared_{base_lang}.mp4"
    shared_base = deliverable_base if deliverable_base.is_file() else legacy_shared
    multitrack_mp4 = multi / f"{proj.name}_multitrack.mp4"

    lines = ["## Upload checklist", ""]
    has_dubs = multi.is_dir() and any(
        (multi / f"{proj.name}_{c}_track.m4a").is_file() for c in proj.langs if c != base_lang
    )
    separate = [c for c in proj.langs if (d / f"{proj.name}_{c}.mp4").is_file()]
    if separate and not has_dubs:
        lines += [
            "### Separate video per language",
            "",
        ]
        for code in separate:
            parts = [f"`{proj.name}_{code}.mp4`"]
            if (d / f"{proj.name}_{code}_thumb.jpg").is_file():
                parts.append(f"cover `{proj.name}_{code}_thumb.jpg`")
            if (d / f"{proj.name}_{code}.srt").is_file():
                parts.append(f"subtitles `{proj.name}_{code}.srt`")
            lines.append(f"- {code}: upload " + ", ".join(parts) + f" + this language's Title/Description/Keywords above")
        if tracks.is_dir() and any(tracks.glob(f"{proj.name}_*.m4a")):
            lines += ["", f"Standalone audio (reuse or re-edit): `{tracks.relative_to(root)}/`"]
        lines.append("")
    if multi.is_dir() and (has_dubs or shared_base.is_file() or multitrack_mp4.is_file()):
        lines += [
            "### One video with multi-language audio tracks (YouTube)",
            "",
        ]
        if shared_base.is_file():
            base_srt = d / f"{proj.name}_{base_lang}.srt"
            srt_note = f" + subtitles `{base_srt.name}`" if base_srt.is_file() else ""
            lines.append(
                f"- Upload base video `{shared_base.name}` (original audio: `{base_lang}`){srt_note}"
                f" with `{base_lang}` cover `{proj.name}_{base_lang}_thumb.jpg`"
                + (
                    f" — slides/picture in `{picture_upload_lang(proj)}` for all audio languages"
                    if picture_upload_lang(proj) != base_lang
                    else ""
                )
            )
        else:
            lines.append(f"- Re-run `videoctl tracks {proj.name} --mode shared` to build the `{base_lang}` base video")
        for code in proj.langs:
            if code == base_lang:
                continue
            track = multi / f"{proj.name}_{code}_track.m4a"
            srt = d / f"{proj.name}_{code}.srt"
            if not srt.is_file():
                srt = multi / f"{proj.name}_{code}.srt"
            if track.is_file():
                item = f"- Add {code} audio track `youtube_multitrack/{track.name}`"
                if srt.is_file():
                    item += f" + subtitles `{srt.name}`"
                if (d / f"{proj.name}_{code}_thumb.jpg").is_file():
                    item += f" + cover `{proj.name}_{code}_thumb.jpg`"
                lines.append(item)
        if multitrack_mp4.is_file():
            lines.append(f"- `{multitrack_mp4.name}` is a local single-file backup (do NOT upload to YouTube Dub)")
        lines += [
            "- Per-language Title/Description/Keywords still come from the sections above",
            "",
        ]
    lines += [
        "### Before uploading",
        "",
        "- Keep one primary language per channel (avoid splitting languages into separate uploads on the same channel).",
        "- Do not put `[EP X]` numbering at the front of titles; put episode numbers in the description or playlist.",
        "- Covers are 1280×720 (enforced at build); eyeball them once for text rendering and 4–8 big readable characters.",
        "- Keep the AI-generation disclosure in each language's Description.",
        "- Chapters and image credits (when present) live in each Description above.",
    ]
    return lines


def build_publish(root: Path, proj, *, use_llm: bool = False, force: bool = False) -> dict:
    """Generate YouTube-ready title, description (with chapters & credits), and keywords per language."""
    sb_path = root / "plan" / "storyboard.json"
    storyboard = proj_mod.read_json(sb_path) if sb_path.is_file() else {"titles": {}, "scenes": []}
    plan_pub_path = root / "plan" / "publish.json"
    plan_pub = proj_mod.read_json(plan_pub_path) if plan_pub_path.is_file() else {}
    credits_path = root / "visuals" / "credits.json"
    credits = proj_mod.read_json(credits_path) if credits_path.is_file() else []

    if use_llm and (force or not plan_pub):
        prompt = (
            "Return one JSON object mapping each language code to "
            "{title, description, keywords} (keywords: list of 8-12 concise YouTube search tags). "
            "Keep claims faithful to the text. Languages: "
            f"{list(proj.langs)}.\n"
            + json.dumps(
                {
                    "titles": storyboard.get("titles", {}),
                    "scenes": [{k: sc.get("text", {})} for k, sc in enumerate(storyboard.get("scenes", []))],
                },
                ensure_ascii=False,
            )
        )
        plan_pub = proj_mod.chat_json(prompt)
        proj_mod.write_json(plan_pub_path, plan_pub)

    credit_lines = [
        f"- {c.get('scene')}/{c.get('file')}: {c.get('title', '')} — {c.get('creator', '')} ({c.get('license', '')}) {c.get('landing', '')}".strip()
        for c in credits
        if c.get("landing") or c.get("title")
    ]

    result: dict[str, dict] = {}
    md_lines = ["# YouTube 发布元数据（Title / Description / Keywords）"]
    for code in proj.langs:
        entry = plan_pub.get(code, {}) if isinstance(plan_pub, dict) else {}
        title = str(
            entry.get("title")
            or storyboard.get("titles", {}).get(code)
            or proj.cfg.get("languages", {}).get(code, {}).get("thumb", {}).get("title")
            or proj.cfg.get("title")
            or proj.name
        ).replace("\n", " ").strip()

        scenes = storyboard.get("scenes", [])
        body_paras = [sc.get("text", {}).get(code, "").strip() for sc in scenes[1:] if sc.get("text", {}).get(code)]
        desc_parts = []
        if entry.get("description"):
            desc_parts.append(str(entry["description"]).strip())
        elif body_paras:
            desc_parts.append("\n\n".join(body_paras[:2]))
            if len(body_paras) > 2 and any(k in body_paras[-1].lower() for k in ("disclaimer", "声明", "注記")):
                desc_parts.append(body_paras[-1])

        tl_file = root / f"timeline_{code}.json"
        if not tl_file.is_file():
            for cand in (root / "work" / "youtube_shared" / "timeline_slot.json", root / "timeline.json"):
                if cand.is_file():
                    tl_file = cand
                    break
        if tl_file.is_file():
            tl = proj_mod.read_json(tl_file)
            chapter_titles = {}
            for sc in scenes:
                ch = sc.get("chapter_titles", sc.get("chapter"))
                if isinstance(ch, dict):
                    chapter_titles[sc.get("id")] = str(ch.get(code) or ch.get("en") or "").strip()
                elif isinstance(ch, str) and ch.strip():
                    chapter_titles[sc.get("id")] = ch.strip()
            chapters = [
                f"{_format_chapter_ts(sc['start'])} {chapter_titles.get(sc['id']) or sc['id']}"
                for sc in tl.get("scenes", [])
            ]
            if chapters:
                desc_parts.append("Chapters:\n" + "\n".join(chapters))

        if credit_lines:
            desc_parts.append("Image Credits:\n" + "\n".join(credit_lines))

        description = "\n\n".join(p for p in desc_parts if p)

        raw_kw = entry.get("keywords") or entry.get("tags") or []
        if isinstance(raw_kw, str):
            keywords = [k.strip() for k in raw_kw.split(",") if k.strip()]
        else:
            keywords = [str(k).strip() for k in raw_kw if str(k).strip()]
        if not keywords:
            q_words = []
            for sc in scenes:
                for q in sc.get("queries", []):
                    if q not in q_words:
                        q_words.append(q)
            keywords = q_words[:12]

        warnings = []
        if has_episode_prefix(title):
            warnings.append("title starts with episode number prefix (move to description/playlist)")
        result[code] = {"title": title, "description": description, "keywords": keywords}
        if warnings:
            result[code]["warnings"] = warnings
            for w in warnings:
                print(f"PUBLISH_WARN {code}: {w}")
        md_lines.extend([
            "",
            f"## {code}",
            "",
            f"### Title",
            title,
            "",
            f"### Description",
            description,
            "",
            f"### Keywords / Tags",
            ", ".join(keywords),
        ])

    md_lines += [""] + _upload_checklist(root, proj)

    out_dir = root / "deliverables"
    out_dir.mkdir(parents=True, exist_ok=True)
    proj_mod.write_json(out_dir / "publish.json", result)
    proj_mod.write(out_dir / "publish.md", "\n".join(md_lines) + "\n")
    print(f"PUBLISH {out_dir / 'publish.md'}")
    return result
