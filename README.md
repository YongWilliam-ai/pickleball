# Pickleball Commentary & Ball-Evidence Pipeline

Local-first tools for generating evidence-grounded commentary from pickleball clips.
The project combines structured match events, optional ball-tracking evidence, commentary
styles, and optional text-to-speech/video muxing. It is designed for reviewable outputs:
facts come from the event data first, while model-generated wording remains a derivative
layer that must be reviewed before audio or video production.

The active package is under [`pickleball/core_package`](pickleball/core_package/).

## What it does

- Generates commentary for prepared `clip_*.mp4` files from an events JSON file.
- Supports `en`, `zh`, `vi`, and `both` (`en` + `zh`) output modes.
- Supports three commentary styles: `style1`, `style2`, and `style3`.
- Produces a ball-evidence report from event data and optional tracking results without
  calling a language model, TTS provider, or video muxer.
- Can reuse existing outputs and rerun TTS from frozen commentary text.
- Includes archived pipelines, review packages, generated clips, and pre-TTS evidence
  deliverables for audit and handoff.

## Evidence and safety rules

The pipeline follows these rules when constructing commentary:

1. Event JSON is authoritative for score, server, point winner, side-out, actor identity,
   and event chronology.
2. Ball tracking may add only neutral rhythm/timing evidence, such as a brief or sustained
   rally, when the evidence passes its matching checks.
3. Commentary must not invent speed, landing point, exact trajectory, intent, error cause,
   court zone, or kitchen-line claims that are not supported by the inputs.
4. Start with text-only validation using `--no-tts`. Enable TTS and video muxing only after
   the selected text has been reviewed and the provider cost/approval gate is satisfied.

## Repository layout

```text
.
├── pickleball/
│   ├── core_package/
│   │   ├── run_simple_commentary.py   # active commentary entry point
│   │   ├── commentary_optimization.py # candidate/selection pipeline
│   │   ├── run_events_pipeline.py     # event-log pipeline
│   │   ├── run_local.ps1              # Windows UTF-8/local-tool launcher
│   │   ├── pipeline/                  # evidence and media helpers
│   │   ├── prompts/                   # prompt wrappers and templates
│   │   ├── archive/                   # legacy scripts and prompts
│   │   ├── tests/                     # focused tests
│   │   └── output/                    # generated local outputs
│   ├── clips/                         # prepared clips and manifests
│   ├── clips2/                        # prepared clips used by current samples
│   ├── clips_from_txt_times/          # time-range clip inputs
│   ├── pred_results7_v2/               # optional ball-analysis results
│   └── pred_results_female/            # additional analysis results
├── boss_review_package_2026-07-21/    # review handoff package
├── pre_tts_evidence_review_2026-07-23/
├── pickleball_ball_evidence_extended_review_2026-07-24/
└── *_RESEARCH.md / *_HANDOFF.md       # research and operator handoff notes
```

## Quick start on Windows

From the repository root:

```powershell
cd pickleball\core_package
py -3.13 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
Copy-Item .env.example .env
```

Keep `.env` local. Never commit or paste API keys. The checked-in `.env.example` is the
configuration template; fill in only the provider settings required for the run you have
approved. For media muxing, install FFmpeg or install the project-local `imageio-ffmpeg`
fallback. Text-only runs with `--no-tts` do not need a working mux step.

The project launcher sets UTF-8 output and uses project-local media tools when available:

```powershell
Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass
```

## Recommended text-only baseline

This small sample processes events `0`, `1`, and `5` in Hong Kong Cantonese mode and does
not call TTS or mux video:

```powershell
cd pickleball\core_package
.\run_local.ps1 `
  --events-file ..\clips2\key_events_from_prediction_summary.json `
  --clips-dir ..\clips2 `
  --job-id cantonese_baseline `
  --lang zh `
  --styles style1 `
  --event-ids 0 1 5 `
  --no-tts
```

For a local evidence-only check, add the ball-analysis directory and skip all model/TTS
work:

```powershell
.\run_local.ps1 `
  --events-file ..\clips2\key_events_from_prediction_summary.json `
  --clips-dir ..\clips2 `
  --ball-analysis-root ..\pred_results7_v2 `
  --job-id evidence_check `
  --evidence-only
```

The evidence-only run writes:

```text
pickleball/core_package/output/evidence_check/ball_evidence_report.json
```

## Main CLI options

```text
--events-file PATH          Structured events JSON with an `events` array
--clips-dir PATH            Directory containing clip_*.mp4 files
--output PATH               Output root; defaults to output/
--job-id NAME               Output subdirectory name
--lang en|zh|vi|both        Output language
--styles style1 style2      One or more commentary styles
--clip-range START END      Process a zero-based half-open index range
--event-ids 0 1 5           Process selected event IDs
--ball-analysis-root PATH   Optional tracking/evidence directory
--evidence-only             Write evidence JSON only; no model/TTS/video work
--no-tts                    Write commentary JSON without audio or muxed video
--rerun-tts                 Rebuild audio/video from existing commentary text
--only-missing              With --rerun-tts, process missing/small audio only
```

## Output structure

Each run is written below `pickleball/core_package/output/<job-id>/`:

```text
<job-id>/
├── ball_evidence_report.json
├── <job-id>_with_commentary.json
├── audio/<style>/<language>/     # only when TTS is enabled
└── videos/                       # only when muxed video is enabled
```

The commentary JSON preserves the source events and adds generated text plus evidence
metadata. Treat the selected text as frozen input for any later TTS step; do not silently
rewrite it during audio generation.

## Provider configuration

Provider configuration is loaded from `pickleball/core_package/.env`. Common variables
include:

| Variable | Use |
| --- | --- |
| `DASHSCOPE_API_KEY` / `DASHSCOPE_MODEL` | DashScope multimodal or compatible text route |
| `NEW_API_COMMENTARY_KEY` | Preferred OpenAI-compatible text route key |
| `NEW_API_COMMENTARY_BASE_URL` / `NEW_API_COMMENTARY_MODEL` | Text route endpoint and model |
| `MINIMAX_API_KEY` | Optional MiniMax TTS |
| `OPENAI_TTS_API_KEY` | Optional OpenAI-compatible TTS path |

Do not put real values in source files, README examples, commits, screenshots, or output
reports. Provider calls and TTS may incur cost; validate the text locally first.

## Legacy and advanced workflows

- `run_events_pipeline.py` handles a full-video plus event-log workflow.
- The former `run_pickleball_clips.py` workflow is archived under
  [`pickleball/core_package/archive/scripts`](pickleball/core_package/archive/scripts/).
- The archived workflow instructions are in
  [`pickleball/core_package/archive/README.md`](pickleball/core_package/archive/README.md).
- `commentary_optimization.py` contains the structured candidate, validation, and selection
  path used for controlled text-only review runs.

Use the active `run_simple_commentary.py` path for new work unless a legacy package or
existing output specifically requires the archived workflow.

## Testing

From `pickleball/core_package`:

```powershell
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe -m py_compile run_simple_commentary.py config.py
```

Tests validate local behavior and evidence handling. They do not prove video-recognition
accuracy, commentary truth beyond the supplied source evidence, provider availability,
profitability, deployment readiness, or TTS approval.

## Data, redistribution, and licensing

This repository contains source code, match-derived data, video clips, generated media,
and review artifacts. Confirm that you have the right to redistribute any third-party
video or data before sharing it further.

No license file is included. Until a license is added, reuse is not automatically granted
by the public GitHub visibility.

## Download

Clone the repository or use GitHub's **Code → Download ZIP** action:

```bash
git clone https://github.com/YongWilliam-ai/pickleball.git
```
