"""pipeline — 文章播客/视频制作流水线（可复用于任意作品）

模块划分:
  config    项目配置加载（projects/<name>/project.yaml + 全局默认值）
  sources   图库检索源（openverse / wikimedia，可按需注册新源）
  quality   图片质量指标与去重
  fetch     批量抓候选图
  review    生成候选图对比页（HTML）
  pick      选定图落地：下全尺寸 + 裁切 + 署名
  timeline  音频分段 -> 场景时间轴
  render    Ken Burns 渲染 + 拼接 + 混音
  tts       (可选) 分段批量 TTS

用法: python3 -m pipeline <子命令> --project projects/<name>
"""
__version__ = "1.0"
