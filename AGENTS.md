# EssayVideoStudio — Agent Instructions

Read [README.md](README.md), [LAYOUT.md](LAYOUT.md), and [skills/essay-video/SKILL.md](skills/essay-video/SKILL.md) before modifying project files.

## Core Rules

1. **Keep the toolchain content-free**: Never hardcode essay text, prompts, paths, or language rules into `toolchain/`. Episode specifics belong in `projects/<id>/` (`project.yaml`, `plan/storyboard.json`, `plan/NOTES.md`).
2. **Use any LLM or none**: You (the active Coding Agent) can write translations, visual queries, card payloads, and `publish.md` directly into `plan/storyboard.json` and `deliverables/`, skipping `videoctl plan` whenever appropriate.
3. **Never delete user assets**: Move superseded audio takes or image candidates into `bak/` or `_archive/`; do not `rm -rf` generated outputs.
4. **Verify provenance**: Every delivered image must have `title`, `creator`, `license`, and `source`/`landing` recorded in `visuals/credits.json` and `visuals/credits.md`.
5. **Respect hardware limits**: Check GPU/memory state before starting local ComfyUI jobs. Do not submit speculative GPU test jobs without user intent.
6. **Keep private files out of Git**: `assets/`, `projects/`, `settings.yaml`, and `.env` are gitignored. Never stage or commit personal voice clips, manuscripts, or API keys.
7. **Keep review artifacts inside the project**: Put all review/audition files (preview clips, extracted frames, audio A/B tests, cover drafts) under `projects/<id>/review/`. Never scatter `review_*` directories in the workspace root (`~/XiangciVideos/`).

## v0.2.0 Architecture Rules (Infographic-First + Retention Guardrails)

1. **Strict Tier Boundary (Data vs. Renderer)**: Local models (e.g., Qwen4) ONLY fill validated JSON data in `plan/storyboard.json` (`card.type`, `card.content`, `bg_mode`, `loop_tag`, `chapter`) checked by `essay_video/schema.py`. Never let a local model write freeform React/CSS/TSX into `remotion/`.
2. **Audio-First, Frame-Locked**: Always generate/clean TTS (`tts`, `speech`) and build exact timelines (`timeline`) before rendering (`video`). Remotion `durationInFrames` is derived deterministically from `timeline_<lang>.json` durations.
3. **Anti-Overflow & Language Lock**: Keep Remotion card text concise (`zh <= 30 chars`, `en <= 20 words`, `ja <= 35 chars`, max 4 bullets per card). Every `card.content` MUST include the target language key (`remotion_render.py` refuses silent cross-language fallback). Reserve `10%` horizontal/top safe margin and keep `show_subtitles: true` by default with `show_progress_bar: false`.
4. **Infographic-First Visual Mix & Pacing**: Prefer programmatic infographic cards (`BigNumberCard`, `QuadrantChart`, `FlowDiagram`, `TwoColumnCompare`, `StatChart`, `BulletList`) with automatic progressive beat reveals every 3–5s. Keep `video_loop` scenes at `<= 30%` of the episode (and newly generated loops `<= 5` per episode); `TitleCard` auto-fades after `4.0s` (`max_duration_s`) on non-solid backgrounds. Loop prompts must never depict faces, hands, crowds, or text.
5. **Retention, Packaging & Distribution Guardrails**:
   - Jump straight into a concrete tension/contrast hook in `s01` (NEVER repeat the title verbatim; run `videoctl rewrite <id>` between `start` and `tts`).
   - Do NOT prefix titles with `[EP X]` numbering; leave a curiosity gap (do not spoil the conclusion in the title).
   - YouTube multi-language audio (one video, per-language dub tracks) defaults `primary_lang` to the project `master` (e.g., `zh`) rather than `en`.
   - **Channel distribution matrix (keep English professional accounts decoupled from Chinese cold-start)**:
     - **LinkedIn main account**: English-only Thought Leadership (not every episode — prioritize strong research/AI engineering pieces). Write a **shortened 150–250 word Feed Post** (never paste the full essay): (1) 1–2 line pre-fold hook, (2) 3 short paragraphs or 3 bullets (`<= 2` lines each), (3) 1 closing punchline + comment CTA (`Full essay & N-min video (English audio track included) in the comments.`), (4) **NO URLs in the body** — links go in the **first comment**. Attach 1 minimal English slide chart from the video.
     - **X main account**: English-only concise Thread (`twitter_thread`, Tweet 1 with NO URL, last tweet with `[link]` + `English audio track included`) + 1–2 minimal English slide charts. Never mix Chinese posts into the English main account.
     - **Chinese main-track cold-start**: route to native Chinese surfaces instead (Bilibili full video upload, Xiaohongshu 3–4 slide chart carousel + ~300-char CN note, or an optional separate pure-CN X alt account via `social.export_cn: true`).
     - No AI-generation disclaimers in post bodies, video descriptions, or blog posts unless explicitly requested.
   - Use `videoctl social <id> --mode release` (exports `linkedin_en.txt` / `x_thread_en.txt` by default) and `--mode seed` to test topics before full production.
   - Use `thumb --layout minimal --highlight <word>` for 4–8 big high-contrast chars on covers.
   - Mix narration with sidechain-ducked ambient BGM normalized to `-14 LUFS` (`mix`) and verify with `qc`.
