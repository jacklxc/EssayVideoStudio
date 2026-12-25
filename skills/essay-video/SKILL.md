---
name: essay-video
description: Turn a manuscript or existing narration into a single- or multi-language essay video using EssayVideoStudio.
version: 4.2.0
license: MIT
---

# Essay Video Pipeline (Agent- & LLM-Agnostic)

Use this skill for turning voice memos, book notes, or UTF-8 Markdown essays into narrated videos in one or more languages (`zh`, `en`, `ja`) using either programmatic **Remotion** motion-graphic cards (`renderer: remotion`, default) or classic static frames (`renderer: still`). Works with any AI Coding Agent or standalone CLI.

## Entry Point & Layout

- CLI entry: `./toolchain/videoctl`
- Active projects: `projects/<id>/`
- Private local voices, image library, ambient loops, and BGM: `assets/voices/`, `assets/library/`, `assets/loops/`, `assets/audio/` (gitignored)
- Global defaults: `settings.yaml` (copied from `settings.example.yaml`)

## Standard Workflow

0. **Boss Mode input (optional)**: Turn a 5-minute voice memo (`.m4a/.mp3/.wav`) and/or rough book notes into a Fair Use, hook-first essay manuscript:
   ```bash
   ./toolchain/videoctl memo --memo path/to/memo.m4a --notes path/to/notes.md --out path/to/essay.md --lang zh [--book-title "..."] [--init-id YYYYMMDD-slug]
   ```
1. **Import manuscript**:
   ```bash
   ./toolchain/videoctl start path/to/essay.md --id YYYYMMDD-slug [--lang zh] [--translation en=en.md] [--translation ja=ja.md]
   ```
2. **Script Rewrite & Plan**:
   - **Rewrite for video retention (`videoctl rewrite`)**: Between `start` and `tts`, convert blog prose to a hook-first spoken script (never repeat the title verbatim in `s01`, curiosity-gap title without `[EP X]`, Pattern Interrupts every 45–60s, clean TTS punctuation). Use `./toolchain/videoctl rewrite <id> --llm [--apply]` (or write `plan/rewrite.json` directly with your Coding Agent). Original `storyboard.json` is backed up to `plan/bak/`.
   - **With an interactive Coding Agent (recommended)**: Read `projects/<id>/plan/storyboard.json`, add missing translations (if needed), populate `card.content[lang]` for **every** target language (no silent cross-language fallback), write concrete 2–3 word English `queries` and visual `note` per scene, then run `./toolchain/videoctl configure <id>`.
   - **With an external OpenAI-compatible LLM**: Run `./toolchain/videoctl plan <id> --languages zh en ja` (uses `llm:` in `settings.yaml` or `.env`).
3. **Visuals & Video Loops (Infographic-First)**:
   - **Remotion mode (default)**: Prefer programmatic infographic cards (`BigNumberCard`, `QuadrantChart`, `FlowDiagram`, `TwoColumnCompare`, `StatChart`, `BulletList`, `QuoteCard`, `TitleCard` with `max_duration_s: 4.0`) with automatic progressive beat reveals every 3–5s and SHA-256 per-scene caching. Keep `video_loop` scenes `<= 30%` of the episode (`<= 5` new loops generated via `./toolchain/videoctl loops <id>`). Keep `show_subtitles: true` and `show_progress_bar: false`.
   - **Image scenes (`bg_mode: "image"` or `renderer: still`)**: Edit `projects/<id>/plan/visuals.yaml` to set `sources: {openverse_stock: true, openverse: false, wikimedia: false}`, run `./toolchain/videoctl run <id> --steps fetch review`, inspect `visuals/candidates/index.html`, and commit picks with `pick` or `image`.
   - **Slot-based loop scenes (`bg_mode: "video_loop"` + `slots`)**: When the ambient loop should occupy only ONE image-slot's time and the rest of the scene is sentence-aligned stills, declare `slots: [{type: "animation"|"image", start, end, queries?, concept?, text?}]` (scene-relative seconds, contiguous, tiling the whole scene) in `plan/storyboard.json`. Slot 0 is the loop; each `image` slot gets one still at `visuals/final/<sid>/slot_NN.jpg`. Source the stills with `python3 toolchain/essay_video/slot_images.py <project_root> [sid ...]` (fetch → vision-score → select), then curate weak slots by eye. `remotion_render.py` builds cross-faded `bgSlots` and falls back to the loop if a still is missing. Full details: `references/slot-images.md`.
4. **Narrate, Mix, QC, Render & Export**:
   ```bash
   ./toolchain/videoctl resume <id>
   ```
   Or run individual steps: `--steps loops tts speech timeline mix subtitles thumb video verify export`.
   - `mix`: Mixes narration with sidechain-ducked ambient BGM (auto-generates a minimal pad if `bgm` is empty) and normalizes to `-14 LUFS`.
   - `video --renderer remotion --scene s03`: Re-renders only changed/selected scenes via per-scene cache.
   - `qc <id>`: Runs deterministic pre-mux gates (storyboard contract/anti-overflow, A/V sync `<= 0.15s`, dead silence `<= 2.0s`, `-14 LUFS`, and TTS WER reports).
5. **YouTube thumbnails & multi-language audio tracks**:
   - Customize and re-export 1280×720 covers without re-rendering video:
     ```bash
     ./toolchain/videoctl thumb <id> [--lang zh] [--layout minimal] [--highlight "关键词"] [--bg final/s05/01.jpg] [--title "..."]
     ```
     Use `--layout minimal` for high-contrast mobile-friendly covers (4–8 big chars, no `kicker`/`footer` clutter). Always visually inspect rendered `_thumb.jpg` files before uploading.
   - Export standalone audio tracks or a scene-synchronized YouTube Multi-Language Audio bundle:
     ```bash
     ./toolchain/videoctl tracks <id> --mode natural   # -> deliverables/audio_tracks/
     ./toolchain/videoctl tracks <id> --mode shared    # -> deliverables/youtube_multitrack/ (equal-length tracks + multitrack MP4 + aligned SRT)
     ```
   - Generate YouTube publishing metadata (title, description with chapter timestamps & image credits, and keyword/tag list):
     - Write `projects/<id>/plan/publish.json` directly (with per-language `title`, `description`, `keywords`) and run `./toolchain/videoctl publish <id>`, or run `./toolchain/videoctl publish <id> --llm` to generate via the configured LLM. Outputs land in `deliverables/publish.md` and `deliverables/publish.json`.
     - `publish.md` ends with a generated **upload checklist**: separate videos per language (mp4 + cover + SRT + that language's metadata) and one shared-timeline video with per-language audio tracks & SRTs from `youtube_multitrack/`, uploaded via YouTube's multi-language audio feature.
6. **Promote (LinkedIn / X — English Main Accounts; CN Decoupled)**:
   - Pre-video topic test: run `./toolchain/videoctl social <id> --mode seed [--llm]` to generate a link-free LinkedIn post (`deliverables/linkedin_seed.md`) before committing full production time.
   - Release promotion: write `projects/<id>/plan/social.json` as `{lang: {linkedin, first_comment, twitter, twitter_thread?}}` (agent-drafted or via `./toolchain/videoctl social <id> --llm`), then run `./toolchain/videoctl social <id>`. Outputs: `deliverables/linkedin_post.md`, `twitter_post.md`, and paste-ready **`linkedin_en.txt` / `x_thread_en.txt`** (default English main accounts; opt-in `social.export_cn: true` also emits `linkedin_cn.txt` / `x_thread_cn.txt` for a separate CN X alt account).
   - **Distribution matrix**:
     - **LinkedIn main account**: English-only Thought Leadership (pick high-substance research/engineering episodes). Always post a **shortened 150–250 word Feed Post** (never the full essay) using the 4-part template: (1) 1–2 line pre-fold hook, (2) 3 short paragraphs or 3 bullets (<=2 lines each), (3) 1 closing punchline + comment CTA (`Full essay & N-min video (English audio track included) in the comments.`), (4) **zero URLs in the body** (the tool rejects links in the body — put blog & YouTube links in `first_comment`). Attach 1 minimal English slide chart from the video.
     - **X main account**: English-only concise Thread + 1–2 minimal English slide charts (Tweet 1 has NO URL; last tweet carries `[link]` + `English audio track included`). Never mix Chinese into the English main account.
     - **Chinese main-track distribution**: Bilibili (full video as-is), Xiaohongshu (3–4 slide charts + ~300-char CN note), optional separate pure-CN X alt account.
   - House style: localize per language (never translate literally); no hashtags/emoji by default; no AI-generation disclaimer in post bodies, video descriptions, or blog posts unless explicitly requested.
   - X drafts are hard-validated against the weighted 280 limit: CJK/fullwidth characters count 2, every URL counts 23 (the check already includes the link). Over-length drafts fail with the exact count.

## Engineering Rules & Hard-Won Lessons

- **Static frames by default**: Essay videos default to `1280×720` static frames (`-loop 1 -t dur`) to avoid subpixel Ken Burns jitter and 1080p->4K upscaling blur. Split long scenes (>20s) across 2–3 images (`01.jpg`, `02.jpg`, `03.jpg`).
- **Natural timelines per language**: Keep `timeline: natural` when publishing separate language videos; `scene_slot` forces fast languages to stall in long silences waiting for slower translations.
- **Visual layer selection**:
  - Concrete objects/places -> `openverse_stock` / `pexels` / `pixabay` (2–3 word queries; Openverse ANDs all words).
  - Historical/archival -> `nasa`, `loc`, `met`, `wikimedia` (`intitle:` terms).
  - Numbers/comparisons -> `python3 -m pipeline charts -p projects/<id>/plan/visuals.yaml` (`matplotlib`, only numbers present in the manuscript).
  - Abstract concepts -> AI image generation (`python3 -m pipeline t2i -p projects/<id>/plan/visuals.yaml` or agent image tool) with concrete visual metaphors, explicit clothing descriptions, and negative prompts (`nude, bare skin, text, watermark, logo, deformed hands`).
- **Slot loops, crossfade & render cache**:
  - Size the animation loop ≥ its slot's duration (slow-motion via `setpts=3*PTS` + `minterpolate=fps=30`) or Remotion's `<Loop>` repeats it — visible repetition. Derive the factor from `slot_duration / source_duration`.
  - Background transitions must fade the OUTGOING image out as the incoming fades in (fade-in → hold → fade-out). Fade-in-only leaves the previous image at full opacity underneath = ghosting / 残影.
  - The per-scene cache hashes each image's name+mtime+size, so replacing a still auto-invalidates that scene — but render-CODE changes (`remotion/` Cards.tsx etc.) do NOT. After editing `remotion/`, clear `work/render/video/remotion_cache/` to force a re-render.
- **Multilingual sentence-level alignment**: Align per sentence, not whole-video: keep the master (`zh`) at 1.0×, speed up `en`/`ja` (≤1.15×), and distribute each language's slack into inter-sentence gaps so all three hit the same scene boundaries. Then `videoctl tracks <id> --mode shared` yields equal-length tracks + one multitrack MP4 (master video + per-language audio + aligned SRT).
- **Vision-scored still selection**: Bias the scoring prompt toward photographic realism — cap maps/diagrams/charts/illustrations/flags/logos/textbook-slide graphics at ≤3 even when thematically related (they read as lesson material). Use concrete, photographable queries (abstract terms recall charts). `max_tokens` ≥ 800 (reasoning models burn small budgets → empty answers). Auto-score can still misjudge abstract slots; curate those by eye (see `references/slot-images.md`).
- **TTS & Audio Quality**:
  - Preprocess reference voice clips before cloning: remove leading/trailing room-noise silence, high-pass `< 90 Hz` rumble, apply light FFT denoise (`afftdn`), and normalize loudness to ~`-18 LUFS`. Dirty reference prefixes cause cloned low-frequency wind noise in every pause.
  - Replace em-dashes (`—`/`——`) with commas in narration text to avoid TTS hallucinations.
  - Use `AILab_Qwen3TTSVoiceClone_Advanced` (default) with `do_sample=True`, `repetition_penalty=1.05`, and a duration-proportional `max_new_tokens` cap (prevents 2048-token / 163.8s runaway loops).
  - For prompt-controlled tone/emotion (no reference audio required), set `tts_node: AILab_Qwen3TTSCustomVoice_Advanced`, `speaker` (`Aiden`/`Dylan`/`Eric`/`Ono_Anna`/`Ryan`/`Serena`/`Sohee`/`Uncle_Fu`/`Vivian`), default `instruct`, and optional per-segment `instructs: {S01_01: "..."}` under `languages.<lang>` in `project.yaml`. Generate in 2–4 sentence semantic segments (~15–25s) so prosody stays natural while leaving enough gaps for `build_scene_slot` trilingual alignment.
  - Never send `x_vector_only=True` on `AILab_Qwen3TTSVoiceClone` when ICL reference text is available; never send `/interrupt` as routine queue cleanup.
  - Always pass `initial_prompt` to `faster-whisper` ASR QC (`speech.py`) so rare proper nouns or historical terms aren't mis-scored as homophones.
  - Protect sentence tails (`speech_end_guard >= 0.25s`, `highpass=f=85`, `afftdn` + guarded silence muting only outside VAD+ASR word boundaries) instead of aggressive `silenceremove` clamping.
- **Thumbnails**: Always pick per-language CJK/Latin fonts (`thumb.py` auto-detects Linux and macOS system fonts) and visually inspect rendered `_thumb.jpg` covers to catch missing-glyph tofu boxes.
- **Asset safety**: Never delete generated takes or candidates; move superseded files to `bak/` or `_archive/`.
