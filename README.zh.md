# EssayVideoStudio

🌐 [English](README.md) | **中文** | [日本語](README.ja.md)

**把一篇 Markdown 文稿变成有配音的随笔视频——中文、英文、日文三语出片——用任意 AI 编程代理或纯 CLI 完成。**

[![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-blue?logo=python&logoColor=white)](https://www.python.org)
[![FFmpeg](https://img.shields.io/badge/ffmpeg-required-4caf50?logo=ffmpeg&logoColor=white)](https://ffmpeg.org)
![Editions zh · en · ja](https://img.shields.io/badge/editions-zh%20%C2%B7%20en%20%C2%B7%20ja-orange)
[![Agent-agnostic](https://img.shields.io/badge/agent-agnostic-7c4dff)](#配合-ai-编程代理使用)
[![License: MIT](https://img.shields.io/badge/license-MIT-lightgrey)](LICENSE)

![三语封面：中文 · English · 日本語](docs/hero.jpg)

一篇文稿进，分语言成片出：声音克隆配音 + ASR 质检、人工挑选或生成的配图（强制署名）、逐句字幕、1280×720 静态帧渲染、YouTube 就绪的元数据与多语言音轨包，以及本地化的 LinkedIn / X 推广文案。

设计与**任意 AI 编程代理**（Antigravity、Claude Code、Codex、Hermes、OpenCode 等）**协作，或纯 CLI 使用**，**不绑定特定 LLM**——翻译、画面规划、图片筛选都可以交给你的代理，或把 `videoctl plan` 指向任意 OpenAI 兼容接口。

## 流水线

```mermaid
flowchart LR
    M["Markdown 文稿"] --> A["分镜脚本<br/>翻译 + 画面规划"]
    A --> F["抓取与审图<br/>图库 / 档案候选"]
    F --> P["选图 / 导入<br/>定稿 + 署名"]
    P --> T["配音 + 语音质检<br/>声音克隆、ASR 校验、降噪"]
    T --> L["时间轴 + 字幕<br/>各语言自然节奏"]
    L --> V["封面 + 渲染<br/>1280x720 静态帧"]
    V --> E["校验 + 导出<br/>deliverables/"]
    E --> Y["音轨 + 发布<br/>YouTube 多音轨与元数据"]
    Y --> S["推广<br/>LinkedIn / X 文案"]
```

每个阶段都是独立、可续跑的子命令——任何环节都可以替换工具（你的代理、别的渲染器、不同的声音），不影响其余部分。

## 多语言版本（中文 · English · 日本語）

一篇文稿可以在一次运行中变成三个母语级版本：

| 阶段 | 各语言的处理 |
|---|---|
| 文稿 | 导入时 `--translation en=essay_en.md --translation ja=essay_ja.md`，或让代理 / LLM 填写 `plan/storyboard.json` |
| 配音 | 每语言一份参考音频（`assets/voices/<lang>_ref_clean.wav`）→ 声音克隆 TTS、逐版本 ASR 校验、降噪与保护句尾的 VAD 停顿清理 |
| 时间轴 | **自然时间轴**——各版本保持自己的节奏，任何语言都不必等待翻译最慢的一方 |
| 封面 | 逐语言的标题 / kicker / 页脚，CJK↔Latin 字体自动探测（Linux & macOS），时长角标取自该版本自己的时间轴 |
| 字幕 | 逐语言逐句 SRT |
| 音频 | `tracks --mode natural` 每语言独立音轨；`--mode shared` 场景对齐音轨包，适配 YouTube 多语言音频功能 |
| 发布 | 逐语言 Title / Description / Keywords + 自动生成上传清单 |
| 推广 | LinkedIn / X 文案**本地化撰写，绝不机器直译**；X 文案按加权 280 字符上限硬校验 |

可以按语言分三支独立发布，也可以一支视频挂多条可切换音轨——上传清单覆盖这两条路线。

## 核心特性

- **代理与 LLM 无关**
  - 你的编程代理直接完成翻译、撰写图片检索词、筛选候选图、编辑 `plan/storyboard.json`——或把 `videoctl plan` 指向任意 OpenAI 兼容接口（`LLM_BASE_URL` / `LLM_API_KEY`）。
- **低成本、模块化步骤**
  - 所有子命令与 `--steps` 流水线阶段都可独立续跑、独立替换；默认静态帧渲染（无 Ken Burns 抖动、无放大模糊）。
- **声音克隆 + 声学质检**
  - ComfyUI（`AILab_Qwen3TTSVoiceClone_Advanced`，CUDA 与 Apple Silicon MPS）带防循环 token 上限、`faster-whisper` ASR 校验（`initial_prompt` 种子）、`highpass` + `afftdn` 降噪，以及保护句尾的 VAD 停顿清理。
- **署名与隐私默认开启**
  - 每一帧都在 `credits.json|md` 记录标题 / 作者 / 许可证 / 来源。`assets/`、`projects/`、`settings.yaml`、`.env` 留在本地（gitignored）——公开仓库只含可复用工具链。
- **发布与推广套件**
  - YouTube 元数据（描述含分段时间戳与图片署名）、两条发布路线的上传清单，以及按平台字符规则校验的逐语言 LinkedIn / X 文案。

## 前置条件

- **Python 3.11+** — `pip install -r requirements.txt`
- **FFmpeg / FFprobe** — `brew install ffmpeg`（macOS）/ `apt install ffmpeg`（Ubuntu/WSL）
- **可选**
  - [ComfyUI](https://github.com/comfyanonymous/ComfyUI) + [ComfyUI-QwenTTS](https://github.com/1038lab/ComfyUI-QwenTTS) 本地声音克隆（CUDA 与 Apple Silicon MPS）
  - 任意 OpenAI 兼容 LLM / 视觉 API（若由交互式编程代理做规划，可完全跳过）

## 快速开始

```bash
# 1. 配置本地设置（gitignored）
cp settings.example.yaml settings.yaml
cp .env.example .env

# 2. 导入文稿（单语言，或附已有翻译）
./toolchain/videoctl start path/to/essay.md --id my-essay \
  --lang zh \
  --translation en=path/to/essay_en.md \
  --translation ja=path/to/essay_ja.md

# 3a. 方案 A——让 AI 代理完善 projects/my-essay/plan/storyboard.json，然后编译：
./toolchain/videoctl configure my-essay
# 3b. 方案 B——或用任意 OpenAI 兼容 LLM 起草翻译与画面方向：
# ./toolchain/videoctl plan my-essay --languages zh en ja

# 4. 抓取图库候选并打开 HTML 审图页
./toolchain/videoctl run my-essay --steps fetch review
# -> projects/my-essay/visuals/candidates/index.html

# 5. 提交选图（图库，或 assets/library/ 下可复用素材）
./toolchain/videoctl pick my-essay 's01=ov_example.jpg' 's02=ov_a.jpg,ov_b.jpg'
./toolchain/videoctl library                          # 浏览本地素材库
./toolchain/videoctl image my-essay s04 my-local-asset-id

# 6. 配音 → ASR 质检 → 降噪 → 时间轴 → 字幕 → 封面 → 渲染 → 校验 → 导出
./toolchain/videoctl resume my-essay

# 7. 逐语言打磨 1280x720 封面（可选）
./toolchain/videoctl thumb my-essay --lang en --bg final/s03/01.jpg --size 72

# 8. YouTube 音频交付物
./toolchain/videoctl tracks my-essay --mode natural   # 每语言独立 .mp3/.m4a
./toolchain/videoctl tracks my-essay --mode shared    # 场景对齐的多音轨包

# 9. 逐语言发布元数据 + 上传清单
./toolchain/videoctl publish my-essay                 # -> deliverables/publish.md & publish.json

# 10. 逐语言 LinkedIn / X 推广文案
./toolchain/videoctl social my-essay --llm            # 或手写 plan/social.json 后去掉 --llm
# -> deliverables/linkedin_post.md & twitter_post.md
```

全部产出落在 `projects/<id>/deliverables/`：`.mp4`、`_thumb.jpg`、`.srt`、`credits.md|json`、`publish.md|json`、`linkedin_post.md`、`twitter_post.md`，以及使用 `tracks` 时的 `audio_tracks/` 与 `youtube_multitrack/`。

## CLI 参考

| 命令 | 用途 |
|---|---|
| `start <ms.md> --id X` | 导入文稿（可用 `--translation` 附翻译版） |
| `plan X --languages zh en ja` | LLM 起草翻译与画面方向（也可自己编辑分镜） |
| `configure X` | 把 `plan/storyboard.json` 编译为工作项目 |
| `run X --steps …` | 可续跑流水线：`tts speech timeline subtitles thumb video verify export` |
| `pick X s01=img.jpg` | 提交审图后的选图 |
| `image X <scene> <asset>` | 导入本地 / 素材库资产（含署名） |
| `library` | 列出 `assets/library/` 下可复用素材 |
| `thumb X [--lang --bg --title --kicker --size --font]` | 逐语言重渲 1280×720 封面 |
| `tracks X --mode natural\|shared\|both` | YouTube 音频交付物（独立或混音包） |
| `publish X [--llm]` | 逐语言元数据 + 上传清单 |
| `social X [--llm]` | LinkedIn / X 文案（X 按加权 280 上限校验） |
| `archive X` · `verify-archive` · `restore` | 外置盘上的版本化归档快照 |
| `status X` | 项目状态、缺失项、上次运行 |

## 配合 AI 编程代理使用

把任意编程代理指向 [AGENTS.md](AGENTS.md) 与 [skills/essay-video/SKILL.md](skills/essay-video/SKILL.md)（这两份面向代理的文档为英文）。代理只编辑 `projects/<id>/` 下的项目文件，绝不把某期内容写死进 `toolchain/`——新一期 = 新项目配置，零代码改动。

## 项目结构

工作区结构、素材库（`assets/voices/`、`assets/library/`）与归档约定见 [LAYOUT.md](LAYOUT.md)（英文）。

## 许可证

[MIT](LICENSE)——工具链可自由使用、fork、改写。你的文稿、声音与图库始终属于你（按设计 gitignored）。
