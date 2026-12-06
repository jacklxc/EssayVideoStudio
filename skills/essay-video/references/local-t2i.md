# 本地文生图（Qwen-Image-2.1 via ComfyUI）

概念镜头（抽象隐喻、情绪氛围、无法在现实实拍图库中直接搜到的画面）图库检索不出来，只能生成。这里是可直接复用的配方。

## 调用方式

```
POST http://127.0.0.1:8188/prompt        {"prompt": <workflow>, "client_id": <uuid>}
GET  http://127.0.0.1:8188/history/<id>  轮询, 3 s 一次, status.completed 或 outputs 出现即为完成
```

产物落在 `~/ComfyUI/output/<filename_prefix>...png`，取 `outputs[*].images[0].filename` 再拷走。
ComfyUI 串行执行，一次提交一张、轮询等完再下一张。

## 节点图（8 节点，官方 t2i 模板）

| 节点 | class_type | 关键参数 |
|---|---|---|
| 1 | UNETLoader | `qwen_image_2.1_int8_convrot.safetensors`, weight_dtype=default |
| 2 | CLIPLoader | `qwen3vl_8b_int8_convrot.safetensors`, type=`qwen_image` |
| 3 | VAELoader | `qwen_image_2.1_vae_bf16.safetensors` |
| 4 | EmptyLatentImage | width/height/batch_size=1 |
| 5 | TextEncodeQwenImage21 | clip=[2,0], prompt, **negative_prompt**, resolution=0 |
| 6 | KSampler | model=[1,0], positive=[5,0], negative=[5,1], latent=[4,0], euler/simple, **cfg 1.0**, denoise 1.0 |
| 7 | VAEDecode | samples=[6,0], vae=[3,0] |
| 8 | SaveImage | filename_prefix, images=[7,0] |

cfg 固定 1.0（Qwen-Image 的蒸馏指导），步数只影响细节。

## 速度（RTX 4090, int8）

| 分辨率 | 步数 | 耗时 |
|---|---|---|
| 1536×864 | 12（草稿） | ≈12 s |
| 2560×1440 | 25（正式） | ≈27 s |

草稿先定构图/构图不对就换提示词，比直接跑 2K 快一倍多。

## 提示词写法

- **中文提示词可用且更好控**（Qwen-Image 中文理解强）：`场景 + 主体/材质 + 光位 + 构图 + 氛围`。
- 项目级 `t2i.style_suffix` 统一色调（muted teal/amber、35mm、film grain、no text），全片一致性靠它。
- 概念镜头要写**具体物件**而不是形容词：「昏暗书桌上一盏孤独亮着的暖光台灯，窗外是蓝灰色雨夜」比「孤独」有用。

## 硬性负面词（必须默认带）

```
nude, naked, bare skin, bare shoulders, exposed body, swimwear,
text, watermark, logo, signature, deformed hands, extra fingers,
low quality, blurry, cartoon, anime
```

理由：要「一个背影/一个人站在其中」时，模型默认给裸背裸体。负面词之外**必须在正面提示里写着装**
（「身穿浅灰色宽松针织衫」），双保险。发 YouTube 的片子这里不能靠运气。

## 出图后必做质检（vision）

逐张看图确认：① 衣服在；② 无文字/水印；③ 手部没畸形；④ 亮度不阴间；⑤ 主体在 16:9 安全区。
一张废图只花一次重生成，混进成片要整段重剪。

## 显存

本地 LLM 服务（如 llama-server / vLLM 容器）会吃掉几乎全部 24 GB，t2i 可能起不来。
先停掉本地 LLM 服务并用 `nvidia-smi` 确认显存释放后再提交；跑完后交由用户决定是否重启。
