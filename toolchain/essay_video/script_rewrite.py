"""Blog-to-video script rewriter (hook-first, pattern interrupts, TTS pacing).

Sits between `start` and `tts`: takes an imported essay storyboard and drafts a
retention-oriented spoken script without modifying source files destructively
(original storyboard is backed up to `plan/bak/` before optional apply).
"""
from __future__ import annotations

import json
import re
import shutil
from datetime import datetime
from pathlib import Path
from typing import Any

from . import project as proj_mod, youtube

_MULTI_PAUSE_RE = re.compile(r"[，,]{2,}")
_SPACE_AROUND_CJK_PUNCT_RE = re.compile(r"\s*([，。！？；：、])\s*")


def optimize_tts_punctuation(text: str, lang: str = "zh") -> str:
    """Clean narration punctuation for steadier Qwen 3 TTS rhythm and fewer glitches.

    - Converts em-dashes to commas (prevents Qwen3-TTS hallucinations).
    - Collapses repeated commas/spaces and strips markdown remnants.
    - Inserts no words and preserves meaning verbatim.
    """
    out = proj_mod.narration_text(str(text or ""))
    out = out.replace("——", "，").replace("—", "，" if lang in ("zh", "ja") else ", ")
    out = out.replace("...", "……" if lang == "zh" else "...")
    out = _MULTI_PAUSE_RE.sub("，" if lang in ("zh", "ja") else ", ", out)
    if lang in ("zh", "ja"):
        out = _SPACE_AROUND_CJK_PUNCT_RE.sub(r"\1", out)
    return " ".join(out.split()).strip()


def build_rewrite_prompt(
    *,
    title: str,
    scenes: list[dict[str, Any]],
    lang: str = "zh",
) -> str:
    """Build the Video Script Rewriter prompt (curiosity-gap title + spoken hook + visual plan)."""
    excerpt = [
        {"id": sc.get("id", f"s{i+1:02d}"), "text": (sc.get("text") or {}).get(lang, "")}
        for i, sc in enumerate(scenes)
    ]
    return (
        "You are a YouTube video-essay script editor converting a blog essay into a "
        f"high-retention spoken script in language '{lang}'. Return ONLY one JSON object "
        "with keys: title_options (list of 3 curiosity-gap titles), thumb_text (4-8 "
        "big CJK chars or 2-4 English words that complement—never repeat—the title), "
        "scenes (list of {id, text, card_type, beat_note}).\n"
        "Hard rules:\n"
        "- NEVER start title_options with episode numbers like '[EP 5]' or '第5期'.\n"
        "- Create a curiosity gap: frame concrete tension/contrast; do NOT spoil the conclusion in the title.\n"
        "- Opening scene (s01): JUMP STRAIGHT into a vivid personal experience, sharp contrast, or "
        "counter-intuitive question in the very first sentence. NEVER repeat the title verbatim.\n"
        "- Every 45-60 seconds, insert a Pattern Interrupt (short punchy sentence or direct question) "
        "to break flat narration and help TTS pacing.\n"
        "- Replace em-dashes with commas; keep sentences short and speakable.\n"
        "- Invent zero statistics or facts absent from the input.\n"
        "- Recommend infographic card_type per scene from: TitleCard (max 4s), BigNumberCard, "
        "QuadrantChart, FlowDiagram, TwoColumnCompare, StatChart, BulletList, QuoteCard. "
        "Use ambient video_loop sparingly (<= 25% of scenes).\n"
        f"Current title: {title}\n"
        f"Input scenes:\n{json.dumps(excerpt, ensure_ascii=False)}"
    )


def _render_rewrite_md(data: dict[str, Any], lang: str) -> str:
    lines = [
        f"# Video Script Rewrite ({lang})",
        "",
        "## Title options (curiosity gap, no `[EP X]`)",
        "",
    ]
    for idx, t in enumerate(data.get("title_options") or [], 1):
        lines.append(f"{idx}. {t}")
    if data.get("thumb_text"):
        lines += ["", "## Suggested thumbnail big text", "", str(data["thumb_text"])]
    lines += ["", "## Rewritten scenes", ""]
    for sc in data.get("scenes") or []:
        ctype = sc.get("card_type") or "QuoteCard"
        beat = f" — {sc['beat_note']}" if sc.get("beat_note") else ""
        lines += [
            f"### {sc.get('id', '?')} (`{ctype}`){beat}",
            "",
            str(sc.get("text") or ""),
            "",
        ]
    return "\n".join(lines).rstrip() + "\n"


def rewrite_project(
    root: Path,
    *,
    lang: str | None = None,
    use_llm: bool = False,
    apply_to_storyboard: bool = False,
    force: bool = False,
) -> dict[str, Any]:
    """Generate or apply `plan/rewrite.json` (backup original storyboard before applying)."""
    root = Path(root)
    sb_path = root / "plan" / "storyboard.json"
    if not sb_path.is_file():
        raise FileNotFoundError(f"storyboard not found: {sb_path}")
    sb = proj_mod.read_json(sb_path)
    target_lang = lang or str(sb.get("master") or "zh")
    plan_path = root / "plan" / "rewrite.json"
    md_path = root / "plan" / "rewrite.md"

    if use_llm and (force or not plan_path.is_file()):
        title = str((sb.get("titles") or {}).get(target_lang) or "")
        prompt = build_rewrite_prompt(
            title=title,
            scenes=sb.get("scenes") or [],
            lang=target_lang,
        )
        data = proj_mod.chat_json(prompt)
        for sc in data.get("scenes") or []:
            if "text" in sc:
                sc["text"] = optimize_tts_punctuation(sc["text"], target_lang)
        data["lang"] = target_lang
        proj_mod.write_json(plan_path, data)
    elif plan_path.is_file():
        data = proj_mod.read_json(plan_path)
        target_lang = str(data.get("lang") or target_lang)
        for sc in data.get("scenes") or []:
            if "text" in sc:
                sc["text"] = optimize_tts_punctuation(sc["text"], target_lang)
    else:
        raise ValueError(
            f"missing {plan_path}: write it with your Coding Agent or pass --llm to generate"
        )

    # Validate title options do not carry episode prefixes
    warnings: list[str] = []
    for t in data.get("title_options") or []:
        if youtube.has_episode_prefix(str(t)):
            warnings.append(f"title option starts with episode prefix: {t!r}")

    proj_mod.write(md_path, _render_rewrite_md(data, target_lang))

    applied = False
    if apply_to_storyboard:
        bak_dir = root / "plan" / "bak"
        bak_dir.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        shutil.copy2(sb_path, bak_dir / f"storyboard.{stamp}.json")

        title_opts = data.get("title_options") or []
        if title_opts:
            chosen = str(title_opts[0]).strip()
            if chosen:
                sb.setdefault("titles", {})[target_lang] = chosen
        by_id = {sc.get("id"): sc for sc in data.get("scenes") or []}
        for sc in sb.get("scenes") or []:
            rw = by_id.get(sc.get("id"))
            if not rw:
                continue
            if rw.get("text"):
                sc.setdefault("text", {})[target_lang] = rw["text"]
        proj_mod.write_json(sb_path, sb)
        applied = True

    print(f"REWRITE {md_path} applied={applied}")
    return {
        "lang": target_lang,
        "rewrite_json": str(plan_path),
        "rewrite_md": str(md_path),
        "applied": applied,
        "warnings": warnings,
        "scenes": len(data.get("scenes") or []),
    }
