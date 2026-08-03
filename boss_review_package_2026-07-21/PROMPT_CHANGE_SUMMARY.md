# Prompt Change Summary

## Active implementation

- Entry point: `run_simple_commentary.py`
- Active Cantonese prompt: `_PROMPT_ZH`
- Active style definitions: `_STYLE_ZH`
- Tested style: `style1` — professional live commentary
- Model: `qwen-plus`
- Test scope: events 0, 1, 5, text only, `--no-tts`

## Main changes

1. Require natural Hong Kong Cantonese and Traditional Chinese.
2. Use only supplied facts and confirmed event fields.
3. Keep unknown key-event actors neutral even when the point winner is known.
4. Prevent inferred shot order, placement, speed, tactics, movement and error cause.
5. Treat side-out only as serve change with no point.
6. Use a fixed Pickleball glossary:
   - drive → 平抽
   - volley → 截擊
   - lob → 高吊球
   - dink → 網前小球
   - forced_error → 受壓失誤
   - unforced_error → 非受迫性失誤
7. Prioritize result and score, then key event, current server and next server.
8. Apply a stricter one-sentence rule to very short clips.

## Verification evidence

- Python compile: PASS
- Source-field match for events 0, 1, 5: PASS
- Generated media files: 0
- MiniMax/TTS: not used
- Video/clip upload to Qwen: not used
- Final review JSON SHA-256 before packaging: `16A3F189F8B52ECFB8FF5B7897B232DE6103770BA3791E2731778001D37909A4`

## Known limitation

The text model received structured event metadata, not video frames. The result is evidence of prompt/text quality and JSON grounding, not proof that the upstream video-event extraction is correct.
