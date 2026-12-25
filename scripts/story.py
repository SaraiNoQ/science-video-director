"""Compile one source of truth into editorial, visual and spoken tracks."""

import hashlib
import json
import os
import re
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ASSETS = ROOT / "assets"


def load(path):
    try:
        return json.loads(path.read_text(encoding="utf-8-sig"))
    except json.JSONDecodeError as exc:
        raise ValueError(f"{path} 第 {exc.lineno} 行 JSON 有误: {exc.msg}") from exc


def encode(value):
    return json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + "\n"


def save(path, value):
    path.parent.mkdir(exist_ok=True, parents=True)
    data = value if isinstance(value, str) else encode(value)
    with tempfile.NamedTemporaryFile(dir=path.parent, mode="w", encoding="utf-8", delete=False) as f:
        f.write(data)
    os.replace(f.name, path)


def require(obj, names, at):
    if not isinstance(obj, dict):
        raise TypeError(f"{at} 应为对象")
    for name in names.split():
        if not isinstance(obj.get(name), str) or not obj[name].strip():
            raise ValueError(f"{at}.{name} 缺少非空文本")


def items(value, at):
    if not isinstance(value, list) or not value:
        raise ValueError(f"{at} 需要非空列表")
    return value


def digest(data):
    return hashlib.sha256(encode(data).encode()).hexdigest()


def unique(obj, seen):
    ident = obj["id"]
    if not re.fullmatch(r"[\w.-]+", ident) or ident in seen:
        raise ValueError(f"ID 重复或含空格/特殊字符 {ident}")
    seen.add(ident)


def validate(plan, style):
    require(plan, "topic audience question answer payoff", "plan")
    require(style.get("art"), "intent material camera motion captions", "art")
    require(style["art"].get("palette"), "paper ink fixed change", "palette")
    require(style["art"].get("fonts"), "chinese latin math", "fonts")
    require(style.get("voice"), "direction continuity speaker", "voice")
    require(style.get("format"), "language", "format")
    for field in ("width", "height", "fps"):
        n = style["format"].get(field)
        if type(n) not in ((int, float) if field == "fps" else (int,)) or not 0 < n < 100000:
            raise ValueError("格式参数错误 " + field)
    seen, claims, used, warnings = set(), set(), set(), []
    for e in items(plan.get("evidence"), "evidence"):
        require(e, "id type claim source locator", "evidence")
        unique(e, seen)
        if e["type"] not in ("source", "calculation", "example", "interpretation"):
            raise ValueError(f"{e['id']} 证据类型无效")
        claims.add(e["id"])
    chapters = items(plan.get("chapters"), "chapters")
    prev = None
    for i, c in enumerate(chapters):
        require(c, "id question result", f"chapter {i + 1}")
        unique(c, seen)
        if i + 1 < len(chapters):
            require(c, "bridge", c["id"])
            if c["bridge"].strip() == chapters[i + 1].get("question"):
                warnings.append(c["id"] + " 只复述了下一问，检查为何需要它")
        for index, s in enumerate(items(c.get("shots"), c["id"] + ".shots")):
            require(s, "id line object before action after cut cue", c["id"] + ".shot")
            unique(s, seen)
            sid = s["id"]
            if type(s.get("join_previous", False)) is not bool or (not index and s.get("join_previous")):
                raise ValueError(f"{sid} join_previous 须为布尔值，且章首不能接续上一章")
            for opt in ("say", "caption"):
                if opt in s:
                    require(s, opt, sid)
            refs = s.get("claim")
            refs = [refs] if isinstance(refs, str) else items(refs, sid + ".claim")
            for ref in refs:
                if not isinstance(ref, str) or ref not in claims:
                    raise ValueError(f"{sid} 引用了不存在的证据 {ref}")
                used.add(ref)
            if s["cue"] not in s["line"] and s["cue"] not in s.get("say", ""):
                warnings.append(f"{sid} 动作触发词未出现在口播，检查对轴")
            if s["before"] == s["after"] or re.fullmatch(
                r"(标题|文字|字幕|图片)?(出现|淡入|放大|平移|切换|渐显|轮播|展示)[。 ]*", s["action"]
            ):
                warnings.append(f"{sid} 静态画面风险，检查是否给出新的视觉信息")
            if prev and s["line"] == prev["line"]:
                warnings.append(f"{sid} 连续重复了同一句旁白")
            if re.search(
                r"值得注意的是|在一定程度上|毋庸置疑|需要强调的是|或许可能|不难看出|综上所述", s["line"]
            ):
                warnings.append(f"{sid} 检查套话，保留影响判断的条件")
            prev = s
    warnings.extend(f"{c} 尚未落到镜头" for c in sorted(claims - used))
    return warnings


def words(lexicon):
    if not isinstance(lexicon, dict):
        raise TypeError("发音词典应为对象")
    for term, entry in lexicon.items():
        if (
            not term.strip()
            or re.fullmatch(r"[\u3400-\u9fff]", term)
            or not isinstance(entry, dict)
            or not ("reading" in entry or "speak" in entry)
        ):
            raise ValueError(f"无效术语 {term!r}，请使用有语境的词组和 reading 或 speak")
        for field in ("reading", "speak"):
            if field in entry:
                require(entry, field, term)
        if "reading" in entry and not re.fullmatch(r"[a-züv]+[1-5]( [a-züv]+[1-5])*", entry["reading"]):
            raise ValueError(f"{term} 须用带调号数字的拼音，音节间留空格")
        if "reading" in entry and len(term) != len(entry["reading"].split()):
            raise ValueError(f"{term} 字数与拼音数不符")
    return re.compile("|".join(map(re.escape, sorted(lexicon, key=len, reverse=True))) or r"(?!)")


def paragraphs(shots, field):
    """Keep authorial paragraph breaks independent of shot boundaries."""
    result = []
    for shot in shots:
        if result and shot.get("join_previous"):
            result[-1] += shot[field]
        else:
            result.append(shot[field])
    return result


def compile_tracks(ep, write=True):
    plan, style, lex = [load(ep / (f + ".json")) for f in ("plan", "style", "lexicon")]
    warnings = validate(plan, style)
    rx = words(lex)
    shots, delivery, captions, terms, chapters = [], [], [], {}, []
    board = [f"# {plan['topic']}", "", plan["question"], "", plan["answer"], ""]
    for i, c in enumerate(plan["chapters"]):
        board += [
            f"## {c['id']}　{c['question']}",
            "",
            "| 镜号 | 证据 | 旁白 | 主体 | 初态 → 动作 → 结果 | 触发词／转场 |",
            "|---|---|---|---|---|---|",
        ]
        chapter_speech = []
        for s in c["shots"]:
            line = s["line"]
            raw = s.get("say", line)
            spoken = rx.sub(lambda m: lex[m[0]].get("speak", m[0]), raw)
            if not spoken.strip():
                raise ValueError(s["id"] + " 缺口播")
            matched = [m[0] for m in rx.finditer(spoken)]
            for term in matched:
                if "reading" in lex[term]:
                    terms[term] = lex[term]["reading"]
            view = s.get("caption", line)
            if re.search(r"\[PAUSE:|<phoneme|<break|<#\d|【重读", view, re.IGNORECASE):
                raise ValueError(s["id"] + " 配音标记进入了字幕")
            risks = list(
                dict.fromkeys(
                    matched
                    + re.findall(
                        r"[a-zA-Z][a-zA-Z0-9_.+-]*|\d+(?:\.\d+)?%?|[行重调长数转得着乐率还为]", raw
                    )
                )
            )
            shots.append({**s, "chapter": c["id"], "spoken": spoken, "listen": risks})
            chapter_speech.append(spoken)
            captions.append({"shot_id": s["id"], "text": view})
            refs = s["claim"] if isinstance(s["claim"], str) else ", ".join(s["claim"])
            row = [
                s["id"],
                refs,
                line,
                s["object"],
                " → ".join(s[k] for k in ("before", "action", "after")),
                s["cue"] + " ／ " + s["cut"],
            ]
            board.append(
                "| " + " | ".join(x.replace("|", r"\|").replace("\n", "<br>") for x in row) + " |"
            )
        delivery.append(
            "".join(chapter_speech)
            if style["format"]["language"].startswith("zh")
            else " ".join(chapter_speech)
        )
        board += ["", c["result"], ""]
        if i + 1 < len(plan["chapters"]):
            nxt = plan["chapters"][i + 1]
            chapters.append(
                {
                    "from": c["id"],
                    "last": c["shots"][-1]["line"],
                    "cause": c["bridge"],
                    "to": nxt["id"],
                    "question": nxt["question"],
                    "first": nxt["shots"][0]["line"],
                }
            )
            board += ["承接　" + c["bridge"], ""]
    board += ["## 结尾回扣", "", plan["payoff"], "", "## 证据", ""]
    board += [
        f"- {e['id']} · {e['type']}　{e['claim']}　{e['source']}　{e['locator']}"
        for e in plan["evidence"]
    ]
    rev = digest([plan, style, lex])
    data = {
        "revision": rev,
        "shots": shots,
        "style": style,
        "boundaries": chapters,
        "warnings": warnings,
    }
    if write:
        out = ep / "build"
        save(out / "storyboard.md", "\n".join(board) + "\n")
        save(out / "narration.md", "\n\n".join(paragraphs(shots, "line")) + "\n")
        save(out / "speech.txt", "\n\n".join(delivery) + "\n")
        save(out / "captions.json", captions)
        save(out / "phonemes.json", terms)
        save(
            out / "listen.json",
            [
                {"shot_id": s["id"], "listen": s["listen"], "spoken": s["spoken"], "cue": s["cue"]}
                for s in shots
            ],
        )
        save(out / "timeline.json", data)
    return data
