"""Plan one production pass. Read skill names only, never run partner code."""

import os
import re
from pathlib import Path

PARTNERS = {
    "story": ("evidence-story-script", "串联核心问题、证据和反例，标明各段回答什么、如何引出下文。"),
    "shots": ("video-shot-planner", "与口播同步设计分镜，逐镜关联论点、初态、变化、结果和下一镜。"),
    "edit": (
        "anti-defensive-writing-zh",
        "跨镜连读，试删同义总结和重复设问。保留原作者分段、必要情绪、数字、反证和适用条件。",
    ),
    "art": ("huashu-art-motion", "只定视觉语言与关键帧，明确画面主次、材质、构图和运动理由。"),
    "motion": ("explainer-motion", "用同一对象的连续变化解释机制，给出动作、触发词和接缝预览。"),
    "sync": ("voice-subtitle-sync", "以实测音频或无声时间轴校准字幕与动作，检查断句、遮挡和漂移。"),
}
ENGINES = {
    "hyperframes": ("hyperframes",),
    "remotion": ("remotion-best-practices", "remotion"),
    "manim": ("manimce-best-practices", "manim"),
}
REFERENCES = Path(__file__).resolve().parents[1] / "references"
DEFAULT_VOICE = "mimo-v2-5-tts"


def _files(root, depth):
    """Allow a skill file, skill directory or collection. Skip inactive copies."""
    try:
        file = root if root.name == "SKILL.md" else root / "SKILL.md"
        if file.is_file():
            yield file
            return
        if depth > 0 and root.is_dir():
            for child in sorted(root.iterdir()):
                if child.name.startswith(".") or not child.is_dir():
                    continue
                if root.name == "remote-skills" and not child.name.startswith("skill-"):
                    continue
                yield from _files(child, depth - 1)
    except (OSError, RuntimeError):
        return


def _name(file):
    with file.open("rb") as fp:
        lines = fp.read(16384).decode("utf-8-sig", "replace").splitlines()
    if not lines or lines[0].strip() != "---":
        return None
    name = None
    for line in lines[1:]:
        if line.rstrip() == "---":
            return name
        match = re.fullmatch(r"""name\s*:\s*(["']?)([\w.-]+)\1\s*(?:#.*)?""", line)
        if match:
            name = match.group(2)
    return None


def _locations(project, roots):
    if isinstance(roots, (str, os.PathLike)):
        roots = (roots,)
    for root in roots:
        yield Path(root).expanduser(), 3
    home = Path.home()
    for parent in (project, *project.parents):
        if parent == home or parent == parent.parent:
            break
        yield parent / ".agents" / "skills", 1
        if (parent / ".git").exists():
            break
    yield home / ".agents" / "skills", 1
    for folder in dict.fromkeys(
        [Path(os.environ.get("CODEX_HOME") or home / ".codex"), home / ".codex"]
    ):
        yield folder / "skills", 1
        yield folder / "skills" / "remote-skills", 2


def routes(project: Path, *, engine="auto", voice=DEFAULT_VOICE, roots=(), scope="full") -> list[dict]:
    """Return stage records. An installed skill is not proof that a tool is available."""
    if engine not in (*ENGINES, "auto", "custom"):
        raise ValueError(f"Unknown engine: {engine}")
    if voice not in ("sound", "existing", "silent", "ttscn", DEFAULT_VOICE):
        raise ValueError(f"Unknown voice: {voice}")
    if scope not in ("script", "full"):
        raise ValueError(f"Unknown scope: {scope}")
    installed, plan = {}, []
    for root, depth in _locations(Path(project).expanduser().resolve(), roots):
        for file in _files(root, depth):
            try:
                name = _name(file)
                if name:
                    installed.setdefault(name, str(file.resolve()))
            except (OSError, RuntimeError):
                continue

    def add(stage, skill, task, source="builtin", path=""):
        plan.append({"stage": stage, "skill": skill, "source": source, "path": path, "task": task})

    def partner(stage):
        skill, task = PARTNERS[stage]
        role = REFERENCES / "partners" / skill / "ROLE.md"
        if skill in installed:
            add(stage, skill, task, "installed", installed[skill])
        elif stage != "art" and role.is_file():
            add(stage, skill, task, "bundled", str(role))
        else:
            add(stage, skill, task)

    for stage in ("story", "shots", "edit"):
        partner(stage)
    if scope == "script":
        return plan
    for stage in ("art", "motion"):
        partner(stage)
    if voice == DEFAULT_VOICE:
        add(
            "speech",
            voice,
            "需新配音时先检查 MIMO_TTS_API_KEY，兼容 MIMO_API_KEY，不回显。"
            "MiMo 默认为茉莉。复用合格录音，按意群补录，抽听疑点、接缝和末句。失败时不自动换服务。",
            "provider",
            str(REFERENCES / "speech.md"),
        )
    elif voice == "sound":
        add(
            "speech",
            "audiogen:generate-audio",
            "由宿主确认 Sound 可用，先试读易错词和长句，缺失时标待配音，不换服务。",
            "provider",
        )
    elif voice == "existing":
        add("speech", voice, "仅用指定的现有录音，核对发音、停顿与实际时长，缺失时标待补录音。")
    elif voice == "silent":
        add("speech", voice, "保持无声，按画面动作和字幕阅读时间排节奏。")
    elif voice in installed:
        add(
            "speech",
            voice,
            "仅用用户点选的配音服务，遵从服务指引。沿用已定音色，只补录需要的内容。",
            "installed",
            installed[voice],
        )
    else:
        add("speech", voice, "指定配音技能未找到，标记待配音，不自动切换服务。", "unavailable")
    partner("sync")
    options = ENGINES if engine == "auto" else (engine,)
    renderer = next((s for key in options for s in ENGINES.get(key, ()) if s in installed), None)
    if renderer:
        add(
            "renderer",
            renderer,
            "核对渲染依赖，按锁定分镜完成样片和成片，保留可复现源码。",
            "installed",
            installed[renderer],
        )
    elif engine in ENGINES:
        add(
            "renderer",
            engine,
            "未找到配套技能，由宿主核对指定引擎。引擎可用则直接实现，不自动换引擎。",
            "unavailable",
        )
    else:
        add("renderer", "custom", "用现有工具按分镜实现，先验证样片，记录依赖和导出步骤。")
    add(
        "review",
        "independent-review",
        "请新的独立子代理审看、回听并标注问题时间码。无法核验的项目列为待审。",
    )
    return plan
