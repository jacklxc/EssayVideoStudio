"""Social promotion drafts (LinkedIn / X) for finished projects.

House style (framework, not episode content):
- One post per language, localized rather than translated — each edition reads natively.
- Structure: a one-sentence question hook, two to four aphoristic first-person
  reflections on the video's core tension, one line announcing the video essay,
  then the link on its own line.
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
    "- Structure: (1) a one-sentence question hook; (2) two to four aphoristic "
    "first-person reflections extending the video's core tension; (3) one line "
    "announcing the short video essay and its angle; the link is appended separately.\n"
    "- Keep claims faithful to the source text; invent no statistics.\n"
    "- No hashtags, no emoji, no AI-disclosure in the post body.\n"
    f"- Twitter posts must fit {X_LIMIT} weighted characters "
    "(CJK/fullwidth characters count 2; a URL counts 23) once the link is appended."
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


def build_social(root: Path, proj, *, use_llm: bool = False, force: bool = False) -> dict:
    """Render per-language LinkedIn / X drafts from plan/social.json (or draft them via LLM)."""
    plan_path = root / "plan" / "social.json"
    plan_social = proj_mod.read_json(plan_path) if plan_path.is_file() else {}

    if use_llm and (force or not plan_social):
        context: dict = {"titles": {}}
        sb_path = root / "plan" / "storyboard.json"
        if sb_path.is_file():
            context["titles"] = proj_mod.read_json(sb_path).get("titles", {})
        pub_path = root / "deliverables" / "publish.json"
        if pub_path.is_file():
            context["publish_metadata"] = proj_mod.read_json(pub_path)
        prompt = (
            "Return one JSON object mapping each language code to "
            "{linkedin, twitter} post drafts. Languages: "
            f"{list(proj.langs)}.\n{STYLE_GUIDE}\n"
            + json.dumps(context, ensure_ascii=False)
        )
        plan_social = proj_mod.chat_json(prompt)
        proj_mod.write_json(plan_path, plan_social)

    result: dict[str, dict] = {}
    linkedin_lines = [
        "# LinkedIn posts — per language",
        "",
        "Paste each post below the language heading, then append the video link "
        "(lnkd.in short link optional).",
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
        twitter = str(entry.get("twitter", "")).strip()
        if not linkedin or not twitter:
            raise ValueError(f"{code} 缺 LinkedIn/X 草稿：写入 plan/social.json 或用 --llm 生成")
        twitter_weighted = weighted_len(twitter) + URL_WEIGHT
        if twitter_weighted > X_LIMIT:
            raise ValueError(
                f"{code} X 帖超长：{twitter_weighted}/{X_LIMIT}（正文 {weighted_len(twitter)} + 链接 {URL_WEIGHT}）"
            )
        result[code] = {
            "linkedin_chars": len(linkedin),
            "twitter_weighted_with_link": twitter_weighted,
        }
        linkedin_lines += ["", f"## {code}", "", linkedin, "", "[link]"]
        twitter_lines += ["", f"## {code}（{twitter_weighted}/{X_LIMIT} 含链接）", "", twitter, "", "[link]"]

    out_dir = root / "deliverables"
    out_dir.mkdir(parents=True, exist_ok=True)
    proj_mod.write(out_dir / "linkedin_post.md", "\n".join(linkedin_lines) + "\n")
    proj_mod.write(out_dir / "twitter_post.md", "\n".join(twitter_lines) + "\n")
    print(f"SOCIAL {out_dir}")
    return result
