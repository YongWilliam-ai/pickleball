# Qwen（DashScope）與 MiniMax API 免費／試用額度核對

核對日期：2026-07-20  
範圍：只查供應商官方文件；沒有建立帳戶、設定 API Key、安裝軟體或發出 API 請求。

## 結論（給本專案的安全選擇）

第一輪只做文字旁白測試（events `0`、`1`、`5`，並使用 `--no-tts`）時，應優先選 **阿里雲百煉／DashScope 的一般 API Key**，前提是帳戶控制台明確顯示目標 Qwen 文字模型仍有「免費額度」，並已開啟「免費額度用完即停」。這可先驗證 prompt 與粵語文字品質，而不觸發 MiniMax 語音成本。

**不要把「免費版 API Token」理解成永久免費或零風險。** API Key 本身不會帶免費資格；是否免費取決於帳戶、地域、部署範圍、模型、剩餘額度及呼叫類型。使用前須在控制台逐項確認。

MiniMax 的官方定價文件目前列出按量計費、預付語音包和付費訂閱，沒有列出適用於 MiniMax TTS 的通用新帳戶免費 API 試用額度。因此，**不要預設 MiniMax API Token 可免費使用**；若控制台真的展示個人促銷或贈送 credits，須先由帳戶持有人截圖／核對條款、到期日和可用模型後才使用。

## 1. DashScope／Qwen（阿里雲百煉）

### 可以先用免費額度嗎？

可以，但僅在官方規則所述的條件都成立時：

- 首次開通百煉會自動發放各模型的新用戶免費額度；通常是每個模型獨立額度（文件以「通常 100 萬 Token」說明），不是一把免費 API Key 的固定權利。[官方：新人免費額度](https://help.aliyun.com/zh/model-studio/new-free-quota/)
- 2025-09-08 11:00 後首次開通的帳戶，該新用戶額度有效期為 90 天；到期或用盡後，餘額不補發、不延長，且同一實名主體重新註冊不會再次領取。[官方：新人免費額度](https://help.aliyun.com/zh/model-studio/new-free-quota/)
- 免費額度只適用於即時模型推理；不包含 Batch、模型微調、部署，或已微調／已部署的自訂模型。[官方：新人免費額度](https://help.aliyun.com/zh/model-studio/new-free-quota/)
- 免費資格受地域與部署範圍限制：官方文件明確列出北京地域且「中國內地」部署範圍的模型；模型頁面或免費額度頁沒有顯示額度時，不能假設可免費呼叫。[官方：新人免費額度](https://help.aliyun.com/zh/model-studio/new-free-quota/)

### 帳務與實名風險

- 一般（非 Token Plan／Coding Plan 專屬）API Key 的即時呼叫會自動優先扣免費額度；專屬 Key 不會使用免費額度，可能直接按量計費。[官方：新人免費額度](https://help.aliyun.com/zh/model-studio/new-free-quota/)
- 未實名的新帳戶在免費額度用盡後會停止並回傳 `AllocationQuota.FreeTierOnly`；若帳戶已實名，官方預設可在額度用盡後進入按量付費。因此必須先開啟每個目標模型的「免費額度用完即停」。[官方：新人免費額度](https://help.aliyun.com/zh/model-studio/new-free-quota/)
- 免費額度顯示是分鐘級更新，且帳戶欠費會令呼叫失敗，即使頁面仍顯示有額度。主帳號與 RAM 子帳號共享額度，所以不要以 API Key 數量估算剩餘免費量。[官方：新人免費額度](https://help.aliyun.com/zh/model-studio/new-free-quota/)

### 給帳戶持有人的操作清單（不交出 Key）

1. 開啟 [阿里雲百煉中國內地版](https://bailian.console.aliyun.com/)，同意服務協議後，前往「免費額度」。
2. 找到本專案將使用的 Qwen 文字模型，確認：地域／部署範圍、剩餘免費 Token、到期日、以及模型狀態均正確。
3. 對該模型開啟「免費額度用完即停」；若控制台提供帳單預警，也設定極低門檻（例如 ¥0.01）。
4. 僅建立「一般 API Key」，**不建立／不使用** Token Plan 或 Coding Plan 專屬 Key；Key 只存於本機未納入版控的 `.env`，不可貼入聊天、截圖、程式碼、Git 或交給我。
5. 先以文字測試和 `--no-tts` 執行固定三個事件；完成後重新整理控制台，核對免費額度與帳單記錄，再決定是否進行下一步。

## 2. MiniMax（粵語 TTS）

### 可以先用免費 API Token 嗎？

根據目前可公開核對的官方 MiniMax 開放平台文件：**沒有證據顯示 MiniMax TTS 有通用、保證的新帳戶免費 API 額度。**官方把 API 產品分為按量計費、預付語音包與訂閱；這些是不同的 Key／帳務體系。[官方：產品定價](https://platform.minimax.io/docs/pricing/overview)

- 一般開放平台 API Key 的按量計費，會按實際使用量扣帳戶餘額。[官方：Pay as You Go](https://platform.minimax.io/docs/guides/pricing-paygo)
- 英文國際站的 TTS 定價列出 `speech-2.8-turbo` 為 $60／百萬字元、`speech-2.8-hd` 為 $100／百萬字元；這是付費價格，不能當成免費試用。[官方：Pay as You Go](https://platform.minimax.io/docs/guides/pricing-paygo)
- 語音訂閱最小方案目前列為每月 $5 並有 100,000 audio points；同樣不是免費方案。[官方：Audio Subscription](https://platform.minimax.io/docs/guides/pricing-speech)
- 中國內地平台也列出語音按量收費：`speech-2.8-turbo` 為 ¥2／萬字元、`speech-2.8-hd` 為 ¥3.5／萬字元；實際字元計算包含標點等，中文字按 2 個字元計。[官方：MiniMax 中國內地按量計費](https://platform.minimaxi.com/docs/guides/pricing-paygo)

### 本專案的安全處理

1. 在 Qwen 文字已被人工批准前，**不建立或使用 MiniMax API Key**。
2. 需要 TTS 時，帳戶持有人應先在正確區域的 MiniMax 控制台確認是否有實際、未過期的促銷 credits，以及它們能否用於 TTS／哪個模型。
3. 若沒有明確免費 credits，先請主管批准一個硬性預算及可接受的區域／帳戶；未取得批准時，維持 `--no-tts`。
4. 不用聲音複刻或 Voice Design 作為第一次測試；官方定價把這些列為另外收費項目。

## 可交給工程工作的最小資料（不含秘密）

在完成 DashScope 控制台核對後，只需回覆：

1. 「Qwen 一般 API Key 已放入本機 `.env`，未分享 Key」；
2. 已選模型名稱、地域／部署範圍、免費額度到期日；
3. 「免費額度用完即停」已開啟；
4. 是否允許只跑 events `0,1,5` 的文字測試；
5. MiniMax 一律先標示「未批准」，直到文字結果通過和帳務上限獲批准。

這些資料足以安全地開始本地非語音測試；不需要、也不應提供 API Key、登入密碼、身分證明、付款卡資料或帳單截圖。
