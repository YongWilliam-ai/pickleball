# Detailed Cantonese Commentary Results 2026-07-27

## PM Summary For Boss

The Qwen text-only Cantonese run for events 0, 1, and 5 is factually usable, but the language is too short and too flat for boss review. I improved the active Cantonese prompt strategy in `pickleball/core_package/run_simple_commentary.py` so future Qwen text-only runs are pushed toward richer Hong Kong Cantonese sports commentary while staying fact-grounded.

Scope stayed controlled:

- Updated only active `_PROMPT_ZH` and `_STYLE_ZH`.
- Did not edit inactive prompt wrappers.
- Did not enable MiniMax.
- Did not generate TTS, audio, or video.
- Did not inspect or print API keys.
- Used existing JSON evidence only.

## What The Current JSON Already Proves

Source files reviewed:

- `pickleball/core_package/output/qwen_ball_evidence_styles_manual_v1/ball_evidence_report.json`
- `pickleball/core_package/output/qwen_ball_evidence_styles_manual_v1/qwen_ball_evidence_styles_manual_v1_with_commentary.json`

Evidence summary:

- The evidence report covers 63 events.
- 40 events are `matched_high_confidence`.
- 23 events are `unmatched`.
- Court geometry is unavailable without a manual court profile.
- Events 0, 1, and 5 all map to matching tracking segments with high tracking quality.
- Events 0 and 1 have safe `sustained_rally` evidence: `球軌跡證據：回合有連續來回。`
- Event 5 has no safe rhythm fact, despite high-confidence tracking, so commentary must not claim sustained rhythm.

Event-specific facts:

| Event | Type | Duration | Key Events | Safe Rhythm Fact | Result Facts |
|---|---:|---:|---|---|---|
| 0 | side_out | 13.87s | drive | sustained rally | No point added; serve changes to Waters |
| 1 | score | 10.73s | volley, forced_error | sustained rally | Waters scores; 1-0 |
| 5 | score | 4.8s | unforced_error | none | Waters scores; 3-0 |

## Current Events 0/1/5 Generated Text

### Event 0

- style1: `Fahey發球。連續來回中有平抽。發球權易手，Waters下一球發球。`
- style2: `Fahey發球。來回出現平抽。連續來回。發球權易手，Waters下一球發球。`
- style3: `Fahey發球，來回中有平抽，連續來回後發球權易手，下一分由Waters發球。`

### Event 1

- style1: `Waters發球。連續來回，出現截擊同受壓失誤。Waters得分，一比零。`
- style2: `Waters發球。來回出現截擊，來回出現受壓失誤，Waters得分，一比零。`
- style3: `Waters發球，來回出現截擊同受壓失誤，Waters得分，一比零。`

### Event 5

- style1: `Waters發球，來回出現非受迫性失誤，Waters領先三比零。`
- style2: `來回出現非受迫性失誤，Waters領先三比零。`
- style3: `來回出現非受迫性失誤，Waters領先三比零。`

## Problems With Current Text

- Event 0 has a 13.87s clip and sustained rally evidence, but the current lines feel like a factual note rather than live commentary.
- Event 1 has volley plus forced error evidence, but the current lines do not build enough rhythm before the score.
- Event 5 is correctly short, but the wording is plain and repeats the same structure across styles.
- Side-out is correct but can sound more natural as `發球權轉到Waters手上`.
- Current outputs often list facts in a row instead of shaping them into a boss-ready sports line.

## Improved Commentary Rules

The active prompt now pushes Qwen toward these rules:

- For long clips or sustained rally evidence, build a richer sequence: server, rally rhythm, key action, then result.
- For short clips or no safe rhythm fact, keep one concise polished sentence.
- Treat key event labels as triggers, not full visual truth.
- Translate and use terms consistently: drive as `平抽`, volley as `截擊`, lob as `高吊球`, block as `封擋`, drop_shot as `放短球`, overhead_smash as `高壓扣殺`, forced_error as `受壓失誤`, unforced_error as `非受迫性失誤`.
- Put score and result near the end.
- Explain side-out naturally as serve changing hands, not as an English label.
- Do not invent court zone, landing point, speed, player intent, exact shot path, or kitchen-line claims unless supported.

## Boss-Ready Rewritten Sample Lines

These are human-written target samples for style comparison. They are richer than the existing JSON while staying inside the provided facts.

### Event 0: side-out, sustained rally, drive

- style1: `Fahey發球。呢球來回拖得住，節奏一路延續，中段有平抽推快一下。最後今分唔加分，發球權轉到Waters手上。`
- style2: `Fahey發球。回合有連續來回，當中出現平抽，節奏比短分更完整。這分最後係發球權易手，下一分由Waters發球。`
- style3: `Fahey發球，這球有連續來回作支撐，平抽係今段最清楚嘅關鍵動作。結果唔係加分，而係發球權轉到Waters手上。`

### Event 1: score, sustained rally, volley, forced_error

- style1: `Waters發球。呢球來回保持得相當完整，中段出現截擊，壓力一路累積到受壓失誤。Waters攞到呢分，比分去到一比零。`
- style2: `Waters發球。回合有連續來回，之後出現截擊，再帶出受壓失誤。Waters得分，這分之後比分係一比零。`
- style3: `Waters發球，連續來回令這球有足夠鋪墊，截擊同受壓失誤係已確認嘅兩個重點。Waters收下這分，一比零。`

### Event 5: score, short clip, unforced_error, no safe rhythm fact

- style1: `短分入面出現非受迫性失誤，Waters再攞一分，領先三比零。`
- style2: `這球以非受迫性失誤作結，Waters得分，比分拉開到三比零。`
- style3: `關鍵係非受迫性失誤，Waters把比分推到三比零。`

## Exact Command To Rerun Qwen Text-Only

Run only after the local text-model key is configured in `.env`. This command is text-only and keeps TTS disabled:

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

Expected output JSON:

```text
C:\Users\user\Desktop\pickleball\pickleball\core_package\output\qwen_detailed_cantonese_styles_2026_07_27\qwen_detailed_cantonese_styles_2026_07_27_with_commentary.json
```

## Exact Manual Stop Point Before MiniMax/TTS

Stop immediately after reviewing the new text-only JSON. Do not run `--rerun-tts`, do not configure or use MiniMax, and do not generate audio or video.

Manual resume sentence required before TTS:

```text
我已審核 qwen_detailed_cantonese_styles_2026_07_27_with_commentary.json，確認文字可進入 TTS。允許只用已審核文字執行 MiniMax/TTS，不重新調用 Qwen，不生成未審核片段。
```

Until that sentence is provided, the approved stop condition is:

```text
TEXT_ONLY_REVIEW_COMPLETE_PENDING_BOSS_TTS_APPROVAL
```
