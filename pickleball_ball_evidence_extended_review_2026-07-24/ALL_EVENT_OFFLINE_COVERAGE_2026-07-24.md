# 全 63 Event 離線覆蓋與擴充人工審閱

本文件只根據本機 `clips2` event JSON 與 `pred_results_female` 的文字化、安全逐拍證據建立；沒有傳送影片、clips、原始座標或金鑰，亦沒有啟用 Qwen、MiniMax 或 TTS。

## 全量覆蓋結果

- Event 總數：63
- `matched_high_confidence`：40
- 安全回退 `unmatched`：23
- 模糊一對多配對：0
- 可安全用作節奏描述：24 個 `sustained_rally`、3 個 `brief_rally`
- 高信心但沒有可口播節奏事實：13 個；仍只使用原 events JSON。

Event 類型：33 `side_out`、1 `side-out`、27 `score`、1 `score_and_set_won`、1 `score_and_game_won`。

這些數字是配對／追蹤覆蓋率，不是影片辨識正確率，更不代表可推論前後場、落點、廚房線、球員身份、球速、戰術或失誤原因。

## 20-event 擴充審閱樣本

首輪 Qwen 比較仍限定在已批准的 events 0、1、5。以下 20 個是文字結果獲批後的較大人工審閱集，包含高信心、無節奏事實、短促、長回合、side-out、得分、set/match ending 及安全回退。

| Event | 類型 | 秒數 | Tracking 狀態 | 可用節奏 | 審閱原因 |
|---:|---|---:|---|---|---|
| 0 | side_out | 13.87 | high | sustained | 長回合、發球權切換 |
| 1 | score | 10.73 | high | sustained | 得分、已批准 Qwen 樣本 |
| 3 | side_out | 7.07 | high | none | 高信心但不得硬加節奏 |
| 5 | score | 4.80 | high | none | 短片、已批准 Qwen 樣本 |
| 15 | side-out | 4.30 | high | brief | 極短回合與標籤變體 |
| 18 | side_out | 5.97 | high | brief | 短促回合 |
| 20 | score | 4.30 | high | brief | 短促得分 |
| 22 | score_and_set_won | 8.20 | high | sustained | 贏局事件 |
| 25 | side_out | 8.06 | fallback | none | 無配對安全回退 |
| 28 | side_out | 17.27 | high | sustained | 最長高信心樣本 |
| 32 | score | 17.17 | fallback | none | 最長得分回退樣本 |
| 36 | score | 12.63 | high | sustained | 中長得分 |
| 41 | score | 9.07 | fallback | none | 中長得分回退 |
| 42 | side_out | 16.43 | high | sustained | 長 side-out |
| 44 | score | 12.30 | fallback | none | 長得分回退 |
| 50 | side_out | 4.80 | fallback | none | 短片回退 |
| 51 | score | 7.53 | high | sustained | 後段高信心得分 |
| 55 | side_out | 12.06 | fallback | none | 後段長回退 |
| 61 | score | 9.17 | fallback | none | 結尾前回退 |
| 62 | score_and_game_won | 10.94 | high | sustained | 比賽完結事件 |

## 審閱規則

每一項、每一種風格均要由人工確認：

1. 比分、得分方、side-out 與發球方只可來自 `event_json`。
2. 逐拍文字只可描述已提供的「回合較短／有連續來回」；沒有安全節奏事實時不可補寫。
3. 不能產生未校正的前／中／後場、廚房線、最後落點、球路、球速、戰術、失誤原因或球員身份。
4. 三種風格要有可辨認的句法與節奏差異，但不可改變任何事實。

## 外部生成狀態

2026-07-24 的 Qwen 批次在受限網路中全部得到 `Connection error`。其後的外部網路重試被安全審核器拒絕，因此目前沒有可審閱的 Qwen 新文字；沒有把空白結果當成成功，也沒有重送或擴大資料範圍。
