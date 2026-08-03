# Pickleball Ball Evidence Implementation

## What is implemented

`pipeline/ball_evidence.py` is the single Interface for joining events to ball-tracking data:

```python
build_ball_evidence(events, prediction_summary, all_ball_analysis)
```

For `clips2`, use `../pred_results_female` as the ball-analysis root. A match is usable only when exactly one segment has both start and end timestamps within `0.15s` of the event, and no other event claims that segment.

## Safe evidence policy

The module may provide only these prompt-safe rhythm facts:

- `brief_rally`
- `sustained_rally`

It records hit, bounce and crossing counts in the local audit report, but never sends raw X/Y positions or counts to the language model. It never derives player identity, shot type, kitchen position, court zone, landing position, speed, tactic or error cause.

`distance_to_line` is deliberately rejected as a court-zone input. Court-zone inference requires a separately reviewed court profile and is not implemented in this phase.

## Command: offline validation only

```powershell
cd C:\Users\user\Desktop\pickleball\pickleball\core_package
Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass

.\run_local.ps1 `
  --events-file ..\clips2\key_events_from_prediction_summary.json `
  --clips-dir ..\clips2 `
  --job-id ball_evidence_offline_validation `
  --ball-analysis-root ..\pred_results_female `
  --evidence-only `
  --no-tts
```

This mode performs no Qwen, MiniMax, TTS, video or audio call. It writes `ball_evidence_report.json` only.

## Verified result for the bundled data

- Events: 63
- `matched_high_confidence`: 40
- `unmatched`: 23
- Ambiguous matches: 0
- Low-quality matches: 0
- Events 0, 1 and 5 map respectively to segments 0, 1 and 5.

## Required approval before Qwen comparison

Do not call Qwen with ball evidence until the user approves sending the non-video, text-safe rhythm summary for events 0, 1 and 5. The intended Qwen run uses all three text styles and `--no-tts`; it makes 9 text calls and does not use MiniMax.

## Required approval before MiniMax

1. A MiniMax API key with confirmed quota and a hard spend limit.
2. One provider-confirmed Cantonese voice ID; do not use the current Mandarin defaults.
3. Approval to test only the approved three clips with `--rerun-tts`, so no Qwen text call is repeated.
4. Manual checks for Cantonese pronunciation, player-name pronunciation, score pronunciation, audio duration and mux result.
