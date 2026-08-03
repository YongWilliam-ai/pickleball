# Pickleball Cantonese Commentary — ChatGPT Handoff

## What William asked for

Take over the local Pickleball Cantonese-commentary task. The goal is a boss-ready result: first make the existing commentary pipeline work locally, then tune Cantonese text using fixed samples, and only later enable TTS/video after explicit cost approval.

Do not ask William to reveal API keys. Do not send secrets, make paid calls, or enable TTS until the gates below are satisfied.

## Source materials and intended scope

- Project package: `C:\Users\user\Desktop\pickleball\pickleball`
- Meeting minutes: `C:\Users\user\Desktop\pickleball\Meeting minutes_William_pickle ball.txt`
- Prompt guide: `C:\Users\user\Desktop\pickleball\粤语解说Prompt调试指南.md`
- The meeting assigns William the Pickleball lane. The first milestone is Cantonese commentary text, not dashboard/video analysis.
- The active entrypoint is `pickleball\core_package\run_simple_commentary.py`.
- The active Chinese prompt is `_PROMPT_ZH`; styles are `_STYLE_ZH` in the same file. `prompts\pickleball.py` is not the active path.
- The recommended first sample is events `0`, `1`, and `5`, with `--no-tts`.

## Completed local setup (2026-07-20)

The extracted package is **not a Git repository**. There is no `.git` baseline for a commit-based review.

Installed and verified in `pickleball\core_package`:

- Project-local `.venv` using installed Python `3.13.5`.
- Requirements installed: DashScope, OpenAI, pandas, openpyxl, requests, websockets, python-dotenv and dependencies.
- `pip check` passed; `run_simple_commentary.py`, `config.py`, and the local duration fallback compile.
- UTF-8 console handling works; `run_simple_commentary.py --help` passed.
- A local-only launcher: `pickleball\core_package\run_local.ps1`.
- FFmpeg fallback: `imageio-ffmpeg==0.6.0` is in the project venv. `tools\ffmpeg.cmd` exposes it as `ffmpeg` for child processes.
- A deliberately limited `ffprobe` duration fallback: `tools\ffprobe.cmd` and `tools\ffprobe_fallback.py`. It supports the duration queries this package makes; it is not claimed to be a complete FFprobe implementation.
- Verified locally on `clips2\clip_000_0.03-13.90.mp4`: FFmpeg reports version `7.1-essentials_build`; `ffprobe` fallback prints duration `13.88`.

The earlier direct official FFmpeg ZIP download was blocked/too slow. It was replaced by the project-local PyPI fallback above; no Windows global PATH was changed.

## Files added or changed by Codex

- `pickleball\core_package\.env` — created with blank key fields. This must stay local and must not be pasted, uploaded, or committed.
- `pickleball\core_package\run_local.ps1` — local launcher; applies UTF-8 and project-local tool PATH only.
- `pickleball\core_package\tools\ffmpeg.cmd`
- `pickleball\core_package\tools\ffprobe.cmd`
- `pickleball\core_package\tools\ffprobe_fallback.py`
- `API_PROVIDER_RESEARCH.md` — official-source notes on DashScope/Qwen and MiniMax pricing/credits.
- This `CHATGPT_HANDOFF.md`.

The local setup checks passed. The `.env` was checked to ensure `NEW_API_COMMENTARY_KEY`, `DASHSCOPE_API_KEY`, and `MINIMAX_API_KEY` remain blank.

## API/cost gate

### Qwen / DashScope (text)

William must personally use the DashScope console to:

1. Confirm `qwen-plus` has usable free quota, including applicable region/deployment and expiry.
2. Turn on “stop when free quota is exhausted” and set a very low billing alert.
3. Create a normal API key, not a Token Plan/Coding Plan-specific key.
4. Put the key only in this local file:

```dotenv
NEW_API_COMMENTARY_KEY=THE_LOCAL_SECRET
NEW_API_COMMENTARY_BASE_URL=https://dashscope.aliyuncs.com/compatible-mode/v1
NEW_API_COMMENTARY_MODEL=qwen-plus
```

Do not request or display the key. DashScope free quota is conditional and not a permanent “free token” property. See `API_PROVIDER_RESEARCH.md` and https://help.aliyun.com/zh/model-studio/new-free-quota/.

### MiniMax (TTS)

Keep `MINIMAX_API_KEY` blank initially. Official pricing did not establish a universal free TTS API trial. Do not enable TTS unless William confirms actual credits or the boss approves a hard budget. Reference: https://platform.minimax.io/docs/pricing/overview.

## Exact next interaction needed from William

Ask him only to reply with this key-free confirmation after he has updated the local `.env`:

```text
Qwen 已設定完成
模型：qwen-plus
免費額度到期日：____
免費額度用完即停：已開啟
允許執行 events 0、1、5 的純文字測試：是
粵語風格：高能／沉穩／專業
```

## Work to perform after that confirmation

1. Inspect and update the active `_PROMPT_ZH` / `_STYLE_ZH` in `run_simple_commentary.py` for natural, fact-grounded Cantonese Pickleball commentary. Do not change the stale prompt wrapper.
2. Run only this initial text-only baseline:

```powershell
cd C:\Users\user\Desktop\pickleball\pickleball\core_package
Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass
.\run_local.ps1 `
  --events-file ..\clips2\key_events_from_prediction_summary.json `
  --clips-dir ..\clips2 `
  --job-id cantonese_baseline `
  --lang zh `
  --styles style1 `
  --event-ids 0 1 5 `
  --no-tts
```

3. Review the output JSON for Cantonese naturalness, Pickleball terminology, no invented facts, and match to event information. Iterate on text prompts before any TTS.
4. Give William a concise reviewable result and a boss-ready status report. Do not state that deployment, video accuracy, or TTS is approved until the relevant evidence and human approval exist.

## Operational guardrails

- Treat event JSON as the evidence source; the recommended script calls a text LLM and does not send clips/video frames to it. Prompts cannot correct missing or wrong event facts.
- Keep all secrets local; do not paste keys into chat, output, screenshots, commits, or reports.
- No model call, paid API call, MiniMax TTS call, or uploaded credential has occurred yet.
- The current blocker is only William’s local DashScope setup/approval signal above.
