# EssayVideoStudio

🌐 [English](README.md) | [中文](README.zh.md) | **日本語**

**Markdown の原稿から、声付きのエッセイ動画へ —— 中国語・英語・日本語の3つのエディションを、任意の AI コーディングエージェントまたは単なる CLI で。**

[![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-blue?logo=python&logoColor=white)](https://www.python.org)
[![FFmpeg](https://img.shields.io/badge/ffmpeg-required-4caf50?logo=ffmpeg&logoColor=white)](https://ffmpeg.org)
![Editions zh · en · ja](https://img.shields.io/badge/editions-zh%20%C2%B7%20en%20%C2%B7%20ja-orange)
[![Agent-agnostic](https://img.shields.io/badge/agent-agnostic-7c4dff)](#ai-コーディングエージェントとの連携)
[![License: MIT](https://img.shields.io/badge/license-MIT-lightgrey)](LICENSE)

![3言語サムネイル：中文 · English · 日本語](docs/hero.jpg)

1 本の原稿 → 言語ごとのナレーション動画：音声クローン TTS と ASR 品質管理、選定または生成した画像（出典記載必須）、文ごとの字幕、1280×720 静止フレームレンダリング、YouTube 対応のメタデータと多言語音声バンドル、言語ごとにローカライズされた LinkedIn / X 投稿文。

任意の **AI コーディングエージェント**（Antigravity、Claude Code、Codex、Hermes、OpenCode など）**との連携、または単なる CLI での利用**を想定し、**特定 LLM に依存しない設計**です——翻訳、ビジュアル企画、画像選定はエージェントに任せられ、`videoctl plan` は OpenAI 互換エンドポイントに向けることもできます。

## パイプライン

```mermaid
flowchart LR
    M["Markdown 原稿"] --> A["絵コンテ<br/>翻訳 + ビジュアル企画"]
    A --> F["取得とレビュー<br/>ストック / アーカイブ候補"]
    F --> P["選定 / 読み込み<br/>確定 + クレジット"]
    P --> T["TTS + 音声 QC<br/>音声クローン、ASR 検証、ノイズ除去"]
    T --> L["タイムライン + 字幕<br/>言語ごとの自然なペース"]
    L --> V["サムネイル + レンダリング<br/>1280x720 静止フレーム"]
    V --> E["検証 + エクスポート<br/>deliverables/"]
    E --> Y["音声トラック + 公開<br/>YouTube 多音声 & メタデータ"]
    Y --> S["プロモーション<br/>LinkedIn / X 投稿"]
```

各ステージは独立して再開可能なサブコマンドです——任意のツール（エージェント、別のレンダラー、別の音声）に差し替えても、他の部分に影響しません。

## 多言語エディション（中文 · English · 日本語）

1 本の原稿から、1 回の実行で 3 つのネイティブ品質エディションを作成できます：

| ステージ | 言語ごとの処理 |
|---|---|
| 原稿 | `--translation en=essay_en.md --translation ja=essay_ja.md` で読み込むか、エージェント / LLM に `plan/storyboard.json` を埋めてもらう |
| ナレーション | 言語ごとの参照音声（`assets/voices/<lang>_ref_clean.wav`）→ クローン TTS、エディションごとの ASR 検証、ノイズ除去と文尾を守る VAD ポーズ処理 |
| タイムライン | **自然タイムライン**——各エディションは自身のペースを維持し、最も遅い翻訳を待つことはありません |
| サムネイル | 言語ごとのタイトル / キッカー / フッター、CJK↔Latin フォントの自動検出（Linux & macOS）、上映時間は該当エディション自身のタイムラインから自動入力 |
| 字幕 | 言語ごとの文単位 SRT |
| 音声 | `tracks --mode natural` → 言語ごとの単独音声；`--mode shared` → YouTube の多言語音声機能向けのシーン同期バンドル |
| 公開 | 言語ごとの Title / Description / Keywords + 自動生成のアップロードチェックリスト |
| プロモーション | LinkedIn / X 投稿は**直訳ではなくローカライズ**；X 投稿は加重 280 文字上限でハード検証 |

言語ごとに別々の動画として公開することも、1 本の動画に切り替え可能な音声トラックを載せることもできます——どちらのルートもアップロードチェックリストでカバーしています。

## 主な機能

- **エージェント & LLM 非依存**
  - 翻訳、検索クエリの作成、候補画像のスクリーニング、`plan/storyboard.json` の編集はコーディングエージェントが直接行います——または OpenAI 互換エンドポイント（`LLM_BASE_URL` / `LLM_API_KEY`）に `videoctl plan` を向けます。
- **低コスト・モジュール化されたステップ**
  - すべてのサブコマンドと `--steps` ステージは個別に再開・置換可能；デフォルトは静止フレームレンダリング（Ken Burns の揺れも、アップスケールのぼやけもなし）。
- **音声クローン + 音響 QC**
  - ComfyUI（`AILab_Qwen3TTSVoiceClone_Advanced`、CUDA & Apple Silicon MPS）にループ防止トークン上限、`faster-whisper` ASR 検証（`initial_prompt` シーディング）、`highpass` + `afftdn` ノイズ除去、文尾を守る VAD ポーズ処理。
- **デフォルトで出典とプライバシーを分離**
  - すべてのフレームは `credits.json|md` にタイトル / 作者 / ライセンス / 出典を記録。`assets/`、`projects/`、`settings.yaml`、`.env` はローカルに残留（gitignore 済み）——公開リポジトリには再利用可能なツールチェーンのみ。
- **公開 & プロモーションキット**
  - YouTube メタデータ（説明にチャプターと画像クレジット）、両公開ルートのアップロードチェックリスト、プラットフォームの文字数計算で検証された言語ごとの LinkedIn / X 投稿文。

## 前提条件

- **Python 3.11+** — `pip install -r requirements.txt`
- **FFmpeg / FFprobe** — `brew install ffmpeg`（macOS）/ `apt install ffmpeg`（Ubuntu/WSL）
- **任意**
  - ローカル音声クローン用の [ComfyUI](https://github.com/comfyanonymous/ComfyUI) + [ComfyUI-QwenTTS](https://github.com/1038lab/ComfyUI-QwenTTS)（CUDA & Apple Silicon MPS）
  - OpenAI 互換 LLM / vision API（対話型エージェントが企画を行う場合は不要）

## クイックスタート

```bash
# 1. ローカル設定を準備（gitignore 済み）
cp settings.example.yaml settings.yaml
cp .env.example .env

# 2. 原稿を読み込む（単一言語、または既存の翻訳付き）
./toolchain/videoctl start path/to/essay.md --id my-essay \
  --lang zh \
  --translation en=path/to/essay_en.md \
  --translation ja=path/to/essay_ja.md

# 3a. 方法 A——AI エージェントに projects/my-essay/plan/storyboard.json を整備してもらい、コンパイル：
./toolchain/videoctl configure my-essay
# 3b. 方法 B——任意の OpenAI 互換 LLM で翻訳とビジュアル方針を下書き：
# ./toolchain/videoctl plan my-essay --languages zh en ja

# 4. ストック候補を取得し HTML レビューページを開く
./toolchain/videoctl run my-essay --steps fetch review
# -> projects/my-essay/visuals/candidates/index.html

# 5. 画像を確定（ストック、または assets/library/ の再利用可能アセット）
./toolchain/videoctl pick my-essay 's01=ov_example.jpg' 's02=ov_a.jpg,ov_b.jpg'
./toolchain/videoctl library                          # ローカル素材ライブラリを一覧
./toolchain/videoctl image my-essay s04 my-local-asset-id

# 6. TTS → ASR 品質管理 → ノイズ除去 → タイムライン → 字幕 → サムネイル → レンダリング → 検証 → エクスポート
./toolchain/videoctl resume my-essay

# 7. 言語ごとに 1280x720 サムネイルを調整（任意）
./toolchain/videoctl thumb my-essay --lang en --bg final/s03/01.jpg --size 72

# 8. YouTube 音声デリバラブル
./toolchain/videoctl tracks my-essay --mode natural   # 言語ごとの単独 .mp3/.m4a
./toolchain/videoctl tracks my-essay --mode shared    # シーン同期の多音声バンドル

# 9. 言語ごとの公開メタデータ + アップロードチェックリスト
./toolchain/videoctl publish my-essay                 # -> deliverables/publish.md & publish.json

# 10. 言語ごとの LinkedIn / X プロモーション投稿
./toolchain/videoctl social my-essay --llm            # または plan/social.json を手書きして --llm なし
# -> deliverables/linkedin_post.md & twitter_post.md
```

成果物はすべて `projects/<id>/deliverables/` に格納されます：`.mp4`、`_thumb.jpg`、`.srt`、`credits.md|json`、`publish.md|json`、`linkedin_post.md`、`twitter_post.md`、`tracks` 使用時は `audio_tracks/` と `youtube_multitrack/` も。

## CLI リファレンス

| コマンド | 目的 |
|---|---|
| `start <ms.md> --id X` | 原稿を読み込む（`--translation` でエディション追加可） |
| `plan X --languages zh en ja` | LLM で翻訳とビジュアル方針を下書き（自分で絵コンテを編集也可） |
| `configure X` | `plan/storyboard.json` を作業プロジェクトへコンパイル |
| `run X --steps …` | 再開可能なパイプライン：`tts speech timeline subtitles thumb video verify export` |
| `pick X s01=img.jpg` | レビュー済みの画像を確定 |
| `image X <scene> <asset>` | ローカル / ライブラリアセットをクレジット付きで読み込む |
| `library` | `assets/library/` の再利用可能アセットを一覧 |
| `thumb X [--lang --bg --title --kicker --size --font]` | 言語ごとに 1280×720 サムネイルを再レンダリング |
| `tracks X --mode natural\|shared\|both` | YouTube 音声デリバラブル（単独または多音声バンドル） |
| `publish X [--llm]` | 言語ごとのメタデータ + アップロードチェックリスト |
| `social X [--llm]` | LinkedIn / X 投稿文（X は加重 280 上限で検証） |
| `archive X` · `verify-archive` · `restore` | 外部ドライブ上の版管理スナップショット |
| `status X` | プロジェクト状態、不足項目、前回実行 |

## AI コーディングエージェントとの連携

いずれのコーディングエージェントにも [AGENTS.md](AGENTS.md) と [skills/essay-video/SKILL.md](skills/essay-video/SKILL.md)（エージェント向けドキュメントは英語）を参照させます。エージェントが編集するのは `projects/<id>/` 内のプロジェクトファイルのみで、特定回の内容を `toolchain/` にハードコードすることはありません——新しい回 = 新しいプロジェクト設定、コード変更ゼロ。

## プロジェクト構成

ワークスペース構成、素材ライブラリ（`assets/voices/`、`assets/library/`）、アーカイブ規約は [LAYOUT.md](LAYOUT.md)（英語）を参照してください。

## ライセンス

[MIT](LICENSE)——ツールチェーンは自由に使用、フォーク、改変できます。原稿、音声、画像ライブラリは常にあなたのものです（設計上 gitignore 済み）。
