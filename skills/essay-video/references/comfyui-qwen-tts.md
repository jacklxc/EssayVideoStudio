# ComfyUI QwenTTS voice-clone — API shapes and runner skeleton

Verified against ComfyUI with the `ComfyUI-QwenTTS` custom node (class `AILab_Qwen3TTSVoiceClone_Advanced` / `AILab_Qwen3TTSVoiceClone`) at `http://127.0.0.1:8188`.

## Node graph (API format)

Three nodes. `reference_audio` comes from a `LoadAudio` node whose `audio` input is a filename inside ComfyUI's `input/` dir (the user's voice samples live there, e.g. a Chinese sample and an English sample):

```json
{
  "1": {"class_type": "LoadAudio",
        "inputs": {"audio": "zh_ref_clean.wav"}},
  "2": {"class_type": "AILab_Qwen3TTSVoiceClone_Advanced",
        "inputs": {"target_text": "<chunk text>",
                  "model_size": "1.7B",
                  "device": "auto",
                  "precision": "bf16",
                  "language": "Chinese",
                  "reference_text": "<transcript of the reference audio>",
                  "x_vector_only": false,
                  "max_new_tokens": 1024,
                  "do_sample": true,
                  "top_p": 0.95,
                  "top_k": 50,
                  "temperature": 0.85,
                  "repetition_penalty": 1.05,
                  "attention": "auto",
                  "unload_models": true,
                  "seed": 12345,
                  "reference_audio": ["1", 0]}},
  "3": {"class_type": "SaveAudioMP3",
        "inputs": {"filename_prefix": "audio/podcast_zh", "quality": "V0", "audio": ["2", 0]}}
}
```

- `language`: `Chinese` / `English` / `Japanese` per edition; keep `reference_text` in the SAME language as the reference audio.
- `filename_prefix` with an `audio/` subfolder prefix lands files in `output/audio/`; the server auto-increments a global per-prefix counter (`podcast_zh_00001.mp3`, ...). The counter survives restarts — never predict filenames, read them from the job's `outputs`.
- `seed`: use a different seed per chunk; keep the base seed per project for reproducibility. Seed sweeps for pacing use fresh seeds (e.g. base + offset blocks).
- Note: `AILab_Qwen3TTSVoiceClone` (Basic) hardcodes `do_sample=False` and `repetition_penalty=1.0`, which increases runaway-loop risk. Prefer `AILab_Qwen3TTSVoiceClone_Advanced`.

## Submit + poll

```python
import json, time, urllib.request, os
BASE = "http://127.0.0.1:8188"

def submit(prompt: dict, client_id: str) -> str:
    r = urllib.request.urlopen(BASE + "/prompt",
        data=json.dumps({"prompt": prompt, "client_id": client_id}).encode(), timeout=30)
    return json.load(r)["prompt_id"]

def wait_job(prompt_id: str, timeout: int = 900):
    # /history is DICT-KEYED by prompt_id; entries do NOT contain a prompt_id field.
    t0 = time.time()
    while time.time() - t0 < timeout:
        h = json.load(urllib.request.urlopen(BASE + "/history"))
        if prompt_id in h:
            e = h[prompt_id]
            st = e.get("status", {})
            if st.get("status_str") in ("success", "error"):
                files = []
                for od in e.get("outputs", {}).values():
                    for f in od.get("audio", []):
                        files.append(os.path.join(os.path.expanduser("~/ComfyUI/output"),
                                                  f.get("subfolder", ""), f["filename"]))
                return st["status_str"], files
        time.sleep(3)
    return "timeout", []
```

Batch pattern: submit chunk N+1 only after N's `wait_job` returns (single GPU). Run the whole batch as a background process that appends one log line per chunk (`submit`, `OK <dt> <file>`, `FAIL`); on first hard failure stop the batch — a broken config burns GPU on every remaining chunk. Make the runner resumable: at start, count existing output files for the prefix and skip already-generated segments in order.

## Voice-clone quality notes
- The reference audio is ~5–30 s of the target voice; `reference_text` must be its exact transcript — a wrong transcript measurably degrades the clone.
- Short chunks (≤ ~30 chars) can come out with odd internal pauses (staccato) that ASR similarity won't catch — the duration check (`chars/4.2` expected) plus a human spot-listen is the only catch. If a title line keeps stuttering across seeds, options: merge it into the following sentence as one spoken lead-in, or ask the user for a different reference clip.
- Per-job model reload (from `unload_models=true`) adds ~30–60 s; on a card that already holds big models, first-token latency can stretch a 100-char chunk to 10+ min. Do not treat slow as failed until the timeout fires.

## ASR verification (QC gate B)

faster-whisper is installed in the default python env (verify: `python3 -c "import faster_whisper"`).

```python
from faster_whisper import WhisperModel
m = WhisperModel("large-v3", device="cpu", compute_type="int8")  # CPU: GPU is busy with TTS
segs, info = m.transcribe(mp3_path, language="zh", beam_size=5,
                          vad_filter=True, initial_prompt="<3–5 domain words from the text>")
text = "".join(s.text for s in segs)
```

Score: NFKC-normalize both target and transcript, strip all punctuation/whitespace, `difflib.SequenceMatcher(None, t, a).ratio()`. Pass ≥ 0.85. Common false-positive diffs: 站/占, 三十/30, 是/事 — a 0.92 with such diffs is a pass. Empty transcript = the audio is a loop or silence: hard fail, do not ask the user.
