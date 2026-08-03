# Pickleball Cantonese Commentary Phase Plan - 2026-07-27

## PM Decision Summary

This package scales the current three-event text review into a controlled 20-event boss review and, only after that review passes, a full 63-event text-only readiness run. The authoritative facts remain the event JSON; ball tracking may contribute only approved neutral rhythm facts. Qwen is an external text-only step and remains manually gated. MiniMax, TTS, audio, and video are outside this plan until a separate written approval.

## Phase 0 - Current State Inventory

- **Status:** DONE
- **Objective:** Establish the authoritative starting point without claiming that missing text is a successful generation.
- **Input files:**
  - `pickleball/core_package/output/qwen_ball_evidence_styles_manual_v1/ball_evidence_report.json`
  - `pickleball/core_package/output/qwen_ball_evidence_styles_manual_v1/qwen_ball_evidence_styles_manual_v1_with_commentary.json`
  - `pickleball/core_package/run_simple_commentary.py`
  - `pickleball/core_package/tests/test_prompt_ball_evidence.py`
  - `DETAILED_CANTONESE_COMMENTARY_RESULTS_2026-07-27.md`
- **Exact action:** Record current evidence, active prompt location, tests, and text review results.
- **Exact command:** No command required; this is a local inventory.
- **Output artifact path:** `PICKLEBALL_COMMENTARY_PHASE_PLAN_2026-07-27.md` (this inventory) and `PICKLEBALL_COMMENTARY_PHASE_TRACKER_2026-07-27.md`.
- **Acceptance criteria:** Inventory identifies 63 evidence events, 40 `matched_high_confidence`, 23 `unmatched`, active `_PROMPT_ZH`/`_STYLE_ZH`, and existing 0/1/5 text.
- **Stop/resume rule:** No approval needed; local read-only evidence only.

| Asset | Current result | Role in the rollout |
|---|---|---|
| `ball_evidence_report.json` | 63 events; 40 high-confidence matches; 23 safe fallbacks | Supplies only neutral rally rhythm facts |
| `qwen_ball_evidence_styles_manual_v1_with_commentary.json` | Existing styles for events 0, 1, 5 | Baseline for quality comparison |
| `run_simple_commentary.py` | Active Cantonese `_PROMPT_ZH` and `_STYLE_ZH` updated | Text-generation interface |
| `test_prompt_ball_evidence.py` | Five prompt/evidence regression tests | Prevents unsupported commentary facts |
| `DETAILED_CANTONESE_COMMENTARY_RESULTS_2026-07-27.md` | Current results and boss-ready samples | Phase 1 review artifact |

## Phase 1 - Events 0/1/5 Quality Review

- **Status:** DONE
- **Objective:** Establish richer targets for the current 3 events x 3 styles while preserving event facts and evidence limits.
- **Input files:** Existing commentary JSON, ball-evidence report, and `DETAILED_CANTONESE_COMMENTARY_RESULTS_2026-07-27.md`.
- **Exact action:** Compare the current Qwen lines with human-written, fact-grounded target lines for `style1`, `style2`, and `style3`.
- **Exact command:** No provider command; use existing JSON only.
- **Output artifact path:** `DETAILED_CANTONESE_COMMENTARY_RESULTS_2026-07-27.md`.
- **Acceptance criteria:** Every event/style target is non-empty; events 0 and 1 use only sustained-rally evidence; event 5 stays concise because it has no safe rhythm fact; scores/results occur near the end.
- **Stop/resume rule:** No approval needed; this is an offline editorial review.

## Phase 2 - Prompt And Code Readiness

- **Status:** DONE
- **Objective:** Make the active Cantonese prompt consistently request richer, natural Hong Kong commentary without inventing visual detail.
- **Input files:** `pickleball/core_package/run_simple_commentary.py` and `pickleball/core_package/tests/test_prompt_ball_evidence.py`.
- **Exact action:** Keep all prompt changes inside active `_PROMPT_ZH` and `_STYLE_ZH`; retain the evidence seam that permits only neutral rhythm language.
- **Exact command:**

```powershell
cd C:\Users\user\Desktop\pickleball
.\pickleball\core_package\.venv\Scripts\python.exe -m py_compile pickleball\core_package\run_simple_commentary.py
.\pickleball\core_package\.venv\Scripts\python.exe -m unittest discover -s pickleball\core_package\tests -p "test_*.py" -v
```

- **Output artifact path:** `pickleball/core_package/run_simple_commentary.py`, `pickleball/core_package/tests/test_prompt_ball_evidence.py`, and `DETAILED_CANTONESE_COMMENTARY_RESULTS_2026-07-27.md`.
- **Acceptance criteria:** Prompt distinguishes long/sustained versus short/no-rhythm clips; recognizes drive, volley, lob, block, drop shot, overhead smash, forced/unforced error labels; explains side-out naturally; prohibits invented court zones, landing, speed, exact path, intent, or kitchen-line claims.
- **Stop/resume rule:** No external approval needed for local compile/test.

## Phase 3 - Text-Only Qwen Rerun For Events 0/1/5

- **Status:** MANUAL
- **Objective:** Regenerate only the nine text cells after the prompt update.
- **Input files:** `pickleball/clips2/key_events_from_prediction_summary.json`, `pickleball/pred_results_female`, active prompt code, and locally configured provider credentials (never displayed or inspected).
- **Exact action:** Run 3 events x 3 styles through Qwen with `--no-tts` after data-export approval.
- **Exact command:**

```powershell
cd C:\Users\user\Desktop\pickleball\pickleball\core_package
Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass
.\run_local.ps1 `
  --events-file ..\clips2\key_events_from_prediction_summary.json `
  --clips-dir ..\clips2 `
  --job-id qwen_detailed_cantonese_styles_2026_07_27 `
  --lang zh `
  --styles style1 style2 style3 `
  --event-ids 0 1 5 `
  --ball-analysis-root ..\pred_results_female `
  --no-tts
```

- **Expected output artifact path:** `pickleball/core_package/output/qwen_detailed_cantonese_styles_2026_07_27/qwen_detailed_cantonese_styles_2026_07_27_with_commentary.json`.
- **Acceptance criteria:** Nine non-empty text fields exist; no output directory or empty text alone counts as a pass; each cell is reviewable against Phase 4.
- **Stop/resume rule:** External routing previously required approval. Resume only after pasting this exact sentence:

```text
我批准把 events 0、1、5 的既有 metadata，以及由 pred_results_female 離線產生的純文字逐拍摘要（配對狀態、追蹤品質、短促／連續回合）傳送到 DashScope qwen-plus；不得傳送影片、clips、原始座標、API key，不得啟用 MiniMax 或 TTS。
```

If Qwen returns a connection or tenant-policy error, record the error without retries through another route, leave this phase MANUAL, and continue with the offline artifacts.

## Phase 4 - Nine-Cell Result Review

- **Status:** READY
- **Objective:** Give Boss a binary, traceable review of the nine generated lines.
- **Input files:** Phase 3 output JSON, Phase 1 targets, and the original ball-evidence report.
- **Exact action:** Populate one row per event/style with fact correctness, Cantonese naturalness, richness, style separation, and pass/fail. A failed fact-correctness review overrides all other scores.
- **Exact command:** No provider command. Populate the CSV locally after Phase 3 produces non-empty text.
- **Output artifact path:** `pickleball/core_package/QWEN_9_CELL_RESULT_REVIEW_2026-07-27.csv`.
- **Acceptance criteria:** Exactly nine rows; all fields complete; no blank commentary marked PASS; facts match event JSON; no unsupported court/trajectory/intent claims; all nine rows PASS before Phase 5.
- **Stop/resume rule:** Stop before Phase 5 if any row fails. Resume only when Boss accepts the corrected nine-cell review or authorizes a further text-only Qwen iteration.

## Phase 5 - Expanded 20-Event Boss Review

- **Status:** READY
- **Objective:** Extend from the approved sample structure to the stratified 20-event review set.
- **Input files:** `pickleball/core_package/ALL_EVENT_OFFLINE_COVERAGE_2026-07-24.md`, Phase 4 PASS review, event JSON, and ball analysis root.
- **Exact action:** Run the defined 20 IDs with all three Cantonese styles, then populate the 60-cell review sheet.
- **Exact command:**

```powershell
cd C:\Users\user\Desktop\pickleball\pickleball\core_package
Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass
.\run_local.ps1 `
  --events-file ..\clips2\key_events_from_prediction_summary.json `
  --clips-dir ..\clips2 `
  --job-id qwen_cantonese_boss_review_20_2026_07_27 `
  --lang zh `
  --styles style1 style2 style3 `
  --event-ids 0 1 3 5 15 18 20 22 25 28 32 36 41 42 44 50 51 55 61 62 `
  --ball-analysis-root ..\pred_results_female `
  --no-tts
```

- **Expected output artifact path:** `pickleball/core_package/output/qwen_cantonese_boss_review_20_2026_07_27/qwen_cantonese_boss_review_20_2026_07_27_with_commentary.json`.
- **Review artifact path:** `PICKLEBALL_COMMENTARY_20_EVENT_BOSS_REVIEW_2026-07-27.md`.
- **Acceptance criteria:** 20 distinct events x 3 non-empty styles = 60 review cells; includes high-confidence, fallback, short, long, side-out, score, set-ending, and game-ending cases; all factual cells PASS before Phase 6.
- **Stop/resume rule:** Requires the same external Qwen authorization as Phase 3 and a completed PASS Phase 4. Stop at any provider/policy error or factual failure. No TTS follows this phase.

## Phase 6 - Full 63-Event Text-Only Readiness

- **Status:** READY
- **Objective:** Define the controlled full-set text-only run; do not execute it until Phase 5 passes.
- **Input files:** Phase 5 output/review, event JSON, ball analysis root, active prompt, and approved Qwen routing.
- **Exact action:** Omit `--event-ids` to process all 63 events in three styles, preserving `--no-tts`.
- **Exact command:**

```powershell
cd C:\Users\user\Desktop\pickleball\pickleball\core_package
Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass
.\run_local.ps1 `
  --events-file ..\clips2\key_events_from_prediction_summary.json `
  --clips-dir ..\clips2 `
  --job-id qwen_cantonese_full_63_2026_07_27 `
  --lang zh `
  --styles style1 style2 style3 `
  --ball-analysis-root ..\pred_results_female `
  --no-tts
```

- **Expected output artifact path:** `pickleball/core_package/output/qwen_cantonese_full_63_2026_07_27/qwen_cantonese_full_63_2026_07_27_with_commentary.json`.
- **Acceptance criteria:** Run begins only after a documented 20-event PASS; 189 expected text cells are non-empty; 63 event outcomes match event JSON; all fallback/no-rhythm events avoid invented rhythm; no TTS/audio/video files are produced.
- **Stop/resume rule:** Manual Boss authorization is required after Phase 5 PASS and before this larger external call. Any partial/empty result is failed, not ready for TTS.

## Phase 7 - MiniMax/TTS Readiness Only

- **Status:** MANUAL
- **Objective:** Make the TTS decision auditable without generating media.
- **Input files:** A reviewed Phase 6 JSON, Phase 6 review summary, and `PICKLEBALL_COMMENTARY_TTS_READINESS_CHECKLIST_2026-07-27.md`.
- **Exact action:** Complete the checklist and obtain written approval; leave `--rerun-tts` unexecuted.
- **Exact command:** No command is authorized in this phase.
- **Output artifact path:** `PICKLEBALL_COMMENTARY_TTS_READINESS_CHECKLIST_2026-07-27.md`.
- **Acceptance criteria:** Boss has approved exact reviewed JSON, voice, budget/quota, pronunciation treatment, and scope; text has passed factual review; all required credentials are locally configured but never displayed; an explicit no-regeneration/no-unreviewed-text rule is accepted.
- **Stop/resume rule:** Do not run MiniMax or TTS. Resume only after a written instruction explicitly authorizes TTS for the named reviewed JSON.

## Phase 8 - Boss Handoff Package

- **Status:** READY
- **Objective:** Assemble an auditable text-only review package for Boss without packaging secrets or media.
- **Input files:** Phase plan, tracker, detailed results, 9-cell and 20-event reviews, generated JSON only if non-empty/reviewed, coverage evidence, and TTS readiness checklist.
- **Exact action:** Check the manifest, then package only the listed artifacts. Do not include `.env`, API keys, audio, or video.
- **Exact command:** No packaging command is authorized until the relevant reviewed results exist. Use the manifest as the allowlist.
- **Output artifact path:** `PICKLEBALL_COMMENTARY_BOSS_HANDOFF_MANIFEST_2026-07-27.md`.
- **Acceptance criteria:** Manifest contains the planned handoff files and excludes credentials/media; generated JSON is included only after its corresponding review passes; commands and stop gates are readable by Boss.
- **Stop/resume rule:** Stop before creating a final zip if any required review is incomplete or any generated text is blank. Resume when the tracker shows the required phases PASS/DONE and Boss requests packaging.

## Cross-Phase Invariants

1. Event JSON remains the source of truth for score, point winner, server, and side-out.
2. Ball evidence may express only approved neutral short/continuous-rally rhythm.
3. Never infer court zone, landing point, speed, exact path, player intent, kitchen-line activity, or an unconfirmed actor.
4. Qwen is text-only; no videos, clips, raw coordinates, secrets, MiniMax, TTS, audio, or video are sent or produced in Phases 0-6.
5. Empty text, a created output directory, or a partial provider response is never a success condition.
