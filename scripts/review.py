"""Keep automated checks separate from an independent, first-viewing verdict."""

import math
import tempfile
from pathlib import Path

from episode import file_hash, locked
from media import inspect_media
from story import ROOT, digest, items, load, require, save
from timedtext import check_cues, read_srt


def inspect(video, out, *, episode=None, srt=None, silent=False, cuts=()):
    video = video.resolve()
    if episode and (srt or silent):
        raise ValueError("单集模式读取已对轴的字幕和声音设置，不能另行覆盖")
    lock = None
    if episode:
        lock = locked(episode)
        srt = episode / "build" / "subtitles.srt"
        silent = lock["voice"] == "silent"
        cuts = list(cuts) + [s["in"] for s in lock["shots"][1:]]
    out.mkdir(exist_ok=True, parents=True)
    qa = Path(tempfile.mkdtemp(prefix="review-", dir=out)).resolve()
    result = inspect_media(video, qa, audio_required=not silent, cuts=cuts)
    result.update(
        video=str(video),
        srt=str(srt.resolve()) if srt else None,
        silent=silent,
        episode=str(episode.resolve()) if episode else None,
        sync=digest(lock) if lock else None,
    )
    if silent and result["has_audio"]:
        result["errors"].append("无声任务仍带有音轨，导出时移除音轨再审")
    if lock:
        fmt = load(episode / "style.json")["format"]
        if any(result[k] != fmt[k] for k in ("width", "height")):
            result["errors"].append("分辨率与本期设定不符")
        if abs(result["fps"] - fmt["fps"]) > 0.06:
            result["warnings"].append("输出帧率与本期设定不同，核查变速与字幕")
        if abs(result["duration"] - lock["duration"]) > 0.5:
            result["warnings"].append("片长与配音/视觉轨时长不同，确认片头留白与片尾长度")
    if srt:
        result["srt_sha256"] = file_hash(srt)
        try:
            rows = read_srt(srt)
            result["caption_count"] = len(rows)
            result["warnings"] += check_cues(rows, result["duration"])
        except ValueError as exc:
            result["errors"].append(str(exc))
    save(qa / "technical.json", result)
    brief = (ROOT / "references" / "viewer.md").read_text(encoding="utf-8")
    save(
        qa / "blind.md",
        brief
        + f"\n\n本次文件 {video}\n\n软字幕 {result['srt'] or '无'}\n\n"
        + f"媒体 SHA256 {result['sha256']}\n\n实际片长 {result['duration']:.3f} 秒。"
        + ("本次要求无声。" if silent else "审听实际音轨。")
        + "\n",
    )
    save(
        qa / "blank.json",
        {
            "sha256": result["sha256"],
            "srt_sha256": result.get("srt_sha256"),
            "reviewer": "",
            "independent": False,
            "picture": "unseen",
            "sound": "silent" if silent else "unheard",
            "retell": "",
            "evidence": [],
            "issues": [],
            "verdict": "pending",
        },
    )
    return {
        "review_dir": str(qa),
        "errors": result["errors"],
        "warning_count": len(result["warnings"]),
        "sample_count": len(result["samples"]),
        "full_decode": result["full_decode"],
        "independent": "pending",
    }


def verify(qa, report, producers):
    result = load(qa / "technical.json")
    r = load(report)
    current = file_hash(Path(result["video"]))
    if current != result["sha256"] or current != r.get("sha256"):
        raise ValueError("样片版本变化或审片报告属于另一版本")
    if r.get("srt_sha256") != result.get("srt_sha256"):
        raise ValueError("审片报告所依据的字幕版本不符")
    if result["srt"] and file_hash(Path(result["srt"])) != result["srt_sha256"]:
        raise ValueError("送审字幕有变，请重新审片")
    if result["episode"] and digest(locked(Path(result["episode"]))) != result["sync"]:
        raise ValueError("审片后工程或音画对轴已变化")
    if result["errors"]:
        raise ValueError("存在技术错误，按 technical.json 修订")
    require(r, "reviewer retell", "review")
    if r.get("independent") is not True or r["reviewer"].strip().casefold() in {
        x.strip().casefold() for x in producers
    }:
        raise ValueError("须由未参与制作的独立审片人提交报告")
    if r.get("picture") != "full" or r.get("sound") != ("silent" if result["silent"] else "full"):
        raise ValueError("尚未完整看过或听过此版本，只能报告抽检")
    instants = set()
    for point in items(r.get("evidence"), "evidence"):
        require(point, "observation", "evidence")
        time = point.get("time")
        if (
            type(time) not in (int, float)
            or not math.isfinite(time)
            or not 0 <= time < result["duration"]
        ):
            raise ValueError("审片证据时间无效")
        instants.add(time)
    if result["duration"] >= 3 and len(instants) < 3:
        raise ValueError("请补齐开场、关键变化和结尾三个时刻的实见实闻")
    if not isinstance(r.get("issues"), list) or r.get("verdict") != "pass":
        raise ValueError("未通过独立审片")
    for issue in r["issues"]:
        require(issue, "problem severity fix", "issue")
        time = issue.get("time")
        if (
            type(time) not in (int, float)
            or not math.isfinite(time)
            or not 0 <= time < result["duration"]
        ):
            raise ValueError("问题时间无效")
        if issue["severity"] != "minor":
            raise ValueError("存在实质问题，修正和复检后再交付")
    if result["warnings"]:
        require(r, "warning_review", "二看技术提醒后补充检查结论")
    return {
        "verdict": "pass",
        "reviewer": r["reviewer"],
        "sha256": current,
        "evidence_count": len(r["evidence"]),
        "minor_issues": r["issues"],
        "technical_scope": "full" if result["full_decode"] else "sampled",
    }
