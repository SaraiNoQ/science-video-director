#!/usr/bin/env python3
"""Local production desk. The host directs agents, tools and creative decisions."""

import argparse
import json
import subprocess
import sys
from pathlib import Path


def routing(p):
    p.add_argument("--scope", choices=["script", "full"], help="只做讲稿和分镜，或启用完整制作路由")
    p.add_argument("--engine", choices=["auto", "custom", "hyperframes", "remotion", "manim"])
    p.add_argument("--voice", choices=["sound", "existing", "silent", "ttscn", "mimo-v2-5-tts"])
    p.add_argument("--root", action="append", dest="roots", type=Path, default=[])


def cli():
    from episode import channel, dispatch, initialize, learn, sync
    from review import inspect, verify
    from story import compile_tracks, save

    parser = argparse.ArgumentParser(description="科普视频总导演 · 生成任务、分镜和审片证据")
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("init", help="新建单集，继承频道规范与已复核经验")
    p.add_argument("channel", type=Path)
    p.add_argument("slug")
    group = p.add_mutually_exclusive_group(required=True)
    group.add_argument("--topic")
    group.add_argument("--example", action="store_true")
    routing(p)
    for cmd, desc in [
        ("route", "重查可用技能"),
        ("build", "验证并导出分镜和配音材料"),
        ("sync", "用实测时间码生成字幕"),
        ("learn", "写入已复核经验"),
    ]:
        p = sub.add_parser(cmd, help=desc)
        p.add_argument("episode", type=Path)
        if cmd == "route":
            routing(p)
        if cmd == "learn":
            p.add_argument("lessons", type=Path)
        if cmd == "sync":
            p.add_argument("timing", type=Path)
            group = p.add_mutually_exclusive_group(required=True)
            group.add_argument("--audio", type=Path)
            group.add_argument("--silent-duration", type=float)
    p = sub.add_parser("inspect", help="核查实际成片或已有视频，生成独立审片任务")
    p.add_argument("video", type=Path)
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--episode", type=Path)
    p.add_argument("--srt", type=Path)
    p.add_argument("--silent", action="store_true")
    p.add_argument("--cut", action="append", default=[], type=float)
    p = sub.add_parser("verify", help="核对版本、技术结果与独立审片报告")
    p.add_argument("qa", type=Path)
    p.add_argument("report", type=Path)
    p.add_argument("--producer", action="append", required=True)
    a = parser.parse_args()
    if a.command == "init":
        return initialize(
            a.channel.resolve(),
            a.slug,
            a.topic,
            a.example,
            engine=a.engine,
            voice=a.voice,
            roots=a.roots,
            scope=a.scope,
        )
    if a.command == "verify":
        return verify(a.qa, a.report, a.producer)
    if a.command == "inspect":
        return inspect(a.video, a.out, episode=a.episode, srt=a.srt, silent=a.silent, cuts=a.cut)
    ep = a.episode.resolve()
    channel(ep)
    if a.command == "route":
        return dispatch(ep, a.engine, a.voice, a.roots, scope=a.scope)
    if a.command == "build":
        data = compile_tracks(ep)
        template = {
            "revision": data["revision"],
            "source": "",
            "cues": [
                {
                    "shot_id": s["id"],
                    "start": None,
                    "end": None,
                    "text": s.get("caption", s["line"]),
                    "cue_at": None,
                }
                for s in data["shots"]
            ],
        }
        save(ep / "build" / "timing.blank.json", template)
        return {
            "build": str(ep / "build"),
            "revision": data["revision"],
            "shots": len(data["shots"]),
            "warnings": data["warnings"],
            "boundaries": data["boundaries"],
        }
    if a.command == "sync":
        return sync(ep, a.timing, a.audio, a.silent_duration)
    if a.command == "learn":
        return learn(ep, a.lessons)


if __name__ == "__main__":
    try:
        sys.dont_write_bytecode = True
        result = cli()
        print(json.dumps(result, ensure_ascii=False, allow_nan=False, indent=2))
        if result.get("errors"):
            sys.exit(2)
    except (
        OSError,
        ValueError,
        TypeError,
        AttributeError,
        KeyError,
        RuntimeError,
        subprocess.SubprocessError,
    ) as exc:
        sys.exit("未通过 · " + str(exc))
