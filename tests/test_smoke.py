"""Offline unit and smoke tests for EssayVideoStudio (no GPU or network required)."""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

REPO_ROOT = Path(__file__).resolve().parents[1]
TOOLCHAIN = REPO_ROOT / "toolchain"
if str(TOOLCHAIN) not in sys.path:
    sys.path.insert(0, str(TOOLCHAIN))

from PIL import Image

from essay_video import project, visuals, youtube
from pipeline_ml import align, comfy, subtitle, thumb


class EssayVideoStudioTests(unittest.TestCase):
    def test_init_configure_and_library_import(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "settings.yaml").write_text(
                (REPO_ROOT / "settings.example.yaml").read_text(encoding="utf-8"),
                encoding="utf-8",
            )
            asset_dir = root / "assets" / "library" / "sample-desk"
            asset_dir.mkdir(parents=True)
            Image.new("RGB", (1920, 1080), (40, 60, 80)).save(asset_dir / "original.jpg")
            (asset_dir / "asset.json").write_text(
                json.dumps(
                    {
                        "title": "Sample Desk",
                        "creator": "Test Author",
                        "license": "CC0 1.0",
                        "source": "https://example.com/sample-desk",
                    }
                ),
                encoding="utf-8",
            )

            zh_md = root / "zh.md"
            en_md = root / "en.md"
            zh_md.write_text("# 测试标题\n\n第一段开场钩子。\n\n第二段展开分析。\n", encoding="utf-8")
            en_md.write_text("# Test Title\n\nFirst hook paragraph.\n\nSecond analysis paragraph.\n", encoding="utf-8")

            with patch.object(project, "ROOT", root), patch.object(visuals, "ROOT", root):
                proj_dir = project.initialize(zh_md, "demo-ep", "zh", {"en": en_md})
                self.assertTrue((proj_dir / "project.yaml").is_file())
                self.assertTrue((proj_dir / "plan" / "text" / "zh" / "S01_01.txt").is_file())
                self.assertTrue((proj_dir / "plan" / "text" / "en" / "S02_01.txt").is_file())

                items = visuals.list_library()
                self.assertEqual(len(items), 1)
                self.assertEqual(items[0]["id"], "sample-desk")

                visuals.import_image(proj_dir, "s01", "sample-desk")
                final_img = proj_dir / "visuals" / "final" / "s01" / "01.jpg"
                self.assertTrue(final_img.is_file())
                with Image.open(final_img) as im:
                    self.assertEqual(im.size, (2560, 1440))

    def test_comfy_voice_sync_and_token_cap(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            voice = root / "assets" / "voices" / "zh_ref.wav"
            voice.parent.mkdir(parents=True)
            voice.write_bytes(b"RIFFdemo")
            comfy_in = root / "comfy_input"
            comfy_in.mkdir()

            with patch.dict("os.environ", {"ESSAY_VIDEO_ROOT": str(root)}):
                client = comfy.ComfyTTS(input_dir=str(comfy_in), unload_models=False)
                resolved = client._resolve_voice_audio("assets/voices/zh_ref.wav")
                self.assertEqual(resolved, "zh_ref.wav")
                self.assertTrue((comfy_in / "zh_ref.wav").is_file())

            self.assertEqual(comfy._auto_max_tokens(3.0), 512)
            self.assertGreaterEqual(comfy._auto_max_tokens(30.0), 1280)
            self.assertLessEqual(comfy._auto_max_tokens(500.0), 4096)

    def test_macos_font_fallback(self) -> None:
        def fake_exists(self_path: Path) -> bool:
            return str(self_path) in {
                "/System/Library/Fonts/PingFang.ttc",
                "/System/Library/Fonts/ヒラギノ角ゴシック W6.ttc",
                "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
            }

        with patch.object(Path, "exists", fake_exists):
            self.assertEqual(thumb._pick_font("zh"), "/System/Library/Fonts/PingFang.ttc")
            self.assertEqual(thumb._pick_font("ja"), "/System/Library/Fonts/ヒラギノ角ゴシック W6.ttc")
            self.assertEqual(thumb._pick_font("en"), "/System/Library/Fonts/Supplemental/Arial Bold.ttf")

    def test_thumb_and_shared_youtube_tracks_e2e(self) -> None:
        import subprocess
        import wave
        from essay_video.__main__ import media

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "settings.yaml").write_text(
                (REPO_ROOT / "settings.example.yaml").read_text(encoding="utf-8"),
                encoding="utf-8",
            )
            zh_md = root / "zh.md"
            en_md = root / "en.md"
            zh_md.write_text("# 封面标题\n\n第一段开场钩子。\n\n第二段展开分析。\n", encoding="utf-8")
            en_md.write_text("# Cover Title\n\nFirst hook paragraph.\n\nSecond analysis paragraph.\n", encoding="utf-8")

            with patch.object(project, "ROOT", root), patch.object(visuals, "ROOT", root):
                proj_dir = project.initialize(zh_md, "yt-demo", "zh", {"en": en_md})
                for sid in ("s01", "s02"):
                    img = proj_dir / "visuals" / "final" / sid / "01.jpg"
                    img.parent.mkdir(parents=True, exist_ok=True)
                    Image.new("RGB", (1280, 720), (30, 50, 70)).save(img)

                # Create short valid mono PCM16 cleaned WAVs + sentence cues
                for lang, dur_s in (("zh", 0.6), ("en", 1.0)):
                    cues = {}
                    for seg_id in ("S01_01", "S02_01"):
                        wav_p = proj_dir / "audio" / lang / "clean" / f"{seg_id}.wav"
                        wav_p.parent.mkdir(parents=True, exist_ok=True)
                        nframes = int(24000 * dur_s)
                        with wave.open(str(wav_p), "wb") as wf:
                            wf.setparams((1, 2, 24000, 0, "NONE", "not compressed"))
                            wf.writeframes(b"\x00\x00" * nframes)
                        cues[seg_id] = [{"start": 0.0, "end": dur_s, "text": seg_id}]
                    (proj_dir / "plan" / "cues" / f"{lang}.json").parent.mkdir(parents=True, exist_ok=True)
                    (proj_dir / "plan" / "cues" / f"{lang}.json").write_text(json.dumps(cues), encoding="utf-8")

                p = media(proj_dir)
                align.build_natural(p)
                thumbs = youtube.render_thumbnails(
                    proj_dir, p, langs=["zh"], kicker="TEST · {mmss}", title_size=64
                )
                self.assertTrue((proj_dir / "deliverables" / "yt-demo_zh_thumb.jpg").is_file())
                self.assertEqual(len(thumbs), 1)

                res = youtube.export_tracks(proj_dir, p, mode="both", include_multitrack=True)
                self.assertEqual(res["shared"]["base_lang"], "zh")
                self.assertTrue(Path(res["shared"]["shared_video"]).name.endswith("_zh.mp4"))
                self.assertFalse((proj_dir / "deliverables" / "youtube_multitrack" / "yt-demo_shared_en.mp4").exists())
                self.assertTrue(Path(res["natural"]["zh"]["m4a"]).is_file())
                self.assertTrue(Path(res["shared"]["multitrack_video"]).is_file())
                # Verify multitrack MP4 actually contains 2 audio streams
                streams = json.loads(subprocess.check_output(
                    ["ffprobe", "-v", "error", "-show_streams", "-of", "json", res["shared"]["multitrack_video"]]
                ))["streams"]
                audio_streams = [s for s in streams if s["codec_type"] == "audio"]
                self.assertEqual(len(audio_streams), 2)

                pub = youtube.build_publish(proj_dir, p)
                self.assertIn("zh", pub)
                self.assertTrue(pub["zh"]["keywords"])
                self.assertTrue((proj_dir / "deliverables" / "publish.md").is_file())
                self.assertTrue((proj_dir / "deliverables" / "publish.json").is_file())
                publish_md = (proj_dir / "deliverables" / "publish.md").read_text(encoding="utf-8")
                self.assertIn("Upload checklist", publish_md)
                self.assertIn("multi-language audio tracks", publish_md)
                self.assertIn("yt-demo_zh.mp4", publish_md)
                self.assertIn("yt-demo_en_track.m4a", publish_md)

    def test_social_posts_weighted_limit_and_render(self) -> None:
        from types import SimpleNamespace

        from essay_video import social

        self.assertEqual(social.weighted_len("abc"), 3)
        self.assertEqual(social.weighted_len("中文"), 4)
        self.assertEqual(social.weighted_len("see https://lnkd.in/g_dszcQN now"), 4 + 23 + 4)

        drafts = {
            "zh": {"linkedin": "钩子问题？\n\n反思两句。\n\n短片一支。",
                   "twitter": "当 AI 把「够好」变免费，什么开始稀缺？\n\n一支短片。"},
            "en": {"linkedin": "Hook?\n\nReflection.\n\nA short video essay.",
                   "twitter": "When AI makes \"good enough\" free, what becomes scarce?\n\nShort video essay."},
        }
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "plan").mkdir(parents=True)
            social_path = root / "plan" / "social.json"
            social_path.write_text(json.dumps(drafts, ensure_ascii=False), encoding="utf-8")
            proj = SimpleNamespace(langs=["zh", "en"], name="demo")

            result = social.build_social(root, proj)
            self.assertEqual(set(result), {"zh", "en"})
            self.assertTrue((root / "deliverables" / "linkedin_post.md").is_file())
            twitter_md = (root / "deliverables" / "twitter_post.md").read_text(encoding="utf-8")
            self.assertIn("含链接", twitter_md)

            # An over-length X post (140 CJK chars = 280 weighted + 23 link) must fail.
            social_path.write_text(
                json.dumps({"zh": {"linkedin": "x", "twitter": "长" * 140}}, ensure_ascii=False),
                encoding="utf-8",
            )
            with self.assertRaises(ValueError):
                social.build_social(root, SimpleNamespace(langs=["zh"], name="demo"))

            # A missing draft must fail with an actionable message.
            social_path.write_text(json.dumps({"zh": {"linkedin": "x"}}), encoding="utf-8")
            with self.assertRaises(ValueError):
                social.build_social(root, SimpleNamespace(langs=["zh"], name="demo"))


if __name__ == "__main__":
    unittest.main()
