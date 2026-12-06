"""多语言有声文章 → 等长音轨 + 视频 + 字幕  可复用流水线。

模块:
  config    项目配置(YAML) → Project/LangCfg
  comfy     ComfyUI Qwen3-TTS 客户端(队列管理/看门狗/重试)
  tts       分段配音(断点续跑, 复读自动拆半)
  qc        时长闸门 + ASR 闸门
  assemble  响度归一 + 段间空白 + 拼接 + manifest
  align     共享时间轴(自然长度 / 场景等长)
  subtitle  SRT 生成
  video     静态图时间轴 → 视频 + 多音轨封装
  cli       统一命令行入口
"""
__version__ = "1.0.0"
