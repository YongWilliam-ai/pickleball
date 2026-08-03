# Pickleball 粵語解說 — 逐拍證據整合進度

日期：2026-07-23  
狀態：**Pre-TTS implementation complete; no Qwen ball-evidence call and no MiniMax call made in this stage.**

## 已完成

1. 新增 `pipeline/ball_evidence.py`，把 events 與 `pred_results_female` 以起止時間各 ≤0.15 秒作唯一高信心配對。
2. 新增 `--ball-analysis-root` 與 `--evidence-only` 到活躍入口 `run_simple_commentary.py`。
3. 每次正常文字生成都會寫入 `ball_evidence_report.json`；`--evidence-only` 可純本機產生報告，不會呼叫 Qwen、MiniMax、TTS 或影片處理。
4. Prompt 只可使用「短促來回／連續來回」等中性節奏事實；不傳 raw coordinates，亦不推斷球員、前後場、廚房線、落點、球速、戰術或失誤原因。
5. 已完成三種粵語文字風格：專業現場快節奏、沉穩逐球旁述、數據感專業觀察。
6. 已建立 10-event 人工審閱表及 MiniMax 前置檢查。

## 真實資料驗證

對 `clips2 + pred_results_female` 執行純本機 evidence-only：

- Events：63
- High-confidence matches：40
- Safe fallbacks：23
- Ambiguous matches：0
- Low-quality prompt-eligible matches：0
- Events 0、1、5 分別對應 segments 0、1、5。

這代表逐拍資料可安全補充回合節奏，但不代表影片／球路 99% 準確。現有 tracking JSON 沒有已校正的球場區域真值；任何前後場或最後落點描述都仍然被系統禁止。

## 測試結果

`python -m unittest discover -s tests -v`：10/10 PASS。

測試覆蓋：唯一高信心配對、無配對、重複配對、低品質回退、短回合、持續回合、無 court profile 不得產生區域，以及 Prompt 不得覆蓋比分、side-out／發球方或未知動作者。

## 下一個批准後的 Qwen 指令

只有在批准傳送 events 0、1、5 的非影片、文字化回合節奏摘要後才可執行。這會產生三種文字風格，共 9 次 Qwen 純文字呼叫：

```powershell
cd C:\Users\user\Desktop\pickleball\pickleball\core_package
Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass

.\run_local.ps1 `
  --events-file ..\clips2\key_events_from_prediction_summary.json `
  --clips-dir ..\clips2 `
  --job-id cantonese_ball_evidence_styles_v1 `
  --lang zh `
  --styles style1 style2 style3 `
  --event-ids 0 1 5 `
  --ball-analysis-root ..\pred_results_female `
  --no-tts
```

## MiniMax 前置條件

MiniMax 未測試，因為沒有 API key、確認額度／預算或確認支援粵語的 voice ID。文字獲批後才可用 `--rerun-tts` 重用既有 JSON，避免重複 Qwen 呼叫；第一輪只可測 3 clips 和一個已確認的粵語 voice ID。
