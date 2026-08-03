# Local verification results

Verified on 2026-07-23 from `pickleball/core_package` using the repository-local virtual environment.

## Commands and results

```powershell
.\.venv\Scripts\python.exe -m py_compile run_simple_commentary.py pipeline\ball_evidence.py
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

- Python compilation: PASS.
- Unit and regression tests: **10/10 PASS**.
- Real-data test: `clips2` (63 events) and `pred_results_female` produced 40 `matched_high_confidence`, 23 safe `unmatched`, and 0 ambiguous mappings.

Offline evidence-only run:

```powershell
.\run_local.ps1 --events-file ..\clips2\key_events_from_prediction_summary.json --clips-dir ..\clips2 --job-id ball_evidence_offline_validation --ball-analysis-root ..\pred_results_female --evidence-only --no-tts
```

- Report was written successfully as `ball_evidence_report.json`.
- Generated media count: 0. No audio, video, Qwen text generation, MiniMax, or TTS was invoked.

## Review method

This extracted package has no usable Git history/fixed comparison point, so the normal repository-diff review could not be applied. A manual review was performed against the agreed specification and local tests: the new evidence seam is isolated in `ball_evidence.py`; only safe textual rhythm facts can reach the prompt; and all uncalibrated spatial or identity inference is rejected.
