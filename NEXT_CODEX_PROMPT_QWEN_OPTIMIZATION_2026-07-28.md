# Next Codex Prompt: Produce the First Actually Optimized Qwen Result

Date: 2026-07-28

## PM Review

The July 27 package is useful preparation, but it does not yet contain an iterated Qwen result:

- The latest Qwen output directory is dated July 24, while the active prompt code was changed on July 27.
- `DETAILED_CANTONESE_COMMENTARY_RESULTS_2026-07-27.md` shows the old Qwen lines and then human-written target samples. The target samples are not new Qwen results.
- `QWEN_9_CELL_RESULT_REVIEW_2026-07-27.csv` has nine `PENDING` rows.
- `PICKLEBALL_COMMENTARY_20_EVENT_BOSS_REVIEW_2026-07-27.md` has sixty `PENDING` cells.
- The current generator makes one candidate at fixed `temperature=0.7`. It does not preserve seeds, response metadata, alternative candidates, hard-gate results, or selection scores.
- Some human target samples add unsupported chronology or causality, such as `中段`, `之後`, or pressure accumulating into an error. Key-event labels are currently unordered, so richer wording must not turn them into a made-up shot sequence.

The next task must therefore execute a research-backed candidate-and-selection pilot and publish the actual selected Qwen text. Producing another empty template or plan is not completion.

## Copy-Ready Prompt

Paste everything below into the latest working Codex task:

```text
/goal Produce, verify, and visibly publish the first actually optimized Qwen text-only Hong Kong Cantonese Pickleball commentary result for events 0, 1, and 5. Use a research-backed three-candidate selection workflow, update the existing result Markdown with the real Qwen winners, and prepare a frozen MiniMax input without running TTS. A plan, template, human rewrite, or prompt-only change is not completion.

Work in:
C:\Users\user\Desktop\pickleball

This is an execution task. Do not finish by creating another roadmap. Continue through implementation, tests, the authorized Qwen text-only pilot, candidate evaluation, one targeted repair iteration if needed, and the result package.

Authorization already granted for this task:
I authorize sending only the sanitized textual metadata for Pickleball events 0, 1, and 5, their confirmed key-event labels, duration/score/server/result fields, and neutral safe ball-evidence summaries to the locally configured Qwen/DashScope text endpoint. Do not send video, clips, images, raw coordinates, API keys, .env contents, audio, or MiniMax data. Use --no-tts. Do not ask me to repeat this authorization.

If the external call is rejected by the execution environment or provider policy, record the exact error and failing command once. Do not bypass the block through another provider or route. Still complete all local implementation, tests, prompt previews, candidate schemas, and the exact resume command, but do not label any preview or human-written text as Qwen-generated.

Use the smallest useful installed skill set:
- $research: consume the completed research note below; do not redo broad research.
- $domain-modeling: define the confirmed commentary-plan vocabulary and forbidden inferences.
- $codebase-design: keep candidate generation, validation, selection, and output metadata at clear module boundaries.
- $tdd: add focused tests before or alongside each implementation slice.
- $code-review: review against this goal and the local project rules. If this extracted folder is not a valid Git repository and no fixed point exists, state that limitation and perform a direct file/spec review without blocking the task.

Read these files first:
1. C:\Users\user\Desktop\pickleball\QWEN_COMMENTARY_OPTIMIZATION_RESEARCH_2026-07-28.md
2. C:\Users\user\Desktop\pickleball\DETAILED_CANTONESE_COMMENTARY_RESULTS_2026-07-27.md
3. C:\Users\user\Desktop\pickleball\PICKLEBALL_COMMENTARY_PHASE_PLAN_2026-07-27.md
4. C:\Users\user\Desktop\pickleball\PICKLEBALL_COMMENTARY_PHASE_TRACKER_2026-07-27.md
5. C:\Users\user\Desktop\pickleball\pickleball\core_package\run_simple_commentary.py
6. C:\Users\user\Desktop\pickleball\pickleball\core_package\pipeline\core_generator.py
7. C:\Users\user\Desktop\pickleball\pickleball\core_package\tests\test_prompt_ball_evidence.py
8. C:\Users\user\Desktop\pickleball\pickleball\core_package\output\qwen_ball_evidence_styles_manual_v1\ball_evidence_report.json
9. C:\Users\user\Desktop\pickleball\pickleball\core_package\output\qwen_ball_evidence_styles_manual_v1\qwen_ball_evidence_styles_manual_v1_with_commentary.json
10. C:\Users\user\Desktop\pickleball\粤语解说Prompt调试指南.md

Phase 0 - Prove the real baseline

Result artifact:
C:\Users\user\Desktop\pickleball\COMMENTARY_BASELINE_SCORECARD_2026-07-28.md

Required result:
- State the modification times of the active prompt code and existing Qwen JSON.
- Show that the existing visible Qwen text predates the July 27 prompt change.
- Copy the nine old Qwen cells for events 0/1/5.
- Score each old cell with the rubric from the research note.
- Clearly label the July 27 boss-ready samples as HUMAN TARGETS, not Qwen output.
- Record the current prompt SHA-256 and the baseline JSON SHA-256.

Phase 1 - Freeze the optimization specification

Result artifact:
C:\Users\user\Desktop\pickleball\QWEN_COMMENTARY_OPTIMIZATION_SPEC_2026-07-28.md

Required result:
- Define a deterministic commentary_plan schema with confirmed server, result, score, next server, rhythm, unordered key events, content slots, target/max characters, and forbidden inferences.
- Treat key_events as an unordered set unless the source explicitly supplies order.
- Do not allow chronology or causality such as 中段, 之後, 先後, 一路累積到, 逼到, 迫使, or a named action actor unless the relevant source field supports it.
- Define three distinct style realization contracts without changing facts.
- Define mechanical hard gates and the 0-2 scoring rubric for evidence fidelity, natural Hong Kong Cantonese, safe richness, style distinction, and TTS rhythm.
- Evidence fidelity must equal 2 and every hard gate must pass before selection.
- Use only Qwen API controls documented in the research note and supported by the configured model.

Phase 2 - Implement the content-plan and candidate pipeline

Required code results:
- Add a pure commentary-plan builder beside the active prompt assembly.
- Split stable system instructions from the per-event plan/user message if the existing client interface can support messages cleanly.
- Keep event JSON as the authority for match facts. Keep ball evidence limited to approved neutral rhythm.
- Replace the long phrase-trigger approach with compact rules plus a small curated few-shot set that demonstrates both rich realization and deliberate omission.
- Fix the current block wording so an unattributed block is neutral, for example 來回中出現封擋, not 有人用封擋.
- Add generation options supported by the configured Qwen endpoint: recorded temperature, seed, JSON mode where supported, completion limit, requested/returned model, response ID, creation time, finish reason, and token usage.
- Start calibration with temperature 0.45 and omit top_p. Use three separate calls with fixed recorded seeds unless the configured model is confirmed to support n=3 in its current mode.
- Preserve all candidates. Only the selected winner may populate text_<style>_zh.
- Never silently overwrite a previous run. Use a new versioned job directory.

Required candidate artifacts:
C:\Users\user\Desktop\pickleball\pickleball\core_package\output\qwen_cantonese_optimized_0_1_5_v2_2026_07_28\commentary_plans.json
C:\Users\user\Desktop\pickleball\pickleball\core_package\output\qwen_cantonese_optimized_0_1_5_v2_2026_07_28\commentary_candidates.json
C:\Users\user\Desktop\pickleball\pickleball\core_package\output\qwen_cantonese_optimized_0_1_5_v2_2026_07_28\commentary_selection.csv
C:\Users\user\Desktop\pickleball\pickleball\core_package\output\qwen_cantonese_optimized_0_1_5_v2_2026_07_28\qwen_cantonese_optimized_0_1_5_v2_2026_07_28_with_commentary.json

Phase 3 - Test before the paid pilot

Required result:
- Add focused tests for commentary plans for events 0, 1, and 5.
- Test unmatched/no-rhythm evidence, wrong score, wrong server, named actor without evidence, invented event order, overlength output, invalid JSON, empty/truncated output, and Mandarin-like wording markers.
- Test that generation settings and response metadata are serialized.
- Test that failed candidates cannot become selected text.
- Test that selected text remains unchanged for the later TTS input.
- Run py_compile and the complete supported unit-test suite.
- Record exact commands and pass counts in the result Markdown. Do not report a broad PASS from only string-presence tests.

Phase 4 - Run the authorized Qwen calibration

Run text-only for:
- events: 0, 1, 5
- styles: style1, style2, style3
- candidates: 3 per event/style
- expected total: 27 candidate texts
- language: zh
- TTS: disabled

Use the project launcher:
C:\Users\user\Desktop\pickleball\pickleball\core_package\run_local.ps1

The implementation may add documented CLI flags for candidates, temperature, seeds, and prompt version. Show and run the final exact command. Do not print or inspect API keys.

Required result:
- Exactly 27 candidate records, unless a recorded provider failure prevented generation.
- Each record has prompt version/hash, plan version, event/style/candidate IDs, generation settings, response metadata, raw text, hard-gate results, rubric scores, and selected status.
- Exactly one selected winner for each of the nine event/style cells.
- Empty output, a directory existing, or a prepared command does not count as success.

Phase 5 - Evaluate and publish visible winners

Primary result artifact:
C:\Users\user\Desktop\pickleball\OPTIMIZED_QWEN_COMMENTARY_RESULTS_2026-07-28.md

Also update:
C:\Users\user\Desktop\pickleball\DETAILED_CANTONESE_COMMENTARY_RESULTS_2026-07-27.md
C:\Users\user\Desktop\pickleball\粤语解说Prompt调试指南.md
C:\Users\user\Desktop\pickleball\pickleball\core_package\QWEN_9_CELL_RESULT_REVIEW_2026-07-27.csv
C:\Users\user\Desktop\pickleball\PICKLEBALL_COMMENTARY_PHASE_TRACKER_2026-07-27.md

The optimized-results Markdown must put the answer near the top:
- A nine-row table with event, style, OLD QWEN TEXT, NEW ACTUAL QWEN TEXT, hard-gate result, score, and why the new line is better.
- A separate table listing all 27 candidates and selection outcome, or a direct link to the complete candidate artifact.
- Exact model and generation settings.
- Prompt version and SHA-256.
- Tests and exact pass counts.
- Remaining failed cells, if any.
- Do not mix human targets with Qwen output. Label every line by source.

Quality acceptance:
- All nine selected texts are non-empty and pass every factual hard gate.
- Events 0 and 1 use all safe content slots and sound richer than the baseline without inventing shot order, actor, court position, placement, speed, intent, emotion, or error cause.
- Event 5 stays concise but the three styles are observably different.
- Result and score stay near the end.
- The three styles differ in cadence and emphasis, not in facts.
- No selected text exceeds its duration-based character cap.

Phase 6 - One targeted optimization loop

If any of the nine cells fails:
- Group failures by concrete tag, such as FACT_ORDER, ACTOR_INVENTED, MANDARIN_TONE, FLAT_LIST, STYLE_COLLAPSE, OVER_LENGTH, or INVALID_JSON.
- Patch the smallest relevant prompt, plan, validator, or few-shot example.
- Add a regression test for that failure.
- Increment the prompt version and preserve the failed v2 artifacts.
- Rerun only failed cells with three fresh recorded seeds.
- Update the result Markdown with v2 versus repaired output.

Allow at most two targeted prompt versions in this task. Do not hide remaining failures. Do not promote a merely longer line as better.

Phase 7 - Freeze the best text for MiniMax

Do not run MiniMax, TTS, audio, or video in this task.

Required artifacts:
C:\Users\user\Desktop\pickleball\MINIMAX_INPUT_FREEZE_0_1_5_2026-07-28.json
C:\Users\user\Desktop\pickleball\MINIMAX_3_EVENT_PILOT_HANDOFF_2026-07-28.md

Required result:
- Freeze the exact selected Qwen text, event/style IDs, source JSON path/hash, character counts, punctuation counts, estimated duration, prompt version/hash, and selection scores.
- Select and explain the recommended style for the first three-event MiniMax voice pilot.
- Include a Cantonese pronunciation review list for player surnames and Pickleball terms.
- Provide the exact next manual resume sentence that authorizes MiniMax to synthesize only this frozen JSON without rerunning or rewriting Qwen.

Phase 8 - Decide whether to expand to 20 events

Update the existing 20-event review document with a real decision:
- READY_FOR_20_EVENT_TEXT_RUN only if all nine selected cells pass.
- NEEDS_QWEN_REPAIR if any cell still fails.
- QWEN_PROVIDER_BLOCKED if no real Qwen text could be generated.

If READY, provide the exact next command and expected artifacts for the existing 20-event set, but do not run the 20-event batch or MiniMax in this task.

Final response requirements:
- Lead with the nine selected new Qwen lines, or clearly say that the provider blocked them.
- List changed files and produced artifacts.
- Report the exact Qwen call count, candidate count, selected count, failed count, model/settings, tests, and pass counts.
- Give the direct path to OPTIMIZED_QWEN_COMMENTARY_RESULTS_2026-07-28.md.
- Give the exact next resume prompt for either the 20-event Qwen expansion or the frozen three-event MiniMax pilot.
- Do not say complete if the nine real Qwen winner cells are missing.
```

## Expected End State

The user should finally be able to open one Markdown file and immediately compare old Qwen text against nine new, actual Qwen-selected lines. The next MiniMax step should consume a frozen reviewed JSON, not regenerate commentary.
