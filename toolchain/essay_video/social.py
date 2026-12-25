"""Social promotion drafts (LinkedIn / X) for finished projects or pre-video topic tests.

House style (distribution matrix):
- Author's existing LinkedIn and X main accounts are English-only:
  - LinkedIn main account: English Thought Leadership, SHORTENED Feed Post
    (150-250 words, never paste the full essay). 4-part template:
      1) 1-2 line pre-fold hook (concrete contrast/tension, no lecturing)
      2) 3 very short paragraphs or 3 bullets (<=2 lines each, mobile-scannable)
      3) 1 closing punchline + light pointer to comments ("Full essay & N-min video
         (English audio track included) in the comments.")
      4) Zero URLs in the body — put video/blog links in the FIRST COMMENT.
    Pair with 1 minimal English slide chart from the video.
  - X main account: English-only concise Thread (or single post) + 1-2 minimal English
    slide charts. First tweet = hook with NO URL; final tweet carries [link] and notes
    "English audio track included".
- Chinese distribution stays decoupled on native Chinese platforms (Bilibili full video,
  Xiaohongshu slide carousel + short CN note, optional separate pure-CN X alt account);
  never mix Chinese posts into English main accounts. Set `social.export_cn: true` in
  `project.yaml` to also emit paste-ready `linkedin_cn.txt` / `x_thread_cn.txt`.
- One entry per language in `plan/social.json`, localized rather than translated.
- Supports `mode="seed"` to draft a standalone pre-video topic-test post before
  investing GPU/time in a full video.
- X/Twitter posts are validated against the weighted 280-character limit
  (CJK/fullwidth characters count 2, every URL counts 23).
- No hashtags or emoji by default; no AI-generation disclaimer in post body or video
  description unless the author explicitly opts in.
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
    "- LinkedIn main account is English-only Thought Leadership: write a SHORTENED Feed Post "
    "(150-250 English words, NEVER paste the full essay) using the 4-part template:\n"
    "  (1) 1-2 line pre-fold hook (concrete contrast or tension, no lecturing);\n"
    "  (2) 3 very short paragraphs or 3 bullet points (<= 2 lines each, mobile-scannable);\n"
    "  (3) 1 closing punchline + light CTA ('Full essay & N-min video (English audio track "
    "included) in the comments.');\n"
    "  (4) ZERO URLs in the post body — put blog and video links in `first_comment`.\n"
    "- Non-English LinkedIn entries follow the same link-free body + first_comment rule.\n"
    "- Keep claims faithful to the source text; invent no statistics.\n"
    "- No hashtags, no emoji, no AI-generation disclaimer in the post body.\n"
    "- X main account is English-only and prefers a concise `twitter_thread` (list of tweet "
    "texts, posted as a stacked reply chain: 1/N main post -> reply to 1/N -> reply to 2/N ...): "
    "put the SINGLE most arresting, contrarian, or mind-bending idea in Tweet 1 (NO link, NO "
    "boring origin framing like 'in an essay I wrote'); expand one idea per reply; save any "
    "origin twist and the video link (appended by the renderer as [link]) for the LAST reply, "
    "noting 'English audio track included' for multi-language videos. Never put a URL in any "
    "tweet except that appended link.\n"
    f"- Twitter posts must fit {X_LIMIT} weighted characters "
    "(CJK/fullwidth characters count 2; a URL counts 23) once the link is appended."
)

SEED_STYLE_GUIDE = (
    "Write standalone pre-video topic-test posts for LinkedIn (~150-220 English words or "
    "native 300-500 CJK chars) BEFORE producing the full video. Rules:\n"
    "- Zero external links in the body.\n"
    "- Open with a sharp lived experience or counter-intuitive contrast (first 1-2 lines).\n"
    "- End with a specific question that invites debate in the comments.\n"
    "- No hashtags, no emoji, no AI-generation disclaimer."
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


def _format_thread(thread: list[str], *, lang: str = "en") -> str:
    """Format an X thread as an explicit stacked reply chain with weighted char counts."""
    n = len(thread)
    blocks: list[str] = []
    for i, text in enumerate(thread, start=1):
        is_last = i == n
        w = weighted_len(text) + (URL_WEIGHT if is_last else 0)
        if lang == "zh":
            if i == 1:
                role = "主帖，不放链接"
            elif is_last:
                role = f"回复 {i - 1}/{n}，含链接"
            else:
                role = f"回复 {i - 1}/{n}"
        else:
            if i == 1:
                role = "Main post, no link"
            elif is_last:
                role = f"Reply to {i - 1}/{n}, link included"
            else:
                role = f"Reply to {i - 1}/{n}"
        block = f"=== {i}/{n} ({role}) [{w}/{X_LIMIT}] ===\n{text}"
        if is_last:
            block += "\n[link]"
        blocks.append(block)
    return "\n\n".join(blocks)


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
            "linkedin_words": len(linkedin.split()),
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
                f"## {code}（thread ×{len(thread)}，叠加回复，末条含链接）",
                "",
                _format_thread(thread, lang=code),
            ]
        else:
            twitter_lines += ["", f"## {code}（{twitter_weighted}/{X_LIMIT} 含链接）", "", twitter, "", "[link]"]

    proj_mod.write(out_dir / "linkedin_post.md", "\n".join(linkedin_lines) + "\n")
    proj_mod.write(out_dir / "twitter_post.md", "\n".join(twitter_lines) + "\n")

    # Paste-ready exports: default to English for LinkedIn & X main accounts
    # (never mix Chinese into English-only main accounts). Export Chinese drafts
    # (`linkedin_cn.txt` / `x_thread_cn.txt`) only when `social.export_cn: true`
    # for separate CN channels (e.g. a dedicated CN X alt account).
    cfg = getattr(proj, "cfg", {}) or {}
    social_cfg = cfg.get("social") or {}
    master = str(cfg.get("master") or "zh")

    def _export_paste_ready(lang: str, suffix: str, comment_label: str) -> None:
        if lang not in result:
            return
        entry = plan_social.get(lang, {}) if isinstance(plan_social, dict) else {}
        body = str(entry.get("linkedin", "")).strip()
        comment = str(entry.get("first_comment", "")).strip() or (
            "完整视频与文字版：[link]" if lang == "zh" else "Full essay & video (English audio track included): [link]"
        )
        if body:
            proj_mod.write(
                out_dir / f"linkedin_{suffix}.txt",
                body + f"\n\n{comment_label}{comment}\n",
            )
        thread_raw = entry.get("twitter_thread") or []
        thread = [str(t).strip() for t in thread_raw if str(t).strip()] if isinstance(thread_raw, list) else []
        if thread:
            x_out = _format_thread(thread, lang=lang) + "\n"
        else:
            x_single = str(entry.get("twitter", "")).strip()
            x_out = (x_single + "\n\n[link]\n") if x_single else ""
        if x_out:
            proj_mod.write(out_dir / f"x_thread_{suffix}.txt", x_out)

    primary_social_lang = str(social_cfg.get("primary_lang") or ("en" if "en" in result else master))
    if primary_social_lang == "en":
        _export_paste_ready("en", "en", "[First comment] ")
    elif primary_social_lang == "zh":
        _export_paste_ready("zh", "cn", "【评论区第一条】")
    else:
        _export_paste_ready(primary_social_lang, primary_social_lang, "[First comment] ")

    if bool(social_cfg.get("export_cn", False)) and primary_social_lang != "zh":
        _export_paste_ready("zh", "cn", "【评论区第一条】")

    # Summary card: one representative frame from the master render.
    summary_s = social_cfg.get("summary_frame_s")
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
