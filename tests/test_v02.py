"""Unit tests for EssayVideoStudio v0.2.0 retention, infographic, and packaging upgrades."""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

REPO_ROOT = Path(__file__).resolve().parents[1]
TOOLCHAIN = REPO_ROOT / "toolchain"
if str(TOOLCHAIN) not in sys.path:
    sys.path.insert(0, str(TOOLCHAIN))

from PIL import Image

from essay_video import project, qc_gate, remotion_render, schema, script_rewrite, social, speech, youtube
from pipeline_ml import comfy, config as ml_config, thumb


class EssayVideoV02Tests(unittest.TestCase):
    def test_primary_upload_lang_defaults_to_master_and_respects_override(self) -> None:
        proj = SimpleNamespace(langs=["zh", "en", "ja"], master="zh", cfg={"master": "zh"})
        self.assertEqual(youtube.primary_upload_lang(proj), "zh")

        proj_override = SimpleNamespace(
            langs=["zh", "en"], master="zh", cfg={"master": "zh", "youtube": {"primary_lang": "en"}}
        )
        self.assertEqual(youtube.primary_upload_lang(proj_override), "en")

    def test_episode_prefix_detection(self) -> None:
        self.assertTrue(youtube.has_episode_prefix("[EP 5] AI 时代如何不被替代？"))
        self.assertTrue(youtube.has_episode_prefix("EP3: 一墙之隔"))
        self.assertTrue(youtube.has_episode_prefix("第2期 从科举回到察举"))
        self.assertFalse(youtube.has_episode_prefix("写代码满分的 AI，为什么搞不定周报？"))

    def test_new_infographic_card_schemas(self) -> None:
        sb_dict = {
            "master": "zh",
            "titles": {"zh": "写代码满分的 AI，为什么写不好周报？"},
            "scenes": [
                {
                    "id": "s01",
                    "text": {"zh": "上周我让 AI 写周报，改了五遍还是没法发。"},
                    "bg_mode": "solid",
                    "card": {
                        "type": "TitleCard",
                        "content": {"zh": {"headline": "标准答案的陷阱", "max_duration_s": 3.5}},
                    },
                },
                {
                    "id": "s02",
                    "text": {"zh": "同样的手艺，价格差七倍。"},
                    "bg_mode": "solid",
                    "card": {
                        "type": "BigNumberCard",
                        "content": {
                            "zh": {
                                "headline": "同样的理发",
                                "stats": [
                                    {"value": "30", "unit": "RMB", "label": "中国"},
                                    {"value": "30", "unit": "USD", "label": "美国", "highlight": True},
                                ],
                            }
                        },
                    },
                },
                {
                    "id": "s03",
                    "text": {"zh": "RLVR 有标准答案，RLHF 没有。"},
                    "bg_mode": "solid",
                    "card": {
                        "type": "QuadrantChart",
                        "content": {
                            "zh": {
                                "chart_title": "有答案 vs 无答案",
                                "quadrant": {
                                    "x_left": "难验证",
                                    "x_right": "易验证",
                                    "y_top": "高价值",
                                    "y_bottom": "低价值",
                                    "corners": ["A", "B", "C", "D"],
                                    "points": [
                                        {"label": "写代码", "x": 0.7, "y": 0.6, "highlight": True},
                                        {"label": "写周报", "x": -0.6, "y": 0.4},
                                    ],
                                },
                            }
                        },
                    },
                },
                {
                    "id": "s04",
                    "text": {"zh": "从产出到定义。"},
                    "bg_mode": "solid",
                    "card": {
                        "type": "FlowDiagram",
                        "content": {
                            "zh": {
                                "headline": "价值转移路径",
                                "flow_steps": [
                                    {"label": "执行", "detail": "AI 免费"},
                                    {"label": "验证", "detail": "RLVR 接管"},
                                    {"label": "定义", "detail": "人类溢价", "highlight": True},
                                ],
                            }
                        },
                    },
                },
            ],
        }
        sb = schema.validate_storyboard(sb_dict)
        self.assertEqual(len(sb.scenes), 4)

        # Invalid quadrant corners count must fail validation
        bad = json.loads(json.dumps(sb_dict))
        bad["scenes"][2]["card"]["content"]["zh"]["quadrant"]["corners"] = ["only", "two"]
        with self.assertRaises(ValueError):
            schema.validate_storyboard(bad)

    def test_no_silent_cross_language_card_fallback(self) -> None:
        sb = schema.validate_storyboard(
            {
                "master": "zh",
                "titles": {"zh": "中文标题", "en": "EN Title"},
                "scenes": [
                    {
                        "id": "s01",
                        "text": {"zh": "钩子", "en": "Hook"},
                        "card": {
                            "type": "TitleCard",
                            "content": {"en": {"headline": "ONLY ENGLISH"}},
                        },
                    }
                ],
            }
        )
        proj = SimpleNamespace(cfg={})
        with self.assertRaises(ValueError) as ctx:
            remotion_render._default_card_for_scene(
                proj, sb, sb.scenes[0], "s01", "zh", 0, False
            )
        self.assertIn("missing language 'zh'", str(ctx.exception))

    def test_packaging_qc_catches_ep_prefix_repeat_and_missing_lang(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "plan").mkdir(parents=True)
            bad_sb = {
                "master": "zh",
                "titles": {"zh": "[EP 5] AI 时代如何不被替代？它会产出价值"},
                "scenes": [
                    {
                        "id": "s01",
                        "text": {"zh": "[EP 5] AI 时代如何不被替代？它会产出价值。后面解释。"},
                        "bg_mode": "video_loop",
                        "card": {"type": "TitleCard", "content": {"en": {"headline": "English Only"}}},
                    },
                    {"id": "s02", "text": {"zh": "二"}, "bg_mode": "video_loop"},
                    {"id": "s03", "text": {"zh": "三"}, "bg_mode": "video_loop"},
                    {"id": "s04", "text": {"zh": "四"}, "bg_mode": "video_loop"},
                ],
            }
            (root / "plan" / "storyboard.json").write_text(json.dumps(bad_sb, ensure_ascii=False), encoding="utf-8")
            res = qc_gate.check_packaging_rules(root, ["zh"])
            self.assertFalse(res["ok"])
            joined = "\n".join(res["errors"])
            self.assertIn("episode prefix", joined)
            self.assertIn("repeats the title", joined)
            self.assertIn("missing language 'zh'", joined)
            self.assertTrue(any("video_loop" in w for w in res["warnings"]))
            self.assertTrue(any("zero infographic" in w for w in res["warnings"]))

    def test_linkedin_forbids_body_url_and_supports_seed_mode(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "plan").mkdir(parents=True)
            proj = SimpleNamespace(langs=["zh"], name="demo")

            # Release mode rejects URL inside LinkedIn body
            (root / "plan" / "social.json").write_text(
                json.dumps(
                    {
                        "zh": {
                            "linkedin": "看我的视频 https://youtu.be/abc123",
                            "twitter": "好问题？一支短片。",
                        }
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            with self.assertRaises(ValueError):
                social.build_social(root, proj)

            # Release mode passes with link-free body + first comment
            (root / "plan" / "social.json").write_text(
                json.dumps(
                    {
                        "zh": {
                            "linkedin": "AI 写代码早就超过我了，为什么周报还是写不好？",
                            "first_comment": "完整视频：https://youtu.be/abc123",
                            "twitter": "写代码满分的 AI，为什么搞不定周报？",
                        }
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            res = social.build_social(root, proj)
            self.assertTrue(res["zh"]["linkedin_link_in_comment"])
            li_md = (root / "deliverables" / "linkedin_post.md").read_text(encoding="utf-8")
            self.assertIn("### First comment", li_md)
            self.assertIn("https://youtu.be/abc123", li_md)

            # Seed mode produces linkedin_seed.md
            (root / "plan" / "social_seed.json").write_text(
                json.dumps({"zh": {"linkedin": "纯中文试水温话题帖，零外链，你怎么看？"}}, ensure_ascii=False),
                encoding="utf-8",
            )
            seed_res = social.build_social(root, proj, mode="seed")
            self.assertEqual(seed_res["zh"]["mode"], "seed")
            self.assertTrue((root / "deliverables" / "linkedin_seed.md").is_file())

    def test_social_defaults_to_english_exports_and_opt_in_cn(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "plan").mkdir(parents=True)
            (root / "plan" / "social.json").write_text(
                json.dumps(
                    {
                        "zh": {
                            "linkedin": "中文短帖正文，无外链。",
                            "first_comment": "完整视频：[link]",
                            "twitter_thread": ["中文第一条。", "中文第二条。"],
                        },
                        "en": {
                            "linkedin": "Hook line here.\n\nPoint one.\n\nPoint two.\n\nFull essay and video in the comments.",
                            "first_comment": "Full essay & video (English audio track included): [link]",
                            "twitter_thread": [
                                "Hook tweet with no link.",
                                "Second tweet with insight. English audio track included:",
                            ],
                        },
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            # Default: exports English paste-ready files, not CN files
            proj_default = SimpleNamespace(langs=["zh", "en"], name="demo", cfg={"master": "zh"})
            res = social.build_social(root, proj_default)
            self.assertIn("linkedin_words", res["en"])
            self.assertTrue((root / "deliverables" / "linkedin_en.txt").is_file())
            self.assertTrue((root / "deliverables" / "x_thread_en.txt").is_file())
            self.assertFalse((root / "deliverables" / "linkedin_cn.txt").exists())
            self.assertFalse((root / "deliverables" / "x_thread_cn.txt").exists())
            li_en = (root / "deliverables" / "linkedin_en.txt").read_text(encoding="utf-8")
            self.assertIn("[First comment]", li_en)
            self.assertIn("English audio track included", li_en)
            x_en = (root / "deliverables" / "x_thread_en.txt").read_text(encoding="utf-8")
            self.assertIn("=== 1/2 (Main post, no link)", x_en)
            self.assertIn("=== 2/2 (Reply to 1/2, link included)", x_en)
            self.assertIn("/280]", x_en)

            # Opt-in export_cn: true emits optional CN files as well
            proj_cn = SimpleNamespace(
                langs=["zh", "en"], name="demo", cfg={"master": "zh", "social": {"export_cn": True}}
            )
            social.build_social(root, proj_cn)
            self.assertTrue((root / "deliverables" / "linkedin_cn.txt").is_file())
            self.assertTrue((root / "deliverables" / "x_thread_cn.txt").is_file())

    def test_script_rewrite_punctuation_and_backup_apply(self) -> None:
        cleaned = script_rewrite.optimize_tts_punctuation("AI 很强——但周报还是写不好 ， 为什么？", "zh")
        self.assertNotIn("——", cleaned)
        self.assertIn("，", cleaned)
        self.assertNotIn(" ， ", cleaned)

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "plan").mkdir(parents=True)
            sb_path = root / "plan" / "storyboard.json"
            sb_path.write_text(
                json.dumps(
                    {
                        "master": "zh",
                        "titles": {"zh": "[EP 6] 旧标题"},
                        "scenes": [{"id": "s01", "text": {"zh": "旧标题。正文。"}}],
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            fake_rw = {
                "title_options": ["写代码满分的 AI，为什么搞不定职场？"],
                "thumb_text": "标准答案的陷阱",
                "scenes": [
                    {
                        "id": "s01",
                        "text": "上周我让 AI 写周报——改了五遍还是没法发。",
                        "card_type": "QuadrantChart",
                        "beat_note": "开场痛点",
                    }
                ],
            }
            with patch.object(script_rewrite.proj_mod, "chat_json", return_value=fake_rw):
                res = script_rewrite.rewrite_project(
                    root, lang="zh", use_llm=True, apply_to_storyboard=True
                )
            self.assertTrue(res["applied"])
            self.assertTrue((root / "plan" / "rewrite.md").is_file())
            self.assertTrue(list((root / "plan" / "bak").glob("storyboard.*.json")))
            new_sb = json.loads(sb_path.read_text(encoding="utf-8"))
            self.assertEqual(new_sb["titles"]["zh"], "写代码满分的 AI，为什么搞不定职场？")
            self.assertNotIn("——", new_sb["scenes"][0]["text"]["zh"])

    def test_minimal_thumbnail_layout(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            img_dir = root / "visuals" / "final" / "s01"
            img_dir.mkdir(parents=True)
            Image.new("RGB", (1280, 720), (35, 55, 85)).save(img_dir / "01.jpg")
            proj = SimpleNamespace(
                name="min-demo",
                dir=root,
                images_dir=root / "visuals",
                langs=["zh"],
                cfg={
                    "title": "默认标题",
                    "languages": {
                        "zh": {
                            "thumb": {
                                "layout": "minimal",
                                "background": "final/s01/01.jpg",
                                "kicker": "SHOULD BE HIDDEN",
                                "footer": "SHOULD BE HIDDEN",
                                "title": "标准答案陷阱",
                                "highlight": "陷阱",
                            }
                        }
                    },
                },
            )
            out = thumb.build(proj, ["zh"])
            p = Path(out["zh"])
            self.assertTrue(p.is_file())
            with Image.open(p) as im:
                self.assertEqual(im.size, (1280, 720))

    def test_custom_voice_workflow_and_per_segment_instruct_config(self) -> None:
        cv = comfy.ComfyTTS(
            node="AILab_Qwen3TTSCustomVoice_Advanced",
            speaker="Ryan",
            instruct="Calm, curious essayist tone",
            unload_models=False,
        )
        wf = cv.build_workflow(
            "AI 写代码早就超过我了，为什么连一份周报都写不好？",
            "zh",
            42,
            "ep6_zh_S01_01",
            max_new_tokens=768,
            instruct="克制但带点反问和好奇感，像对朋友讲一件反常识的事",
        )
        self.assertNotIn("10", wf)
        self.assertEqual(wf["20"]["class_type"], "AILab_Qwen3TTSCustomVoice_Advanced")
        inputs = wf["20"]["inputs"]
        self.assertEqual(inputs["speaker"], "Ryan")
        self.assertEqual(inputs["language"], "Chinese")
        self.assertEqual(inputs["max_new_tokens"], 768)
        self.assertIn("反常识", inputs["instruct"])
        self.assertTrue(inputs["do_sample"])

        # Unknown speaker fails fast before queueing GPU work
        with self.assertRaises(ValueError):
            cv.build_workflow("hi", "en", 1, "bad", speaker="NonExistentSpeaker")

        # VoiceClone workflow stays untouched (keeps LoadAudio node 10)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            voice = root / "assets" / "voices" / "zh_ref.wav"
            voice.parent.mkdir(parents=True)
            voice.write_bytes(b"RIFFdemo")
            with patch.dict("os.environ", {"ESSAY_VIDEO_ROOT": str(root)}):
                vc = comfy.ComfyTTS(
                    node="AILab_Qwen3TTSVoiceClone_Advanced",
                    input_dir=str(root),
                    unload_models=False,
                )
                wf_vc = vc.build_workflow("测试", "zh", 7, "p", str(voice), "参考文本")
            self.assertIn("10", wf_vc)
            self.assertEqual(wf_vc["20"]["class_type"], "AILab_Qwen3TTSVoiceClone_Advanced")

        # project.yaml parses tts_node / speaker / instruct / instructs
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            yaml_text = (
                "name: cv-demo\n"
                "master: zh\n"
                "languages:\n"
                "  zh:\n"
                "    text_dir: plan/text/zh\n"
                "    tts_node: AILab_Qwen3TTSCustomVoice_Advanced\n"
                "    speaker: Dylan\n"
                "    instruct: 沉稳克制\n"
                "    instructs:\n"
                "      S01_01: 略带反问与停顿\n"
                "scenes:\n"
                "  - {id: s01, segments: {zh: [S01_01]}}\n"
            )
            (root / "project.yaml").write_text(yaml_text, encoding="utf-8")
            p = ml_config.load(root)
            zh = p.lang("zh")
            self.assertEqual(zh.tts_node, "AILab_Qwen3TTSCustomVoice_Advanced")
            self.assertEqual(zh.speaker, "Dylan")
            self.assertEqual(zh.instruct, "沉稳克制")
            self.assertEqual(zh.instructs["S01_01"], "略带反问与停顿")

    def test_zh_speech_plan_tightens_long_interior_pauses(self) -> None:
        # 24kHz -> 20 rms bins per second; total 4.0s with 1.2s silent gap from 1.0 to 2.2s
        data = {
            "duration": 4.0,
            "vad": [[0.2, 1.0], [2.2, 3.6]],
            "words": [
                [0.2, 1.0, "第一句", 0.95],
                [2.2, 3.6, "第二句", 0.95],
            ],
            "expected": "第一句第二句",
            "rms": [-30.0] * 80,
        }
        edits = speech.plan("zh", data)
        self.assertTrue(any(kind == "trim_pause" for _, _, _, kind in edits), edits)

        # Short 0.5s gap must remain untouched (no over-trimming)
        data_short = {
            "duration": 3.0,
            "vad": [[0.2, 1.0], [1.5, 2.6]],
            "words": [
                [0.2, 1.0, "第一句", 0.95],
                [1.5, 2.6, "第二句", 0.95],
            ],
            "expected": "第一句第二句",
            "rms": [-80.0] * 60,
        }
        edits_short = speech.plan("zh", data_short)
        self.assertFalse(any(kind == "trim_pause" for _, _, _, kind in edits_short), edits_short)


if __name__ == "__main__":
    unittest.main()
