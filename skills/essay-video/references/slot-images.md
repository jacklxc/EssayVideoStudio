# Slot-Based Loop Backgrounds & Image Selection

For `video_loop` scenes where the ambient loop should occupy only ONE image-slot's
time and the rest of the scene is filled with sentence-aligned stills, declare a slot
timeline in `plan/storyboard.json` and source the stills with `slot_images.py`.

This keeps a scene visually alive (a new relevant photo every 1–3 sentences) without the
loop repeating, and keeps every still tied to the narration it underlays.

## 1. Declaring slots (`plan/storyboard.json`)

A scene with `bg_mode: "video_loop"` may carry a `slots` array. Times are **scene-relative
seconds**, contiguous, tiling the whole scene:

```json
"slots": [
  {"type": "animation", "start": 0.0, "end": 12.87},
  {"type": "image", "start": 12.87, "end": 22.42,
   "queries": ["border checkpoint", "immigration control", "border fence"],
   "concept": "Passports and visas locking people inside borders; the same labor priced differently on either side of an invisible wall.",
   "text": "护照和签证，把人锁在了墙里，于是同样的劳动，在墙两边形成了不同的价格。"},
  {"type": "image", "start": 22.42, "end": 38.6,
   "queries": ["business dinner table", "colleagues meal"],
   "concept": "Local trust and information flowing around a dinner table.",
   "text": "很多关键的信任和信息，只在当地的饭桌上流动。"}
]
```

- `type: "animation"` = the loop (usually slot 0). **Its duration must be ≥ the loop
  video's length**, or Remotion's `<Loop>` repeats it (visible 重复). See §5.
- `type: "image"` = one still. Fields:
  - `queries` — 2–3 word **English, concrete, photographable** search terms. Avoid
    abstract terms ("inequality", "heritage") — they recall charts/maps; use concrete
    ones ("slum beside skyscraper", "historic old town street") — they recall photos.
  - `concept` — one English sentence describing what the still must evoke. This is what
    the vision model scores against.
  - `text` — the source sentence(s) the slot covers (provenance / audit only).
- Slot boundaries = sentence / 意群 boundaries (1–3 sentences per slot). Derive them from
  the master-language SRT (`deliverables/<id>_<master>.srt`, absolute timecodes) minus the
  scene start (`work/render/timeline.json` → `scenes[].start`). **`timeline.json`
  `segments` is often empty — do not rely on it.**

## 2. Sourcing the stills

```bash
python3 toolchain/essay_video/slot_images.py <project_root> [sid ...]
# env: VISION_URL (default http://127.0.0.1:8080/v1/chat/completions), VISION_MODEL (default qwen)
```

For each image slot it: fetches candidates (`pipeline.sources`: openverse + wikimedia,
provenance kept) → scores each with the vision LLM against the slot `concept` → picks the
best passing one (relevance ≥ 6, no text, not too dark, cross-slot dHash dedup) → writes
`visuals/final/<sid>/slot_NN.jpg` + provenance to `work/slot_credits.json`. Existing
`slot_*.jpg` are MOVED to `bak/` (never deleted). Omit `sid` to process every slot scene.

### Scoring prompt rules (hard-won)

- Bias HARD toward photographic realism. Cap **maps / diagrams / charts / graphs /
  illustrations / flags / symbols / logos / clip-art / coats-of-arms / textbook-slide
  graphics at ≤3 EVEN IF thematically related** — they read as lesson material, not an
  evocative real-world scene. (A thematically-"perfect" choropleth world map scoring 8 was
  the bug this rule fixes.)
- `max_tokens` ≥ 800. The vision model is a reasoning model; an 80-token budget is eaten by
  reasoning → empty answer → `KeyError("relevance")`.
- Output is a single JSON `{"relevance":0-10,"has_text":bool,"too_dark":bool}`.

## 3. Curating weak slots by eye

Auto-scoring can still misjudge an abstract-concept slot (a stray photo scores 9). For
weak slots, curate manually — the agent does this, not the user:

1. Re-query with concrete terms; fetch fresh candidates (`slot_images.py` is incremental,
   or call `pipeline.sources` directly).
2. Lay candidates out **numbered** (contact sheet, ~8 cols; new/unscored first).
3. Pick the best on-topic PHOTO by eye (vision-assisted). Reject military/portrait/
   text-heavy/illustration mismatches even if the auto-score is high.
4. Copy the pick to `visuals/final/<sid>/slot_NN.jpg`; move the weak one to `bak/`; record
   its provenance (source/license/title/creator/landing) in `slot_credits.json`.

## 4. Rendering

`remotion_render.py` reads `slots`, builds `bgSlots` (loop slot + image slots resolving
`final/<sid>/slot_NN.jpg`), cross-fades at boundaries (fade-in → hold → fade-out), and
falls back to the loop if an image is missing. Render:

```bash
./toolchain/videoctl run <id> --steps video --renderer remotion   # all scenes
./toolchain/videoctl run <id> --steps video --scene s06           # one scene (smoke test)
./toolchain/videoctl tracks <id> --mode shared                    # multitrack bundle
```

## 5. Cache, loop length & ghosting pitfalls

- **Cache hash** includes each image's name+mtime+size → replacing a still auto-invalidates
  that scene. But **render-CODE changes (`remotion/` Cards.tsx etc.) do NOT change the
  hash** — after editing `remotion/`, clear `work/render/video/remotion_cache/` (move to
  `bak/`) to force a re-render.
- **Loop repetition**: the animation slot's `<Loop durationInFrames={slot}>` repeats the
  video if it's shorter than the slot. Size slow-motion loops to ≈ the slot length:
  `ffmpeg -i src.mp4 -vf "setpts=F*PTS,minterpolate=fps=30:mi_mode=mci:mc_mode=aobmc:vsbmc=1" -c:v libx264 -crf 18 -pix_fmt yuv420p -an out.mp4`
  where `F ≈ slot_duration / source_duration` (×1.02 safety). Source loops live in
  `bak/.../slow6x_orig/`; the 3× versions in `visuals/loops/`.
- **Ghosting (残影)**: background transitions must fade the OUTGOING image out as the
  incoming fades in. Fade-in-only leaves the previous image at full opacity underneath =
  double-exposure. `Cards.tsx` implements fade-in → hold → fade-out for both the slot path
  (`bgSlots`) and the image path (`bgSrcs`).