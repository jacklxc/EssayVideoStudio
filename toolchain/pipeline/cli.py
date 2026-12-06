"""命令行入口: python3 -m pipeline <cmd> --project projects/<name>"""
from __future__ import annotations

import argparse

from . import avscript, charts, config, fetch, pick, render, review, sheet, t2i, timeline, vision_rank


def main(argv=None):
    ap = argparse.ArgumentParser(prog="pipeline", description="文章播客/视频流水线")
    sub = ap.add_subparsers(dest="cmd", required=True)

    def common(p):
        p.add_argument("--project", "-p", required=True, help="projects/<name> 目录")
        return p

    f = common(sub.add_parser("fetch", help="抓候选图"))
    f.add_argument("--only", nargs="*", default=None)
    f.add_argument("--per-source", type=int, default=None)

    r = common(sub.add_parser("review", help="生成候选图对比页"))
    r.add_argument("--only", nargs="*", default=None)
    r.add_argument("--sheets", action="store_true", help="同时生成每场景的联系表(JPEG)")

    p = common(sub.add_parser("pick", help="选定图落地(下全尺寸+裁切+署名)"))
    p.add_argument("picks", nargs="+", help="s01=wm_ab12.jpg 或 s03=a.jpg,b.jpg")
    p.add_argument("--bias", default="center", choices=["top", "center", "bottom"])

    pr = common(sub.add_parser("probe", help="打印时间轴与缺图检查"))
    pr.add_argument("--only", nargs="*", default=None)

    v = common(sub.add_parser("video", help="渲染成片"))
    v.add_argument("--preview", action="store_true", help="720p 快速预览")
    v.add_argument("--allow-missing", action="store_true")
    v.add_argument("--name", default=None)

    rk = common(sub.add_parser("rank", help="用远程视觉模型给候选图打分(可选, 不占显存)"))
    rk.add_argument("--only", nargs="*", default=None)

    ch = common(sub.add_parser("charts", help="按 charts.yaml 生成数据图表镜头"))
    ch.add_argument("--only", nargs="*", default=None)

    av = common(sub.add_parser("avscript", help="导出 AV 分镜表(Markdown + CSV)"))

    t2 = common(sub.add_parser("t2i", help="本地文生图(Qwen-Image-2.1 via ComfyUI)"))
    t2.add_argument("--only", nargs="*", default=None)
    t2.add_argument("--draft", action="store_true", help="1024x576/12步 快速看构图")
    t2.add_argument("--steps", type=int, default=None)
    t2.add_argument("--prompt", default=None, help="单张测试提示词")
    t2.add_argument("--out", default=None)

    ls = sub.add_parser("list", help="列出现有项目")
    ls.add_argument("--all", action="store_true")

    k = sub.add_parser("keys", help="查看/设置图源 API key（写入仓库根目录 .env）")
    k.add_argument("--set", nargs="*", default=None, metavar="SOURCE=KEY")

    a = ap.parse_args(argv)

    if a.cmd == "list":
        for d in config.list_projects():
            print(d.relative_to(config.ROOT))
        return

    if a.cmd == "keys":
        from . import sources as S
        mapping = {"pexels": "PEXELS_API_KEY", "pixabay": "PIXABAY_API_KEY"}
        if a.set:
            import os
            from pathlib import Path
            root = Path(os.environ.get("ESSAY_VIDEO_ROOT") or Path(__file__).resolve().parents[2]).expanduser()
            env = root / ".env"
            text = env.read_text(encoding="utf-8") if env.exists() else ""
            for pair in a.set:
                src, _, key = pair.partition("=")
                var = mapping.get(src.strip().lower())
                if not var:
                    raise SystemExit(f"未知图源 {src}（支持: {', '.join(mapping)}）")
                lines = [l for l in text.splitlines() if not l.startswith(var + "=")]
                lines.append(f"{var}={key.strip()}")
                text = "\n".join(lines) + "\n"
                print(f"{var} 已写入 {env}")
            env.write_text(text)
        for name, var in mapping.items():
            print(f"{name:8} {var:16} {'已配置' if S._secret(var) else '未配置'}")
        return

    proj = config.load(a.project)

    if a.cmd == "fetch":
        fetch.run(proj, only=a.only, per_source=a.per_source)
        review.build_index(proj)
    elif a.cmd == "review":
        review.build_index(proj)
        if getattr(a, "sheets", False):
            sheet.all_scenes(proj)
    elif a.cmd == "pick":
        pick.run(proj, a.picks, bias=a.bias)
        review.build_index(proj)
    elif a.cmd == "probe":
        render.probe(proj)
    elif a.cmd == "rank":
        vision_rank.run(proj, only=a.only)
        review.build_index(proj)
    elif a.cmd == "charts":
        charts.run(proj, only=a.only)
    elif a.cmd == "avscript":
        avscript.write(proj)
    elif a.cmd == "t2i":
        t2i.run(proj, only=a.only, draft=a.draft, steps=a.steps, prompt=a.prompt, out=a.out)
    elif a.cmd == "video":
        render.run(proj, preview=a.preview, allow_missing=a.allow_missing, name=a.name)


if __name__ == "__main__":
    main()
