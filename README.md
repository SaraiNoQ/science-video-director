# 科普视频总导演 · science-video-director

面向中文科普和 AI 原理讲解的 Codex Skill。围绕一个问题同时编写论据、口播和镜头，统一视觉、声音、字幕与审片标准。宿主负责调用制作工具和独立代理，Python 脚本管理版本、对轴和本地检查。

## 在项目中使用

在项目根目录执行以下命令。已有同名目录时先检查版本，避免覆盖自己的修改。

```sh
mkdir -p .agents/skills
git clone https://github.com/SaraiNoQ/science-video-director.git .agents/skills/science-video-director
```

在项目的新会话中试试以下请求。

> 用 $science-video-director 给普通观众讲明白，为什么准确率 99% 的模型仍可能漏掉所有缺陷。只做第一版口播与分镜，给出可复算的例子。

> 用 $science-video-director 把已核准的分镜制作成中文视频。先验证一个关键转折，再制作全片，导出独立字幕并交给没有参与制作的代理审片。

## 快速自检

脚本使用 Python 3.9 以上版本和标准库。对实测音轨和视频执行同步与检查时需要 FFmpeg、FFprobe。预览与成片所需的渲染器、配音服务由宿主提供。以下示例在仓库根目录运行。

```sh
D="$PWD/scripts/director.py"
C="$(mktemp -d)"
python3 "$D" init "$C" demo --example
python3 "$D" build "$C/episodes/demo"
cat "$C/episodes/demo/build/storyboard.md"
```

## 工作方式

| 环节 | 说明 |
| --- | --- |
| [编导与美术](references/craft.md) | 先设计观众能验证的变化，联写每一镜的旁白、对象、动作与转场 |
| [调度](references/dispatch.md) | 优先使用可用的专项技能，内置五份专项规范，按需选择一个主渲染器 |
| [单集工程](references/format.md) | 分离频道底稿和单集快照，保留可重建的证据与分镜 |
| [配音与字幕](references/speech.md) | 词组发音、朗读文字、显示文字分开，按实测时间码对齐 |
| [审片与复盘](references/review.md) | 检查实际媒体和版本，独立观众先复述再提意见，将确认过的经验写回频道 |

请将频道工作目录放在本仓库之外。录音、私有素材、密钥和复盘均无需提交。仅有抽帧或字幕时不得声称完整审片。

## 来源

改编自 [Video Production Skills](https://github.com/Ucmp0001/video-production-skills) 和 [反防御性写作](https://github.com/Devilyuu/anti-defensive-writing-zh) 的内容分别保留了[原许可一](references/partners/video-production-skills.LICENSE)与[原许可二](references/partners/anti-defensive-writing-zh.LICENSE)。具体来源与改动见[调度说明](references/dispatch.md)。
