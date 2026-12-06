# EssayVideoStudio

An agent-ready, modular **text-to-essay-video** pipeline for turning Markdown/text manuscripts into single-language or multi-language (`zh` / `en` / `ja`) narrated videos with stock/archive/chart/generated visuals, VAD-guarded pause & noise cleanup, per-sentence subtitles, and 1280×720 static-frame rendering.

Designed to work **with any AI Coding Agent** (Antigravity, Claude Code, Codex, Hermes, OpenCode, etc.) **or pure CLI**, and **without binding to a specific LLM**.

## Key Features

- **Agent- & LLM-Agnostic**:
  - Let your Coding Agent directly translate manuscripts, write visual search queries, screen candidate images, and edit `plan/storyboard.json` — or optionally run `videoctl plan` against any OpenAI-compatible endpoint (`LLM_BASE_URL` / `LLM_API_KEY`).
- **Low-Cost, Modular Steps**:
  - Top-level subcommands (`start`, `plan`, `configure`, `pick`, `image`, `thumb`, `tracks`, `publish`, `social`, `library`, `status`, `archive`, `verify-archive`, `restore`) and `--steps` pipeline stages (`configure`, `fetch`, `review`, `tts`, `speech`, `timeline`, `subtitles`, `thumb`, `video`, `verify`, `export`) are all individually resumable and replaceable.
- **Voice Cloning + Acoustic QC**:
  - Integrates with ComfyUI (`AILab_Qwen3TTSVoiceClone_Advanced`) with anti-loop token capping, `faster-whisper` ASR verification (`initial_prompt`-seeded), `highpass` + `afftdn` denoising, and VAD-guarded pause cleanup that protects sentence tails.
- **Multi-Language Natural Timelines**:
  - Separate natural timelines per language (`timeline: natural`) so faster languages never stall waiting for slower translations, plus per-language CJK/Latin thumbnail font selection (Linux & macOS).
- **Publishing & Promotion Kit**:
  - Per-language YouTube metadata (title, description with chapters & image credits, keywords) plus a generated upload checklist (separate videos vs. multi-language audio tracks), and LinkedIn / X post drafts — X drafts are validated against the weighted 280-character limit (CJK counts 2, every URL counts 23).
- **Private Asset Separation**:
  - Keep `assets/voices/`, `assets/library/`, `projects/`, `settings.yaml`, and `.env` locally (gitignored) while sharing the reusable toolchain cleanly on GitHub.

## Prerequisites

- **Python 3.11+** (`pip install -r requirements.txt`)
- **FFmpeg / FFprobe** (`brew install ffmpeg` on macOS, `apt install ffmpeg` on Ubuntu/WSL)
- **Optional**:
  - [ComfyUI](https://github.com/comfyanonymous/ComfyUI) + [ComfyUI-QwenTTS](https://github.com/1038lab/ComfyUI-QwenTTS) for local voice cloning (works on CUDA and Apple Silicon MPS)
  - Any OpenAI-compatible LLM / Vision API (if not using an interactive Coding Agent for planning and image ranking)

## Quick Start

```bash
# 1. Configure local settings (gitignored)
cp settings.example.yaml settings.yaml
cp .env.example .env

# 2. Import manuscript (single-language or with existing translations)
./toolchain/videoctl start path/to/essay.md --id my-essay \
  --lang zh \
  --translation en=path/to/essay_en.md \
  --translation ja=path/to/essay_ja.md

# 3a. Option A: Have your AI Agent enrich `projects/my-essay/plan/storyboard.json`, then compile:
./toolchain/videoctl configure my-essay
# 3b. Option B: Or use any OpenAI-compatible LLM configured in settings.yaml / .env:
# ./toolchain/videoctl plan my-essay --languages zh en ja

# 4. Fetch stock candidates and build HTML review page
./toolchain/videoctl run my-essay --steps fetch review
# Open: projects/my-essay/visuals/candidates/index.html

# 5. Select images (stock picks or reusable local assets under assets/library/)
./toolchain/videoctl pick my-essay 's01=ov_example.jpg' 's02=ov_a.jpg,ov_b.jpg'
# Or import from local reusable asset library or custom generated art:
./toolchain/videoctl library
./toolchain/videoctl image my-essay s04 my-local-asset-id

# 6. Run TTS, ASR QC + denoising, subtitles, thumbnails, rendering, verify, and export
./toolchain/videoctl resume my-essay

# 7. Customize 1280x720 per-language thumbnails (optional)
./toolchain/videoctl thumb my-essay --lang en --bg final/s03/01.jpg --size 72

# 8. Export standalone YouTube audio tracks or aligned multi-language YouTube tracks
./toolchain/videoctl tracks my-essay --mode natural   # standalone .mp3 / .m4a per language
./toolchain/videoctl tracks my-essay --mode shared    # scene-aligned video + tracks + multitrack MP4

# 9. Generate YouTube publishing metadata (Title, Description with chapters & credits, Keywords/Tags)
./toolchain/videoctl publish my-essay                 # writes deliverables/publish.md & publish.json (+ upload checklist)

# 10. Draft LinkedIn / X promotion posts per language
./toolchain/videoctl social my-essay --llm            # or write plan/social.json ({lang: {linkedin, twitter}}) and run without --llm
#   -> deliverables/linkedin_post.md & twitter_post.md (X drafts checked against the weighted 280 limit)
```

Deliverables are exported to `projects/<id>/deliverables/` (`.mp4`, `_thumb.jpg`, `.srt`, `credits.md`, `credits.json`, `publish.md`, `publish.json`, `linkedin_post.md`, `twitter_post.md`, plus `audio_tracks/` and `youtube_multitrack/` when using `tracks`).

## Using With an AI Coding Agent

Point any Coding Agent at [AGENTS.md](AGENTS.md) and [skills/essay-video/SKILL.md](skills/essay-video/SKILL.md). The agent only edits per-project files under `projects/<id>/` and never hardcodes episode content into `toolchain/`.

## Project Layout

See [LAYOUT.md](LAYOUT.md) for the workspace, asset library (`assets/voices/`, `assets/library/`), and archive conventions.
