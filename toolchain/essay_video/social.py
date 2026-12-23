"""Social promotion drafts (LinkedIn / X) for finished projects or pre-video topic tests.

House style (v0.2.0):
- One post per language, localized rather than translated — each edition reads natively.
- LinkedIn: NO external links in the post body (avoids reach suppression and 15s polite-click
  bounce pollution on YouTube). Put the video/essay link in the FIRST COMMENT instead.
- Supports `mode="seed"` to draft a standalone 300-500 char native topic-test post before
  investing GPU/time in a full video.
- X/Twitter posts are validated against the weighted 280-character limit
  (CJK/fullwidth characters count 2, every URL counts 23).
- No hashtags or emoji by default; AI-generation disclosure lives in the video
  description, not the post body, unless the author opts in.
"""
from __future__ import annotations

import json
import re
import unicodedata
from pathlib import Path

from . import project as proj_mod

X_LIMIT = 280
URL_WEIGHT = 23  # X wraps every URL as t.co and counts it as 23 characters

_URL_RE = re.compile(r"(?:https?://\S+|\b(?:lnkd\.in|bit\.ly|tinyurl\.com|t\.co)/\S+)")

STYLE_GUIDE = (
    "Write social promotion posts for a completed video essay. Rules:\n"
    "- One entry per language; localize for each audience, never translate literally.\n"
    "- LinkedIn MUST NOT contain any URL or external link in the post body. Put a short "
    "pointer like '完整视频和文字版放在评论区' / 'Full video and essay link in the first comment' "
    "at the end of the body, and provide the link blurb in `first_comment`.\n"
    "- Structure: (1) a concrete personal tension or counter-intuitive hook; (2) two to four "
    "concise first-person reflections; (3) one discussion question or comment pointer.\n"
    "- Keep claims faithful to the source text; invent no statistics.\n"
    "- No hashtags, no emoji, no AI-disclosure in the post body.\n"
    "- X may be a thread: optional `twitter_thread` (list of tweet texts). First tweet is a "
    "short hook (<= ~100 chars) with NO link; expand the argument in middle tweets; the LAST "
    "tweet carries the video link (appended by the renderer as [link]). Never put a URL in "
    "any tweet except that appended link.\n"
    f"- Twitter posts must fit {X_LIMIT} weighted characters "
    "(CJK/fullwidth characters count 2; a URL counts 23) once the link is appended."
)

SEED_STYLE_GUIDE = (
    "Write standalone pre-video topic-test posts for LinkedIn (native 300-500 CJK chars or "
    "~150-220 English words) BEFORE producing the full video. Rules:\n"
    "- Zero external links in the body.\n"
    "- Open with a sharp lived experience or counter-intuitive contrast.\n"
    "- End with a specific question that invites debate in the comments.\n"
    "- No hashtags, no emoji, no AI-disclosure."
)


def weighted_len(text: str) -> int:
    """X-style weighted length: CJK/fullwidth and emoji count 2, each URL counts URL_WEIGHT."""
    text = _URL_RE.sub("x" * URL_WEIGHT, text)
    total = 0
    for ch in text:
        if unicodedata.east_asian_width(ch) in ("W", "F") or ord(ch) > 0x1F000:
            total += 2
        else:
            total += 1
    return total


def has_url(text: str) -> bool:
    """Return True if text contains a URL or common short-link domain."""
    return bool(_URL_RE.search(str(text or "")))


def build_social(
    root: Path,
    proj,
    *,
    use_llm: bool = False,
    force: bool = False,
    mode: str = "release",
) -> dict:
    """Render per-language LinkedIn (link-free body + first comment) / X drafts.

    mode="release": reads/writes plan/social.json -> deliverables/linkedin_post.md & twitter_post.md.
    mode="seed": pre-video topic test posts -> deliverables/linkedin_seed.md.
    """
    if mode not in ("release", "seed"):
        raise ValueError(f"unsupported social mode {mode!r}; expected 'release' or 'seed'")

    plan_name = "social_seed.json" if mode == "seed" else "social.json"
    plan_path = root / "plan" / plan_name
    plan_social = proj_mod.read_json(plan_path) if plan_path.is_file() else {}

    if use_llm and (force or not plan_social):
        context: dict = {"titles": {}}
        sb_path = root / "plan" / "storyboard.json"
        if sb_path.is_file():
            sb = proj_mod.read_json(sb_path)
            context["titles"] = sb.get("titles", {})
            if mode == "seed":
                context["opening_scenes"] = [sc.get("text", {}) for sc in sb.get("scenes", [])[:3]]
        pub_path = root / "deliverables" / "publish.json"
        if pub_path.is_file() and mode == "release":
            context["publish_metadata"] = proj_mod.read_json(pub_path)
        if mode == "seed":
            prompt = (
                "Return one JSON object mapping each language code to "
                "{linkedin} topic-test post drafts. Languages: "
                f"{list(proj.langs)}.\n{SEED_STYLE_GUIDE}\n"
                + json.dumps(context, ensure_ascii=False)
            )
        else:
            prompt = (
                "Return one JSON object mapping each language code to "
                "{linkedin, first_comment, twitter} post drafts. Languages: "
                f"{list(proj.langs)}.\n{STYLE_GUIDE}\n"
                + json.dumps(context, ensure_ascii=False)
            )
        plan_social = proj_mod.chat_json(prompt)
        proj_mod.write_json(plan_path, plan_social)

    out_dir = root / "deliverables"
    out_dir.mkdir(parents=True, exist_ok=True)
    result: dict[str, dict] = {}

    if mode == "seed":
        lines = [
            "# LinkedIn topic-test posts (pre-video seed)",
            "",
            "Post natively with NO external links to validate audience resonance before "
            "spending time/GPU on full video production.",
        ]
        for code in proj.langs:
            entry = plan_social.get(code, {}) if isinstance(plan_social, dict) else {}
            linkedin = str(entry.get("linkedin", "")).strip()
            if not linkedin:
                raise ValueError(f"{code} 缺 LinkedIn 试水温草稿：写入 plan/{plan_name} 或用 --llm 生成")
            if has_url(linkedin):
                raise ValueError(f"{code} LinkedIn 正文禁止包含外链：{linkedin[:60]!r}")
            result[code] = {"linkedin_chars": len(linkedin), "mode": "seed"}
            lines += ["", f"## {code}（{len(linkedin)} chars）", "", linkedin]
        proj_mod.write(out_dir / "linkedin_seed.md", "\n".join(lines) + "\n")
        print(f"SOCIAL_SEED {out_dir}")
        return result

    linkedin_lines = [
        "# LinkedIn posts — per language (link-free body + first comment)",
        "",
        "DO NOT put URLs in the post body (suppresses reach and pulls 15s polite clicks "
        "that hurt YouTube retention). Paste the body first, then post the link in the "
        "FIRST COMMENT.",
    ]
    twitter_lines = [
        "# X / Twitter posts — per language",
        "",
        f"X counts CJK as 2 and every URL as {URL_WEIGHT} against a {X_LIMIT} weighted "
        "limit; counts below already include the link. Paste the post, then the link.",
    ]
    for code in proj.langs:
        entry = plan_social.get(code, {}) if isinstance(plan_social, dict) else {}
        linkedin = str(entry.get("linkedin", "")).strip()
        first_comment = str(entry.get("first_comment", "")).strip()
        twitter = str(entry.get("twitter", "")).strip()
        thread_raw = entry.get("twitter_thread") or []
        thread = [str(t).strip() for t in thread_raw if str(t).strip()] if isinstance(thread_raw, list) else []
        if not linkedin or not (twitter or thread):
            raise ValueError(f"{code} 缺 LinkedIn/X 草稿：写入 plan/social.json 或用 --llm 生成")
        if has_url(linkedin):
            raise ValueError(
                f"{code} LinkedIn 正文禁止包含外链（请移到 first_comment）：{linkedin[:60]!r}"
            )
        if any(has_url(t) for t in thread):
            raise ValueError(f"{code} X thread 内禁止放 URL（链接只由渲染器追加到末条）")
        if thread:
            weights = [weighted_len(t) for t in thread]
            if any(w > X_LIMIT for w in weights[:-1]) or weights[-1] + URL_WEIGHT > X_LIMIT:
                raise ValueError(
                    f"{code} X thread 超长：weights={weights}（末条另计链接 {URL_WEIGHT}，上限 {X_LIMIT}）"
                )
            twitter_weighted = weights[-1] + URL_WEIGHT
        else:
            twitter_weighted = weighted_len(twitter) + URL_WEIGHT
            if twitter_weighted > X_LIMIT:
                raise ValueError(
                    f"{code} X 帖超长：{twitter_weighted}/{X_LIMIT}（正文 {weighted_len(twitter)} + 链接 {URL_WEIGHT}）"
                )
        default_comment = (
            "完整视频与文字版：[link]" if code == "zh" else "Full video and essay: [link]"
        )
        comment_text = first_comment or default_comment
        result[code] = {
            "linkedin_chars": len(linkedin),
            "linkedin_link_in_comment": True,
            "twitter_weighted_with_link": twitter_weighted,
            **({"twitter_thread_tweets": len(thread)} if thread else {}),
        }
        linkedin_lines += [
            "",
            f"## {code}",
            "",
            "### Body (no links)",
            "",
            linkedin,
            "",
            "### First comment",
            "",
            comment_text,
        ]
        if thread:
            twitter_lines += [
                "",
                f"## {code}（thread ×{len(thread)}，末条含链接）",
                "",
                "\n\n".join(thread),
                "",
                "[link]",
            ]
        else:
            twitter_lines += ["", f"## {code}（{twitter_weighted}/{X_LIMIT} 含链接）", "", twitter, "", "[link]"]

    proj_mod.write(out_dir / "linkedin_post.md", "\n".join(linkedin_lines) + "\n")
    proj_mod.write(out_dir / "twitter_post.md", "\n".join(twitter_lines) + "\n")

    # Paste-ready Chinese exports (author's main accounts publish pure
    # Chinese; links only in LinkedIn first comment / X thread last tweet).
    master = str((getattr(proj, "cfg", {}) or {}).get("master") or "zh")
    if master in result:
        entry = plan_social.get(master, {}) if isinstance(plan_social, dict) else {}
        body = str(entry.get("linkedin", "")).strip()
        comment = str(entry.get("first_comment", "")).strip() or (
            "完整视频与文字版：[link]" if master == "zh" else "Full video and essay: [link]"
        )
        if body:
            proj_mod.write(
                out_dir / "linkedin_cn.txt",
                body + f"\n\n【评论区第一条】{comment}\n",
            )
        thread_raw = entry.get("twitter_thread") or []
        thread = [str(t).strip() for t in thread_raw if str(t).strip()] if isinstance(thread_raw, list) else []
        x_text = "\n\n".join(thread) if thread else str(entry.get("twitter", "")).strip()
        if x_text:
            proj_mod.write(out_dir / "x_thread_cn.txt", x_text + "\n\n[link]\n")
        # Summary card: one representative frame from the master render.
        summary_s = ((getattr(proj, "cfg", {}) or {}).get("social") or {}).get("summary_frame_s")
        master_mp4 = out_dir / f"{root.name}_{master}.mp4"
        if summary_s is not None and master_mp4.is_file():
            import subprocess

            subprocess.run(
                [
                    "ffmpeg", "-y", "-v", "error",
                    "-ss", str(summary_s), "-i", str(master_mp4),
                    "-frames:v", "1", str(out_dir / "summary_card.png"),
                ],
                capture_output=True,
                check=False,
            )
    print(f"SOCIAL {out_dir}")
    return result
