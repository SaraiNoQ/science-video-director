# 单集数据与版本

目录 C 是长期复用的频道，E 是 C/episodes/本期简称。命令中的 D 是脚本绝对路径。运行时使用项目可写目录。不要在安装目录存频道数据。已有工程先备份修改版，已有 E 不会被 init 覆盖。

```bash
python3 "$D" init "$C" ratio-example --example
python3 "$D" build "$C/episodes/ratio-example"
```

首期 init 从 [style](../assets/style.json) 和 [lexicon](../assets/lexicon.json) 建立栏目基线。后续各期复制频道设置和已核实的经验到单集。明确属于全栏目的声音或画风才修改频道底稿。单集改动不追溯旧片。

**修改三个源文件**　plan.json、style.json、lexicon.json。前两个样例可参照 [完整三章示例](../assets/example.json)。

| 位置 | 字段 | 写法 |
|---|---|---|
| 顶层 | topic、audience、question、answer、payoff | 一集一个可复述的核心疑问。payoff 描述结尾如何呈现答案。 |
| evidence 数组 | id、type、claim、source、locator | type 为 source / calculation / example / interpretation。分别标注资料、可核算式、示意前提、推断。source 写来源名及可访问 URL 或文件名，locator 写页码、图表、时码或算式。 |
| chapters 数组 | id、question、result、bridge、shots | 除末章外须写 bridge，与下一章首句一起审。可单章。 |
| shots 数组 | id、claim、line、object、before、action、after、cue、cut | claim 是证据 ID 或非空数组。line 是口播或无声讲解文字。object 是保留身份的主体。cue 给出触发动作的原词，cut 写与下一镜的关联或收束。 |
| 镜头可选 | say、caption、direction、asset、seconds_est、join_previous | 分开口语写法与字幕显示。direction 等仅给制作人员。素材记录出处、使用范围和授权状态。估时不用于最终对轴。 |

同一自然段拆成多镜时，续镜设 `"join_previous": true`，直接接在前镜文字之后，标点和必要空格写在原文里。章首不接续。缺省按旧格式另起一段。narration.md 与随包 MiMo 脚本按此拼接，字幕、镜号和触发词仍各自独立。送读时一次选完整意群。

各层 ID 全局唯一，不含空格。每次 build 在 E/build 覆盖派生结果。timeline.json 是编译后的单集，含版本、镜头、表演指导和章界。storyboard.md 可独立阅读。narration.md 保留解说稿，speech.txt 按章汇总口播材料，captions.json 单独保留显示文本，phonemes.json 和 listen.json 用于发音复核。timing.blank.json 只提供空白时间轴。已有 timing.json、成片与历史审片不覆盖。

build 检查结构、证据引用、章界、口播标记和部分风险，无法判断论证是否真实。低质量镜头与套话提示交给编导逐条判断。先改源文件再 build。版本变化使之前的 sync 失效，核实旧时间码哪些仍能用，再更新并检查。
