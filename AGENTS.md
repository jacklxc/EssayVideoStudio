# EssayVideoStudio — Agent Instructions

Read [README.md](README.md), [LAYOUT.md](LAYOUT.md), and [skills/essay-video/SKILL.md](skills/essay-video/SKILL.md) before modifying project files.

## Core Rules

1. **Keep the toolchain content-free**: Never hardcode essay text, prompts, paths, or language rules into `toolchain/`. Episode specifics belong in `projects/<id>/` (`project.yaml`, `plan/storyboard.json`, `plan/NOTES.md`).
2. **Use any LLM or none**: You (the active Coding Agent) can write translations, visual queries, card payloads, and `publish.md` directly into `plan/storyboard.json` and `deliverables/`, skipping `videoctl plan` whenever appropriate.
3. **Never delete user assets**: Move superseded audio takes or image candidates into `bak/` or `_archive/`; do not `rm -rf` generated outputs.
4. **Verify provenance**: Every delivered image must have `title`, `creator`, `license`, and `source`/`landing` recorded in `visuals/credits.json` and `visuals/credits.md`.
5. **Respect hardware limits**: Check GPU/memory state before starting local ComfyUI jobs. Do not submit speculative GPU test jobs without user intent.
6. **Keep private files out of Git**: `assets/`, `projects/`, `settings.yaml`, and `.env` are gitignored. Never stage or commit personal voice clips, manuscripts, or API keys.

## v2 Architecture Rules (Remotion + Local LLM + Audio-First)

1. **Strict Tier Boundary (Data vs. Renderer)**: Local models (e.g., Qwen4) ONLY fill validated JSON data in `plan/storyboard.json` (`card.type`, `card.content`, `bg_mode`, `loop_tag`, `chapter`) checked by `essay_video/schema.py`. Never let a local model write freeform React/CSS/TSX into `remotion/`.
2. **Audio-First, Frame-Locked**: Always generate/clean TTS (`tts`, `speech`) and build exact timelines (`timeline`) before rendering (`video`). Remotion `durationInFrames` is derived deterministically from `timeline_<lang>.json` durations.
3. **Anti-Overflow Physical Limits**: Keep Remotion card text concise (`zh <= 30 chars`, `en <= 20 words`, `ja <= 35 chars`, max 4 bullets per card). Reserve `10%` horizontal/top safe margin and bottom band for subtitles + chapter progress bar.
4. **Background Modes & 4090 Loop Budget**: `bg_mode` is `"solid" | "video_loop" | "image"`. Cap newly triggered `generate_loop: true` scenes at **<= 5 per episode**; reuse `assets/loops/` or fallback to `bg_mode: "solid"` for remaining scenes. Loop prompts must never depict faces, hands, crowds, or text.
5. **House Style Guardrails**: Jump straight into a sharp hook in paragraph 1 (never repeat the title verbatim); never put spoken AI disclaimers in narration audio (keep disclosure in `publish.md` description); mix narration with sidechain-ducked ambient BGM normalized to `-14 LUFS` (`mix`) and verify with `qc`.
