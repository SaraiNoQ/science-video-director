"""Read, check and export measured subtitle cues. Times are seconds, never inferred."""

from __future__ import annotations

import re
import unicodedata
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path
from tempfile import NamedTemporaryFile

_STAMP = r"[0-9]{2,}:[0-5][0-9]:[0-5][0-9][,.][0-9]{3}"
_TIMING = re.compile(rf"({_STAMP})[ \t]+-->[ \t]+({_STAMP})")
# Match production directions, not arbitrary brackets such as [0, 1] or [12].
_MARKER = re.compile(
    r"-->|</?[a-z][\w:.-]*(?:\s[^<>]*)?/?>|<#[^<>]+#>|\{\\[a-z]|\{\{"
    r"|[\[【（(]\s*(?:pause|break|beat|voice|phoneme|pinyin|prosody|rate|pitch|"
    r"emphasis|emphasize|slow|fast|whisper(?:ing)?|laughs?|chuckle|sighs?|"
    r"breath|inhale|exhale|coughs?|长?停顿|停连|停|重读|重音|强调|轻声|低语|"
    r"吸气|叹气|语速(?:放缓|加快)?|放慢|加快|读音|拼音|发音|音效|切镜)"
    r"\s*(?:[:：=][^\n\]】）)]*|[0-9.]+\s*(?:ms|s|秒)?)?[\]】）)]"
    r"|[({（]\s*(?=[a-züv]{0,5}[aeiouüv])[a-züv]{1,6}[1-5]"
    r"(?:\s+[a-züv]{1,6}[1-5])*\s*[)}）]",
    re.IGNORECASE,
)


def _seconds(value, label):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise TypeError(f"{label} 必须是以秒计的数值")
    seconds = Decimal(str(value))
    if not seconds.is_finite() or seconds < 0 or seconds >= 2**42:
        raise ValueError(f"{label} 必须是非负有限值，且能保留毫秒精度")
    return seconds


def _ms(seconds):
    return int((seconds * 1000).to_integral_value(rounding=ROUND_HALF_UP))


def _width(line):
    """Approximate displayed length in full-width characters."""
    return sum(
        1 if unicodedata.east_asian_width(c) in "WF" else 0.5
        for c in line
        if not unicodedata.combining(c)
    )


def _validate(rows, duration):
    if not isinstance(rows, list) or not rows:
        raise ValueError("字幕必须是非空列表")
    limit = None if duration is None else _seconds(duration, "媒体时长")
    cues, warnings = [], []
    previous = Decimal(0)
    for i, row in enumerate(rows, 1):
        if not isinstance(row, dict):
            raise TypeError(f"字幕 {i} 需包含 start、end、text")
        label = f"字幕 {i}" + (f"（{row['shot_id']}）" if row.get("shot_id") else "")
        start = _seconds(row.get("start"), f"{label} start")
        end = _seconds(row.get("end"), f"{label} end")
        a, b = _ms(start), _ms(end)
        if start < previous:
            raise ValueError(f"{label} 时间倒序或与前条重叠")
        if limit is not None:
            if end > limit:
                raise ValueError(f"{label} 超出媒体时长")
            # A valid last endpoint must not round past a fractional-ms media end.
            b = min(b, int(limit * 1000))
        if b <= a:
            raise ValueError(f"{label} 结束时间必须晚于起始时间，毫秒舍入后也要有时长")
        previous = end

        text = row.get("text")
        if not isinstance(text, str):
            raise TypeError(f"{label} text 必须是字符串")
        text = text.replace("\r\n", "\n").replace("\r", "\n")
        lines = [line.strip() for line in text.split("\n")]
        if any(not line.strip("\u200b\u200c\u200d\ufeff").strip() for line in lines):
            raise ValueError(f"{label} 含空文本或空行")
        if _MARKER.search(text) or re.search(r"[\x00-\x08\x0b-\x1f\x7f\ud800-\udfff]", text):
            raise ValueError(f"{label} 含配音、制作标记或无效字符")
        widths = [_width(line) for line in lines]
        if len(lines) > 2:
            warnings.append(f"{label} 超过两行")
        if max(widths) > 20:
            warnings.append(f"{label} 单行超过 20 个全角字符")
        rate = sum(widths) * 1000 / (b - a)
        if rate > 9:
            warnings.append(f"{label} 阅读速度偏快，约 {rate:.1f} 个全角字符/秒")
        cues.append((a, b, "\n".join(lines)))
    return cues, warnings


def check_cues(rows: list, duration=None) -> list[str]:
    """Raise ValueError for unusable cues, return nonfatal readability warnings."""
    return _validate(rows, duration)[1]


def _stamp(ms):
    seconds, millis = divmod(ms, 1000)
    minutes, seconds = divmod(seconds, 60)
    hours, minutes = divmod(minutes, 60)
    return f"{hours:02d}:{minutes:02d}:{seconds:02d},{millis:03d}"


def export_srt(rows: list, path: Path, duration=None) -> list[str]:
    """Validate the entire track before atomically replacing the destination."""
    cues, warnings = _validate(rows, duration)
    path = Path(path)
    temp_path = None
    try:
        with NamedTemporaryFile(
            mode="w", encoding="utf-8", newline="\n", dir=path.parent, delete=False
        ) as tmp:
            temp_path = Path(tmp.name)
            for i, (a, b, text) in enumerate(cues, 1):
                tmp.write(f"{i}\n{_stamp(a)} --> {_stamp(b)}\n{text}\n\n")
        temp_path.replace(path)
    finally:
        if temp_path:
            temp_path.unlink(missing_ok=True)
    return warnings


def _parse_stamp(value):
    h, m, s, ms = map(int, re.split(r"[:,.]", value))
    if h >= 2**42 // 3600 + 1:
        raise ValueError("字幕时间超出毫秒精度范围")
    return (((h * 60 + m) * 60 + s) * 1000 + ms) / 1000


def read_srt(path: Path) -> list[dict]:
    """Read UTF-8 SRT (including BOM/CRLF). Call check_cues for media limits."""
    content = Path(path).read_text(encoding="utf-8-sig").strip()
    rows = []
    for i, block in enumerate(re.split(r"\n(?:[ \t]*\n)+", content), 1):
        parts = block.split("\n", 2)
        if len(parts) != 3 or not parts[0].strip().isdecimal():
            raise ValueError(f"SRT 第 {i} 段缺少序号、时间或正文")
        match = _TIMING.fullmatch(parts[1].strip())
        if not match:
            raise ValueError(f"SRT 第 {i} 段时间格式错误")
        start, end = map(_parse_stamp, match.groups())
        rows.append({"start": start, "end": end, "text": parts[2]})
    check_cues(rows)
    return rows
