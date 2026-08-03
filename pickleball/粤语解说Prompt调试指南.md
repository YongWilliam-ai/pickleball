# 匹克球粤语解说 Prompt 调试指南（实习生版）

这份文档讲清楚怎样使用 `pickleball` 当前推荐的主流程，把中文解说调成粤语，从安装环境、配置模型、修改 Prompt、低成本测试，到最后生成配音视频。

## 先记住这 6 件事

1. 所有命令建议在 `pickleball/core_package` 目录执行。
2. 当前推荐入口是 `run_simple_commentary.py`。
3. 当前主流程真正生效的中文 Prompt 是同一文件里的 `_PROMPT_ZH`，风格补充是 `_STYLE_ZH`。
4. `prompts/pickleball.py` 是旧流水线的薄封装；修改它不会改变 `run_simple_commentary.py` 的结果。
5. 粤语继续使用 `--lang zh` 和 JSON 中的 `zh`/`text_zh` 字段，不要先新增 `yue` 语言。
6. 先加 `--no-tts` 调文字；文字确认后用 `--rerun-tts` 直接复用已生成文本，不必再次调用 LLM。

## 一、当前主流程实际做了什么

```text
events JSON + clips 目录
  → 读取球员、发球方、事件类型、得分方、比分、key_events
  → run_simple_commentary.py 组装 _PROMPT_ZH + _STYLE_ZH
  → 纯文本 LLM 生成粤语解说
  → 写入 *_with_commentary.json
  → 可选：按 style 选择 TTS 音色
  → 可选：ffmpeg 把音频合回对应 clip
```

非常重要：当前 `run_simple_commentary.py` 调用的是 `_call_text_llm(prompt)`，没有把视频或抽帧传给模型。也就是说：

- 模型能确定的事实主要来自 events JSON。
- `key_events` 里只有 `drive`、`volley`、`lob` 等信息时，模型并不能真的“看见”具体落点和每一拍。
- Prompt 能改善语言风格和组织方式，但不能凭空提高画面事实准确度。
- 如果某个动作一直说错，应先检查或补充 events JSON 的 `key_events`，不要无限堆 Prompt。

## 二、第一次安装环境

推荐 Python 3.11。

当前这份项目目录里已经有一个 `.venv`，但它的 Python 链接指向另一台机器上已不存在的绝对路径，不能直接使用。请在自己机器上重建。

### macOS

```bash
cd "/片段解说生成/pickleball/core_package"

# 如果没有 python3.11
brew install python@3.11

# --clear 只重建这个虚拟环境目录，不会删除项目代码和数据
python3.11 -m venv --clear .venv
source .venv/bin/activate

python -m pip install --upgrade pip
python -m pip install -r requirements.txt

brew install ffmpeg
```

### Windows PowerShell

```powershell
cd pickleball\core_package
py -3.11 -m venv --clear .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
winget install Gyan.FFmpeg
```

### 检查是否装好

```bash
python --version
ffmpeg -version
ffprobe -version
python run_simple_commentary.py --help
```

帮助信息里应该能看到 `--events-file`、`--clips-dir`、`--event-ids`、`--no-tts` 和 `--rerun-tts`。

## 三、配置文本模型和 TTS

先创建本机 `.env`：

```bash
test -f .env || cp .env.example .env
```

### 方案 A：用 DashScope 生成文字

```dotenv
DASHSCOPE_API_KEY=这里填自己的Key
DASHSCOPE_BASE_URL=https://dashscope.aliyuncs.com/compatible-mode/v1
DASHSCOPE_MODEL=qwen3-vl-plus
DASHSCOPE_TEXT_MODEL=qwen-plus
```

虽然这里可以配置 VL 模型，但当前推荐脚本只发纯文本 Prompt，不会把 clip 发给它。

### 方案 B：用其他 OpenAI 兼容文本模型

当前 `run_simple_commentary.py` 使用的是 `NEW_API_COMMENTARY_*` 这一组配置：

```dotenv
NEW_API_COMMENTARY_KEY=这里填自己的Key
NEW_API_COMMENTARY_BASE_URL=https://你的接口地址/v1
NEW_API_COMMENTARY_MODEL=你的文本模型名
```

只填写 `COMMENTARY_API_KEY` 并不足以保证当前主入口会选中该 Key。为了避免配置看似正确、实际走了别的模型，主入口请优先明确填写上面的 `NEW_API_COMMENTARY_*` 三项。

### 需要 TTS 时再配置

```dotenv
MINIMAX_API_KEY=这里填自己的Key
VOICE_STYLE1_ZH=供应商提供的粤语音色ID
```

注意：

- `style1`、`style2`、`style3` 的中文音色定义在 `config.py` 的 `COMMENTARY_STYLES`。
- `VOICE_STYLE1_ZH`、`VOICE_STYLE2_ZH`、`VOICE_STYLE3_ZH` 可以在 `.env` 覆盖对应音色。
- 当前 `style2`、`style3` 的默认中文音色名称偏普通话。做粤语时必须换成供应商明确支持粤语的音色，不要只看名字猜。
- `.env` 不能提交到 Git，也不能把完整 Key 放进截图和日志。

## 四、认识输入文件

项目里可以直接用这组现成样例：

```text
pickleball/clips2/
  key_events_from_prediction_summary.json
  clip_000_0.03-13.90.mp4
  clip_001_24.00-34.73.mp4
  ...
```

events JSON 顶层需要有 `events` 数组。每条事件至少依赖：

```text
event_id
event
event_start_timestamp
event_end_timestamp
state_after.players
state_after.current_game_points
state_after.server_side
meta.point_winner（得分事件时）
key_events
```

脚本通过时间戳匹配 clip 文件：优先要求开始和结束时间误差都小于约 0.5 秒；找不到时才做有限的宽松匹配。

## 五、先跑未修改的中文基线

```bash
cd "/片段解说生成/pickleball/core_package"
source .venv/bin/activate

python run_simple_commentary.py \
  --events-file ../clips2/key_events_from_prediction_summary.json \
  --clips-dir ../clips2 \
  --job-id cantonese_baseline \
  --lang zh \
  --styles style1 \
  --event-ids 0 1 5 \
  --no-tts
```

这三条包含 `side_out`、普通得分和较短片段，适合做固定回归样本。

输出文件：

```text
core_package/output/cantonese_baseline/
  cantonese_baseline_with_commentary.json
```

单风格输出重点看每条 event 中的：

```json
{
  "commentary": {
    "clip_file": "...",
    "duration": 10.73,
    "text_zh": "生成的中文解说"
  }
}
```

如果一次指定多个 style，字段会变成 `text_style1_zh`、`text_style2_zh` 等。

`--no-tts` 只跳过语音和合轨，仍会调用文本 LLM 并产生费用。

## 六、修改前备份并找到生效位置

```bash
cp run_simple_commentary.py run_simple_commentary.py.bak
```

快速定位：

```bash
rg -n "_PROMPT_ZH|_STYLE_ZH|_commentary_limits" run_simple_commentary.py
```

第一次只需要关注：

- `_PROMPT_ZH`：全局角色、事实使用、句子顺序、长度和输出格式。
- `_STYLE_ZH`：`style1`/`style2`/`style3` 的语气差异。
- `_commentary_limits`：文字过长或 TTS 超时时才调，不要一开始动。

## 七、把 `_PROMPT_ZH` 改成粤语

保留 `{style_note}`、`{p1}`、`{p2}`、`{duration}`、`{event_label}`、`{facts_block}`、`{target_words}`、`{max_words}` 这些占位符。删掉或拼错任何一个，都可能在运行时触发格式化错误。

建议把 `_PROMPT_ZH` 的开头和规则改成下面这种写法。默认是“香港粤语口语 + 繁体字”。

```python
_PROMPT_ZH = """\
你係一名現場匹克球短視頻粵語解說員，唔係賽後復盤員，亦唔係技術教學講師。
只可以根據下方已確認事實同 key events 去講，唔可以亂作比分、人名、戰術意圖或者心理狀態。
解說要似香港體育短視頻口播：短句、順口、有畫面感，唔好寫成書面普通話。
{style_note}

【片段事實】
球員：{p1} vs {p2}
時長：約 {duration}s
事件：{event_label}
{facts_block}
【規則】
- 開頭用一句短句交代發球方，每條要換講法，例如「Waters 開波。」「Fahey 準備發球。」「Waters 底線開出。」開頭唔可以先講邊個贏呢分。
- 之後先講 key events 提供到嘅動作，最後先自然帶出得分、side-out 或比分。
- 冇足夠資料就講得保守啲，唔好作落點、拍數、球速、站位或者球員意圖。
- 球員只用姓氏；已知姓名時唔好用顏色或者方位代稱。
- 使用自然粵語，例如「呢球」「佢」「入咗」「搶到主動」「比數去到」；但唔好每句硬塞語氣詞。
- 匹克球術語要前後一致；kitchen 可以統一寫「廚房線」，side-out 可以保留英文再用粵語解釋。
- 目標約 {target_words} 字，上限 {max_words} 字，開場句計入總字數。
- 輸出鍵仍然叫 zh，唔可以新增 yue 或 cantonese。

嚴格只輸出 JSON，唔加 markdown，唔加額外說明：
{{"zh": "<粵語解說>"}}"""
```

为什么建议同时改掉原来的“第一句 3～7 字”：球员姓氏通常是英文，按“汉字数量”限制会很模糊，而且原有示例本身经常超过 7 个字符。粤语版改成“短句”更稳定。

不要把 `{facts_block}` 中的事实标签全部翻成粤语作为第一步。它们是给模型看的内部事实，不是最后输出；先用最终输出硬规则控制粤语即可。

## 八、修改 `_STYLE_ZH`

只修改你实际测试的 style。第一次建议只跑 `style1`：

```python
_STYLE_ZH = {
    "style1": "風格：高能粵語口播。先交代發球，再跟住動作推高節奏，關鍵一拍先爆一下；一條最多一個情緒高點。",
    "style2": "風格：沉穩粵語旁述。每句只加一個清楚事實，語氣克制，唔亂加情緒。",
    "style3": "風格：資深專業粵語解說。資料足夠先用匹克球術語，唔好講成教學片。",
}
```

`config.py` 中 `COMMENTARY_STYLES[style_id]["label"]` 主要用于终端显示和选音色；真正注入当前主 Prompt 的风格文字在这里的 `_STYLE_ZH`。

## 九、每轮怎样测试 Prompt

### 1. 先查语法

```bash
python -m py_compile run_simple_commentary.py
```

### 2. 固定同一组事件跑 v1

```bash
python run_simple_commentary.py \
  --events-file ../clips2/key_events_from_prediction_summary.json \
  --clips-dir ../clips2 \
  --job-id cantonese_prompt_v1 \
  --lang zh \
  --styles style1 \
  --event-ids 0 1 5 \
  --no-tts
```

下一轮只改一个问题，并改 `job-id`：

```text
cantonese_prompt_v1
cantonese_prompt_v2
cantonese_prompt_v3
```

不要一直复用同一个 `job-id` 做互相矛盾的实验。脚本发现旧输出 JSON 时，会以旧文件为基底并保留未重跑事件，容易把不同版本混在一起。

### 3. 必要时测试三种风格

```bash
python run_simple_commentary.py \
  --events-file ../clips2/key_events_from_prediction_summary.json \
  --clips-dir ../clips2 \
  --job-id cantonese_styles_v1 \
  --lang zh \
  --styles style1 style2 style3 \
  --event-ids 0 1 5 \
  --no-tts
```

三种风格会产生三次 LLM 调用/事件。先把 style1 调通，再做这个对比，避免浪费费用。

## 十、怎样评价一版粤语 Prompt

| 检查项 | 合格标准 |
|---|---|
| 事实 | 发球方、得分方、side-out、比分没有说错 |
| 信息边界 | 没有编造 events JSON 未提供的落点、拍数、站位或心理活动 |
| 顺序 | 先交代发球，再动作，最后结果；开头不剧透 |
| 粤语自然度 | 是自然口播，不是普通话逐字换字，也不是滥用语气词 |
| 术语 | 发球、接发、第三拍、厨房线、截击等词表统一 |
| 长度 | 文本能在 clip 内自然读完，结尾不被切断 |
| 格式 | `text_zh` 有内容，没有 markdown 或解释文字 |

建议让懂粤语的同事盲听/盲读，不要只看有没有“咗、喇、嘅”。自然粤语不等于语气词越多越好。

## 十一、文字确认后生成 TTS，不再调 LLM

先确认 `.env` 中已有：

```dotenv
MINIMAX_API_KEY=自己的Key
VOICE_STYLE1_ZH=明确支持粤语的音色ID
```

然后直接使用上一轮 JSON 的文字：

```bash
python run_simple_commentary.py \
  --clips-dir ../clips2 \
  --job-id cantonese_prompt_v1 \
  --lang zh \
  --styles style1 \
  --event-ids 0 1 5 \
  --rerun-tts \
  --rerun-tts-json output/cantonese_prompt_v1/cantonese_prompt_v1_with_commentary.json
```

这条命令不会重新生成解说文字，只读取已有 `text_zh`，生成：

```text
output/cantonese_prompt_v1/
  audio/style1/zh/*.mp3
  videos/*_style1_zh.mp4
```

试听时检查：

- 音色是否真的按粤语发音，而不是普通话音色硬读粤语字。
- 英文姓氏和数字比分是否自然。
- 音频有没有超过视频时长。
- 句间停顿是否太长，高潮是否来得太早。
- 语速只做小步调整，每次改约 `0.05`～`0.1`。

## 十二、文字或音频太长怎么调

当前主入口有自己的一套保守预算，在 `run_simple_commentary.py` 顶部：

```python
_FILL_RATIO = 0.78
_ZH_CPS = 5.2
```

并通过 `_commentary_limits()` 算出 `{target_words}` 和 `{max_words}`。

调整顺序：

1. 先在 `_PROMPT_ZH` 中要求更短、更少铺垫。
2. 再小幅降低 `_FILL_RATIO`，例如 `0.78 → 0.72`。
3. 粤语实际语速和普通话不同，`_ZH_CPS` 必须用试听结果校准，不要一次大改。
4. 最后再微调 `config.py` 中对应音色的 `speed`。

一次只改一个参数，否则无法判断是哪项起作用。

## 十三、小批量和全量运行

小批量 10 条，仅文字：

```bash
python run_simple_commentary.py \
  --events-file ../clips2/key_events_from_prediction_summary.json \
  --clips-dir ../clips2 \
  --job-id cantonese_batch_v1 \
  --lang zh \
  --styles style1 \
  --clip-range 0 10 \
  --no-tts
```

注意：`--clip-range 0 10` 使用 Python 切片语义，是 0-based、左闭右开，即处理 `events[0]` 到 `events[9]`。

全量文字：

```bash
python run_simple_commentary.py \
  --events-file ../clips2/key_events_from_prediction_summary.json \
  --clips-dir ../clips2 \
  --job-id cantonese_final \
  --lang zh \
  --styles style1 \
  --no-tts
```

全量文字确认后，再用 `--rerun-tts` 为同一个 job 生成音频和视频。

## 十四、常见问题

### 命令默认生成英文

当前默认 `--lang en`。做粤语必须显式写：

```bash
--lang zh
```

### 改了 `prompts/pickleball.py`，结果没变化

当前主入口不从这里读取 Prompt。请修改 `run_simple_commentary.py` 的 `_PROMPT_ZH` 和 `_STYLE_ZH`。

只有运行归档脚本 `archive/scripts/run_pickleball_clips.py` 时，旧 Prompt `archive/prompts/pickleball.py` 才是重点。不要把新旧两条流水线混在一次调试里。

### 输出仍像普通话

- 把 `_PROMPT_ZH` 里的普通话成品示例全部换掉。
- 在 JSON 输出格式前再次强调“`zh` 只写自然粤语”。
- 提供 3～5 个自然正例即可，不要堆大量语气词。
- 检查 `_STYLE_ZH` 是否仍然用普通话描述并与主规则冲突。

### 动作细节经常编错

这是当前纯文本主流程的边界。检查 events JSON 的 `key_events`；如果只有很粗的动作标签，Prompt 应明确要求保守表达。需要真正看画面的事实抽取时，应评估旧视觉流水线或先增强上游事件数据，而不是继续加语言规则。

### 显示 `clip 未找到`

检查：

- `--clips-dir` 是否指向包含 mp4 的目录。
- event 的 `event_start_timestamp` / `event_end_timestamp` 是否与文件名时间一致。
- 文件名是否保持类似 `clip_001_24.00-34.73.mp4` 的格式。

### 配了 `COMMENTARY_API_KEY`，却仍走 DashScope 或没有走预期模型

当前主入口用隔离配置，优先看 `NEW_API_COMMENTARY_KEY`。请完整配置 `NEW_API_COMMENTARY_KEY`、`NEW_API_COMMENTARY_BASE_URL`、`NEW_API_COMMENTARY_MODEL`。

### 文字是粤语，声音仍像普通话

Prompt 已经完成它的工作，问题在 TTS。换成明确支持粤语的 `VOICE_STYLE1_ZH`，并让母语者试听。不要试图靠增加“请用粤语发音”的文字规则修复普通话音色。

### 同一事件的多风格字段找不到

- 单风格：`text_zh`
- 多风格：`text_style1_zh`、`text_style2_zh`、`text_style3_zh`

`--rerun-tts` 时传入的 `--styles` 必须和当时生成文字时一致。

## 十五、交付前最后检查

- 使用的是 `run_simple_commentary.py`，没有误改归档 Prompt。
- 固定样本至少覆盖 side-out、得分和短片段。
- 粤语由懂粤语的人审核过。
- 没有编造 events JSON 未提供的细节。
- `zh` 字段和 CLI 协议没有被随意改名。
- 选用了明确支持粤语的 TTS 音色。
- 文字先全量审核，再用 `--rerun-tts` 生成音频，避免浪费调用费用。
- `.env`、API Key、真实密钥没有进入提交、文档、截图或日志。
