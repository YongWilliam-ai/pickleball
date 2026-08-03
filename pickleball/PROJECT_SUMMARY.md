# Pickleball Project Summary

## 1. 项目目标

这个项目用于对匹克球比赛视频片段自动生成解说文本（`zh` / `en` / `both`），并可选进行 TTS 配音后合成回视频。

核心能力：
- 多模态分析 clip 画面内容
- 结合事件/比分数据做“确定性”结果描述（降低模型瞎猜）
- 支持不同解说风格（`style1` / `style2` / `style3`）
- 可按片段批量处理、增量更新、复用已有分析结果

---

## 2. 目录与关键文件

- `core_package/`
  - **`run_simple_commentary.py`：主入口（推荐）**，events JSON + clips 目录 → 解说 / TTS
  - `run_events_pipeline.py`：全场视频 + 事件日志，一条龙切片并解说
  - `new_voice.py`：基于已有解说重做语音
  - `config.py`：模型、TTS、字数规则配置
  - `archive/`：旧版 `run_pickleball_clips.py` 与完整 `pickleball` prompt，见 `archive/README.md`
  - `prompts/pickleball.py`：薄封装，转发 `archive/prompts/pickleball.py`（供 `sport_loader`）
  - `output/`：运行输出
- `clips_from_txt_times/`：已有切片输入目录（`clip_*.mp4`）
- `pred_results7_v2/`：球轨迹/卡点数据（旧流水线可选）

---

## 3. 运行方式（推荐）

在 `core_package/` 下激活虚拟环境后，使用 **`run_simple_commentary.py`**（详见仓库根目录 `README.md`）。

### 环境准备（macOS）

```bash
cd core_package
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
brew install ffmpeg
cp .env.example .env
```

然后编辑 `.env`，至少填好：
- `DASHSCOPE_API_KEY`
- `DASHSCOPE_MODEL`（推荐 `qwen3-vl-plus`）

可选（需要配音时）：
- `MINIMAX_API_KEY`
- 或 `OPENAI_TTS_API_KEY`

---

## 4. 示例：女单片段批量解说

> CLI 无单独 `--gender` 参数；内容由片段与 events JSON 体现。

### 4.1 先小范围试跑（建议）

```bash
cd core_package
source .venv/bin/activate

python run_simple_commentary.py \
  --events-file ../clips2/key_events_from_prediction_summary.json \
  --clips-dir ../clips2 \
  --job-id womens_singles_test \
  --lang en \
  --styles style1 \
  --clip-range 0 5 \
  --no-tts
```

### 4.2 全量出解说（仅文本）

```bash
python run_simple_commentary.py \
  --events-file ../clips/key_events_with_highlight_score.json \
  --clips-dir ../clips \
  --job-id womens_singles_full \
  --lang both \
  --styles style1 style3 \
  --no-tts
```

### 4.3 文本确认后生成配音视频

```bash
python run_simple_commentary.py \
  --events-file ../clips_from_txt_times/key_events_from_prediction_summary.json \
  --clips-dir ../clips_from_txt_times \
  --job-id womens_singles_full \
  --lang zh \
  --styles style1
```

### 4.4 旧版 `run_pickleball_clips`（可选）

已归档到 `core_package/archive/scripts/`。用法见 `core_package/archive/README.md`。

---

## 5. 输出结果在哪

默认输出：`core_package/output/{job_id}/`

`run_simple_commentary` 重点看：
- `{job_id}_with_commentary.json`（或类似命名）：events 内嵌 `commentary` 字段
- `audio/{style}/{lang}/`、`videos/`：TTS 与成片（未加 `--no-tts` 时）

旧版流水线另含 `facts/facts.json`、`{job_id}_commentary.json` 等，见归档脚本说明。

---

## 6. 常用排错建议

- 配音失败：先加 `--no-mux` 验证文本链路是否正常
- 解说字数超时：调整 `config.py` 的 `DURATION_RULES`
- 事实不准：优先补齐 `--events-file`，并使用球轨迹目录
- 重跑少量片段：使用 `--clip-idx` 或 `--clip-range` + `--update-json`

