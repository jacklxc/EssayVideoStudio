"""Unit and integration tests for EssayVideoStudio v2 upgrade modules."""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
import wave
from pathlib import Path
from unittest.mock import patch

REPO_ROOT = Path(__file__).resolve().parents[1]
TOOLCHAIN = REPO_ROOT / "toolchain"
if str(TOOLCHAIN) not in sys.path:
    sys.path.insert(0, str(TOOLCHAIN))

import numpy as np

from essay_video import audio_mix, ingest, loops, project, qc_gate, remotion_render, schema
from essay_video.__main__ import media
from pipeline_ml import align, subtitle


def _write_tone_wav(path: Path, dur_s: float = 1.5, freq: float = 220.0, sr: int = 24000) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    n = int(round(dur_s * sr))
    t = np.arange(n, dtype=np.float64) / sr
    # Modulated tone so ebur128 & silencedetect measure realistic speech-like energy
    sig = 0.25 * np.sin(2.0 * np.pi * freq * t)
    pcm = (np.clip(sig, -1.0, 1.0) * 32767.0).astype(np.int16)
    with wave.open(str(path), "wb") as wf:
        wf.setparams((1, 2, sr, 0, "NONE", "not compressed"))
        wf.writeframes(pcm.tobytes())


class EssayVideoUpgradeTests(unittest.TestCase):
    def test_schema_overflow_and_loop_budget(self) -> None:
        base = {
            "master": "zh",
            "titles": {"zh": "测试标题"},
            "scenes": [
                {
                    "id": "s01",
                    "text": {"zh": "开场钩子。"},
                    "bg_mode": "solid",
                    "card": {
                        "type": "TitleCard",
                        "content": {"zh": {"headline": "短标题"}},
                    },
                }
            ],
        }
        sb = schema.validate_storyboard(base)
        self.assertEqual(len(sb.scenes), 1)

        # Overflow (> 30 CJK chars) must fail strict validation
        bad_overflow = json.loads(json.dumps(base))
        bad_overflow["scenes"][0]["card"]["content"]["zh"]["headline"] = "字" * 35
        with self.assertRaises(ValueError):
            schema.validate_storyboard(bad_overflow, strict_overflow=True)

        # > 5 new video_loop generations must fail
        too_many_loops = {"master": "zh", "titles": {"zh": "T"}, "scenes": []}
        for i in range(6):
            too_many_loops["scenes"].append({
                "id": f"s{i+1:02d}",
                "text": {"zh": "句。"},
                "bg_mode": "video_loop",
                "generate_loop": True,
            })
        with self.assertRaises(ValueError):
            schema.validate_storyboard(too_many_loops)

    def test_ingest_boss_mode_prompt_and_mocked_draft(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            notes = root / "notes.md"
            notes.write_text("- 图书馆翻到一本讲制度演化的书\n- 反直觉点：制度不是设计出来的\n", encoding="utf-8")
            out_md = root / "essay.md"

            prompt = ingest.build_draft_prompt(
                memo_text="刚才翻了目录，觉得和 AI 招聘很像",
                notes_text=notes.read_text(encoding="utf-8"),
                lang="zh",
                book_title="演化秩序",
                book_author="某作者",
            )
            self.assertIn("NEVER repeat the title verbatim", prompt)
            self.assertIn("NEVER add a spoken AI disclaimer", prompt)

            fake_resp = {
                "title": "制度为什么像演化——而不是设计",
                "paragraphs": [
                    "刚合上书，我突然想到昨天和几位工程师聊起 AI 招聘的事。",
                    "表面看我们在设计规则，实际上是筛选机制在反向塑造人——这很有意思。",
                ],
            }
            with patch.object(ingest.project, "chat_json", return_value=fake_resp):
                res = ingest.draft_from_inputs(notes_path=notes, out_path=out_md, lang="zh")

            self.assertEqual(res["paragraphs"], 2)
            md_text = out_md.read_text(encoding="utf-8")
            self.assertTrue(md_text.startswith("# 制度为什么像演化，而不是设计"))
            self.assertNotIn("——", md_text)

    def test_procedural_loop_and_prompt_guardrail(self) -> None:
        with self.assertRaises(ValueError):
            loops.validate_loop_prompt("close-up human face smiling with text overlay")
        loops.validate_loop_prompt("minimalist dark architectural shadow slowly shifting")

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "settings.yaml").write_text(
                (REPO_ROOT / "settings.example.yaml").read_text(encoding="utf-8"),
                encoding="utf-8",
            )
            sb = {
                "master": "zh",
                "titles": {"zh": "测试"},
                "scenes": [
                    {
                        "id": "s01",
                        "text": {"zh": "第一段。"},
                        "bg_mode": "video_loop",
                        "loop_tag": "thinking",
                        "generate_loop": True,
                    }
                ],
            }
            (root / "plan").mkdir(parents=True)
            (root / "plan" / "storyboard.json").write_text(json.dumps(sb), encoding="utf-8")
            with patch.object(project, "ROOT", root):
                res = loops.generate_episode_loops(root, procedural_fallback=True)
                self.assertEqual(res["generated"], ["s01"])
                loop_mp4 = root / "visuals" / "loops" / "s01.mp4"
                self.assertTrue(loop_mp4.is_file() and loop_mp4.stat().st_size > 1000)
                # Second run hits cache
                res2 = loops.generate_episode_loops(root, procedural_fallback=True)
                self.assertEqual(res2["cached"], ["s01"])

    def test_audio_mix_ducking_and_qc_gate(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            voice = root / "voice.wav"
            pad = root / "pad.wav"
            out_mp3 = root / "mixed.mp3"
            _write_tone_wav(voice, dur_s=2.0, freq=260.0)
            audio_mix.generate_ambient_pad(pad, duration_s=4.0)
            self.assertTrue(pad.is_file())

            res = audio_mix.mix_track(
                voice,
                out_mp3,
                bgm_path=pad,
                bgm_db=-26.0,
                ducking=True,
                scene_starts=[0.0, 1.0],
                target_lufs=-14.0,
            )
            self.assertTrue(out_mp3.is_file())
            self.assertAlmostEqual(res["duration_s"], 2.0, delta=0.15)
            loud = qc_gate.check_loudness(out_mp3, target_lufs=-14.0, tolerance_lu=3.0)
            self.assertTrue(loud["ok"], loud)
            sil = qc_gate.check_dead_silence(out_mp3, max_silence_s=2.0)
            self.assertTrue(sil["ok"], sil)

    def test_remotion_props_cache_and_e2e_render(self) -> None:
        if not remotion_render.remotion_available() or not remotion_render.find_browser_executable():
            self.skipTest("Remotion or local Chromium not available")
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "settings.yaml").write_text(
                (REPO_ROOT / "settings.example.yaml").read_text(encoding="utf-8"),
                encoding="utf-8",
            )
            zh_md = root / "zh.md"
            zh_md.write_text("# Remotion 测试\n\n第一句反直觉钩子。\n\n第二句展开论点。\n", encoding="utf-8")

            with patch.object(project, "ROOT", root):
                proj_dir = project.initialize(zh_md, "remotion-demo", "zh", {})
                sb_path = proj_dir / "plan" / "storyboard.json"
                sb = project.read_json(sb_path)
                sb["scenes"][0]["card"] = {
                    "type": "TitleCard",
                    "content": {"zh": {"kicker": "TEST", "headline": "Remotion 测试"}},
                }
                sb["scenes"][1]["bg_mode"] = "video_loop"
                sb["scenes"][1]["generate_loop"] = True
                sb["scenes"][1]["card"] = {
                    "type": "QuoteCard",
                    "content": {"zh": {"quote": "第一句反直觉钩子。", "highlight_terms": ["钩子"]}},
                }
                project.write_json(sb_path, sb)
                project.compile_plan(proj_dir)
                loops.generate_episode_loops(proj_dir, procedural_fallback=True)

                cues = {}
                for seg_id in ("S01_01", "S02_01"):
                    wav_p = proj_dir / "audio" / "zh" / "clean" / f"{seg_id}.wav"
                    _write_tone_wav(wav_p, dur_s=0.8)
                    cues[seg_id] = [{"start": 0.0, "end": 0.8, "text": seg_id}]
                project.write_json(proj_dir / "plan" / "cues" / "zh.json", cues)

                p = media(proj_dir)
                align.build_natural(p)
                tl_path = p.dir / "timeline_zh.json"
                mix_res = audio_mix.mix_project_language(p, "zh", tl_path)
                tl = project.read_json(tl_path)
                res = remotion_render.render_language_video(
                    p, "zh", tl, audio_path=Path(mix_res["audio"])
                )
                self.assertEqual(res["rendered_scenes"], 2)
                self.assertTrue(Path(res["file"]).is_file())

                # Second render with unchanged storyboard must hit scene cache 100%
                res_cached = remotion_render.render_language_video(
                    p, "zh", tl, audio_path=Path(mix_res["audio"])
                )
                self.assertEqual(res_cached["cached_scenes"], 2)
                self.assertEqual(res_cached["rendered_scenes"], 0)

                gate = qc_gate.run_qc_gate(proj_dir, p, raise_on_fail=True)
                self.assertTrue(gate["passed"], gate)

    def test_minimax_h3_workflow_builder_and_per_lang_speed(self) -> None:
        wf_t2v = loops.build_minimax_h3_workflow("minimalist golden handcuffs", width=768, height=448, length=97)
        self.assertIn("104", wf_t2v)
        self.assertNotIn("50", wf_t2v)
        self.assertEqual(wf_t2v["70"]["class_type"], "MiniMaxH3TurboLoRA")

        wf_i2v = loops.build_minimax_h3_workflow("subtle golden glint", first_frame_name="handcuffs.jpg")
        self.assertEqual(wf_i2v["50"]["inputs"]["image"], "handcuffs.jpg")
        self.assertEqual(wf_i2v["104"]["inputs"]["first_frame"], ["50", 0])

        with self.assertRaises(ValueError):
            loops.build_minimax_h3_workflow("bad dims", width=768, height=432)

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "settings.yaml").write_text(
                (REPO_ROOT / "settings.example.yaml").read_text(encoding="utf-8"),
                encoding="utf-8",
            )
            zh_md = root / "zh.md"
            ja_md = root / "ja.md"
            zh_md.write_text("# 标题\n\n第一句开场钩子。\n\n第二句正文。\n", encoding="utf-8")
            ja_md.write_text("# タイトル\n\n最初のフック。\n\n二つ目の文。\n", encoding="utf-8")

            with patch.object(project, "ROOT", root):
                proj_dir = project.initialize(zh_md, "spd-demo", "zh", {"ja": ja_md})
                import yaml
                cfg_p = proj_dir / "project.yaml"
                cfg = yaml.safe_load(cfg_p.read_text(encoding="utf-8"))
                cfg["languages"]["ja"]["speed"] = 1.5
                cfg_p.write_text(yaml.safe_dump(cfg, allow_unicode=True), encoding="utf-8")

                for lang, dur_s in (("zh", 1.2), ("ja", 1.8)):
                    cues = {}
                    for seg_id in ("S01_01", "S02_01"):
                        _write_tone_wav(proj_dir / "audio" / lang / "clean" / f"{seg_id}.wav", dur_s=dur_s)
                        cues[seg_id] = [{"start": 0.0, "end": dur_s, "text": seg_id}]
                    project.write_json(proj_dir / "plan" / "cues" / f"{lang}.json", cues)

                p = media(proj_dir)
                tl = align.build_scene_slot(p, ["zh", "ja"])
                # 1.8s / 1.5 = 1.2s so ja matches zh without forcing zh to wait
                self.assertAlmostEqual(tl["languages"]["ja"]["duration_s"], tl["languages"]["zh"]["duration_s"], delta=0.2)
                srt_out = subtitle.build(p, ["ja"])
                srt_txt = Path(srt_out["ja"]).read_text(encoding="utf-8")
                self.assertIn("S02_01", srt_txt)


if __name__ == "__main__":
    unittest.main()
