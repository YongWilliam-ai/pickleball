# Pickleball Commentary Boss Handoff Manifest - 2026-07-27

## Allowlist

- `PICKLEBALL_COMMENTARY_PHASE_PLAN_2026-07-27.md`
- `PICKLEBALL_COMMENTARY_PHASE_TRACKER_2026-07-27.md`
- `DETAILED_CANTONESE_COMMENTARY_RESULTS_2026-07-27.md`
- `PICKLEBALL_COMMENTARY_20_EVENT_BOSS_REVIEW_2026-07-27.md`
- `PICKLEBALL_COMMENTARY_TTS_READINESS_CHECKLIST_2026-07-27.md`
- `pickleball/core_package/ALL_EVENT_OFFLINE_COVERAGE_2026-07-24.md`
- `pickleball/core_package/QWEN_9_CELL_RESULT_REVIEW_2026-07-27.csv`
- `pickleball/core_package/QWEN_9_CALL_COMPARISON_TEMPLATE.md`
- `pickleball/core_package/output/qwen_ball_evidence_styles_manual_v1/ball_evidence_report.json`
- `pickleball/core_package/output/qwen_ball_evidence_styles_manual_v1/qwen_ball_evidence_styles_manual_v1_with_commentary.json`
- Any new Qwen JSON only after its corresponding review is fully PASS.
- The exact `--no-tts` commands recorded in the phase plan.

## Explicit Exclusions

- `.env` files, API keys, provider credentials, shell history, and logs that could contain secrets.
- MiniMax configuration, audio, video, muxed media, and any `--rerun-tts` output.
- Raw tracking coordinates, source clips, and unreviewed or empty provider responses.

## Package Gate

Do not create a final zip until the tracker shows the intended text-review phases as DONE/PASS and the included generated JSON has non-empty text plus a completed review artifact. This manifest is the package allowlist.
