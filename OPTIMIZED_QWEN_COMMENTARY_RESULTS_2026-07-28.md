# Optimized Qwen Commentary Results — 2026-07-28

## Result: QWEN_PROVIDER_BLOCKED

No Qwen line was generated. The local configuration preflight passed (presence-only), then the one authorized text-only calibration attempt failed before a provider response: socket access was denied by the execution environment (`WinError 10013`), surfaced as `openai.APIConnectionError: Connection error`. The key was neither inspected nor printed. No retry, alternate provider or route, TTS, audio, video, or MiniMax operation was attempted. The exact failure record is `pickleball/core_package/output/qwen_cantonese_optimized_0_1_5_v2_2026_07_28/provider_failure.json`.

| Metric | Result |
|---|---:|
| Qwen requests attempted | 1 (no provider response) |
| Qwen calls completed | 0 |
| Candidate texts | 0 of expected 27 |
| Selected texts | 0 of expected 9 |
| Failed cells | 9 (provider blocked) |
| Temperature | 0.45 |
| Seeds reserved | 2026072801, 2026072802, 2026072803 |
| Prompt version | `zh_hk_commentary_v2` |

The local candidate pipeline is implemented in `pickleball/core_package/commentary_optimization.py`; it constructs deterministic plans, uses JSON mode, records metadata, preserves candidates, and blocks unsafe candidates from selection. Focused tests: 4 passed. The task folder is an extracted folder rather than a usable Git worktree, so the requested review is a direct file/spec review.

## Exact resume command

After configuring the approved Qwen endpoint locally (without sharing the key), run:

```powershell
cd C:\Users\user\Desktop\pickleball\pickleball\core_package
Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass
.\run_local.ps1 --optimized-qwen --events-file ..\clips2\key_events_from_prediction_summary.json --evidence-file output\qwen_ball_evidence_styles_manual_v1\ball_evidence_report.json --output-dir output\qwen_cantonese_optimized_0_1_5_v2_retry1_2026_07_28 --event-ids 0 1 5 --styles style1 style2 style3
```

This command remains text-only; it sends only the authorized sanitized fields. The distinct retry directory preserves the blocked v2 evidence and will write `commentary_plans.json`, `commentary_candidates.json`, and `commentary_selection.csv` only after configuration preflight passes.
