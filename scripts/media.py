"""Read-only local video QA. Long masters are sampled, never labelled fully checked."""

import hashlib
import json
import math
import re
import subprocess
import tempfile
from fractions import Fraction
from pathlib import Path


def _run(*args):
    try:
        p = subprocess.run(args, check=False, stdin=subprocess.DEVNULL, capture_output=True, timeout=180)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise RuntimeError(f"{args[0]} 无法运行或超时: {exc}") from exc
    log = p.stderr.decode("utf-8", "replace")
    if p.returncode:
        raise RuntimeError(f"{args[0]} 失败: {log[-600:]}")
    return p.stdout, log


def _seconds(value):
    try:
        n = float(value)
        if math.isfinite(n) and n > 0:
            return n
    except (TypeError, ValueError):
        pass
    return 0.0


def _spread(items, limit):
    if len(items) <= limit:
        return items
    return [items[round(i * (len(items) - 1) / (limit - 1))] for i in range(limit)]


def inspect_media(video: Path, out: Path, *, audio_required: bool = True, cuts=()) -> dict:
    """Inspect first non-cover video and first audio stream. Cuts are seconds from start."""
    video, out = Path(video).resolve(), Path(out)
    if not video.is_file():
        raise ValueError(f"找不到视频文件 {video}")
    stat = video.stat()
    source = ("-protocol_whitelist", "file", "-i", str(video))
    raw, _ = _run("ffprobe", "-v", "error", "-show_streams", "-show_format", "-of", "json", *source)
    info = json.loads(raw)
    streams = info.get("streams", [])
    v = next(
        (
            s
            for s in streams
            if s["codec_type"] == "video" and not s.get("disposition", {}).get("attached_pic")
        ),
        None,
    )
    a = next((s for s in streams if s["codec_type"] == "audio"), None)
    if not v:
        raise ValueError("没有可解码的视频轨道")
    duration = _seconds(v.get("duration")) or _seconds(info.get("format", {}).get("duration"))
    fps = 0.0
    for field in ("avg_frame_rate", "r_frame_rate"):
        try:
            fps = _seconds(Fraction(v.get(field, "0")))
        except (ValueError, ZeroDivisionError):
            continue
        if fps:
            break
    if not duration or not fps or not v.get("width") or not v.get("height"):
        raise ValueError("视频时长、帧率或尺寸无效")
    errors, warnings, samples = [], [], []
    if a is None and audio_required:
        errors.append("缺少音轨")
    if a and _seconds(a.get("duration")) and abs(duration - float(a["duration"])) > 0.5:
        warnings.append("音视频轨道时长相差超过 0.5 秒，请复核首尾")
    sha = hashlib.sha256()
    with video.open("rb") as fh:
        for block in iter(lambda: fh.read(1024 * 1024), b""):
            sha.update(block)

    # Bound decode cost to seven 15-second windows on longer masters.
    full = duration <= 180
    windows = [(0.0, duration)] if full else [((duration - 15) * i / 6, 15.0) for i in range(7)]
    if not full:
        warnings.append("长片仅抽检 7 段各 15 秒，未做全片解码")
    ff = ("ffmpeg", "-hide_banner", "-nostdin", "-nostats", "-xerror", "-threads", "2")
    vmap = ("-map", f"0:{v['index']}")
    audio = ("-map", f"0:{a['index']}", "-af", "silencedetect=n=-50dB:d=3,volumedetect") if a else ()
    vf = "scale=320:-2:flags=fast_bilinear,blackdetect=d=0.5,freezedetect=n=-50dB:d=4"
    events = {"black_start": [], "freeze_start": [], "silence_start": []}
    peaks = []
    for start, length in windows:
        seek = () if full else ("-ss", str(start), "-t", str(length))
        _, log = _run(*ff, *seek, *source, *vmap, "-vf", vf, *audio, "-f", "null", "-")
        if not re.search(r"frame=\s*[1-9]", log):
            errors.append(f"{start:.2f} 秒起未解出视频帧")
        for kind, t in re.findall(r"(black_start|freeze_start|silence_start):\s*([\d.eE+-]+)", log):
            events[kind].append(round(start + float(t), 3))
        peak = re.search(r"max_volume:\s*(-?[\d.]+|-inf) dB", log)
        if peak:
            peaks.append(float(peak[1]))
    for kind, label in zip(events, ("黑场 ≥0.5 秒", "近似静帧 ≥4 秒", "低于 -50 dB ≥3 秒")):
        times = events[kind]
        if times:
            warnings.append(f"{label}，共 {len(times)} 处，起点秒数（最多列 8 处）{times[:8]}")
    if a and (not peaks or max(peaks) <= -70):
        if full:
            (errors if audio_required else warnings).append("音轨无有效信号或全程接近静音")
        else:
            warnings.append("抽检区间均未发现有效音频信号，请复核全片")

    # Unique evidence folder prevents clobbering either a source or a previous review.
    out.mkdir(parents=True, exist_ok=True)
    folder = Path(tempfile.mkdtemp(prefix="frames-", dir=out))
    last = max(0.0, duration - 1.5 / fps)
    times = {last * i / 6 for i in range(7)}
    markers = sorted({float(c) for c in (cuts or ()) if 0 < float(c) < duration})
    delta = max(0.2, 1.5 / fps)
    for cut in _spread(markers, 6):
        times.update((max(0.0, cut - delta), min(last, cut + delta)))
    seen = set()
    for target in sorted(times):
        frame, log = _run(
            *ff,
            "-ss",
            str(target),
            *source,
            *vmap,
            "-frames:v",
            "1",
            "-vf",
            r"scale=min(960\,iw):-2,showinfo",
            "-c:v",
            "mjpeg",
            "-q:v",
            "3",
            "-f",
            "image2pipe",
            "-",
        )
        pts = re.search(r"pts_time:\s*([\d.eE+-]+)", log)
        if not frame or not pts:
            warnings.append(f"{target:.3f} 秒未能抽帧")
            continue
        # Accurate input seeking rebases the first decoded PTS to the requested offset.
        t = round(target + float(pts[1]), 3)
        if t in seen:
            continue
        seen.add(t)
        dest = folder / f"frame-{t:010.3f}s.jpg"
        dest.write_bytes(frame)
        samples.append({"time": t, "file": dest.relative_to(out).as_posix()})
    if not samples:
        errors.append("没有可供复核的样帧")
    end = video.stat()
    if (stat.st_size, stat.st_mtime_ns) != (end.st_size, end.st_mtime_ns):
        raise RuntimeError("检查期间视频已变化，请重试")
    return {
        "sha256": sha.hexdigest(),
        "duration": duration,
        "width": v["width"],
        "height": v["height"],
        "fps": fps,
        "has_audio": a is not None,
        "errors": errors,
        "warnings": warnings,
        "samples": samples,
        "full_decode": full,
        "windows": windows,
        "events": events,
    }
