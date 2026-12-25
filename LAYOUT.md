# Workspace & Asset Library Layout

```text
EssayVideoStudio/
  README.md / AGENTS.md / LAYOUT.md
  settings.example.yaml            # Copy to settings.yaml (gitignored)
  .env.example                     # Copy to .env (gitignored)
  skills/essay-video/              # Agent-agnostic workflow skill & references
  toolchain/
    videoctl                       # Shared CLI entry point
    essay_video/                   # Project lifecycle, VAD/ASR speech cleanup, archive
    pipeline/                      # Image sourcing, quality screening, charts, T2I, Ken Burns
    pipeline_ml/                   # Multi-language TTS, timeline alignment, SRT, thumbnails, video
  assets/                          # Private local assets (gitignored, never pushed)
    voices/                        # Cleaned reference voice clips (e.g. zh_ref_clean.wav)
    library/<asset_id>/            # Reusable local images + asset.json metadata
  projects/<project_id>/           # Active projects (gitignored)
    project.yaml                   # Per-project config (relative paths)
    source/                        # Original & translated manuscripts
    plan/                          # storyboard.json, storyboard.md, visuals.yaml, cues/, text/, NOTES.md
    audio/<lang>/raw/              # Raw TTS or imported narration segments
    audio/<lang>/clean/            # Denoised, loudness-normalized PCM16 WAV segments
    visuals/candidates/            # Candidate stock/archive downloads + index.html review page
    visuals/final/<scene_id>/      # Final 2560x1440 16:9 images
    visuals/credits.json|md        # Per-image attribution and license provenance
    review/                        # Project-local review artifacts (previews, frames, A/B audio); never create review_* in workspace root
    deliverables/                  # Final .mp4, _thumb.jpg, .srt, credits.*, publish.md (+upload checklist), linkedin_post.md, twitter_post.md, linkedin_en.txt, x_thread_en.txt (optional *_cn.txt via social.export_cn: true)
    work/                          # Speech ASR reports, render cache, lock, last-run.json
```

## Reusable Asset Format (`assets/library/<asset_id>/`)

Each folder in `assets/library/` contains:
- `original.jpg` (or `.png` / `.webp`)
- `asset.json`:
  ```json
  {
    "title": "Descriptive title",
    "creator": "Author or photographer",
    "license": "CC0 1.0",
    "source": "https://example.com/landing-page"
  }
  ```

List local library assets with `./toolchain/videoctl library` and import one into a scene with:
```bash
./toolchain/videoctl image <project_id> <scene_id> <asset_id>
```
