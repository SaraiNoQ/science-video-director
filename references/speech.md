# 声音制作和同步

## 选声与审听

按真实可用能力选定一名讲述者。默认新语音使用 Sound 的 audiogen:generate-audio，读取当前声音与试音指引。首期先比较同一小段的两种读法，选定后保持音色、说话距离和动态一致。单独生成干声。保留原录音时使用 existing。明确要求无声才将 silent 设为最终模式。请求指定其他配音工具时遵从用户，缺失时不更换供应商。

从 listen.json 挑选多音字、数字、英文缩写、真假转折和两个段落交界处。按完整意群送入，避免按屏幕短字幕逐句合成。让疑问后有思考时间，结果出现前稍停，重读造成变化的词。可在镜头里加 direction，例如“说到第二组时放轻，强调才两道”。风格指令和拼音表与正文分开。保留每次录音的版本、实测时长与试听记录，避免因重复请求增加费用。

术语表的键用有语境的完整词组。reading 采用每字一个带声调数字的拼音，speak 只在朗读轨替换，按最长词组优先。多义词不同读法使用不同短语或在该镜 say 中改写。caption 保留科学记号。例子如下。

```json
{
  "重新计算": {"reading":"chong2 xin1 ji4 suan4"},
  "权重": {"reading":"quan2 zhong4"},
  "10 ms": {"speak":"十毫秒"}
}
```

只在用户已经选定对应服务时应用其专用标记。ttscn 的拼音覆盖和 [PAUSE:x] 依赖 Azure 或 MiniMax 适配器，默认 Edge 会忽略。MiMo 的语气可用单独的 context 参数。未证实支持词典的引擎使用自然改写、局部重录与实听。不要将拼音 JSON 或导演备注直接朗读。语音识别用于候选时间和漏句检查，不能判定“行”读 háng 还是 xíng。对照最终实音回听纠正过的词、呼吸与接缝。

## 记录时间

从 build/timing.blank.json 复制到 E/timing.json，保留 revision。对齐实际旁白轨与视频零点。source 取 manual（实听标注）、aligned（强制对齐后校对）、provider（实音时间戳）。无声片用 visual。每镜至少一条字幕，允许多条连续相同 shot_id。start 和 end 为全片绝对秒，cue_at 为该镜首条记录上的关键动作触发秒，可留空。以下数值只展示格式。

```json
{"revision":"本期编译出的版本值","source":"manual","cues":[
  {"shot_id":"S1","start":0.26,"end":1.53,"text":"杯子挪到右边。","cue_at":0.53},
  {"shot_id":"S1","start":1.72,"end":2.8,"text":"它指得准吗？"}
]}
```

```bash
python3 "$D" sync "$E" "$E/timing.json" --audio "$E/voice.wav"
# 仅在无声模式下使用实际画面总秒数
python3 "$D" sync "$E" "$E/timing.json" --silent-duration 42.1
```

结果为 build/subtitles.srt 和 build/sync.json。每镜口播边界与动作触发时刻分开存。按帧率一次换算绝对边界，镜头可以提前建立或在句后停留。停顿、补录和拼接改动影响后面的时间，重新对齐、渲染并复核。保留末句，禁止用截断或强制加速掩盖误差。
