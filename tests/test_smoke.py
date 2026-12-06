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

from essay_video import project, visuals
from pipeline_ml import comfy, thumb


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
            zh_md.write_text("# 测试标题\n\n第一段测试正文。\n", encoding="utf-8")
            en_md.write_text("# Test Title\n\nFirst test paragraph.\n", encoding="utf-8")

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


if __name__ == "__main__":
    unittest.main()
