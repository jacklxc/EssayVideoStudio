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

from pipeline import config as visual_config, fetch, pick, review, t2i
from pipeline_ml import align, assemble, config, subtitle, thumb, tts, video

from . import archive, assets_lib, audio_mix, ingest, loops, project, qc_gate, remotion_render, script_rewrite, social, speech, visuals, youtube

STEPS = ("configure", "fetch", "review", "loops", "tts", "speech", "timeline", "mix", "subtitles", "thumb", "video", "verify", "export")
DEFAULT = ("review", "loops", "tts", "speech", "timeline", "mix", "subtitles", "thumb", "video", "verify", "export")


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


def missing_visuals(proj, *, renderer: str | None = None):
    active_renderer = renderer or proj.cfg.get("renderer", "still")
    if active_renderer == "remotion":
        sb_path = proj.dir / "plan" / "storyboard.json"
        if sb_path.is_file():
            sb = project.read_json(sb_path)
            need_img = {sc["id"] for sc in sb.get("scenes", []) if sc.get("bg_mode") == "image"}
            return [sid for sid in proj.scene_ids() if sid in need_img and not video.scene_images(proj, sid)]
        return []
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
    video_langs = (
        {youtube.primary_upload_lang(p)}
        if location is not None and p.timeline_policy == "scene_slot"
        else set(p.langs)
    )
    base_video_dur = None
    for lang in p.langs:
        out = location or p.dir / "video"
        name = f"{p.name}_{lang}"
        mp4, cover = out / f"{name}.mp4", out / f"{name}_thumb.jpg"
        if location:
            captions = out / f"{name}.srt"
        else:
            captions = p.lang(lang).segments_dir / f"{name}.srt"
        required = [cover, captions] + ([mp4] if lang in video_langs else [])
        if not all(x.is_file() and x.stat().st_size for x in required):
            raise ValueError(f"{lang} 缺视频、封面或字幕")
        if lang in video_langs:
            streams = json.loads(subprocess.check_output(
                ["ffprobe","-v","error","-show_streams","-of","json",str(mp4)]))["streams"]
            durations = {x["codec_type"]:float(x["duration"]) for x in streams}
            if durations.keys() != {"audio","video"} or abs(durations["audio"]-durations["video"]) >= 1:
                raise ValueError(f"{lang} 音画时长不一致：{durations}")
            audio_dur = durations["audio"]
            video_dur = durations["video"]
            base_video_dur = video_dur if base_video_dur is None else base_video_dur
            subprocess.run(["ffmpeg","-v","error","-xerror","-threads","4","-i",str(mp4),"-f","null","-"],
                           check=True)
        else:
            track_m4a = out / "youtube_multitrack" / f"{name}_track.m4a"
            if track_m4a.is_file():
                audio_dur = float(subprocess.check_output(
                    ["ffprobe","-v","error","-show_entries","format=duration","-of","csv=p=0",str(track_m4a)],
                    text=True).strip())
            else:
                audio_dur = base_video_dur or 0.0
            video_dur = base_video_dur or audio_dur
        timecode = re.compile(r"\d{2}:\d{2}:\d{2},\d{3}")
        prior = ""
        for index, cue in enumerate(captions.read_text().strip().split("\n\n"), 1):
            number, timing, *lines = cue.splitlines()
            times = timecode.findall(timing)
            if int(number) != index or len(lines) != 1 or len(times) != 2 or not prior <= times[0] < times[1]:
                raise ValueError(f"{lang} 第 {index} 条字幕格式或顺序异常")
            prior = times[1]
        if audio_dur:
            hrs, mins, rest = prior.replace(",", ".").split(":")
            if int(hrs)*3600+int(mins)*60+float(rest) > audio_dur + .25:
                raise ValueError(f"{lang} 字幕超过音轨长度")
        from PIL import Image
        with Image.open(cover) as image:
            if image.size != (1280,720):
                raise ValueError(f"{lang} 封面应为 1280×720")
            image.verify()
        print(f"VERIFY {lang} {video_dur:.2f}s {index} cues")


def export(root, p):
    out = root / "deliverables"
    out.mkdir(parents=True, exist_ok=True)
    # In shared-timeline (multi-language audio) mode, export only the primary upload video (default: en) to avoid duplicate MP4s.
    video_langs = (
        {youtube.primary_upload_lang(p)} if p.timeline_policy == "scene_slot" else set(p.langs)
    )
    for lang in p.langs:
        name = f"{p.name}_{lang}"
        files = [f"{name}_thumb.jpg", f"{name}.srt"]
        if lang in video_langs:
            files.insert(0, f"{name}.mp4")
        for fn in files:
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
    from pipeline_ml.comfy import CUSTOM_VOICE_NODES
    for lang in dict.fromkeys(x.split("/")[0] for x in selected):
        ls = p.lang(lang)
        lang_node = getattr(ls, "tts_node", "") or p.tts.get("node", "")
        is_custom_voice = lang_node in CUSTOM_VOICE_NODES
        if not is_custom_voice and (not ls.voice_audio or not ls.voice_text):
            raise ValueError(f"{lang} 缺参考配音或逐字稿，检查 project.yaml 的 voice_audio / voice_text（或切换 tts_node 为 AILab_Qwen3TTSCustomVoice_Advanced）")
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
        elif step == "loops":
            if (root / "plan" / "storyboard.json").is_file():
                res = loops.generate_episode_loops(
                    root,
                    procedural_fallback=not getattr(args, "comfy_loops", False),
                )
                print(f"LOOPS {res}")
        elif step == "tts":
            make_tts(p, args.only)
        elif step == "speech":
            speech.analyze(root, model_name=args.asr_model, force=args.force)
        elif step == "timeline":
            align.build(p)
        elif step == "mix":
            mix_cfg = p.cfg.get("audio_mix") or {}
            if mix_cfg.get("enabled"):
                for lang in p.langs:
                    tl_path = p.dir / (f"timeline_{lang}.json" if p.timeline_policy == "natural" else "timeline.json")
                    if tl_path.is_file():
                        res = audio_mix.mix_project_language(p, lang, tl_path)
                        tl_data = project.read_json(tl_path)
                        if p.timeline_policy == "natural":
                            tl_data["mixed"] = res["audio"]
                        else:
                            tl_data.setdefault("languages", {}).setdefault(lang, {})["mixed"] = res["audio"]
                        project.write_json(tl_path, tl_data)
        elif step in ("thumb", "video"):
            active_renderer = getattr(args, "renderer", None) or p.cfg.get("renderer", "still")
            if step == "thumb":
                missing = [sid for sid in p.scene_ids() if not video.scene_images(p, sid)]
                if missing and active_renderer != "remotion":
                    project.write_json(stamped, {"stage": step, "state": "needs_images", "scenes": missing})
                    raise ValueError("等待选图：" + ", ".join(missing) +
                                     f"。到 {root / 'visuals/candidates/index.html'} 选图，或放入带署名的自有素材")
                thumb.build(p)
            else:
                missing = missing_visuals(p, renderer=active_renderer)
                if missing:
                    project.write_json(stamped, {"stage": step, "state": "needs_images", "scenes": missing})
                    raise ValueError("等待选图：" + ", ".join(missing) +
                                     f"。到 {root / 'visuals/candidates/index.html'} 选图，或放入带署名的自有素材")
                if active_renderer == "remotion" and remotion_render.remotion_available():
                    for code in p.langs:
                        tl_path = p.dir / (f"timeline_{code}.json" if p.timeline_policy == "natural" else "timeline.json")
                        tl_data = project.read_json(tl_path)
                        if "languages" in tl_data and code in tl_data["languages"]:
                            tl_lang = {"scenes": tl_data["scenes"], "gap": tl_data.get("gap", 0), **tl_data["languages"][code]}
                        else:
                            tl_lang = tl_data
                        mixed = Path(tl_lang["mixed"]) if tl_lang.get("mixed") and Path(tl_lang["mixed"]).is_file() else None
                        remotion_render.render_language_video(
                            p, code, tl_lang, audio_path=mixed, only_scenes=args.scene
                        )
                else:
                    video.run(p)
        elif step == "subtitles":
            subtitle.build(p)
        elif step == "verify":
            verify(p)
            gate = qc_gate.run_qc_gate(root, p, raise_on_fail=False)
            for w in gate.get("warnings", []):
                print(f"QC_WARN {w}")
            if not gate.get("passed", True):
                raise ValueError("QC 门禁未通过：\n" + "\n".join(gate["errors"]))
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
    new.add_argument("--include-title-scene", action="store_true", help="旧行为：把标题作为 s01 口播（默认关闭，避免开头念标题）")
    for command in ("status", "configure", "plan", "rewrite", "pick", "image", "t2i", "thumb", "tracks", "publish", "social", "mix", "qc", "archive"):
        sub.add_parser(command).add_argument("id")
    memo_p = sub.add_parser("memo", help="老板模式：语音备忘/笔记 → 结构化文稿")
    memo_p.add_argument("--memo", type=Path, default=None, help="语音备忘路径 (.m4a/.mp3/.wav/.ogg)")
    memo_p.add_argument("--notes", type=Path, default=None, help="读书/主题笔记 (.md/.txt)")
    memo_p.add_argument("--out", type=Path, required=True, help="输出主文稿路径 (.md)")
    memo_p.add_argument("--lang", choices=project.LANGS, default="zh")
    memo_p.add_argument("--book-title", default="")
    memo_p.add_argument("--book-author", default="")
    memo_p.add_argument("--thesis", default="")
    memo_p.add_argument("--asr-model", default="large-v3")
    memo_p.add_argument("--init-id", default="", help="成稿后直接初始化项目 ID")
    loops_p = sub.add_parser("loops", help="管理或生成视频循环背景 (assets/loops/)")
    loops_p.add_argument("id", nargs="?", default="", help="项目 ID（省略则只列出素材库）")
    loops_p.add_argument("--list", action="store_true")
    loops_p.add_argument("--comfy", action="store_true", help="使用本机 ComfyUI GPU 生成而非程序化垫底")
    loops_p.add_argument("--max-new", type=int, default=5)
    sub.add_parser("library", help="列出 assets/library 中可用的本地复用素材")
    assets_p = sub.add_parser("assets", help="管理统一素材库 (assets/)：列出、编目与同步备份")
    assets_p.add_argument("action", nargs="?", choices=("list", "catalog", "sync"), default="list")
    assets_p.add_argument("--dest", type=Path, default=None, help="sync 目标目录（如 E:\\XiangciVideos\\Assets）")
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
    th.add_argument("--layout", choices=("classic", "minimal"), default="", help="封面预设（minimal=去杂讯高对比超大字）")
    th.add_argument("--highlight", default="", help="高亮关键词（撞色显示）")
    th.add_argument("--no-export", action="store_true")
    rw = sub.choices["rewrite"]
    rw.add_argument("--lang", choices=project.LANGS, default=None)
    rw.add_argument("--llm", action="store_true", help="调用配置的 LLM 生成视频脚本改写建议")
    rw.add_argument("--apply", action="store_true", help="备份原 storyboard 后写入改写文本与首选标题")
    rw.add_argument("--force", action="store_true")
    tr = sub.choices["tracks"]
    tr.add_argument("--mode", choices=("natural", "shared", "both"), default="natural")
    tr.add_argument("--lang", nargs="+", choices=project.LANGS, default=None)
    tr.add_argument("--speedup", type=float, default=1.0)
    tr.add_argument("--multitrack", action="store_true", help="Also mux a single-file *_multitrack.mp4 backup")
    pub = sub.choices["publish"]
    pub.add_argument("--llm", action="store_true", help="调用配置的 LLM 生成描述与关键词")
    pub.add_argument("--force", action="store_true")
    soc = sub.choices["social"]
    soc.add_argument("--llm", action="store_true", help="调用配置的 LLM 起草 LinkedIn/X 帖子")
    soc.add_argument("--mode", choices=("release", "seed"), default="release", help="seed=发视频前纯中文试水温短帖")
    soc.add_argument("--force", action="store_true")
    runner = sub.choices["run"]
    runner.add_argument("--steps", nargs="+", choices=STEPS)
    runner.add_argument("--scene", action="append")
    runner.add_argument("--only", action="append", default=[], metavar="LANG/SEGMENT")
    runner.add_argument("--asr-model", default="large-v3")
    runner.add_argument("--renderer", choices=("remotion", "still"), default=None)
    runner.add_argument("--comfy-loops", action="store_true")
    runner.add_argument("--force", action="store_true")
    mix_p = sub.choices["mix"]
    mix_p.add_argument("--lang", nargs="+", choices=project.LANGS, default=None)
    mix_p.add_argument("--bgm", default="")
    mix_p.add_argument("--bgm-db", type=float, default=-28.0)
    mix_p.add_argument("--no-ducking", action="store_true")
    mix_p.add_argument("--target-lufs", type=float, default=-14.0)
    qc_p = sub.choices["qc"]
    qc_p.add_argument("--strict-av", type=float, default=0.15)
    qc_p.add_argument("--no-lufs", action="store_true")
    qc_p.add_argument("--max-silence", type=float, default=2.0)
    t2i_p = sub.choices["t2i"]
    t2i_p.add_argument("--only", nargs="+", default=None, help="只生成指定场景 ID（如 s07）")
    t2i_p.add_argument("--prompt", default="", help="临时覆盖提示词（配合 --only 单场景）")
    t2i_p.add_argument("--steps", type=int, default=None)
    t2i_p.add_argument("--draft", action="store_true", help="1536x864 快速草稿构图")
    t2i_p.add_argument("--force", action="store_true", help="将旧图移入 bak/ 并重生成")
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
            print("PROJECT", project.initialize(
                project.input_path(args.manuscript), args.id, args.lang, translations,
                include_title_scene=args.include_title_scene,
            ))
            return
        if args.command == "library":
            print(json.dumps(visuals.list_library(), ensure_ascii=False, indent=2))
            return
        if args.command == "assets":
            if args.action == "list":
                print(json.dumps(assets_lib.build_catalog(), ensure_ascii=False, indent=2))
            elif args.action == "catalog":
                cat = assets_lib.build_catalog()
                print(f"CATALOG library={len(cat['library'])} loops={len(cat['loops'])} music={len(cat['music'])} channel={len(cat['channel'])}")
            elif args.action == "sync":
                if not args.dest:
                    raise ValueError("assets sync 需要 --dest <目标目录>")
                print(json.dumps(assets_lib.sync_to_dir(project.input_path(args.dest).resolve()), ensure_ascii=False, indent=2))
            return
        if args.command == "memo":
            out_md = project.input_path(args.out)
            res = ingest.draft_from_inputs(
                memo_path=project.input_path(args.memo) if args.memo else None,
                notes_path=project.input_path(args.notes) if args.notes else None,
                out_path=out_md,
                lang=args.lang,
                book_title=args.book_title,
                book_author=args.book_author,
                thesis=args.thesis,
                model_name=args.asr_model,
                cache_dir=project.ROOT / "work" / "memo_cache",
            )
            if args.init_id:
                res["project"] = str(project.initialize(out_md, args.init_id, args.lang, {}))
            print(json.dumps(res, ensure_ascii=False, indent=2))
            return
        if args.command == "loops" and (args.list or not args.id):
            print(json.dumps(loops.list_loops(), ensure_ascii=False, indent=2))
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
            elif args.command == "rewrite":
                result = script_rewrite.rewrite_project(
                    root, lang=args.lang, use_llm=args.llm,
                    apply_to_storyboard=args.apply, force=args.force,
                )
                print(json.dumps(result, ensure_ascii=False, indent=2))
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
                    layout=args.layout, highlight=args.highlight,
                    export_to_deliverables=not args.no_export,
                )
            elif args.command == "tracks":
                p = media(root)
                if args.mode in ("shared", "both"):
                    missing = missing_visuals(p)
                    if missing:
                        raise ValueError("等待选图：" + ", ".join(missing))
                result = youtube.export_tracks(
                    root, p, mode=args.mode, langs=args.lang, speedup=args.speedup,
                    include_multitrack=args.multitrack,
                )
                print(json.dumps(result, ensure_ascii=False, indent=2))
            elif args.command == "publish":
                p = media(root)
                result = youtube.build_publish(root, p, use_llm=args.llm, force=args.force)
                print(json.dumps(result, ensure_ascii=False, indent=2))
            elif args.command == "social":
                p = media(root)
                result = social.build_social(root, p, use_llm=args.llm, force=args.force, mode=args.mode)
                print(json.dumps(result, ensure_ascii=False, indent=2))
            elif args.command == "loops":
                res = loops.generate_episode_loops(
                    root,
                    procedural_fallback=not args.comfy,
                    max_new_loops=args.max_new,
                )
                print(json.dumps(res, ensure_ascii=False, indent=2))
            elif args.command == "mix":
                p = media(root)
                if args.bgm or args.no_ducking or args.bgm_db != -28.0 or args.target_lufs != -14.0:
                    am = p.cfg.setdefault("audio_mix", {"enabled": True})
                    am["enabled"] = True
                    if args.bgm:
                        am["bgm"] = args.bgm
                    am["bgm_db"] = args.bgm_db
                    am["ducking"] = not args.no_ducking
                    am["target_lufs"] = args.target_lufs
                out = {}
                for code in (args.lang or list(p.langs)):
                    tl_path = p.dir / (f"timeline_{code}.json" if p.timeline_policy == "natural" else "timeline.json")
                    res = audio_mix.mix_project_language(p, code, tl_path)
                    if p.timeline_policy == "natural" and tl_path.is_file():
                        tl_data = project.read_json(tl_path)
                        tl_data["mixed"] = res["audio"]
                        project.write_json(tl_path, tl_data)
                    out[code] = res
                print(json.dumps(out, ensure_ascii=False, indent=2))
            elif args.command == "t2i":
                views = visual_config.load(root / "plan" / "visuals.yaml")
                if args.prompt and args.only and len(args.only) == 1:
                    sid = args.only[0]
                    dst = views.final_dir / sid / "01.jpg"
                    if dst.exists() and not args.force:
                        raise ValueError(f"{sid}/01.jpg 已存在，加 --force 覆盖（旧图移入 bak/）")
                    if dst.exists() and args.force:
                        bak_dir = dst.parent / "bak"
                        bak_dir.mkdir(exist_ok=True)
                        shutil.move(str(dst), str(bak_dir / f"01_{int(dst.stat().st_mtime)}.jpg"))
                    t2i.generate(views, args.prompt, dst, steps=args.steps or 25, draft=args.draft,
                                 negative=t2i._default_negative(views))
                    visuals.record_credit(root, sid, dst.name, title=args.prompt[:80],
                                          creator="Local Qwen-Image-2.1", license="Author-generated",
                                          landing="local://comfyui/qwen-image-2.1")
                else:
                    created = t2i.run(views, only=args.only, draft=args.draft, steps=args.steps, force=args.force) or []
                    for sid, dst, prompt_txt in created:
                        visuals.record_credit(root, sid, dst.name, title=prompt_txt[:80],
                                              creator="Local Qwen-Image-2.1", license="Author-generated",
                                              landing="local://comfyui/qwen-image-2.1")
            elif args.command == "qc":
                p = media(root)
                res = qc_gate.run_qc_gate(
                    root, p,
                    strict_av_s=args.strict_av,
                    check_audio_lufs=not args.no_lufs,
                    max_silence_s=args.max_silence,
                    raise_on_fail=True,
                )
                print(json.dumps(res, ensure_ascii=False, indent=2))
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
