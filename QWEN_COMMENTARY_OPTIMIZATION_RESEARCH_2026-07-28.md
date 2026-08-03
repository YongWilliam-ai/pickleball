# Qwen Commentary Optimization Research

Date: 2026-07-28  
Scope: Traditional Hong Kong Cantonese Pickleball commentary in the existing text-only pipeline, before MiniMax TTS.  
Execution boundary: Research only. No Qwen, MiniMax, TTS, audio, or video API was called.

## Executive recommendation

Use a two-stage text workflow:

1. Build a deterministic `commentary_plan` from confirmed event metadata and safe ball evidence.
2. Ask Qwen for three commentary candidates from that plan, reject factual failures mechanically, then select the best remaining candidate with a fixed rubric and pairwise review.

The current prompt is already conservative, but the current generation layer sends a single user message at fixed `temperature=0.7`. It does not record candidate seeds or generation settings, request multiple candidates, use API-level JSON mode, or retain response metadata. The existing events 0, 1, and 5 outputs are factual but flat because one-shot generation must simultaneously decide content, wording, style, length, and format.

The practical next iteration should improve richness through discourse structure, not new visual claims: opening context, safe rally rhythm, neutral key-action wording, and a result payoff. Factuality remains a hard gate.

## Current local baseline

Files inspected:

- `C:\Users\user\Desktop\pickleball\pickleball\core_package\run_simple_commentary.py`
  - Lines 61-75: conservative duration-to-character budget.
  - Lines 111-144: active Traditional Chinese/Hong Kong Cantonese prompt.
  - Lines 155-158: three Cantonese style notes.
  - Lines 300-360: confirmed-fact assembly and safe tracking facts.
  - Lines 408-425: prompt assembly.
  - Lines 826-884: one Qwen text result per event/style and output-field writing.
- `C:\Users\user\Desktop\pickleball\pickleball\core_package\pipeline\core_generator.py`
  - Lines 479-500: OpenAI-compatible `client.chat.completions.create(...)` calls use only `model`, `messages`, and fixed `temperature=0.7`.
- `C:\Users\user\Desktop\pickleball\DETAILED_CANTONESE_COMMENTARY_RESULTS_2026-07-27.md`
  - Read the events 0/1/5 evidence summary, existing generated text, prompt changes, human target examples, text-only rerun command, and pre-TTS stop condition.
- `C:\Users\user\Desktop\pickleball\pickleball\core_package\output\qwen_ball_evidence_styles_manual_v1\qwen_ball_evidence_styles_manual_v1_with_commentary.json`
  - Read event metadata and all three Cantonese style outputs for events 0, 1, and 5.

Observed calibration cases:

| Event | Evidence class | Current result |
|---|---|---|
| 0 | 13.87 s, side-out, drive, `sustained_rally` | Correct but list-like; insufficient progression for the clip length. |
| 1 | 10.73 s, score, volley, forced error, `sustained_rally` | Correct but repetitive; little build before the score. |
| 5 | 4.8 s, score, unforced error, no safe rhythm fact | Correctly short; styles 2 and 3 are nearly identical. |

## Recommended content-planning contract

Create the plan locally before model generation. Do not ask Qwen to infer missing plan fields.

```json
{
  "schema_version": 1,
  "event_id": 0,
  "style_id": "style1",
  "language": "zh-HK",
  "duration_sec": 13.87,
  "target_chars": 49,
  "max_chars": 56,
  "confirmed": {
    "server": "Fahey",
    "result_type": "side_out",
    "point_winner": null,
    "score_after": null,
    "next_server": "Waters",
    "rhythm": "sustained_rally",
    "key_events": ["drive"]
  },
  "content_slots": [
    "server_or_neutral_open",
    "safe_rally_rhythm",
    "neutral_key_action",
    "result_payoff"
  ],
  "forbidden_inferences": [
    "actor_for_unattributed_key_event",
    "key_event_order",
    "court_zone",
    "landing_point",
    "speed",
    "player_intent",
    "error_cause"
  ]
}
```

Planning rules:

- Include only slots backed by confirmed data.
- Treat `key_events` as an unordered set unless the source provides order.
- If an action has no actor, require neutral wording.
- If no rhythm fact exists, omit the rhythm slot rather than filling it creatively.
- For side-out, use the event's confirmed score delta and next-server data. USA Pickleball explains that under traditional singles side-out scoring, losing the rally transfers serve and awards no point; however, scoring format must remain explicit because optional rally-scoring formats also exist. [USA Pickleball side-out scoring](https://usapickleball.org/pickleball-skills/level-one/pickleball-scoring-positioning-side-out-scoring/)
- Use `target_chars` as a target, not permission to invent. The existing local budget at `run_simple_commentary.py:61-75` remains the authority until measured MiniMax timing data exists.

## Prompt design

Alibaba Cloud recommends clear, specific prompts and a framework that separates context, objective, style, tone, audience, and response format. It also recommends explicit task steps for complex work. [Qwen text-to-text prompt guide](https://www.alibabacloud.com/help/en/model-studio/prompt-engineering-guide)

Refactor the active prompt into these sections:

1. `SYSTEM ROLE`: Hong Kong Cantonese live Pickleball commentator; Traditional Chinese; oral delivery.
2. `OBJECTIVE`: Turn the supplied plan into one TTS-ready line without adding facts.
3. `CONFIRMED PLAN`: Insert the deterministic JSON plan.
4. `REALIZATION STEPS`: Select supported slots, connect them naturally, end on the result, then self-check against forbidden inferences.
5. `STYLE`: Inject exactly one `_STYLE_ZH` note.
6. `LENGTH`: Target and hard cap from `_commentary_limits`.
7. `OUTPUT`: One JSON object with commentary and compact self-check fields.

Add a small curated few-shot set, not a large prose rule list. Alibaba Cloud documents few-shot examples as a way to make specialized, formatted output more accurate and consistent. [Prompt sample optimization](https://www.alibabacloud.com/help/en/model-studio/prompt-sample-optimization/)

Use six to nine local examples covering:

- long side-out with safe sustained-rally evidence;
- score with multiple unattributed key events;
- short score with no rhythm fact;
- unmatched ball evidence;
- game-ending event;
- one example per style showing genuinely different cadence.

Examples must demonstrate omission: include at least one case where unsupported rhythm, actor, or shot order is deliberately absent.

## Candidate generation and selection

### Candidate generation

- Generate three candidates per event/style during calibration.
- Preferred portable method: three separate Chat Completions calls with a recorded deterministic seed list. This works without assuming the model supports multi-response `n`.
- Optional method: `n=3`, but only after confirming the configured model is a Qwen3 non-thinking model. Official documentation limits `n` to 1-4 and that model family/mode. [Qwen Chat Completions parameters](https://www.alibabacloud.com/help/en/model-studio/qwen-api-via-openai-chat-completions)
- Start the controlled experiment with `temperature=0.45`, omit `top_p`, and keep all other inputs fixed. Compare later against `temperature=0.25` and `0.65` on the same calibration set. These numeric values are project experiment settings, not Alibaba Cloud defaults.
- Do not set both `temperature` and `top_p`; Alibaba Cloud recommends choosing one diversity control. [Qwen Chat Completions parameters](https://www.alibabacloud.com/help/en/model-studio/qwen-api-via-openai-chat-completions)

### Mechanical hard gates

Reject a candidate before stylistic scoring if any check fails:

- invalid JSON or missing required field;
- non-Traditional or clearly non-Hong-Kong phrasing beyond the approved terminology list;
- character count above `max_chars`;
- wrong score, scorer, server, next server, or result type;
- point awarded on a confirmed traditional side-out event;
- named actor or event order not present in evidence;
- rhythm claim without a confirmed rhythm fact;
- court zone, landing point, speed, intent, or error cause not in evidence;
- Markdown, brackets, emoji, or TTS-hostile punctuation;
- empty or truncated output, including `finish_reason == "length"`.

### Scored rubric

Score each surviving candidate 0-2 per dimension:

| Dimension | 0 | 1 | 2 |
|---|---|---|---|
| Evidence fidelity | Unsupported or contradictory | Ambiguous but not clearly wrong | Every clause traceable to a plan field |
| HK Cantonese naturalness | Mandarin-like or awkward | Understandable | Natural broadcast-ready Hong Kong Cantonese |
| Information richness | Flat list or filler | Some progression | Uses all safe slots with clear build and payoff |
| Style distinction | Generic | Partly matches style | Clearly realizes the selected style |
| TTS rhythm | Hard to speak or overlong | Usable | Short clauses, clean punctuation, natural breath points |

Hard rule: evidence fidelity must score 2. Then rank by total score. For a tie, compare the top two in both A/B and B/A order and require the same winner; otherwise mark for human review.

Alibaba Cloud's evaluation guidance supports fixed datasets, separate measurable dimensions, pass rates, and detailed low-scoring cases. It also says each evaluation dimension should focus on one goal and have quantifiable score levels. [Model Studio model evaluation](https://www.alibabacloud.com/help/en/model-studio/model-evaluation-overview)

## Deterministic metadata

Save one record per candidate:

```json
{
  "prompt_version": "zh_hk_commentary_v2",
  "prompt_sha256": "<local hash>",
  "plan_schema_version": 1,
  "event_id": 0,
  "style_id": "style1",
  "candidate_index": 0,
  "model_requested": "<configured model>",
  "model_returned": "<response.model>",
  "temperature": 0.45,
  "top_p": null,
  "seed": 2026072801,
  "response_id": "<response.id>",
  "created": "<response.created>",
  "finish_reason": "<choice.finish_reason>",
  "usage": {
    "prompt_tokens": 0,
    "completion_tokens": 0,
    "total_tokens": 0
  },
  "text": "<candidate>",
  "hard_gate_pass": true,
  "rubric": {},
  "selected": false
}
```

`model`, response `id`, `created`, `finish_reason`, and token `usage` are documented response fields. `system_fingerprint` is currently returned as `null`, so do not use it as a reproducibility key. [Qwen Chat Completions response](https://www.alibabacloud.com/help/en/model-studio/qwen-api-via-openai-chat-completions)

## Allowed APIs and controls

Use only controls documented for the configured Qwen model and endpoint:

| API/control | Allowed use | Project note |
|---|---|---|
| `client.chat.completions.create` | Existing OpenAI-compatible text call | Current integration point is `pipeline\core_generator.py:479-500`. |
| `model` | Existing configured model ID | Record requested and returned model IDs. |
| `messages` | Separate stable system instructions from per-event user plan | Current code sends one user message only. |
| `temperature` | Diversity control in `[0, 2)` | Use alone; begin with the proposed 0.45 calibration setting. |
| `top_p` | Alternative diversity control in `(0, 1]` | Omit when `temperature` is set. |
| `seed` | Best-effort reproducibility, range `0` to `2^31-1` | Record a fixed seed per candidate. Reproducibility is not guaranteed byte-for-byte. |
| `n` | Generate 1-4 responses | Use only for Qwen3 non-thinking models; otherwise make separate calls. |
| `response_format={"type":"json_object"}` | API-level valid JSON mode | Prompt/messages must explicitly contain the word `JSON`; verify configured model support. |
| `max_completion_tokens` | Bound full model output on supported newer models | Size from the JSON schema plus commentary cap; still enforce characters locally. |
| response `usage` and `finish_reason` | Audit cost and detect truncation | Persist them with each candidate. |

Official references:

- [OpenAI-compatible Qwen Chat Completions API](https://www.alibabacloud.com/help/en/model-studio/qwen-api-via-openai-chat-completions)
- [Qwen structured output / JSON mode](https://www.alibabacloud.com/help/en/model-studio/qwen-structured-output)

Do not introduce JSON Schema response parameters unless a future official document for the exact configured model and endpoint explicitly documents them. The reviewed Chat Completions page documents `json_object`, not a guaranteed schema-constrained response mode for this integration.

## Copy-ready local implementation locations

### 1. Content plan

Add a pure helper beside `_build_prompt`:

```text
C:\Users\user\Desktop\pickleball\pickleball\core_package\run_simple_commentary.py
Existing anchor: def _build_prompt(...) at line 408
Suggested helper: def _build_commentary_plan(...)
```

It should return the content-planning contract above. Keep `_build_facts_block(...)` as the fact source; do not re-derive sports facts in the generator.

### 2. Prompt split

Replace the monolithic active prompt at:

```text
C:\Users\user\Desktop\pickleball\pickleball\core_package\run_simple_commentary.py:111
```

Keep stable role/rules in a system message and put only the event plan, selected style, and length budget in the user message.

### 3. Documented generation controls

Extend the calls at:

```text
C:\Users\user\Desktop\pickleball\pickleball\core_package\pipeline\core_generator.py:485
C:\Users\user\Desktop\pickleball\pickleball\core_package\pipeline\core_generator.py:496
```

Copy-ready parameter shape after model-support checks:

```python
response = client.chat.completions.create(
    model=model,
    messages=[
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": user_prompt},
    ],
    temperature=0.45,
    seed=seed,
    response_format={"type": "json_object"},
    max_completion_tokens=max_completion_tokens,
)
```

Do not add `top_p` beside `temperature`. Do not add `n` unless the configured model is confirmed as Qwen3 non-thinking.

### 4. Candidate artifacts

Write candidate metadata under a new text-only job directory:

```text
C:\Users\user\Desktop\pickleball\pickleball\core_package\output\<job-id>\commentary_candidates.json
C:\Users\user\Desktop\pickleball\pickleball\core_package\output\<job-id>\commentary_selection.csv
C:\Users\user\Desktop\pickleball\pickleball\core_package\output\<job-id>\<job-id>_with_commentary.json
```

Only the selected text should populate the existing `text_<style>_zh` fields used by the later TTS stage. TTS must not regenerate or rewrite it.

## TTS-ready length and rhythm

- Preserve the local `0.78` speech fill ratio and `5.2` Chinese characters/second until real MiniMax timing measurements justify a change.
- Below 25 characters: one sentence, one key event, result and score; omit repeated names and setup.
- At 25-45 characters: two short clauses plus result.
- Above 45 characters: opener, safe rhythm/action build, and result payoff, normally two or three sentences.
- Prefer full stops and commas. Avoid parentheses, slashes, English labels, Markdown, emoji, and long enumerations.
- Count Chinese characters and punctuation locally after generation. API token limits prevent runaway output but do not replace the project's character and audio-duration budget.
- Before MiniMax, measure selected-text character count, punctuation count, and estimated duration. After the first approved TTS pilot, replace estimated characters/second with measured per-voice timing percentiles.

## Anti-patterns to avoid

- Increasing richness by adding court position, shot placement, speed, intention, emotion, actor, or event order absent from evidence.
- Treating key-event labels as a chronological play-by-play sequence.
- Letting Qwen decide whether a fact is confirmed instead of constructing the plan locally.
- Keeping one long prompt with overlapping or contradictory priorities when a compact plan plus examples can express the task.
- Setting both `temperature` and `top_p`.
- Assuming `n` works on every Qwen model or in thinking mode.
- Trusting prompt-only JSON and then repairing arbitrary text with a permissive regex when supported JSON mode is available.
- Using `max_completion_tokens` as a character or TTS-duration guarantee.
- Selecting the most exciting line before factual hard gates pass.
- Allowing the same model to judge without a fixed rubric, saved scores, and human spot checks.
- Overfitting to events 0, 1, and 5; they are calibration cases, not sufficient release coverage.
- Sending selected commentary to TTS and then silently rewriting it during the TTS stage.

## Phased next step

1. Implement the local plan builder, structured-output call options, candidate metadata, hard gates, and rubric without making an API call.
2. Add unit tests for events 0, 1, and 5 plus unmatched evidence, wrong score, unsupported actor/order, overlength, invalid JSON, and Mandarin-like output markers.
3. With separate approval, run text-only Qwen for events 0, 1, and 5, three styles, three candidates each: 27 candidates total.
4. Publish before/after text, hard-gate results, rubric scores, selected candidates, parameters, seeds, and response metadata.
5. Expand to the existing 20-event review set only after all nine event/style cells have an evidence-fidelity score of 2 and no hard-gate failures.
6. Stop for human approval before any MiniMax/TTS operation.

## Sources consulted and exactly what was read

1. [Alibaba Cloud: OpenAI-compatible Qwen Chat Completions](https://www.alibabacloud.com/help/en/model-studio/qwen-api-via-openai-chat-completions)  
   Read the request parameter definitions for `temperature`, `top_p`, `n`, `response_format`, `max_completion_tokens`, `seed`, and `stop`; read response fields for choices, `finish_reason`, model, ID, creation time, and token usage.
2. [Alibaba Cloud: Qwen structured output](https://www.alibabacloud.com/help/en/model-studio/qwen-structured-output)  
   Read JSON-mode requirements, including `response_format={"type":"json_object"}`, the requirement to mention JSON in messages, supported Qwen model families, and thinking-mode caveats.
3. [Alibaba Cloud: Text-to-text prompt guide](https://www.alibabacloud.com/help/en/model-studio/prompt-engineering-guide)  
   Read clear/specific prompting, the context-objective-style-tone-audience-response framework, task-step guidance, separators, and example-led prompting.
4. [Alibaba Cloud: Prompt sample optimization](https://www.alibabacloud.com/help/en/model-studio/prompt-sample-optimization/)  
   Read the rationale for few-shot examples in specialized formatted tasks, sample construction, retrieval behavior, and validation guidance.
5. [Alibaba Cloud Model Studio: Model evaluation](https://www.alibabacloud.com/help/en/model-studio/model-evaluation-overview)  
   Read fixed-dataset comparison, evaluation workflow, numeric/classification/manual dimensions, score reports, pass rates, scorer prompts, and dimension-design best practices.
6. [USA Pickleball: 2026 Official Rulebook landing page](https://usapickleball.org/rules/)  
   Read confirmation that the official rulebook governs play and that the complete 2026 rulebook is the current download.
7. [USA Pickleball: Side-Out Scoring](https://usapickleball.org/pickleball-skills/level-one/pickleball-scoring-positioning-side-out-scoring/)  
   Read traditional singles and doubles side-out scoring, point eligibility, service transfer, score order, and the warning that optional rally-scoring formats also exist.

## Confidence and known gaps

Confidence: High for the API parameter names, ranges, JSON-mode requirements, local integration points, and side-out scoring distinction. Medium-high for the recommended candidate count, temperature experiments, rubric weights, and TTS phrasing targets because these are project-specific experiments rather than vendor-prescribed values.

Known gaps:

- The configured runtime model is environment-dependent; this review did not read secrets or call the service, so Qwen3/non-thinking eligibility for `n` is not confirmed.
- Official documentation defines sampling controls but does not prescribe an ideal temperature for Cantonese sports commentary; `0.45`, `0.25`, and `0.65` are proposed test points.
- The 2026 rulebook's linked ebook was identified through the official USA Pickleball page, but this research relied on the official scoring explainer for directly readable side-out details.
- No official Hong Kong Cantonese Pickleball terminology standard was found in the consulted primary sources. The current translations remain project terminology and need human Cantonese sports review.
- No MiniMax voice timing was measured because TTS was explicitly out of scope. The current character-rate budget remains an engineering estimate until an approved audio pilot produces measurements.
- Events 0, 1, and 5 cover useful extremes but not all 63-event failure modes, especially game-ending events, unmatched tracking, repeated action labels, and long clips.
