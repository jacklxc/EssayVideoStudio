# 文章播客 / 视频流水线

一套可复用的工具：**音频分段 → 场景时间轴 → 图库检索 → 人审选图 → Ken Burns 合成成片**。
代码不含任何具体作品内容；每个作品在 `projects/<name>/project.yaml` 里描述自己。

## 快速开始（新作品）

```bash
# 1) 建项目
mkdir -p projects/my_episode && $EDITOR projects/my_episode/project.yaml

# 2) 抓候选图（自动生成审图页）
python3 -m pipeline fetch --project projects/my_episode

# 3) 浏览器打开审图页挑图
#    projects/my_episode/images/candidates/index.html
#    Windows: \\wsl.localhost\Ubuntu\home\<user>\...\projects\my_episode\images\candidates\index.html

# 4) 选定的图落地（下全尺寸 + 裁 16:9 + 写署名）
python3 -m pipeline pick --project projects/my_episode s01=wm_ab12cd.jpg s03=ov_11aa22.jpg,wm_33bb44.jpg

# 5) 检查时间轴/缺图
python3 -m pipeline probe --project projects/my_episode

# 6) 渲染
python3 -m pipeline video --project projects/my_episode --preview   # 720p 快试
python3 -m pipeline video --project projects/my_episode             # 正式
```

## project.yaml 结构

```yaml
name: my_episode
title: 标题
language: zh
audio: ~/path/to/final_audio.mp3              # 成片音轨
segments_manifest: ~/path/to/manifest.json    # [{id, duration_s}, ...] 分段时长
segment_gap: 1.2                              # 段间空白(与音轨拼接口径一致)
video:  {width: 1920, height: 1080, fps: 30, kenburns_zoom: 0.10, crf: 18}
images: {target_width: 2560, target_height: 1440, min_brightness: 45, min_sharpness: 8}
sources: {openverse: true, wikimedia: true}
scenes:
  - id: s01
    segments: [S01]            # 该场景覆盖的音频段（决定显示时长）
    queries: [desk lamp, server room]   # 图库检索词（2-3 词，Openverse 是多词 AND）
    note: 标题画面（可选，显示在审图页）
    prompt: 中文提示词（可选，检索效果差时用本地文生图兜底）
```

## 目录约定（每个项目自带素材，互不干扰）

```
projects/<name>/
  project.yaml
  images/candidates/<scene>/   # 候选图 + meta.json(许可/作者/指标)
  images/candidates/index.html # 审图页
  images/final/<scene>/01.jpg  # 成片用图 2560x1440
  images/credits.json|md       # 署名清单（YouTube 简介直接用）
  video/                       # 成片 + _tmp 中间片段缓存
```

## 设计要点

- **零显存预筛**：亮度/对比度/清晰度/鲜艳度 + dHash 近重复去重，先淘汰"阴间图/糊图/重复图"，人只做最终审美判断。阈值在 `images:` 段可调。
- **可插拔图源**：`pipeline/sources.py` 里 `SOURCES` 注册表；接 Pexels/Unsplash API 只需加一个函数返回同样字段。
- **增量/可重跑**：文件名是 URL 哈希，重复跑不会冲突；`meta.json` 记录已抓过的图；渲染中间片段按 mtime 缓存。
- **署名自动落库**：`pick` 时把 作者/许可/原页面 写进 credits，避免发视频时说不清版权。
- **本地文生图兜底**：检索不到合适图时，可用 `python3 -m pipeline t2i --project projects/<name>` 跑本地 Qwen-Image-2.1，产物同样放进 `images/final/<scene>/`，后续流程不变。

## 子命令

| 命令 | 作用 |
|---|---|
| `fetch` | 抓候选图 + 生成审图页 |
| `review` | 只重建审图页（`--sheets` 同时输出每场景联系表 JPEG） |
| `rank` | 可选：远程视觉模型按场景语义给候选图打分（不占本地显存，成本几分钱） |
| `charts` | 按 `charts.yaml` 生成数据图表镜头（matplotlib，中文已配字体） |
| `avscript` | 导出 AV 分镜表 `AV_SCRIPT.md/csv`（时间码｜台词｜画面计划） |
| `pick` | 选定图落地、裁切、记署名 |
| `probe` | 打印时间轴、缺图/漏段检查 |
| `video` | Ken Burns 渲染 + 拼接 + 混音 |
| `keys` | 查看/设置图源 API key（写仓库根目录 `.env`） |
| `list` | 列出所有项目 |

## 图源分层（按专业频道做法）

| 层 | 源 | 用途 |
|---|---|---|
| 专业图库 | `openverse_stock`(StockSnap/Rawpixel)、`pexels`、`pixabay` | B-roll、氛围底图 |
| 档案/公共领域 | `nasa`, `loc`, `met`, `wikimedia` | 历史、科学、艺术素材 |
| 自制 | `charts`（数据图）、`motion`（ffmpeg 动效）、`text`（字幕卡） | 数据镜头、差异化 |
| 生成 | `t2i`（Qwen-Image-2.1，需 GPU） | 现实中不存在的概念画面 |

> 检索词写法：**主体 + 情绪/动作 + 构图/色调**（如 `empty office desk moody lighting`），不要用长句。

## 资源占用

- `fetch` / `review` / `rank` / `pick` / `probe`：**不需要 GPU**（网络 + CPU）
- `video`：ffmpeg 编码，CPU 为主；`--preview` 720p 更快
- 本地文生图兜底才需要 GPU（Qwen-Image-2.1 约 17GB 显存），与本地大模型服务互斥

