# 匹克球片段解说生成器

基于多模态大模型，为已剪辑的匹克球比赛片段自动生成双语解说（中文 + 英文），并可合成 TTS 配音嵌回视频。

---

## 工作原理

```
已切好的 clip（mp4）
     │
     ├─── 球追踪数据（pred_results7_v2，可选）
     │         hit_points / bounce_points / crossings
     │
     ▼
视觉语言模型（Qwen-VL / GPT-4o 等）看画面
     │
     ├─── structured_analysis：确认 key_action / 是否得分 / 落点
     ├─── 解说动作句（不含结果）
     │
     ▼
代码层组装最终解说文本
     │
     ├─── 结果句从 scorebook 事件数据确定性生成（winner / score / side-out）
     ├─── 音频卡点由球追踪时间轴驱动（发球段 / 活球段 / 得分段）
     │
     ▼
MiniMax / OpenAI TTS 生成配音，ffmpeg 合入视频
```

---

## 环境要求

- Python 3.10+
- ffmpeg（需在 PATH 中，用于切片与合轨）
- 阿里云 DashScope API Key（必需，用于多模态视频理解）
- MiniMax 或 OpenAI API Key（可选，用于 TTS 语音合成）

---

## 安装

**Windows PowerShell**

```powershell
cd core_package
python -m venv .venv
.\.venv\Scripts\Activate.ps1
$env:PYTHONIOENCODING = 'utf-8'
pip install -r requirements.txt
winget install Gyan.FFmpeg
```

**macOS / Linux**

```bash
cd core_package
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
brew install ffmpeg
```

---

## 配置

```bash
cp core_package/.env.example core_package/.env
```

编辑 `.env`，按需填入以下变量：

| 变量 | 必填 | 说明 |
|------|------|------|
| `DASHSCOPE_API_KEY` | 必需 | 阿里云通义千问，用于多模态视频理解 |
| `DASHSCOPE_MODEL` | 必需 | 推荐 `qwen3-vl-plus`（支持上传视频文件） |
| `MINIMAX_API_KEY` | 可选 | MiniMax TTS，不配则只生成文本，不生成音频 |
| `COMMENTARY_API_KEY` | 可选 | 解说文本 LLM（可与 DashScope 不同，如 Claude / GPT-4o） |
| `COMMENTARY_BASE_URL` | 可选 | 解说文本 LLM 的接入地址 |
| `COMMENTARY_MODEL` | 可选 | 解说文本 LLM 的模型名 |
| `OPENAI_TTS_API_KEY` | 可选 | style3 使用 OpenAI TTS（`gpt-4o-mini-tts`）时需配 |

> `.env` 格式为 `KEY=value`，不要带引号和空格，如 `DASHSCOPE_API_KEY=sk-xxxx`

推荐目录结构如下，脚本会优先按这个相对布局自动找数据：

```text
C:\Users\86135\Desktop\pickleball\
├── README.md
├── core_package\
├── clips_from_txt_times\
└── pred_results7_v2\
```

---

## 当前主入口（推荐）

日常批量生成解说请使用 **`core_package/run_simple_commentary.py`**：从 events JSON（如 `key_events_from_prediction_summary.json`）读取片段与比分事实，为每个 clip 生成解说文本（规则写在脚本内联 prompt），并可选 TTS 与视频合轨。

```bash
cd core_package
source .venv/bin/activate   # Windows: .venv\Scripts\Activate.ps1

python run_simple_commentary.py \
  --events-file ../clips2/key_events_from_prediction_summary.json \
  --clips-dir ../clips2 \
  --lang en \
  --styles style1 \
  --output output
```

旧版 **`run_pickleball_clips.py`**（多模式、与 `sport_loader` 深度耦合）已移至 **`core_package/archive/scripts/`**。需要沿用旧命令或参数时，在 `core_package` 下执行 `python archive/scripts/run_pickleball_clips.py ...`，说明见 [`core_package/archive/README.md`](core_package/archive/README.md)。

---

## 旧版多模式流水线（已归档，可选）

### 模式一：已有切好的 clip 目录

`clips_from_txt_times` 目录里放好 `clip_001_*.mp4` 等视频文件，直接解说：

```bash
# 只生成解说 JSON，不生成音频
python archive/scripts/run_pickleball_clips.py \
  --clips-only \
  --clips-dir ../clips_from_txt_times \
  --job-id my_match \
  --lang zh \
  --no-mux

# 同时生成配音并嵌回视频（需配 MINIMAX_API_KEY）
python archive/scripts/run_pickleball_clips.py \
  --clips-only \
  --clips-dir ../clips_from_txt_times \
  --job-id my_match \
  --lang zh
```

**配合球追踪数据**（可大幅提升解说音频卡点精度）：

将 `pred_results7_v2` 目录放在 `clips_from_txt_times` 的同级目录下，脚本会自动检测并加载。也可手动指定：

```bash
python archive/scripts/run_pickleball_clips.py \
  --clips-only \
  --clips-dir ../clips_from_txt_times \
  --ball-analysis-root ../pred_results7_v2 \
  --job-id my_match \
  --lang zh \
  --no-mux
```

球追踪数据提供击球点、弹跳点、过网时刻，解说音频会卡在真实的发球、活球和判分时刻，而不是均匀铺满整段。

---

### 模式二：全场视频 + 时间区间 JSON（先切片再解说）

```bash
# segments.json 格式：[[10.5, 22.0], [30.0, 45.5], ...]
# 或：[{"start": 10.5, "end": 22.0}, ...]
python archive/scripts/run_pickleball_clips.py \
  --source-video ./video/match.mp4 \
  --segments-json ./segments.json \
  --job-id my_match \
  --lang zh \
  --no-mux
```

切出的 clip 会写到 `output/my_match/_sliced_clips/`，解说 JSON 在 `output/my_match/`。

---

### 模式三：全场视频 + key_events 日志（事件驱动）

```bash
python run_events_pipeline.py \
  --video ./video/match.mp4 \
  --events ./timeline/match.log \
  --sport pickleball \
  --lang zh \
  --output ./output/my_match
```

key_events 日志提供结构化的比分状态（server / score / state_after），解说中的「谁得分、比分变化、换发球权」等事实将从日志中确定性读取，**不靠模型猜测**。

---

## 常用参数

| 参数 | 说明 | 示例 |
|------|------|------|
| `--lang` | 输出语言 | `zh` / `en` / `both` |
| `--styles` | 解说风格（可多选） | `style1 style2` |
| `--batch-mode` | 处理精度 | `balanced`（默认）/ `fast` / `accurate` |
| `--clip-idx` | 只处理指定编号的 clip | `--clip-idx 1 3 5` |
| `--clip-range` | 只处理编号区间（含头含尾） | `--clip-range 5 12` |
| `--no-mux` | 只生成解说 JSON，跳过音频 | — |
| `--facts-only` | 只做视觉分析，跳过解说生成 | — |
| `--reuse-facts` | 复用已有 facts.json，跳过视觉分析 | `--reuse-facts output/job/facts/facts.json` |
| `--update-json` | 增量写回，新结果合并入已有 commentary.json | — |
| `--no-facts-db` | 跳过结构化视觉分析（速度最快，质量最低） | — |

---

## 解说风格

`config.py` 中预置三种风格。当前主流程在 **`run_simple_commentary.py`** 的内联 prompt 与 `COMMENTARY_STYLES` 中体现；旧版完整风格块仍见 **`archive/prompts/pickleball.py`**（经 `prompts/pickleball.py` 薄封装供 `core_generator` 加载）。

| 风格 | 说明 | TTS |
|------|------|-----|
| `style1` 激情四射 | 高能口播，节奏爆，收尾有劲 | MiniMax |
| `style2` 沉稳冷静 | 克制专业，重点突出 | MiniMax |
| `style3` 资深专业 | 术语丰富，播音腔 | MiniMax |

指定多风格时同时输出，每种风格各生成一套音频和视频：

```bash
python archive/scripts/run_pickleball_clips.py --clips-only --clips-dir ../clips_from_txt_times \
  --styles style1 style2 --lang zh
```

---

## 输出结构

```
output/
└── {job_id}/
    ├── {job_id}_commentary.json      # 所有 clip 的解说词 + 调试信息
    ├── timings.json                  # 每条 clip 的处理耗时
    ├── facts/
    │   ├── facts.json                # 视觉分析事实缓存（可用 --reuse-facts 复用）
    │   └── facts_debug.json          # 详细调试信息（ball_timing / sub_events 等）
    ├── audio/
    │   └── {style_id}/{lang}/        # 各风格各语言的 mp3 文件
    └── videos/
        └── {clip}_{style}_{lang}.mp4 # 带配音的成片
```

`commentary.json` 每条记录的核心字段：

```json
{
  "clip_path": "...",
  "clip_event_type": "score",
  "commentary": {
    "zh": "Haworth发球，Staksrud回压得很深，Haworth拿下这分，比分来到8比6。",
    "en": "Haworth opens the serve, Staksrud drives it deep, and Haworth takes the point — 8-6."
  },
  "commentaries": {
    "style1": { "zh": "...", "en": "..." },
    "style2": { "zh": "...", "en": "..." }
  },
  "facts_first_mode": true,
  "timing_source": "pred_results7_v2"
}
```

---

## 自定义解说风格

**主流程**：编辑 `core_package/run_simple_commentary.py` 中的 `_PROMPT_EN` / `_PROMPT_ZH` / `_PROMPT_VI` 及风格相关字符串。

**旧版流水线 / `core_generator` 动态拼装**：编辑 `core_package/archive/prompts/pickleball.py`（仓库内路径；`prompts/pickleball.py` 仅转发）。

**调整解说员人设**

```python
COMMENTATOR_ROLE = """你是一名熟悉匹克球的短视频现场解说员...
# 修改这里来改变整体语气和风格约束
```

**调整各风格的补充指令**

```python
COMMENTATOR_STYLES = [
    {
        "id": "style1",
        "label": "激情四射",
        "role": COMMENTATOR_ROLE + "\n\n风格补充：..."  # 在这里加/改
    },
    ...
]
```

**调整解说字数上限**

编辑 `config.py` 中的 `DURATION_RULES`：

```python
DURATION_RULES = [
    ((0, 8),    {"zh_max": 25,  "en_max": 18}),   # clip < 8s
    ((8, 15),   {"zh_max": 45,  "en_max": 35}),   # 8–15s
    ((15, 25),  {"zh_max": 60,  "en_max": 45}),   # 15–25s
    ...
]
```

---

## 重新生成指定 clip 的配音

基于已有解说 JSON 和 timeline 日志，用自定义风格重新生成一条 clip 的语音：

```bash
python new_voice.py \
  --timeline ./timeline/match.log \
  --commentary ./output/my_match/my_match_commentary.json \
  --clips ./output/my_match/clips \
  --video-clips clip_03_score_120.50-131.20.mp4 \
  --user-requirements "我要更搞笑、更有梗的解说" \
  --output ./output/my_match_custom \
  --save-json
```

---

## 文件结构

```
core_package/
├── run_simple_commentary.py  # 主入口（推荐）：events JSON + clips → 解说 / TTS
├── run_events_pipeline.py    # 事件驱动：全场视频 + log → 切片 + 解说
├── new_voice.py              # 基于已有解说重新生成自定义风格语音
├── config.py                 # API 配置、解说风格、字数规则、TTS 音色
├── requirements.txt
├── .env.example
├── clips/                    # 默认 clip 存放目录
├── timeline/                 # 可选：key_events .log 文件
├── output/                   # 运行输出
├── archive/                  # 旧版脚本与完整 pickleball prompt，见 archive/README.md
│   ├── scripts/run_pickleball_clips.py
│   └── prompts/pickleball.py
├── pipeline/
│   ├── core_generator.py     # 多模态调用、TTS 生成、视频合轨
│   ├── clip.py               # 切片工具、ball tracking 数据加载与标准化
│   ├── pickleball_rules.py   # 比赛规则上下文、outcome guard
│   ├── prompt_templates.py   # prompt 构建与格式化
│   └── sport_loader.py       # 运动配置加载
└── prompts/
    └── pickleball.py         # 薄封装，转发 archive/prompts/pickleball.py
```

---

## 常见问题

**Q: 音频比视频长，导致合轨失败**

调低 `config.py` 中对应时长段的 `zh_max` / `en_max`，或在 `.env` 中调整 TTS 语速（`speed`）。

**Q: 解说把「谁得分」说错了**

优先提供 key_events 日志（模式三），scorebook 的 `state_after` 会直接告诉系统得分方和比分，不再依赖模型从视频猜测。

**Q: 解说内容太平、没有现场感**

在 `run_simple_commentary.py` 的风格补充字符串或 `config.COMMENTARY_STYLES` 中加强指令，或改用 `style3`（OpenAI TTS 的 ballad 声音有更好的情绪起伏）。

**Q: 只想重跑某几条 clip，不想全部重跑**

```bash
python archive/scripts/run_pickleball_clips.py --clips-only --clips-dir ../clips_from_txt_times \
  --clip-idx 3 7 12 --update-json --no-mux
```

`--update-json` 会把新结果合并写回已有的 `commentary.json`，不会覆盖其他条目。

**Q: 想跳过视觉分析（已有 facts.json）直接重新生成解说文本**

```bash
python archive/scripts/run_pickleball_clips.py --clips-only --clips-dir ../clips_from_txt_times \
  --reuse-facts ./output/my_match/facts/facts.json --no-mux
```
