# 材料包格式

应用支持四类本地材料包：听力、阅读、写作、翻译。每份包是一个 UTF-8 JSON 文件；听力包还需要同目录下的一个音频文件。导入后 JSON、音频会复制到应用数据目录的 `content/<id>/`，**不是**只保存原路径。

内置示范位于 [`cet_sprint/resources/demo/`](../cet_sprint/resources/demo/)，可直接打开对照。

## 通用规则

- 顶层必须是 JSON 对象；文件不超过 4 MB，音频不超过 128 MB。
- `level` 只能是 `CET4` 或 `CET6`。
- `title` 必填，最长 160 字符。
- `id` 可省略；省略时由类型、标题、等级生成稳定 ID。手写时只能使用字母、数字、`.`、`_`、`-`，长度 2–80。
- `kind` 为 `original` 或 `imported`；用户导入的原创内容可写 `original`，否则写 `imported`。
- `source`、`license`、`revision` 可选，用于标注来源、授权与版本。
- 同一 `id` 重复导入会更新材料记录，但不会删除已有练习历史。

## 题目对象

听力与阅读共用题目结构：

```json
{
  "id": "q1",
  "prompt": "What is the speaker's main purpose?",
  "choices": ["选项 A", "选项 B", "选项 C", "选项 D"],
  "correct": 1,
  "explanation": "解析文字，可选",
  "evidence": [],
  "hints": []
}
```

- `choices` 为 2–5 项，不能重复。
- `correct` 是从 0 开始的选项索引；上例 `1` 表示第二项。
- 每题 `id` 在材料内唯一；省略时会生成 `q1`、`q2`……
- `explanation` 最长 3000 字符。

## 听力

```json
{
  "schema": 2,
  "id": "listening-sample",
  "level": "CET6",
  "title": "Sample Talk",
  "audio": "sample.wav",
  "duration_ms": 60000,
  "segments": [
    {"start_ms": 0, "end_ms": 6000, "text": "First sentence."},
    {"start_ms": 6000, "end_ms": 12000, "text": "Second sentence."}
  ],
  "questions": [
    {
      "id": "q1",
      "prompt": "Why does the speaker mention trees?",
      "choices": ["A", "B", "C", "D"],
      "correct": 1,
      "explanation": "…",
      "hints": [
        {"kind": "keyword", "cue": "why do cities need more trees", "text": "why cities need more trees", "choice": 1, "start_ms": 0, "end_ms": 6912},
        {"kind": "synonym", "cue": "the talk's central question", "text": "why cities need more trees", "choice": 1, "start_ms": 0, "end_ms": 6912}
      ],
      "evidence": [{"start_ms": 0, "end_ms": 6912, "quote": "Why do cities need more trees?"}]
    }
  ]
}
```

- `audio` 必须是**同目录**下的单个文件名，扩展名支持 `.wav`、`.mp3`、`.m4a`、`.ogg`、`.flac`、`.opus`。不能写路径或 URL。
- `segments` 提供逐句时间轴，用于交卷后的原文回听与证据定位；可省略，省略时用 `transcript` 作为纯文本原文。
- `duration_ms` 建议填真实音频时长；不填时由播放器读取，但校验会更宽松。
- `hints.kind` 为 `keyword`（音频原词）或 `synonym`（同义转述）。
- `hints.text` 是**要标注的选项原文片段**，必须能在对应选项中找到；`hints.cue` 是给用户看的提示语，可省略。
- `hints.start_ms` / `end_ms` 控制提示出现的时间窗；两个都省略表示该题全程显示提示。
- `evidence` 用于交卷后高亮原文片段；`quote` 可选。

兼容字段：`schema: 1` 的旧听力包仍可导入；新包建议一律使用 `schema: 2` 和逐句时间轴。

## 阅读

```json
{
  "schema": 2,
  "id": "reading-sample",
  "level": "CET4",
  "title": "Sample Passage",
  "passage": {
    "paragraphs": [
      {"id": "p1", "text": "First paragraph."},
      {"id": "p2", "text": "Second paragraph."}
    ]
  },
  "questions": [
    {
      "id": "q1",
      "prompt": "What is the main idea?",
      "choices": ["A", "B", "C", "D"],
      "correct": 1,
      "explanation": "…",
      "evidence": [{"paragraph": "p1", "quote": "First paragraph."}]
    }
  ]
}
```

- `passage` 也可以直接写字符串，用空行分段；此时段落 ID 自动为 `p1`、`p2`……
- 使用对象形式时，段落 `id` 只能包含字母、数字、`_`、`-`，且不能重复。
- 每题的 `evidence[].paragraph` 必须是存在的段落 ID；`quote` 用于在段内高亮，若找不到会退化为整段高亮。
- 阅读题干与选项建议使用英文；解析可用中文。

## 写作

```json
{
  "id": "writing-sample",
  "level": "CET6",
  "title": "Learning from Failure",
  "prompt": "Write an essay on …",
  "starter_sentence": "Curiosity is a lifelong habit.",
  "minutes": 30,
  "min_words": 150,
  "outline": ["开头：…", "主体：…", "结尾：…"],
  "rubric": ["任务完成", "组织连贯", "语言准确"],
  "sample": "Reference essay …"
}
```

- `starter_sentence` 可选，字符串，最长 600 字符；未配置或留空时与旧版行为完全一致（不从自由 `prompt` 文本自动推断）。
- 配置 `starter_sentence` 后，写作页会独立展示给定开头句与词数规则，且不自动插入或删改编辑器原文；用户可直接续写，也可从完整给定句起笔。若正文开头与给定句完全匹配（保持大小写与标点一致、允许首尾及内部空白差异、后接空白或结尾），统计词数时仅自动扣减一次；未写完、拼接为更长词、中后段出现或无空白紧黏均不扣减，草稿与提交记录始终保留用户原始输入。
- `minutes` 为 5–90；`min_words` 为 30–500。
- `outline` 最多 12 项；`rubric` 为 1–8 项；`sample` 最长 6000 字符。
- 严格模式会隐藏 `outline` 与 `sample`，保留 `starter_sentence` 展示与一致计数。

## 翻译

```json
{
  "id": "translation-sample",
  "level": "CET4",
  "title": "Sample Translation",
  "source_text": "中文原文……",
  "reference": "Reference translation …",
  "points": ["信息点 1：……", "信息点 2：……"],
  "minutes": 30
}
```

- `source_text` 必填，最长 3000 字符；`reference` 必填，最长 4000 字符。
- `points` 最多 20 项，每项最长 200 字符；建议写成可自查的具体信息点。

## 导入步骤

1. 打开“资料”页；
2. 选择对应类型（听力 / 阅读 / 写作 / 翻译）的导入按钮；
3. 选择 JSON 文件；听力包自动读取同目录音频；
4. 校验失败会提示具体字段，修正后重新导入；
5. 成功后在材料清单中出现，可立即开始练习。

## 版权提醒

应用不内置真题。导入考试真题、教材文章、新闻或他人音频前，请确认你拥有相应使用权。内置示范文本、题目与两段 TTS 音频均为原创演示，可自由用于学习，但不代表官方考试材料。
