"""Entry points shared by AI Coding Agents and an interactive shell."""
from __future__ import annotations

import argparse
import fcntl
import json
import re
import shutil
import subprocess
import sys
import urllib.error
from pathlib import Path
from tempfile import TemporaryDirectory

from pipeline import config as visual_config, fetch, pick, review
from pipeline_ml import align, assemble, config, subtitle, thumb, tts, video

from . import archive, project, social, speech, visuals, youtube

STEPS = ("configure", "fetch", "review", "tts", "speech", "timeline", "subtitles", "thumb", "video", "verify", "export")
DEFAULT = ("review", "tts", "speech", "timeline", "subtitles", "thumb", "video", "verify", "export")


def media(root):
    result = config.load(root)
    result.dir = root / "work" / "render"
    result.dir.mkdir(parents=True, exist_ok=True)
    cfg = result.cfg
    cfg["images"] = str(config.load(root).images_dir.resolve())
    for lang in result.langs:
        for key in ("edited_wav", "sentence_cues"):
            if cfg["languages"][lang].get(key):
                cfg["languages"][lang][key] = str((root / cfg["languages"][lang][key]).resolve())
    return result


def missing_visuals(proj):
    return [sid for sid in proj.scene_ids() if not video.scene_images(proj, sid)]


def status(root):
    p = config.load(root)
    report = {"project": str(root), "needs_images": missing_visuals(p), "editions": {},
              "review": str(root / "visuals/candidates/index.html")}
    for lang in p.langs:
        ids = assemble.order_of(p, lang)
        files = p.lang(lang).segments_dir
        report["editions"][lang] = {
            "segments": len(ids), "missing_tts": [sid for sid in ids if not (files / f"{sid}.mp3").is_file()],
            "export": (root / "deliverables" / f"{p.name}_{lang}.mp4").is_file(),
        }
    marker = root / "work" / "last-run.json"
    if marker.exists():
        report["last_run"] = project.read_json(marker)
    print(json.dumps(report, ensure_ascii=False, indent=2))


def verify(p, location=None):
    for lang in p.langs:
        out = location or p.dir / "video"
        name = f"{p.name}_{lang}"
        mp4, cover = out / f"{name}.mp4", out / f"{name}_thumb.jpg"
        if location:
            captions = out / f"{name}.srt"
        else:
            captions = p.lang(lang).segments_dir / f"{name}.srt"
        if not all(x.is_file() and x.stat().st_size for x in (mp4,cover,captions)):
            raise ValueError(f"{lang} 缺视频、封面或字幕")
        streams = json.loads(subprocess.check_output(
            ["ffprobe","-v","error","-show_streams","-of","json",str(mp4)]))["streams"]
        durations = {x["codec_type"]:float(x["duration"]) for x in streams}
        if durations.keys() != {"audio","video"} or abs(durations["audio"]-durations["video"]) >= 1:
            raise ValueError(f"{lang} 音画时长不一致：{durations}")
        timecode = re.compile(r"\d{2}:\d{2}:\d{2},\d{3}")
        prior = ""
        for index, cue in enumerate(captions.read_text().strip().split("\n\n"), 1):
            number, timing, *lines = cue.splitlines()
            times = timecode.findall(timing)
            if int(number) != index or len(lines) != 1 or len(times) != 2 or not prior <= times[0] < times[1]:
                raise ValueError(f"{lang} 第 {index} 条字幕格式或顺序异常")
            prior = times[1]
        hrs, mins, rest = prior.replace(",", ".").split(":")
        if int(hrs)*3600+int(mins)*60+float(rest) > durations["audio"]+.25:
            raise ValueError(f"{lang} 字幕超过音轨长度")
        subprocess.run(["ffmpeg","-v","error","-xerror","-threads","4","-i",str(mp4),"-f","null","-"],
                       check=True)
        from PIL import Image
        with Image.open(cover) as image:
            if image.size != (1280,720):
                raise ValueError(f"{lang} 封面应为 1280×720")
            image.verify()
        print(f"VERIFY {lang} {durations['video']:.2f}s {index} cues")


def export(root, p):
    out = root / "deliverables"
    for lang in p.langs:
        name = f"{p.name}_{lang}"
        for fn in (f"{name}.mp4", f"{name}_thumb.jpg", f"{name}.srt"):
            src = (p.lang(lang).segments_dir if fn.endswith(".srt") else p.dir / "video") / fn
            pending = out / f".{fn}.pending"
            shutil.copy2(src, pending)
            pending.replace(out / fn)
    for source in (root / "visuals").glob("credits.*"):
        shutil.copy2(source, out / source.name)
    if not (out / "publish.md").exists():
        youtube.build_publish(root, p)
    print(f"DELIVERABLES {out}")


def make_tts(p, only):
    absent = [(lang, sid) for lang in p.langs for sid in assemble.order_of(p, lang)
              if not (p.lang(lang).segments_dir / f"{sid}.mp3").is_file()]
    selected = list(only)
    if not absent and not selected:
        print("TTS_CACHED")
        return
    if selected:
        for item in selected:
            lang, sep, sid = item.partition("/")
            if not sep or lang not in p.langs or sid not in assemble.order_of(p, lang):
                raise ValueError(f"未知音段：{item}，格式 en/S01_01")
    else:
        selected = [f"{lang}/{sid}" for lang, sid in absent]
    for lang in dict.fromkeys(x.split("/")[0] for x in selected):
        if not p.lang(lang).voice_audio or not p.lang(lang).voice_text:
            raise ValueError(f"{lang} 缺参考配音或逐字稿，检查 project.yaml 的 voice_audio / voice_text")
        ids = [x.split("/")[1] for x in selected if x.startswith(lang+"/")]
        result = tts.run(p, [lang], ids)
        if result[lang]["fail"]:
            raise ValueError(f"{lang} 有配音失败；按上一行的段 ID 重试")


def run(root, args):
    steps = tuple(args.steps or DEFAULT)
    stamped = root / "work" / "last-run.json"
    p = media(root)
    views = visual_config.load(root / "plan" / "visuals.yaml") if (root / "plan/visuals.yaml").exists() else None
    for step in steps:
        project.write_json(stamped, {"stage": step, "state": "running"})
        print(f"STEP {step}")
        if step == "configure":
            project.compile_plan(root)
            p = media(root)
            views = visual_config.load(root / "plan" / "visuals.yaml")
        elif step in ("fetch", "review"):
            if views is None:
                raise ValueError("找图需要 plan/visuals.yaml，先运行 configure 或写入分镜")
            views.candidates_dir.mkdir(parents=True, exist_ok=True)
            if step == "fetch":
                fetch.run(views, only=args.scene)
            index = review.build_index(views)
            print(f"REVIEW {index or views.candidates_dir / 'index.html'}")
        elif step == "tts":
            make_tts(p, args.only)
        elif step == "speech":
            speech.analyze(root, model_name=args.asr_model, force=args.force)
        elif step == "timeline":
            align.build(p)
        elif step in ("thumb", "video"):
            missing = missing_visuals(p)
            if missing:
                project.write_json(stamped, {"stage": step, "state": "needs_images", "scenes": missing})
                raise ValueError("等待选图：" + ", ".join(missing) +
                                 f"。到 {root / 'visuals/candidates/index.html'} 选图，或放入带署名的自有素材")
            (thumb.build if step == "thumb" else video.run)(p)
        elif step == "subtitles":
            subtitle.build(p)
        elif step == "verify":
            verify(p)
        elif step == "export":
            visuals.verify_credits(root, p, video.scene_images)
            verify(p)
            export(root, p)
        project.write_json(stamped, {"stage": step, "state": "done"})


def main():
    parser = argparse.ArgumentParser(prog="videoctl", description="从文稿到视频的本地工具箱")
    sub = parser.add_subparsers(dest="command", required=True)
    new = sub.add_parser("init", aliases=["start"], help="导入新文稿")
    new.add_argument("manuscript", type=Path)
    new.add_argument("--id")
    new.add_argument("--lang", choices=project.LANGS, default="zh")
    new.add_argument("--translation", action="append", default=[], metavar="LANG=FILE")
    for command in ("status", "configure", "plan", "pick", "image", "thumb", "tracks", "publish", "social", "archive"):
        sub.add_parser(command).add_argument("id")
    sub.add_parser("library", help="列出 assets/library 中可用的本地复用素材")
    sub.add_parser("run", aliases=["resume"]).add_argument("id")
    sub.choices["plan"].add_argument("--languages", nargs="+", choices=project.LANGS, default=[])
    sub.choices["pick"].add_argument("choices", nargs="+")
    image = sub.choices["image"]
    image.add_argument("scene")
    image.add_argument("file", help="本地图片路径或 assets/library/<id>")
    for field in ("title", "creator", "license", "source"):
        image.add_argument("--" + field, default="")
    th = sub.choices["thumb"]
    th.add_argument("--lang", nargs="+", choices=project.LANGS, default=None)
    th.add_argument("--bg", default="", help="封面背景图（相对 visuals/，如 final/s05/01.jpg）")
    th.add_argument("--title", default="")
    th.add_argument("--kicker", default="")
    th.add_argument("--footer", default="")
    th.add_argument("--size", type=int, default=None, help="主标题字号")
    th.add_argument("--font", default="")
    th.add_argument("--no-export", action="store_true")
    tr = sub.choices["tracks"]
    tr.add_argument("--mode", choices=("natural", "shared", "both"), default="natural")
    tr.add_argument("--lang", nargs="+", choices=project.LANGS, default=None)
    tr.add_argument("--speedup", type=float, default=1.0)
    pub = sub.choices["publish"]
    pub.add_argument("--llm", action="store_true", help="调用配置的 LLM 生成描述与关键词")
    pub.add_argument("--force", action="store_true")
    soc = sub.choices["social"]
    soc.add_argument("--llm", action="store_true", help="调用配置的 LLM 起草 LinkedIn/X 帖子")
    soc.add_argument("--force", action="store_true")
    runner = sub.choices["run"]
    runner.add_argument("--steps", nargs="+", choices=STEPS)
    runner.add_argument("--scene", action="append")
    runner.add_argument("--only", action="append", default=[], metavar="LANG/SEGMENT")
    runner.add_argument("--asr-model", default="large-v3")
    runner.add_argument("--force", action="store_true")
    sub.choices["archive"].add_argument("--root", type=Path)
    sub.add_parser("verify-archive").add_argument("path", type=Path)
    restored = sub.add_parser("restore")
    restored.add_argument("path", type=Path)
    restored.add_argument("--id")
    args = parser.parse_args()
    try:
        if args.command in ("init", "start"):
            translations = {}
            for item in args.translation:
                lang, sep, path = item.partition("=")
                if not sep or lang not in project.LANGS or lang == args.lang or lang in translations:
                    raise ValueError(f"翻译参数应为 en=文件 或 ja=文件：{item}")
                translations[lang] = project.input_path(path)
            print("PROJECT", project.initialize(project.input_path(args.manuscript), args.id, args.lang, translations))
            return
        if args.command == "library":
            print(json.dumps(visuals.list_library(), ensure_ascii=False, indent=2))
            return
        if args.command == "restore":
            archive.restore(project.input_path(args.path).resolve(), args.id)
            return
        if args.command == "verify-archive":
            metadata = archive.check(project.input_path(args.path).resolve())
            print(f"ARCHIVE_OK {metadata['project']} {len(metadata['files'])} files")
            return
        root = project.directory(args.id)
        if not (root / "project.yaml").is_file():
            raise ValueError(f"项目不存在：{root}")
        if args.command == "status":
            status(root)
            return
        (root / "work").mkdir(exist_ok=True)
        with (root / "work" / ".lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            if args.command == "configure":
                project.compile_plan(root)
            elif args.command == "plan":
                project.enrich(root, args.languages)
                project.compile_plan(root)
            elif args.command == "pick":
                for choice in args.choices:
                    scene, sep, files = choice.partition("=")
                    if not sep or not project.ID_PATTERN.fullmatch(scene) or any(
                        not re.fullmatch(r"[A-Za-z0-9_.-]+", f) or f in (".","..") for f in files.split(",")
                    ):
                        raise ValueError(f"选图格式错误：{choice}")
                views = visual_config.load(root / "plan" / "visuals.yaml")
                pick.run(views,args.choices)
                review.build_index(views)
            elif args.command == "image":
                current = config.load(root)
                if args.scene not in current.scene_ids():
                    raise ValueError(f"未知场景：{args.scene}")
                spec = args.file
                if "/" in spec or "\\" in spec or spec.startswith((".", "~")) or ":" in spec:
                    spec = project.input_path(spec)
                visuals.import_image(root, args.scene, spec, args.title,
                                     args.creator, args.license, args.source)
            elif args.command == "thumb":
                p = media(root)
                missing = missing_visuals(p)
                if missing:
                    raise ValueError("等待选图：" + ", ".join(missing))
                youtube.render_thumbnails(
                    root, p, args.lang,
                    background=args.bg, title=args.title, kicker=args.kicker,
                    footer=args.footer, title_size=args.size, font=args.font,
                    export_to_deliverables=not args.no_export,
                )
            elif args.command == "tracks":
                p = media(root)
                if args.mode in ("shared", "both"):
                    missing = missing_visuals(p)
                    if missing:
                        raise ValueError("等待选图：" + ", ".join(missing))
                result = youtube.export_tracks(root, p, mode=args.mode, langs=args.lang, speedup=args.speedup)
                print(json.dumps(result, ensure_ascii=False, indent=2))
            elif args.command == "publish":
                p = media(root)
                result = youtube.build_publish(root, p, use_llm=args.llm, force=args.force)
                print(json.dumps(result, ensure_ascii=False, indent=2))
            elif args.command == "social":
                p = media(root)
                result = social.build_social(root, p, use_llm=args.llm, force=args.force)
                print(json.dumps(result, ensure_ascii=False, indent=2))
            elif args.command in ("run", "resume"):
                try:
                    run(root, args)
                except Exception as error:
                    marker = root / "work" / "last-run.json"
                    current = project.read_json(marker) if marker.exists() else {}
                    if current.get("state") != "needs_images":
                        project.write_json(marker, {**current, "state": "check", "reason": str(error)})
                    raise
            elif args.command == "archive":
                current = config.load(root)
                visuals.verify_credits(root,current,video.scene_images)
                verify(current,root/"deliverables")
                archive.publish(root, project.input_path(args.root).resolve() if args.root else None)
    except (OSError, ValueError, KeyError, RuntimeError, subprocess.CalledProcessError) as exc:
        print(f"CHECK {exc}", file=sys.stderr)
        sys.exit(2)


if __name__ == "__main__":
    main()
