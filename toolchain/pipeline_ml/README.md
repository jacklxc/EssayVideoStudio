# pipeline_ml — 多语言有声文章流水线

支持多语言独立时间轴，也可以制作共用画面和等长音轨。日常入口见项目根目录 [README.md](../../README.md)。
所有行为由 `projects/<name>/project.yaml` 驱动，代码里没有写死任何语言、段落或路径。

```
texts/<lang>/*.txt ──tts──▶ audio/<lang>/segments/*.mp3
                                   │
                                 qc │ (时长闸门 + ASR 闸门)
                                   ▼
                             assemble (响度归一 + 段间空白)
                                   │
                                align │ (共享时间轴：场景等长/自然长度)
                                   ▼
                   timeline.json ──subs──▶ <name>_<lang>.srt
                        │
                      video ──▶ video/<name>_<lang>.mp4  (同一画面, 不同音轨)
```

## 依赖

- `python3`（3.11+）、`ffmpeg`/`ffprobe`、`pyyaml`
- ComfyUI + `AILab_Qwen3TTSVoiceClone_Advanced` 节点（TTS 阶段，兼容 `AILab_Qwen3TTSVoiceClone`）
- `faster-whisper`（可选，ASR 闸门）

## 用法

```bash
cd toolchain
# 1) 分段配音（断点续跑：已存在的段自动跳过）
python3 -m pipeline_ml tts -p ../projects/my_project
python3 -m pipeline_ml tts -p ../projects/my_project --lang ja --only S02b S14a   # 只补指定段

# 2) 质检（时长闸门；--asr 打开转写闸门）
python3 -m pipeline_ml qc -p ../projects/my_project --asr

# 3) 装配 + 对齐 + 字幕 + 视频 + 自检
python3 -m pipeline_ml assemble -p ../projects/my_project        # 响度归一 + manifest
python3 -m pipeline_ml align    -p ../projects/my_project        # 共享时间轴
python3 -m pipeline_ml subs     -p ../projects/my_project        # SRT
python3 -m pipeline_ml video    -p ../projects/my_project        # 共用画面 + 逐语言封装
python3 -m pipeline_ml verify   -p ../projects/my_project        # 时长偏差自检

# 一条命令跑完（跳过已完成的 TTS）
python3 -m pipeline_ml all -p ../projects/my_project --skip-tts
```

## project.yaml 关键字段

| 字段 | 说明 |
|---|---|
| `master` | 主语言；`natural` 策略下以它定画面节奏 |
| `gap` | 段间空白秒数（默认 1.4） |
| `timeline` | `natural`（默认）：每种语言按自己节奏出片，互不等待；`scene_slot`：场景级等长，短语言补静音（多音轨单视频用） |
| `gap` / `gap_inner` | 场景之间 / 场景内句间的空白秒数（默认 1.4 / 1.4） |
| `desilence` | `threshold_db` 判定静音，超过 `keep + 2 × guard` 的静音才会缩短。`languages.<code>.desilence` 可以覆盖全局设置 |
| `images` | 画面目录，`final/<scene>/*.jpg`；场景 id 与 `scenes[].id` 对应 |
| `languages.<code>.text_dir` | 该语言分段文本目录，文件名 = 段 id |
| `languages.<code>.segments` | 段音频目录（可直接指向已有产物目录复用） |
| `languages.<code>.edited_wav` | 自然时间轴可读取已剪辑的逐段音频。目录内使用段 ID 命名的单声道 PCM16 WAV，同一语言的采样率一致 |
| `languages.<code>.gap` / `gap_inner` | 自然时间轴可为单个语言版本覆盖场景之间及场景内的停顿 |
| `languages.<code>.sentence_cues` | 逐句字幕 JSON。按段 ID 存储段内相对时间 `start`、`end` 和台词 `text` |
| `languages.<code>.preserve_audio_tail` | 自然时间轴封装时保留完整音轨。适用于画面因帧长取整而略短的版本 |
| `languages.<code>.rate` | 期望语速（字/秒），只用于时长闸门与看门狗 |
| `languages.<code>.voice_audio` / `voice_text` | 参考音频（ComfyUI/input 下文件名）与参考文本 |
| `tts.output_dir` | ComfyUI 输出根目录，用于定位新产物；也可用环境变量 `COMFYUI_OUTPUT` |
| `scenes[].segments.<lang>` | 该场景在各语言下由哪些段组成（不同语言切段粒度可以不同） |

## 设计要点（踩过的坑）

1. **复读自动拆半**：模型偶发不吐 EOS，一路生成到上限。时长超出 `exp×2.4` 就换 seed 重试，5 次仍不行就按句边界拆两半分别生成、中间补 0.3s 静音，最多递归两层。
2. **队列看门狗**：等待队列空闲并提交自己的任务。超时会报告任务 ID，队列交给原请求自然完成。
3. **产物定位靠任务 ID**：从 ComfyUI 任务历史的实际输出获取文件名。
4. **响度归一用 ebur128 的 `I:` 行**：`-af ebur128` 汇总行解析正则 `I:\s*(-?\d+\.\d+)\s*LUFS`，取最后一个；极短片段退化为 `astats` RMS + 5.5。
5. **对齐用实测时长**：时间轴与补齐静音都基于 ffprobe 实测，不用 manifest 里的旧值，否则三轨会漂移。
6. **先 WAV 后 MP3**：逐段 MP3 直接 concat 会累积帧填充误差，长内容可差十几秒；对齐阶段统一转 WAV 拼接、最后一次性编码。
7. **ASR 比时长更可信**：克隆的语速可能只有期望值的一半，时长闸门会误报；"慢但正确"用 ASR 相似度（≥0.85）判定，只有相似度崩了才是真复读。
8. **视频纯静态**：`video.motion: false`，一张图一段 `-loop 1 -t`，不做 Ken Burns（2x 画布下亚像素取整会抖）。
9. **720p 输出**：1080p 素材放大到 4K 画布再缩回会糊；1280×720 输出的 2x 画布恰为 2560×1440。
10. **段内长停顿是"视频过长"的主因**：实测日文段 61-77%、英文个别段 77% 的时长是 >0.35s 的停顿。`desilence.keep=1.0` 只压掉超过 1 秒的异常停顿，自然停顿原样保留；`keep` 调小会明显缩短但可能吞掉语义停顿。
11. **尾音保护**：本项目的日语配置设 `fade_out: 0.0`，保留源音频的首尾，仅缩短长静音的中间部分。先对比原始 TTS 与成片的句尾波形，检查断点在哪一步出现。原始音段收声过急时可用同一音色重生成最后一句，生成时附一条临时后接句，在两句之间确认有安静的空隙后移除后接句。核对识别文本的最后几个字和段落整体相似度，试听时重点检查轻声结尾。
12. **封面字体按语言选**：`FONT_BY_LANG`（zh→文泉驿、ja→fonts-japanese-gothic、其他→DejaVu）；用错字体会整屏豆腐块。kicker/title 支持 `{min}`、`{mmss}` 自动填时长。

## 扩展

- **段级等长**：把 `scenes` 拆到每段一个 id、`segments` 只放该段，`timeline: scene_slot` 即变成段级对齐。
- **整轨变速**：`align --speedup 1.05` 会把补齐后的音轨整体 atempo，用来压缩长语言的静音比例。
- **单视频多音轨**：`video` 已产出同画面、同长度的多语言 mp4；若要一个文件多音轨，用 `ffmpeg -i a.mp4 -i b.mp3 -map 0:v -map 0:a -map 1:a` 合流。
