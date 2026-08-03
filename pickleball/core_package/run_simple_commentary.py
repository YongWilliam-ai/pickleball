#!/usr/bin/env python3
"""
run_simple_commentary.py  —  简化版解说生成器

改动要点（相比旧版 archive/scripts/run_pickleball_clips.py）:
  1. 单一紧凑 prompt，所有规则内联合并，无多 block 动态拼装。
  2. 直接从 events JSON 里读取事实（球员名、比分、event 类型），无需额外 LLM 结构化分析。
  3. TTS 整段一次性生成，不切分段落。
  4. 输出：在输入 events JSON 每个 event 里追加 commentary 字段，写到新 JSON 文件。

用法示例:
  python run_simple_commentary.py \\
      --events-file ../clips2/key_events_from_prediction_summary.json \\
      --clips-dir   ../clips2 \\
      --lang en \\
      --styles style1 \\
      --output output
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

try:
    from dotenv import load_dotenv
    _env_file = Path(__file__).parent / ".env"
    load_dotenv(_env_file if _env_file.exists() else None)
except ImportError:
    pass

from config import (
    COMMENTARY_STYLES,
    NEW_VOICE_COMMENTARY_API_KEY,
    NEW_VOICE_COMMENTARY_BASE_URL,
    NEW_VOICE_COMMENTARY_MODEL,
    get_duration_limits,
)
from pipeline.ball_evidence import DEFAULT_MATCH_TOLERANCE_SEC, build_ball_evidence
from pipeline.core_generator import VideoCommentaryGenerator

# ──────────────────────────────────────────────────────────────────────
# 保守时长预算（独立于 config.py 的 get_duration_limits）
# 问题：get_duration_limits 用 fill_ratio=0.88、3.3 wps 计算，不含句间停顿，
# 短片段（<8s）实测 TTS 经常超出视频时长。
# 这里用更保守的参数：fill_ratio=0.78、en=2.9wps/zh=5.2cps。
# ──────────────────────────────────────────────────────────────────────
_FILL_RATIO = 0.78   # 目标语音占视频时长比例
_EN_WPS     = 2.9    # TTS 英文词/秒（含句间停顿）
_ZH_CPS     = 5.2    # TTS 中文字/秒（含句间停顿）


def _commentary_limits(duration: float) -> dict:
    """
    返回比 get_duration_limits 更保守的字数上限，防止 TTS 超出视频时长。
    同时尊重 DURATION_RULES 里的硬上限（极短片段不能无限塞词）。
    """
    base = get_duration_limits(duration)
    target_secs = max(duration * _FILL_RATIO, 0.5)
    en_max = min(max(round(target_secs * _EN_WPS), 5), base["en_max"])
    zh_max = min(max(round(target_secs * _ZH_CPS), 8), base["zh_max"])
    return {
        "en_max":    en_max,
        "zh_max":    zh_max,
        "en_target": min(max(round(target_secs * _EN_WPS * 0.88), 4), en_max),
        "zh_target": min(max(round(target_secs * _ZH_CPS * 0.88), 6), zh_max),
    }


# ──────────────────────────────────────────────────────────────────────
# 简化 Prompt（英文）
# 合并：角色 + 核心规则 + 已确认事实 + 风格提示 + 输出格式
# ──────────────────────────────────────────────────────────────────────
_PROMPT_EN = """\
You are a live English pickleball commentator for short-form video clips.
Call the action concisely like a real broadcast. Rely only on what you can see with high confidence.
Use pickleball language when the picture supports it: serve, return, third shot, drop, drive, transition, kitchen, dink, speed-up, volley, put-away.
{style_note}

[Clip facts]
Players : {p1} vs {p2}
Duration: ~{duration}s
Event   : {event_label}
{facts_block}
[Rules]
- FIRST sentence must be a brief scene-setter (3–7 words) using the server info above. Vary the phrasing every clip — pick freely from styles like: "Waters serving.", "Fahey on serve here.", "Waters at the baseline to serve.", "Fahey comes in to serve.", "Waters, serving from the back." Do NOT copy the same template every time. Do NOT reveal the point result in this opening line.
- After the opener, build the visible action before reaching the outcome.
- Include at least one concrete hinge: return depth, third-ball quality, floating reply, transition step, kitchen arrival, or first speed-up.
- Avoid vague filler like "baseline pattern", "higher ball", "changes the rhythm", or "builds real pressure" when the picture can give you something specific.
- If a confirmed winner / score is listed above, weave it naturally toward the end after the action builds.
- When referring to a player, use their surname only (e.g. "Waters", not "Anna Leigh Waters" or "Anna").
- Vary sentence structure across clips; don't echo the same opener.
- No em dashes. Every sentence must be syntactically complete.
- Target ~{target_words} words. Hard cap: {max_words} words. The opener counts toward this total.

Output strict JSON only (no markdown, no extra text):
{{"en": "<English commentary>"}}"""


# ──────────────────────────────────────────────────────────────────────
# 简化 Prompt（中文）
# ──────────────────────────────────────────────────────────────────────
_PROMPT_ZH = """\
你係一名香港粵語匹克球短片現場評述員，不係賽後覆盤員，亦唔係技術教學講師。
全段必須用自然、專業、適合口述嘅香港粵語書面語同繁體字；球員姓氏可以保留英文。
只可以根據下方片段資料同「已確認事實」評述，資料冇提供嘅內容一律唔可以自行補充。
{style_note}

【片段事实】
球员：{p1} vs {p2}
时长：约 {duration}s
事件：{event_label}
{facts_block}
【规则】
- 一般情況用一句短句交代已確認嘅發球方，例如「Waters發球」或「Fahey發球」；如果發球方未確認，就用「呢球開波」。開場唔可以預先講得分結果。
- 如果字數上限少過 25 字，呢條係最高優先級硬規則：只輸出一句，省略發球開場、下一分發球方同重複球員姓氏；只保留一個關鍵事件、得分方同比分，而且全句只可以出現一個球員姓氏，例如「來回出現非受迫性失誤，Waters領先三比零。」
- 長片段或有「連續來回」證據時，要比短片段寫得更有層次：先交代開波，再寫「連續來回」嘅節奏同壓力感，之後放入關鍵動作，最後先講發球權、得分或比分。只可以講節奏，不可以講落點、球速、站位、前後場、廚房線、球員意圖或精確路線。
- 短片段或冇安全節奏事實時，保持精簡但要順口：一句交代關鍵事件、得分方同比分；唔好硬加「連續來回」或冇證據嘅鋪墊。
- 結果同比分要靠近結尾；開頭同中段先講已確認節奏同關鍵事件，唔好一開口就講邊個得分。
- 之後只按已提供嘅關鍵動作標籤描述，最後先自然交代已確認結果同比分。
- 關鍵動作術語每個只翻譯一次：drive「平抽」、volley「截擊」、lob「高吊球」、block「封擋」、drop_shot「放短球」、overhead_smash「高壓扣殺」、dink「網前小球」、forced_error「受壓失誤」、unforced_error「非受迫性失誤」。唔可以寫成「抽擊平抽」等同義重複。
- 關鍵動作觸發要自然：有 drive 就可寫「來回中有平抽推快節奏」；有 volley 就可寫「來回入面出現截擊」；有 lob 就可寫「以高吊球改變節奏」；有 block 就可寫「有人用封擋穩住一拍」；有 drop_shot 就可寫「放短球令節奏收細」；有 overhead_smash 就可寫「高壓扣殺成為關鍵一下」；有 forced_error 就寫「來回出現受壓失誤」；有 unforced_error 就寫「來回出現非受迫性失誤」。如果標籤冇指明執行者，就全部用中性句式。
- 關鍵動作標籤只代表該動作或結果喺事件資料出現；除非資料明確寫出，唔可以推斷邊位球員執行、先後次序、落點、球速、第三板質素、走位、戰術目的或失誤原因。
- 關鍵動作冇指明執行者時，用「來回中有平抽」「來回出現截擊」「來回出現受壓失誤」等中性句式；縱使已知得分方，亦唔可以擅自寫成發球方、接發方或對手做出該動作。
- 如有「球軌跡證據」，只可以自然寫成「短促來回」或「連續來回」等節奏描述；長片段可加「節奏維持得住」「來回拖長」等口播語氣，但唔可以讀出擊球、彈跳或跨越次數，亦唔可以把它解讀成前後場、廚房線、落點、球速、戰術或任何球員動作。
- side-out 只可以解作發球權易手兼今分唔加分；除非關鍵動作明確包含失誤，絕對唔可以補寫未能回球、出界、落網或任何失分原因。輸出用「發球權易手」或「發球權轉到Waters手上」呢類自然粵語，唔直接讀英文 side-out。
- 非 side-out 事件唔可以講下一分或下一球由邊位發球；下一位發球方只可以喺 side-out 事件而且資料明確提供時交代。
- 內容取捨優先次序係：已確認結果同比分、關鍵事件、目前發球方、下一位發球方；超出字數時由最低優先項開始刪減。
- 資料有限時寧願寫短啲，只講已確認動作同結果。唔可以用「可能」「似乎」「應該」包裝猜測；如內容無法確認，直接省略。
- 唔好寫成「這段先出現」「畫面中完成處理」等摘要腔，亦唔好加入教學、心理揣測、煽情口號或過火俚語。
- 只可以用已提供嘅姓氏稱呼球員；角色未能由發球方／接發方明確推斷時，用「發球方」「接發方」或「對手」，唔可以用衫色、位置或自創身份代稱。
- 用短句、清楚標點同自然粵語語序，方便稍後 TTS；唔用破折號、括號、Markdown 或表情符號。
- 目標約 {target_words} 字，上限 {max_words} 字，開場句計入總字數。

嚴格只輸出 JSON，唔加 Markdown 或額外文字：
{{"zh": "<粵語評述>"}}"""


# ──────────────────────────────────────────────────────────────────────
# 风格提示（一行，注入 prompt）
# ──────────────────────────────────────────────────────────────────────
_STYLE_EN = {
    "style1": "Style: High-energy. Build the action, lift the pace, snap shut on the payoff ball. One short emotional beat is welcome when earned.",
    "style2": "Style: Measured play-by-play. Every sentence adds one concrete detail. No hype, authority comes from clarity.",
    "style3": "Style: Professional analyst. Use pickleball terms tactically; sound like a seasoned analyst, not a teacher.",
}
_STYLE_ZH = {
    "style1": "風格：專業現場快節奏。長來回要有推進感，先講節奏，再講關鍵動作，最後收喺發球權、得分或比分；可以有少量現場張力，但唔叫口號、唔補畫面細節。",
    "style2": "風格：沉穩逐球旁述。用兩至三句清楚交代發球、已確認節奏、關鍵事件同結果；語氣克制，句子順口，唔加未證實情緒或戰術判斷。",
    "style3": "風格：專業觀察。把高信心回合節奏同關鍵動作連成清楚判斷，聽落似資深評述而唔係教學；唔讀像素數字，唔推斷落點、球速、球員意圖或畫面外資訊。",
}


# ──────────────────────────────────────────────────────────────────────
# 越南语 Prompt
# ──────────────────────────────────────────────────────────────────────
_PROMPT_VI = """\
You are a live pickleball commentator. Write one commentary line in VIETNAMESE for this short-form video clip.
Sound like a live Vietnamese sports broadcaster. Stay concise and natural.
Use pickleball terms where they fit: phát bóng, trả bóng, cú thứ ba, drop, drive, kitchen, dink, speed-up, volley, put-away.
{style_note}

[Clip facts]
Players : {p1} vs {p2}
Duration: ~{duration}s
Event   : {event_label}
{facts_block}
[Rules]
- FIRST sentence must be a brief scene-setter (≤8 words) naming who is serving, e.g. "Waters đang phát bóng," or "Fahey chuẩn bị phát bóng." Do NOT reveal the result in this opening line.
- Build the action next. Do NOT reveal the result in the opening line.
- Include at least one concrete detail: return depth, third-ball quality, kitchen arrival, or first speed-up.
- If confirmed facts are listed above, weave winner/score naturally at the end after the action builds.
- When referring to a player, use their surname only (e.g. "Waters", not the full name).
- No em dashes. Every sentence must be grammatically complete Vietnamese.
- Target ~{target_words} words. Hard cap: {max_words} words. The opener counts toward this total.

Output strict JSON only (no markdown, no extra text):
{{"vi": "<Vietnamese commentary>"}}"""

_STYLE_VI = {
    "style1": "Style: High-energy. Build action, lift pace, finish strong on the key ball. One short emotional beat is welcome.",
    "style2": "Style: Measured, calm play-by-play. Every sentence adds one concrete detail. No hype.",
    "style3": "Style: Professional analyst. Use pickleball terms tactically when the picture supports it.",
}

# ──────────────────────────────────────────────────────────────────────
# 非标准语言的 TTS voice fallback（在 COMMENTARY_STYLES 里找不到时使用）
# 新增语言：在这里加一条 voice 配置即可
# ──────────────────────────────────────────────────────────────────────
_LANG_VOICE_FALLBACK: dict[str, dict] = {
    "vi": {
        "tts_provider": "openai",
        "api_key":   os.getenv("OPENAI_TTS_API_KEY"),
        "base_url":  os.getenv("OPENAI_TTS_BASE_URL", "https://api.openai.com/v1"),
        "model":     os.getenv("OPENAI_TTS_MODEL", "gpt-4o-mini-tts"),
        "voice":     os.getenv("OPENAI_TTS_VOICE_VI", os.getenv("OPENAI_TTS_VOICE", "alloy")),
        "speed":     float(os.getenv("OPENAI_TTS_SPEED_VI", "1.0")),
    },
}


# ──────────────────────────────────────────────────────────────────────
# 工具函数
# ──────────────────────────────────────────────────────────────────────

def _player_name(raw: str) -> str:
    """规范化球员名：首字母大写（保留全名，用于内部索引）。"""
    return str(raw or "").strip().title() or "Player"


def _surname(raw: str) -> str:
    """
    提取姓氏（最后一个单词）供解说和 prompt 使用。
    例：'ANNA LEIGH WATERS' → 'Waters'，'KATE FAHEY' → 'Fahey'
    """
    name = _player_name(raw)
    parts = name.split()
    return parts[-1] if parts else name


def _current_server_name(ev: dict) -> str | None:
    """
    推断本拍 clip 里的发球方名字。

    逻辑：
      - score / score_and_*：标准匹克球规则下只有发球方得分，
        所以本分得分方 = 本分发球方 = state_after.server_side（得分后继续发球）。
      - side_out：发球权切换，本拍发球方 = state_after.server_side 的对手。
      - 其他：无法确定，返回 None。
    """
    event = str(ev.get("event") or "")
    state = ev.get("state_after") or {}
    players = state.get("players") or {}
    server_after = state.get("server_side")  # 本 event 之后谁发球

    if event in ("score", "score_and_set_won", "score_and_game_won", "terminal_rally"):
        server_side = server_after
    elif event == "side_out":
        if server_after == 1:
            server_side = 2
        elif server_after == 2:
            server_side = 1
        else:
            return None
    else:
        return None

    if server_side not in (1, 2):
        return None
    raw = str(players.get(f"p{server_side}") or "").strip()
    return _player_name(raw) if raw else None


def _tracking_facts_for_prompt(ball_evidence: dict | None, language: str) -> str:
    """Return only high-confidence, non-geometric tracking facts for a prompt."""
    if not ball_evidence:
        return ""
    if ball_evidence.get("status") != "matched_high_confidence":
        return ""
    if ball_evidence.get("tracking_quality") != "high":
        return ""

    if language.startswith("zh"):
        facts = [str(item).strip() for item in ball_evidence.get("confirmed_facts_zh") or [] if str(item).strip()]
        if not facts:
            return ""
        return (
            "【球轨迹证据】\n"
            + "\n".join(f"- {item}" for item in facts)
            + "\n- 此证据只可交代回合节奏，不能覆盖得分、比分、发球方或关键动作；"
            + "不能推断球员身份、前后场、厨房线、落点、球速、战术或失误原因。\n"
        )
    return ""


def _build_facts_block(ev: dict, language: str, ball_evidence: dict | None = None) -> str:
    """
    从 scorebook event 数据构建已确认事实块。
    所有名字只传姓氏（_surname），避免 LLM 混用全名。
    """
    is_vi = language.startswith("vi")
    state = ev.get("state_after") or {}
    meta  = ev.get("meta") or {}
    players = state.get("players") or {}
    # 只用姓氏传给 LLM
    s1 = _surname(players.get("p1") or "")
    s2 = _surname(players.get("p2") or "")
    pts = state.get("current_game_points") or {}
    event_type = str(ev.get("event") or "")
    point_winner_side = meta.get("point_winner")  # 1 or 2

    # 发球方姓氏
    raw_server = _current_server_name(ev)  # 返回 title 全名
    server_surname = _surname(raw_server) if raw_server else None

    lines: list[str] = []

    if not language.startswith("zh"):
        # English / Vietnamese
        if server_surname:
            lines.append(f"- Server this rally: {server_surname}")
        if point_winner_side == 1:
            lines.append(f"- Confirmed point winner: {s1}")
        elif point_winner_side == 2:
            lines.append(f"- Confirmed point winner: {s2}")
        if pts and event_type != "side_out":
            lines.append(f"- Score after this point: {pts.get('p1', 0)}-{pts.get('p2', 0)}")
        if event_type == "side_out":
            lines.append("- Side-out: serve changes sides, no score change.")
        server_side = state.get("server_side")
        if server_side == 1:
            lines.append(f"- Next server: {s1}")
        elif server_side == 2:
            lines.append(f"- Next server: {s2}")
        if not lines:
            return ""
        return (
            "[Confirmed facts]\n"
            + "\n".join(lines) + "\n"
            + "- NAME RULE: If the server is confirmed above, you may use that surname"
            + " for actions clearly belonging to the server, and the other player's surname"
            + " for the returner's actions. For actions where the role is ambiguous or"
            + " cannot be logically derived from server/returner, fall back to 'the server',"
            + " 'the returner', or 'their opponent'.\n"
        )
    else:
        # 中文
        if server_surname:
            lines.append(f"- 本拍发球方：{server_surname}（用于开头场景交代）")
        if point_winner_side == 1:
            lines.append(f"- 已确认本分得分方：{s1}")
        elif point_winner_side == 2:
            lines.append(f"- 已确认本分得分方：{s2}")
        if pts and event_type != "side_out":
            lines.append(f"- 这分过后比分：{pts.get('p1', 0)}-{pts.get('p2', 0)}")
        if event_type == "side_out":
            lines.append("- 本拍之后发球权切换（side-out），不加分。")
        server_side = state.get("server_side")
        if server_side == 1:
            lines.append(f"- 下一分准备发球方：{s1}")
        elif server_side == 2:
            lines.append(f"- 下一分准备发球方：{s2}")
        if not lines:
            return ""
        return (
            "【已确认事实】\n"
            + "\n".join(lines) + "\n"
            + "- 姓名使用规则：如果发球方已确认，可以用发球方姓氏称呼发球方的动作，"
            + "用另一方姓氏称呼接发方的动作。无法从发球/接发角色明确推断时，"
            + "改用「发球方」「接发方」「对手」等中性称谓。\n"
            + _tracking_facts_for_prompt(ball_evidence, language)
        )


def _event_label(ev: dict, language: str) -> str:
    """组合 event 类型 + key_events 给 prompt 看。"""
    event = str(ev.get("event") or "unknown")
    key_events: list[str] = ev.get("key_events") or []

    if language.startswith("zh"):
        label_map = {
            "score":              "得分",
            "side_out":           "side-out（发球权切换，不加分）",
            "score_and_set_won":  "得分并赢得这局",
            "score_and_game_won": "得分并赢得比赛",
            "terminal_rally":     "最后一分",
        }
        label = label_map.get(event, event)
        if key_events:
            label += "，关键动作：" + "、".join(key_events)
        return label

    if language.startswith("vi"):
        label_map = {
            "score":              "ghi điểm / giành điểm",
            "side_out":           "side-out (đổi phát bóng, không ghi điểm)",
            "score_and_set_won":  "ghi điểm + thắng ván",
            "score_and_game_won": "ghi điểm + thắng trận",
            "terminal_rally":     "điểm cuối trận",
        }
        label = label_map.get(event, event)
        if key_events:
            label += " — hành động chính: " + ", ".join(key_events)
        return label

    # default: English
    label_map = {
        "score":              "score / point won",
        "side_out":           "side-out (serve change, no score)",
        "score_and_set_won":  "score + set won",
        "score_and_game_won": "score + match won",
        "terminal_rally":     "terminal rally / match ending",
    }
    label = label_map.get(event, event)
    if key_events:
        label += " — key actions: " + ", ".join(key_events)
    return label


def _build_prompt(ev: dict, duration: float, style_id: str, language: str, ball_evidence: dict | None = None) -> str:
    state   = ev.get("state_after") or {}
    players = state.get("players") or {}
    # 只用姓氏作为 Players 标签
    p1 = _surname(players.get("p1") or "")
    p2 = _surname(players.get("p2") or "")
    lims = _commentary_limits(duration)   # 保守时长预算，防 TTS 超出视频

    if language.startswith("zh"):
        return _PROMPT_ZH.format(
            style_note   = _STYLE_ZH.get(style_id, _STYLE_ZH["style1"]),
            p1=p1, p2=p2,
            duration     = round(duration, 1),
            event_label  = _event_label(ev, "zh"),
            facts_block  = _build_facts_block(ev, "zh", ball_evidence),
            target_words = lims["zh_target"],
            max_words    = lims["zh_max"],
        )

    if language.startswith("vi"):
        return _PROMPT_VI.format(
            style_note   = _STYLE_VI.get(style_id, _STYLE_VI["style1"]),
            p1=p1, p2=p2,
            duration     = round(duration, 1),
            event_label  = _event_label(ev, "vi"),
            facts_block  = _build_facts_block(ev, "vi"),
            target_words = lims["en_target"],
            max_words    = lims["en_max"],
        )

    # default: English
    return _PROMPT_EN.format(
        style_note   = _STYLE_EN.get(style_id, _STYLE_EN["style1"]),
        p1=p1, p2=p2,
        duration     = round(duration, 1),
        event_label  = _event_label(ev, "en"),
        facts_block  = _build_facts_block(ev, "en"),
        target_words = lims["en_target"],
        max_words    = lims["en_max"],
    )


def _blank_ball_evidence(event_id: Any, status: str, reason: str) -> dict[str, Any]:
    return {
        "event_id": event_id,
        "status": status,
        "provenance": {"source": "ball_tracking"},
        "tracking_quality": "unavailable",
        "metrics": {},
        "confirmed_fact_ids": [],
        "confirmed_facts_zh": [],
        "rejected_inferences": [reason],
    }


def _load_ball_evidence(events: list[dict], root_value: str | None) -> tuple[dict[Any, dict], dict[str, Any]]:
    """Load the optional tracking artefacts without changing normal text-only behavior."""
    if not root_value:
        return {}, {"status": "not_requested"}

    root = Path(root_value).expanduser().resolve()
    prediction_path = root / "prediction_summary.json"
    analysis_path = root / "all_ball_analysis.json"
    context: dict[str, Any] = {
        "status": "requested",
        "root": str(root),
        "match_tolerance_sec": DEFAULT_MATCH_TOLERANCE_SEC,
    }
    if not prediction_path.is_file() or not analysis_path.is_file():
        context["status"] = "unavailable"
        context["reason"] = "required_tracking_json_missing"
        return {}, context

    try:
        prediction_summary = json.loads(prediction_path.read_text(encoding="utf-8"))
        all_ball_analysis = json.loads(analysis_path.read_text(encoding="utf-8"))
        if not isinstance(prediction_summary, list) or not isinstance(all_ball_analysis, list):
            raise ValueError("tracking JSON roots must be arrays")
    except Exception as exc:
        context["status"] = "unavailable"
        context["reason"] = f"tracking_json_unreadable:{type(exc).__name__}"
        return {}, context

    context["prediction_summary"] = prediction_path.name
    context["all_ball_analysis"] = analysis_path.name
    context["status"] = "loaded"
    return build_ball_evidence(events, prediction_summary, all_ball_analysis), context


def _write_ball_evidence_report(
    path: Path,
    events: list[dict],
    evidence_by_event: dict[Any, dict],
    context: dict[str, Any],
) -> None:
    report_events: list[dict[str, Any]] = []
    for event in events:
        event_id = event.get("event_id")
        evidence = evidence_by_event.get(event_id)
        if evidence is None:
            status = "not_requested" if context.get("status") == "not_requested" else "unavailable"
            reason = "ball_analysis_not_requested" if status == "not_requested" else str(context.get("reason") or "ball_analysis_unavailable")
            evidence = _blank_ball_evidence(event_id, status, reason)
        report_events.append(evidence)

    status_counts: dict[str, int] = {}
    for evidence in report_events:
        status = str(evidence.get("status") or "unknown")
        status_counts[status] = status_counts.get(status, 0) + 1
    payload = {
        "schema_version": 1,
        "context": context,
        "summary": {
            "event_count": len(report_events),
            "status_counts": status_counts,
            "court_geometry": "unavailable_without_manual_court_profile",
        },
        "events": report_events,
    }
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


def _extract_text(raw: str, language: str) -> str:
    """从 LLM 输出中提取 JSON 文本字段。"""
    if language.startswith("zh"):
        key = "zh"
    elif language.startswith("vi"):
        key = "vi"
    else:
        key = "en"
    # Try full JSON parse first
    m = re.search(r'\{[^{}]*"' + key + r'"[^{}]*\}', raw, re.DOTALL)
    if m:
        try:
            return json.loads(m.group()).get(key, "").strip()
        except Exception:
            pass
    # Fallback: regex extract
    m2 = re.search(r'"' + key + r'"\s*:\s*"((?:[^"\\]|\\.)+)"', raw)
    if m2:
        return m2.group(1).replace('\\"', '"').strip()
    return raw.strip()


def _find_clip(clips_dir: Path, ts_start: float, ts_end: float) -> Path | None:
    """
    通过文件名里的时间戳匹配对应 clip 文件。
    策略：
      1. 精确匹配：开始 ±0.5s 且结束 ±0.5s
      2. 宽松匹配：结束 ±0.5s 且开始 ±5s（clip 可能被预裁）
    """
    candidates = []
    for f in sorted(clips_dir.glob("*.mp4")):
        parts = f.stem.split("_")
        if len(parts) >= 3:
            time_part = "_".join(parts[2:])
            if "-" in time_part:
                s, e = time_part.split("-", 1)
                try:
                    fs, fe = float(s), float(e)
                except ValueError:
                    continue
                end_diff   = abs(fe - ts_end)
                start_diff = abs(fs - ts_start)
                if end_diff < 0.5 and start_diff < 0.5:
                    return f                          # 精确匹配，直接返回
                if end_diff < 0.5 and start_diff < 5.0:
                    candidates.append((start_diff, f))  # 宽松匹配备选
    if candidates:
        candidates.sort(key=lambda x: x[0])
        return candidates[0][1]
    return None


def _ffprobe_duration(path: Path) -> float:
    try:
        r = subprocess.run(
            ["ffprobe", "-v", "error", "-show_entries", "format=duration",
             "-of", "default=noprint_wrappers=1:nokey=1", str(path)],
            capture_output=True, text=True, timeout=10,
        )
        if r.returncode == 0 and r.stdout.strip():
            return float(r.stdout.strip())
    except Exception:
        pass
    return 0.0


# ──────────────────────────────────────────────────────────────────────
# --rerun-tts：从已有 JSON 文本重新生成 TTS + mux（不调 LLM）
# ──────────────────────────────────────────────────────────────────────

def _run_rerun_tts(args: Any, game_out: Path, job_id: str, clips_dir: Path) -> None:
    """读取已有 _with_commentary.json，对每个 event 的 text_* 字段重新生成 TTS 并 mux。"""
    # 确定要读取的 JSON 文件
    if args.rerun_tts_json:
        src_json = Path(args.rerun_tts_json).resolve()
    else:
        src_json = game_out / f"{job_id}_with_commentary.json"

    if not src_json.exists():
        print(f"[error] 找不到 JSON 文件：{src_json}")
        print("  请先正常跑一次生成文本，或用 --rerun-tts-json 指定路径。")
        return

    languages = ["en", "zh"] if args.lang == "both" else [args.lang]
    style_ids = args.styles

    gen = VideoCommentaryGenerator(
        text_commentary_api_key  = NEW_VOICE_COMMENTARY_API_KEY,
        text_commentary_base_url = NEW_VOICE_COMMENTARY_BASE_URL,
        text_commentary_model    = NEW_VOICE_COMMENTARY_MODEL,
        use_isolated_commentary_config=True,
    )

    data: dict = json.loads(src_json.read_text(encoding="utf-8"))
    events: list[dict] = data.get("events", [])

    # event_id → list index 的映射
    id_to_idx = {ev.get("event_id"): i for i, ev in enumerate(events)}

    indices = list(range(len(events)))
    if args.event_ids:
        indices = [id_to_idx[eid] for eid in args.event_ids if eid in id_to_idx]
    elif args.clip_range:
        lo, hi = args.clip_range
        indices = [i for i in indices if lo <= i < hi]

    videos_dir = game_out / "videos"
    audio_dir  = game_out / "audio"
    videos_dir.mkdir(exist_ok=True)
    audio_dir.mkdir(exist_ok=True)

    print(f"\n{'='*56}")
    print(f"  rerun-tts  —  {job_id}")
    print(f"{'='*56}")
    print(f"  source  : {src_json.name}")
    print(f"  clips   : {clips_dir}")
    print(f"  lang    : {args.lang}   styles: {style_ids}")
    print(f"  only-missing: {args.only_missing}")

    changed = 0
    for n, idx in enumerate(indices, start=1):
        ev = events[idx]
        commentary: dict = ev.get("commentary") or {}
        if not commentary or commentary.get("error"):
            continue

        clip_name = commentary.get("clip_file", "")
        clip_path = clips_dir / clip_name if clip_name else None
        if not clip_path or not clip_path.exists():
            # 尝试用时间戳再找一次
            ts_start = float(ev.get("event_start_timestamp") or 0)
            ts_end   = float(ev.get("event_end_timestamp") or 0)
            clip_path = _find_clip(clips_dir, ts_start, ts_end)
        if not clip_path:
            print(f"\n  [{n}/{len(indices)}] event_id={ev.get('event_id')}  clip 未找到，跳过")
            continue

        print(f"\n  [{n}/{len(indices)}] event_id={ev.get('event_id')}  {clip_path.name}")

        for style_id in style_ids:
            style_meta  = COMMENTARY_STYLES.get(style_id, {})
            style_label = style_meta.get("label", style_id)

            for lang in languages:
                field_prefix = f"{style_id}_{lang}" if len(style_ids) > 1 else lang
                text_key  = f"text_{field_prefix}"
                audio_key = f"audio_{field_prefix}"
                video_key = f"video_{field_prefix}"

                text = str(commentary.get(text_key) or "").strip()
                if not text or len(text) < 5:
                    print(f"    [{style_label}/{lang}] 无文本，跳过")
                    continue

                style_audio_dir = audio_dir / style_id / lang
                style_audio_dir.mkdir(parents=True, exist_ok=True)
                audio_path = style_audio_dir / f"{clip_path.stem}.mp3"

                # --only-missing：跳过已存在且够大的 mp3
                if args.only_missing and audio_path.exists() and audio_path.stat().st_size > 1024:
                    print(f"    [{style_label}/{lang}] 已有音频，跳过（--only-missing）")
                    continue

                print(f"    [{style_label}/{lang}] 文本: {text[:80]}")
                voice_cfg = style_meta.get(f"voice_{lang}") or _LANG_VOICE_FALLBACK.get(lang)
                ok, _ = gen.generate_audio(text, str(audio_path), lang, voice_config=voice_cfg)
                if not ok:
                    continue

                commentary[audio_key] = str(audio_path.relative_to(game_out))

                out_video = videos_dir / f"{clip_path.stem}_{style_id}_{lang}.mp4"
                mux_ok = VideoCommentaryGenerator.mux_audio_to_video(
                    str(clip_path), str(audio_path), str(out_video)
                )
                if mux_ok:
                    commentary[video_key] = out_video.name
                    changed += 1

        ev["commentary"] = commentary

    # 回写 JSON
    src_json.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\n  [ok] 完成 {changed} 条，已更新：{src_json}")
    print(f"{'='*56}\n")


# ──────────────────────────────────────────────────────────────────────
# Main
# ──────────────────────────────────────────────────────────────────────

def main() -> None:
    import argparse
    parser = argparse.ArgumentParser(
        prog="run_simple_commentary.py",
        description="简化版解说生成：单 prompt，整段 TTS，输出带 commentary 字段的 events JSON。",
    )
    parser.add_argument("--events-file", default=None,
                        help="key_events_from_prediction_summary.json 路径（--rerun-tts 且指定了 --job-id 时可省略）")
    parser.add_argument("--clips-dir", required=True,
                        help="clip_XXX_START-END.mp4 文件所在目录")
    parser.add_argument("--output", default="output",
                        help="输出根目录（默认 output/）")
    parser.add_argument("--job-id", default=None,
                        help="输出子文件夹名（默认取 events 文件名 stem）")
    parser.add_argument("--lang", default="en", choices=["en", "zh", "vi", "both"],
                        help="生成语言：en / zh / vi / both（en+zh，默认 en）")
    parser.add_argument("--styles", nargs="+", default=["style1"],
                        choices=list(COMMENTARY_STYLES.keys()),
                        help="解说风格，可多选（默认 style1）")
    parser.add_argument("--clip-range", nargs=2, type=int, default=None,
                        metavar=("START", "END"),
                        help="只处理 events[START:END]（0-based，左闭右开）")
    parser.add_argument("--event-ids", nargs="+", type=int, default=None,
                        metavar="ID",
                        help="只处理指定 event_id 的片段，支持零散多个，例：--event-ids 1 3 5")
    parser.add_argument("--ball-analysis-root", default=None,
                        help="可选：包含 prediction_summary.json 和 all_ball_analysis.json 的逐拍分析目录")
    parser.add_argument("--evidence-only", action="store_true",
                        help="只生成 ball_evidence_report.json，不调用文本模型、TTS 或视频合成")
    parser.add_argument("--no-tts", action="store_true",
                        help="跳过 TTS 和 mux，只生成解说 JSON")
    parser.add_argument("--rerun-tts", action="store_true",
                        help="从已有 JSON 里的文本重新生成 TTS + mux，跳过 LLM")
    parser.add_argument("--rerun-tts-json", default=None,
                        help="指定要重跑的 JSON 路径（默认自动找 output/<job-id>/<job-id>_with_commentary.json）")
    parser.add_argument("--only-missing", action="store_true",
                        help="与 --rerun-tts 配合：只处理 mp3 缺失或小于 1KB 的片段")
    args = parser.parse_args()

    if not args.events_file and not args.job_id:
        parser.error("--events-file 或 --job-id 至少提供一个（--rerun-tts 时可只传 --job-id）")
    output_root = Path(args.output).resolve()
    job_id      = args.job_id or Path(args.events_file).stem
    events_path = Path(args.events_file).resolve() if args.events_file else None
    clips_dir   = Path(args.clips_dir).resolve()
    game_out    = output_root / job_id
    game_out.mkdir(parents=True, exist_ok=True)

    # ── --rerun-tts 分支：从已有 JSON 文本重新生成音频，不调 LLM ──────
    if args.rerun_tts:
        _run_rerun_tts(args, game_out, job_id, clips_dir)
        return

    gen = VideoCommentaryGenerator(
        text_commentary_api_key  = NEW_VOICE_COMMENTARY_API_KEY,
        text_commentary_base_url = NEW_VOICE_COMMENTARY_BASE_URL,
        text_commentary_model    = NEW_VOICE_COMMENTARY_MODEL,
        use_isolated_commentary_config=True,
    )

    if not events_path:
        parser.error("正常生成模式必须提供 --events-file")
    events_data: dict = json.loads(events_path.read_text(encoding="utf-8"))
    events: list[dict] = events_data.get("events", [])
    ball_evidence_by_event, ball_evidence_context = _load_ball_evidence(events, args.ball_analysis_root)
    ball_evidence_report_path = game_out / "ball_evidence_report.json"
    _write_ball_evidence_report(
        ball_evidence_report_path,
        events,
        ball_evidence_by_event,
        ball_evidence_context,
    )
    if args.evidence_only:
        print(f"[ok] 已写入逐拍证据报告：{ball_evidence_report_path}")
        return

    languages = ["en", "zh"] if args.lang == "both" else [args.lang]
    # 注意：vi 需要在 .env 里配置 OPENAI_TTS_API_KEY 才能走 TTS
    style_ids = args.styles

    # event_id → list index 的映射
    id_to_idx = {ev.get("event_id"): i for i, ev in enumerate(events)}

    indices = list(range(len(events)))
    if args.event_ids:
        indices = [id_to_idx[eid] for eid in args.event_ids if eid in id_to_idx]
    elif args.clip_range:
        lo, hi = args.clip_range
        indices = [i for i in indices if lo <= i < hi]

    print(f"\n{'='*56}")
    print(f"  run_simple_commentary  —  {job_id}")
    print(f"{'='*56}")
    print(f"  events : {events_path.name}  ({len(indices)} 条待处理)")
    print(f"  clips  : {clips_dir}")
    print(f"  lang   : {args.lang}   styles: {style_ids}")
    print(f"  no-tts : {args.no_tts}")
    print(f"  ball evidence : {ball_evidence_context.get('status')}  ({ball_evidence_report_path.name})")

    videos_dir = game_out / "videos"
    audio_dir  = game_out / "audio"
    if not args.no_tts:
        videos_dir.mkdir(exist_ok=True)
        audio_dir.mkdir(exist_ok=True)

    # 如果输出 JSON 已存在，以它为基底（保留其他事件的已有解说）
    # 否则以原始 events 为基底
    out_json = game_out / f"{job_id}_with_commentary.json"
    if out_json.exists():
        existing = json.loads(out_json.read_text(encoding="utf-8"))
        output_events: list[dict] = existing.get("events", list(events))
        print(f"  [info] 检测到已有输出 JSON，本次只更新指定事件，其余保留")
    else:
        output_events: list[dict] = list(events)

    for n, idx in enumerate(indices, start=1):
        ev = dict(output_events[idx])  # shallow copy, enrich in place
        output_events[idx] = ev

        ts_start = float(ev.get("event_start_timestamp") or 0)
        ts_end   = float(ev.get("event_end_timestamp") or 0)
        clip_path = _find_clip(clips_dir, ts_start, ts_end)

        if clip_path is None:
            print(f"\n  [{n}/{len(indices)}] event_id={ev.get('event_id')}  clip 未找到，跳过")
            ev["commentary"] = {"error": "clip_not_found"}
            continue

        duration = _ffprobe_duration(clip_path) or max(ts_end - ts_start, 1.0)
        print(f"\n  [{n}/{len(indices)}] event_id={ev['event_id']}  {clip_path.name}  ({duration:.1f}s)")

        commentary: dict[str, Any] = {
            "clip_file": clip_path.name,
            "duration":  round(duration, 2),
        }
        ball_evidence = ball_evidence_by_event.get(ev.get("event_id"))
        if ball_evidence:
            commentary["ball_tracking"] = {
                "status": ball_evidence.get("status"),
                "tracking_quality": ball_evidence.get("tracking_quality"),
                "provenance": ball_evidence.get("provenance"),
                "confirmed_fact_ids": ball_evidence.get("confirmed_fact_ids", []),
                "metrics": ball_evidence.get("metrics", {}),
            }

        for style_id in style_ids:
            style_meta  = COMMENTARY_STYLES.get(style_id, {})
            style_label = style_meta.get("label", style_id)

            for lang in languages:
                field_prefix = f"{style_id}_{lang}" if len(style_ids) > 1 else lang

                # ── 1. LLM 生成解说文本 ────────────────────────────────
                prompt = _build_prompt(ev, duration, style_id, lang, ball_evidence)
                print(f"    [gen][{style_label}/{lang}] LLM 调用…")
                t0 = time.time()
                try:
                    raw  = gen._call_text_llm(prompt)
                    text = _extract_text(raw, lang)
                except Exception as exc:
                    print(f"    [warn][{style_label}/{lang}] LLM 失败: {exc}")
                    text = ""
                print(f"    [{style_label}/{lang}] ({time.time()-t0:.1f}s) {text[:90]}")
                commentary[f"text_{field_prefix}"] = text

                if args.no_tts or not text or len(text.strip()) < 5:
                    continue

                # ── 2. TTS 整段生成（不切分）──────────────────────────
                # 优先从风格配置取，找不到则查 _LANG_VOICE_FALLBACK（用于 vi 等扩展语言）
                voice_cfg = style_meta.get(f"voice_{lang}") or _LANG_VOICE_FALLBACK.get(lang)
                style_audio_dir = audio_dir / style_id / lang
                style_audio_dir.mkdir(parents=True, exist_ok=True)
                audio_path = style_audio_dir / f"{clip_path.stem}.mp3"

                ok, elapsed = gen.generate_audio(text, str(audio_path), lang, voice_config=voice_cfg)
                if not ok:
                    continue
                commentary[f"audio_{field_prefix}"] = str(audio_path.relative_to(game_out))

                # ── 3. Mux 音频到视频 ──────────────────────────────────
                out_video = videos_dir / f"{clip_path.stem}_{style_id}_{lang}.mp4"
                mux_ok = VideoCommentaryGenerator.mux_audio_to_video(
                    str(clip_path), str(audio_path), str(out_video)
                )
                if mux_ok:
                    commentary[f"video_{field_prefix}"] = out_video.name

        ev["commentary"] = commentary

    # ── 写输出 JSON ────────────────────────────────────────────────────
    out_data = dict(events_data)
    out_data["events"] = output_events
    out_json.write_text(json.dumps(out_data, ensure_ascii=False, indent=2), encoding="utf-8")

    print(f"\n  [ok] 已写入: {out_json}")
    print(f"{'='*56}\n  完成\n{'='*56}\n")


if __name__ == "__main__":
    main()
