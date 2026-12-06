# EssayVideoStudio — Agent Instructions

Read [README.md](README.md), [LAYOUT.md](LAYOUT.md), and [skills/essay-video/SKILL.md](skills/essay-video/SKILL.md) before modifying project files.

## Core Rules

1. **Keep the toolchain content-free**: Never hardcode essay text, prompts, paths, or language rules into `toolchain/`. Episode specifics belong in `projects/<id>/` (`project.yaml`, `plan/storyboard.json`, `plan/NOTES.md`).
2. **Use any LLM or none**: You (the active Coding Agent) can write translations, visual queries, image selections, and `publish.md` directly into `plan/storyboard.json` and `deliverables/`, skipping `videoctl plan` and `vision_rank.py` whenever appropriate.
3. **Never delete user assets**: Move superseded audio takes or image candidates into `bak/` or `_archive/`; do not `rm -rf` generated outputs.
4. **Verify provenance**: Every delivered image must have `title`, `creator`, `license`, and `source`/`landing` recorded in `visuals/credits.json` and `visuals/credits.md`.
5. **Respect hardware limits**: Check GPU/memory state before starting local ComfyUI jobs. Do not submit speculative GPU test jobs without user intent.
6. **Keep private files out of Git**: `assets/`, `projects/`, `settings.yaml`, and `.env` are gitignored. Never stage or commit personal voice clips, manuscripts, or API keys.
