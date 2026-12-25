"""Channel-specific memory, episode initialization and measured cue binding."""

import hashlib
import json
import math
import re
import shutil
import subprocess
from itertools import groupby
from pathlib import Path

from routing import DEFAULT_VOICE, routes
from story import ASSETS, compile_tracks, digest, items, load, require, save, words
from timedtext import export_srt


def file_hash(path):
    sha = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            sha.update(block)
    return sha.hexdigest()


def channel(ep):
    if ep.parent.name != "episodes" or not (ep / "plan.json").is_file():
        raise ValueError("请指定频道 episodes 下已初始化的单集目录")
    return ep.parent.parent


def dispatch(ep, engine=None, voice=None, roots=(), *, scope=None):
    root = channel(ep)
    config = ep / "dispatch.json"
    old = load(config) if config.exists() else {}
    engine = engine or old.get("engine", "auto")
    if not voice:
        voice = old.get("voice") or load(ep / "style.json")["voice"].get("route") or DEFAULT_VOICE
    scope = scope if scope is not None else old.get("scope", "full")
    jobs = routes(root, engine=engine, voice=voice, roots=roots, scope=scope)
    result = {"scope": scope, "engine": engine, "voice": voice, "stages": jobs}
    save(config, result)
    return result


def initialize(root, slug, topic, example=False, **opts):
    if not re.fullmatch(r"[\w-][\w.-]{0,94}", slug):
        raise ValueError("单集名须用字母、汉字、数字、下划线或连字符开头，不能含路径")
    if not example and not (topic or "").strip():
        raise ValueError("填写 --topic 或选择 --example")
    ep = root / "episodes" / slug
    if ep.exists():
        raise ValueError(f"{ep} 已存在，使用 build/route 继续，或换单集名")
    root.mkdir(exist_ok=True, parents=True)
    for name in ("style.json", "lexicon.json"):
        if not (root / name).exists():
            shutil.copyfile(ASSETS / name, root / name)
    lex = load(root / "lexicon.json")
    ledger = load(root / "lessons.json") if (root / "lessons.json").exists() else []
    for entry in ledger:
        if entry["kind"] == "pronunciation" and entry.get("verified") is True and "term" in entry:
            lex[entry["term"]] = entry["entry"]
    words(lex)
    ep.mkdir(parents=True)
    shutil.copyfile(root / "style.json", ep / "style.json")
    save(ep / "lexicon.json", lex)
    save(ep / "prior.json", ledger)
    sample = load(ASSETS / "example.json")
    if example:
        plan = sample
    else:

        def blank(row):
            return {k: row[k] if k in ("id", "type") else "" for k in row}

        c, e = sample["chapters"][0], sample["evidence"][0]
        plan = {
            **blank(sample),
            "topic": topic,
            "evidence": [{**blank(e), "type": "source"}],
            "chapters": [{**blank(c), "shots": [{**blank(c["shots"][0]), "claim": "E1"}]}],
        }
    save(ep / "plan.json", plan)
    dispatch(ep, **opts)
    return {
        "episode": str(ep),
        "prior_lessons": len(ledger),
        "read": ["dispatch.json", "prior.json", "plan.json", "style.json", "lexicon.json"],
    }


def learn(ep, path):
    """Merge observations atomically. Later, verified, context-specific readings win."""
    root = channel(ep)
    log = root / "lessons.json"
    history = load(log) if log.exists() else []
    ids = {x["key"] for x in history}
    count = 0
    for entry in items(load(path), "lessons"):
        require(entry, "kind anchor observation action", "lesson")
        allowed = {"kind", "anchor", "observation", "action", "verified", "term", "entry"}
        if set(entry) - allowed or entry["kind"] not in (
            "pronunciation",
            "weak-shot",
            "transition",
            "keeper",
            "writing",
        ):
            raise ValueError("复盘类型或字段无效")
        if entry.get("verified") is not True:
            raise ValueError("待验证记录保留在本期，不写入频道")
        if "term" in entry or "entry" in entry:
            require(entry, "term", "lesson")
            if entry["kind"] != "pronunciation" or len(entry["term"]) < 2:
                raise ValueError("发音修订须用有语境的词组，禁止全局替换单个字")
            words({entry["term"]: entry.get("entry")})
        key = digest([ep.name, dict(sorted(entry.items()))])
        if key not in ids:
            history.append({"key": key, "episode": ep.name, **entry})
            ids.add(key)
            count += 1
    if count:
        save(log, history)
    return {"added": count, "total": len(history), "store": str(log)}


def duration_of(path):
    if not path.is_file():
        raise ValueError("找不到实测音频 " + str(path))
    p = subprocess.run(
        [
            "ffprobe",
            "-v",
            "error",
            "-protocol_whitelist",
            "file",
            "-select_streams",
            "a:0",
            "-show_entries",
            "stream=codec_type,duration:format=duration",
            "-of",
            "json",
            str(path.resolve()),
        ],
        capture_output=True,
        text=True,
        timeout=30,
        check=True,
    )
    data = json.loads(p.stdout)
    if not data.get("streams"):
        raise ValueError("未发现音轨")
    val = data["streams"][0].get("duration")
    sec = float(val if val not in (None, "N/A") else data["format"]["duration"])
    if not math.isfinite(sec) or sec <= 0:
        raise ValueError("音频时长无效")
    return sec


def current(ep):
    data = compile_tracks(ep, write=False)
    if load(ep / "build" / "timeline.json") != data:
        raise ValueError("分镜、词典或风格已变，请重新 build 并对轴")
    return data


def match_text(text):
    # Keep decimal points, ratios and separators between numbers.
    compact = re.sub(r"\s+", "", text)
    punct = r"[，。！？；：、,.?!;:]"
    return re.sub(r"(?<!\d)" + punct + "|" + punct + r"(?!\d)", "", compact)


def sync(ep, timing, audio=None, silent_duration=None):
    """Each shot has at least one measured caption. Never synthesize word timings."""
    data = current(ep)
    config = load(ep / "dispatch.json")
    silent = config["voice"] == "silent"
    if silent != (audio is None):
        raise ValueError("请根据 dispatch.json 的声音模式提供 --audio 或 --silent-duration")
    length = silent_duration if silent else duration_of(audio)
    raw = load(timing)
    require(raw, "source revision", "timing")
    if raw["revision"] != data["revision"]:
        raise ValueError("时间码与本版分镜不匹配")
    if raw["source"] not in (("visual",) if silent else ("manual", "aligned", "provider")):
        raise ValueError("请提供实测时间来源")
    rows = items(raw.get("cues"), "cues")
    for r in rows:
        require(r, "shot_id text", "cue")
    groups = [(k, list(group)) for k, group in groupby(rows, key=lambda r: r["shot_id"])]
    if [k for k, _ in groups] != [s["id"] for s in data["shots"]]:
        raise ValueError("时间轴存在漏镜、乱序或多余镜头")
    anchors = []
    for (sid, group), s in zip(groups, data["shots"]):
        if match_text("".join(r["text"] for r in group)) != match_text(s.get("caption", s["line"])):
            raise ValueError(f"{sid} 字幕与口播显示稿不一致，请核实数字、否定、限定词或更新 caption")
        mark = group[0].get("cue_at")
        if mark is not None and (
            type(mark) not in (float, int) or not group[0]["start"] <= mark <= group[-1]["end"]
        ):
            raise ValueError(f"{sid} 触发点超出该镜口播")
        anchors.append(
            {
                "shot_id": sid,
                "in": group[0]["start"],
                "out": group[-1]["end"],
                "cue": s["cue"],
                "cue_at": mark,
            }
        )
    dest = ep / "build" / "subtitles.srt"
    warnings = export_srt(rows, dest, length)
    warnings += [
        a["shot_id"] + " 仅有意群边界，动作需实听或目视" for a in anchors if a["cue_at"] is None
    ]
    lock = {
        "revision": data["revision"],
        "voice": config["voice"],
        "duration": length,
        "source": raw["source"],
        "srt_sha256": file_hash(dest),
        "audio": str(audio.resolve()) if audio else None,
        "audio_sha256": file_hash(audio) if audio else None,
        "shots": anchors,
        "warnings": warnings,
    }
    save(ep / "build" / "sync.json", lock)
    return lock


def locked(ep):
    lock = load(ep / "build" / "sync.json")
    if (
        lock["revision"] != current(ep)["revision"]
        or lock["voice"] != load(ep / "dispatch.json")["voice"]
    ):
        raise ValueError("当前分镜或配音方式与对轴记录不一致")
    if lock["srt_sha256"] != file_hash(ep / "build" / "subtitles.srt"):
        raise ValueError("字幕已变化，请重建对轴")
    if lock["audio"] and lock["audio_sha256"] != file_hash(Path(lock["audio"])):
        raise ValueError("旁白已变化，请重建对轴")
    return lock
