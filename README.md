# EssayVideoStudio

🌐 **English** | [中文](README.zh.md) | [日本語](README.ja.md)

**Turn a Markdown manuscript into narrated essay videos — in 中文, English, and 日本語 — with any AI Coding Agent or pure CLI.**

[![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-blue?logo=python&logoColor=white)](https://www.python.org)
[![FFmpeg](https://img.shields.io/badge/ffmpeg-required-4caf50?logo=ffmpeg&logoColor=white)](https://ffmpeg.org)
![Editions zh · en · ja](https://img.shields.io/badge/editions-zh%20%C2%B7%20en%20%C2%B7%20ja-orange)
[![Works with any coding agent](https://img.shields.io/badge/agent-agnostic-7c4dff)](#using-with-an-ai-coding-agent)
[![License: MIT](https://img.shields.io/badge/license-MIT-lightgrey)](LICENSE)

![Trilingual covers: 中文 · English · 日本語](docs/hero.jpg)

One manuscript in → per-language narrated videos out: cloned voice narration with ASR quality control, hand-picked or generated visuals with mandatory credits, per-sentence subtitles, 1280×720 static-frame rendering, YouTube-ready metadata & multi-language audio bundles, and localized LinkedIn / X promotion drafts.

Designed to work **with any AI Coding Agent** (Antigravity, Claude Code, Codex, Hermes, OpenCode, …) **or pure CLI**, and **without binding to a specific LLM** — let your agent do the translation, visual planning, and image screening, or point `videoctl plan` at any OpenAI-compatible endpoint.

## Pipeline

```mermaid
flowchart LR
    M["Markdown manuscript"] --> A["storyboard<br/>translations + visual plan"]
    A --> F["fetch & review<br/>stock / archive candidates"]
    F --> P["pick / image<br/>finals + credits"]
    P --> T["TTS + speech QC<br/>voice clone, ASR check, denoise"]
    T --> L["timeline + subtitles<br/>per-language natural pacing"]
    L --> V["thumbnails + render<br/>1280x720 static frames"]
    V --> E["verify + export<br/>deliverables/"]
    E --> Y["tracks + publish<br/>YouTube multitrack & metadata"]
    Y --> S["social<br/>LinkedIn / X drafts"]
```

Every stage is a standalone, resumable subcommand — swap any tool (your agent, another renderer, a different voice) without touching the rest.

## Multilingual editions (zh · en · ja)

One manuscript can become three native-quality editions in a single run:

| Stage | Per-language behavior |
|---|---|
| Manuscript | Import with `--translation en=essay_en.md --translation ja=essay_ja.md`, or let your agent / LLM fill `plan/storyboard.json` |
| Narration | A reference clip per language (`assets/voices/<lang>_ref_clean.wav`) → voice-cloned TTS, per-edition ASR verification, denoise & VAD-guarded pause cleanup |
| Timeline | **Natural timelines** — each edition keeps its own pacing; no language stalls waiting for the slowest translation |
| Covers | Per-language title / kicker / footer with automatic CJK↔Latin font detection (Linux & macOS); the runtime badge fills from that edition's own timeline |
| Subtitles | Per-sentence SRT per language |
| Audio | `tracks --mode natural` → standalone audio per language; `--mode shared` → scene-equalized bundle for YouTube's multi-language audio feature |
| Publish | Per-language Title / Description / Keywords + generated upload checklist |
| Promote | LinkedIn / X drafts **localized, never machine-translated**; X drafts hard-checked against the weighted 280-character limit |

Ship the editions as separate videos per language, or as one video with switchable audio tracks — both routes are covered by the upload checklist.

## Key Features

- **Agent- & LLM-Agnostic**
  - Your Coding Agent directly translates manuscripts, writes visual search queries, screens candidate images, and edits `plan/storyboard.json` — or run `videoctl plan` against any OpenAI-compatible endpoint (`LLM_BASE_URL` / `LLM_API_KEY`).
- **Low-Cost, Modular Steps**
  - All subcommands and `--steps` pipeline stages are individually resumable and replaceable; static-frame rendering by default (no Ken Burns jitter, no upscale blur).
- **Voice Cloning + Acoustic QC**
  - ComfyUI (`AILab_Qwen3TTSVoiceClone_Advanced`, CUDA & Apple Silicon MPS) with anti-loop token capping, `faster-whisper` ASR verification (`initial_prompt`-seeded), `highpass` + `afftdn` denoising, and VAD-guarded pause cleanup that protects sentence tails.
- **Provenance & Privacy by Default**
  - Every frame records title / creator / license / source in `credits.json|md`. `assets/`, `projects/`, `settings.yaml`, and `.env` stay local (gitignored) — the public repo carries only the reusable toolchain.
- **Publishing & Promotion Kit**
  - YouTube metadata (chapters & image credits in the description), an upload checklist for both publishing routes, and per-language LinkedIn / X drafts validated against the platform's character math.

## Prerequisites

- **Python 3.11+** — `pip install -r requirements.txt`
- **FFmpeg / FFprobe** — `brew install ffmpeg` (macOS) / `apt install ffmpeg` (Ubuntu/WSL)
- **Optional**
  - [ComfyUI](https://github.com/comfyanonymous/ComfyUI) + [ComfyUI-QwenTTS](https://github.com/1038lab/ComfyUI-QwenTTS) for local voice cloning (CUDA & Apple Silicon MPS)
  - Any OpenAI-compatible LLM / vision API (skip entirely if an interactive Coding Agent does the planning)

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

# 3a. Option A — let your AI Agent enrich projects/my-essay/plan/storyboard.json, then compile:
./toolchain/videoctl configure my-essay
# 3b. Option B — or draft translations & visual directions via any OpenAI-compatible LLM:
# ./toolchain/videoctl plan my-essay --languages zh en ja

# 4. Fetch stock candidates and open the HTML review page
./toolchain/videoctl run my-essay --steps fetch review
# -> projects/my-essay/visuals/candidates/index.html

# 5. Commit image picks (stock, or reusable local assets under assets/library/)
./toolchain/videoctl pick my-essay 's01=ov_example.jpg' 's02=ov_a.jpg,ov_b.jpg'
./toolchain/videoctl library                          # browse the local asset library
./toolchain/videoctl image my-essay s04 my-local-asset-id

# 6. TTS → ASR QC → denoise → timeline → subtitles → covers → render → verify → export
./toolchain/videoctl resume my-essay

# 7. Polish per-language 1280x720 covers (optional)
./toolchain/videoctl thumb my-essay --lang en --bg final/s03/01.jpg --size 72

# 8. YouTube audio deliverables
./toolchain/videoctl tracks my-essay --mode natural   # standalone .mp3/.m4a per language
./toolchain/videoctl tracks my-essay --mode shared    # scene-aligned multitrack bundle

# 9. Per-language publish metadata + upload checklist
./toolchain/videoctl publish my-essay                 # -> deliverables/publish.md & publish.json

# 10. LinkedIn / X promotion drafts per language
./toolchain/videoctl social my-essay --llm            # or write plan/social.json and drop --llm
# -> deliverables/linkedin_post.md & twitter_post.md
```

Everything lands in `projects/<id>/deliverables/`: `.mp4`, `_thumb.jpg`, `.srt`, `credits.md|json`, `publish.md|json`, `linkedin_post.md`, `twitter_post.md`, plus `audio_tracks/` and `youtube_multitrack/` when using `tracks`.

## CLI Reference

| Command | Purpose |
|---|---|
| `start <ms.md> --id X` | Import a manuscript, optionally with `--translation` editions |
| `plan X --languages zh en ja` | LLM-drafted translations & visual directions (or edit the storyboard yourself) |
| `configure X` | Compile `plan/storyboard.json` into the working project |
| `run X --steps …` | Resumable pipeline: `tts speech timeline subtitles thumb video verify export` |
| `pick X s01=img.jpg` | Commit reviewed image picks |
| `image X <scene> <asset>` | Import a local / library asset with provenance |
| `library` | List reusable local assets under `assets/library/` |
| `thumb X [--lang --bg --title --kicker --size --font]` | Re-render 1280×720 covers per language |
| `tracks X --mode natural\|shared\|both` | YouTube audio deliverables (standalone or multitrack) |
| `publish X [--llm]` | Per-language metadata + upload checklist |
| `social X [--llm]` | LinkedIn / X drafts (X validated against the weighted 280 limit) |
| `archive X` · `verify-archive` · `restore` | Checked edition snapshots on an external drive |
| `status X` | Project state, missing pieces, last run |

## Using With an AI Coding Agent

Point any Coding Agent at [AGENTS.md](AGENTS.md) and [skills/essay-video/SKILL.md](skills/essay-video/SKILL.md). The agent only edits per-project files under `projects/<id>/` and never hardcodes episode content into `toolchain/` — new episode = new project config, zero code edits.

## Project Layout

See [LAYOUT.md](LAYOUT.md) for the workspace layout, the asset library (`assets/voices/`, `assets/library/`), and archive conventions.

## License

[MIT](LICENSE) — the toolchain is free to use, fork, and adapt. Your manuscripts, voices, and image libraries stay yours (gitignored by design).
