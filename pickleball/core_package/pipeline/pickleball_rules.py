"""
Pickleball-specific rule guards for commentary generation.

The analyzer log is useful for selecting the kind of clip we are looking at,
but it is not reliable enough to be used as narration content.  This module
turns log metadata into a small, explicit rule context:

- which kind of pickleball moment this likely is;
- which claims are safe to make;
- which claims should be avoided unless the visual model clearly sees them.

The final commentary is still generated from video, but this rule context keeps
the model from freely inventing a story around the point result.
"""

from __future__ import annotations

import re
from copy import deepcopy
from typing import Any


def _compact_text(value: Any) -> str:
    return re.sub(r"\s+", "", str(value or ""))


def _contains_any(text: str, terms: tuple[str, ...]) -> bool:
    return any(term in text for term in terms)


def _matching_terms(text: str, terms: tuple[str, ...]) -> list[str]:
    return [term for term in terms if term in text]


def _append_rule_candidate(
    candidates: list[dict],
    rule: dict,
    priority: int,
    raw: str,
    terms: tuple[str, ...] = (),
    event_type: str = "",
    required_event_type: str | None = None,
    always: bool = False,
) -> None:
    if required_event_type is not None and event_type != required_event_type:
        return

    hits = _matching_terms(raw, terms) if terms else []
    if not always and not hits:
        return

    score = priority + len(dict.fromkeys(hits)) * 10
    if required_event_type and event_type == required_event_type:
        score += 5

    rule = deepcopy(rule)
    rule["match_priority"] = priority
    rule["match_score"] = score
    rule["match_terms"] = list(dict.fromkeys(hits))
    rule["match_policy"] = "priority_plus_keyword_hits"
    candidates.append(rule)


def _base_rule(rule_id: str, label: str, phase: str, prompt: str) -> dict:
    return {
        "rule_id": rule_id,
        "label": label,
        "phase": phase,
        "prompt": prompt,
        "allowed_claims_zh": [],
        "forbidden_claims_zh": [],
        "forbidden_claims_en": [],
        "fallback_zh": "",
        "fallback_en": "",
    }


def build_pickleball_rule_context(ev: dict) -> dict:
    """
    Classify a pickleball clip into a conservative rule context.

    Matching is explicit and score-based, not first-hit wins.  This makes mixed
    raw_desc strings like “截击 + 庆祝 + 裁判” easier to route consistently.
    Higher priority rules win, then extra keyword hits break ties.
    """
    raw = _compact_text((ev or {}).get("raw_desc"))
    event_type = str((ev or {}).get("event_type") or "").lower()
    candidates: list[dict] = []

    rule = _base_rule(
        "score_official_call",
        "裁判判分/死球",
        "dead_ball_score",
        (
            "匹克球规则状态：裁判判分或死球后的下一分准备。"
            "只看视频确认是否已经无飞行球、是否正在判分；可以说这一分结束、裁判判分、双方准备下一分。"
            "禁止倒推前一拍如何得分，禁止补写发球、接发、相持、截击、下网、出界或制胜。"
        ),
    )
    rule["forbidden_claims_zh"] = ["发球后", "接发后", "连续相持", "网前截击", "回球下网", "回球出界", "制胜分"]
    rule["forbidden_claims_en"] = ["off the serve", "after the return", "rally", "volley winner", "into the net", "out of bounds", "winner"]
    rule["fallback_zh"] = "裁判这边已经示意给分，场上没活球了，马上转入下一分。"
    rule["fallback_en"] = "The official signals the point, there is no live ball, and both players get ready for the next one."
    _append_rule_candidate(
        candidates,
        rule,
        priority=125,
        raw=raw,
        terms=("裁判", "判罚", "判分", "得分判罚手势"),
        event_type=event_type,
        required_event_type="score",
    )

    rule = _base_rule(
        "score_after_point",
        "一分结束/下一分准备",
        "dead_ball_score",
        (
            "匹克球规则状态：画面很可能已经在这一分结束之后。"
            "只看视频确认球是否已落地或场上是否无飞行球；可以说这一分结束、球已落地、双方准备下一分。"
            "禁止补写看不见的发球、接发、上网、长相持、截击过程；也不要猜具体得分原因。"
        ),
    )
    rule["forbidden_claims_zh"] = ["发球后", "接发后", "迅速上网", "连续相持", "底线对拉", "网前截击", "回球下网", "回球出界", "制胜分"]
    rule["forbidden_claims_en"] = ["off the serve", "after the return", "moves in", "long rally", "baseline exchange", "volley", "into the net", "out of bounds", "winner"]
    rule["fallback_zh"] = "这分已经定下来了，场上没活球，双方马上准备下一分。"
    rule["fallback_en"] = "The ball is already down, the point is over, and both players reset for the next one."
    _append_rule_candidate(
        candidates,
        rule,
        priority=95,
        raw=raw,
        terms=("场上无飞行球", "死球间隙", "持球准备发球", "已落地停止飞行", "下一分准备", "回合结束", "得分后的调整"),
        event_type=event_type,
        required_event_type="score",
    )

    rule = _base_rule(
        "score_net_exchange",
        "网前处理/网前回合结束",
        "kitchen_exchange",
        (
            "匹克球规则状态：网前处理或网前回合结束。"
            "只围绕画面里清楚可见的网前动作说，常用词是网前、截击、低手处理、球落地、庆祝或这一分结束。"
            "禁止因为庆祝去编故事，尤其不要说未及回防、未能回接、没有反应。"
            "只有清楚看到球出界或下网，才能说出界或下网；否则只说这一分结束。"
        ),
    )
    rule["forbidden_claims_zh"] = ["未及回防", "未能回防", "未能成功回防", "未及回接", "未能回接", "未再回击", "未触球", "没有反应", "被迫失误"]
    rule["forbidden_claims_en"] = ["cannot recover", "fails to recover", "cannot get back", "fails to get back", "does not return", "does not touch", "no touch", "no response", "forced error"]
    rule["fallback_zh"] = "网前这一下已经拼出来了，最后还是这一边把这分拿住。"
    rule["fallback_en"] = "The kitchen-line exchange is handled cleanly, the action stops, and the point is over."
    _append_rule_candidate(
        candidates,
        rule,
        priority=105,
        raw=raw,
        terms=("低手截击", "网前", "截击", "庆祝"),
        event_type=event_type,
    )

    rule = _base_rule(
        "score_big_action",
        "大幅度击球",
        "big_action",
        (
            "匹克球规则状态：大幅度击球动作。"
            "重点说清楚击球动作本身和随后画面可见状态。"
            "如果看不清球落点，不要补写对手回接、下网、出界、制胜或未及回防；只保守说动作完成或这一分结束。"
        ),
    )
    rule["forbidden_claims_zh"] = ["对手回接", "回球下网", "回球未过网", "出界得分", "制胜分", "未及回防", "未能回防", "未触球", "后场大幅"]
    rule["forbidden_claims_en"] = ["the opponent returns", "into the net", "fails to clear", "out of bounds", "winner", "cannot recover", "fails to recover", "does not touch", "no touch", "from the backcourt"]
    rule["fallback_zh"] = "这一拍抡得够开，场上节奏一下收住，这分也跟着定下来了。"
    rule["fallback_en"] = "A big swing comes through, then the action settles and the point is over."
    _append_rule_candidate(
        candidates,
        rule,
        priority=90,
        raw=raw,
        terms=("腾空", "大幅度", "伸展", "挥拍", "扣杀"),
        event_type=event_type,
    )

    rule = _base_rule(
        "score_rally_end",
        "发球/底线相持后结束",
        "rally_end",
        (
            "匹克球规则状态：可能是发球或底线相持后的一分结束。"
            "按时间顺序描述看得清的发球、底线回合或动作停住；不要提前报结果。"
            "最后落点看不清时，只说动作停住或这一分结束，不要猜下网、出界或制胜。"
        ),
    )
    rule["forbidden_claims_zh"] = ["制胜分", "明显战术", "针对反手弱点"]
    rule["forbidden_claims_en"] = ["winner", "clear tactic", "targets the backhand weakness"]
    rule["fallback_zh"] = "双方先在底线顶了起来，最后这一拍定下来，这分也有归属了。"
    rule["fallback_en"] = "The exchange stays around the baseline, then the action stops and the point is over."
    _append_rule_candidate(
        candidates,
        rule,
        priority=85,
        raw=raw,
        terms=("发球", "底线", "相持", "多拍"),
        event_type=event_type,
    )

    if event_type == "score":
        rule = _base_rule(
            "score_general",
            "得分/一分结束",
            "point_end",
            (
                "匹克球规则状态：这可能是一分结束片段。"
                "score 只说明有得分或回合结束，不能说明怎么得分。"
                "只看视频选择一个最明显的关键事件；看不清结果时，只说这一分结束。"
            ),
        )
        rule["forbidden_claims_zh"] = ["制胜分", "回球下网", "回球出界", "未及回防", "未能回接"]
        rule["forbidden_claims_en"] = ["winner", "into the net", "out of bounds", "fails to recover", "fails to return"]
        rule["fallback_zh"] = "这一拍打完，胜负已经出来了，双方很快转入下一分。"
        rule["fallback_en"] = "The action stops, the point is over, and both players reset for the next one."
        _append_rule_candidate(
            candidates,
            rule,
            priority=40,
            raw=raw,
            terms=(),
            event_type=event_type,
            required_event_type="score",
            always=True,
        )

    if candidates:
        candidates.sort(key=lambda item: (item.get("match_score", 0), item.get("match_priority", 0), len(item.get("match_terms", []) or [])), reverse=True)
        return candidates[0]

    rule = _base_rule(
        "visual_general",
        "纯视觉通用",
        "unknown",
        (
            "匹克球规则状态：只看视频识别关键事件。"
            "不要补全看不到的发球、接发或回合起点；只说当前画面里最清楚的动作和状态。"
        ),
    )
    rule["fallback_zh"] = "双方先把这一拍对上了，场面随后收住。"
    rule["fallback_en"] = "Both players handle the visible exchange, and the action settles."
    rule["match_priority"] = 0
    rule["match_score"] = 0
    rule["match_terms"] = []
    rule["match_policy"] = "fallback_visual_general"
    return rule


def format_pickleball_rule_prompt(rule_context: dict) -> str:
    """Render a rule context into a compact prompt block."""
    if not rule_context:
        return ""
    parts = [
        f"事件规则：{rule_context.get('label', rule_context.get('rule_id', '通用'))}",
        str(rule_context.get("prompt") or "").strip(),
    ]
    forbidden_zh = [x for x in rule_context.get("forbidden_claims_zh", []) if x]
    forbidden_en = [x for x in rule_context.get("forbidden_claims_en", []) if x]
    if forbidden_zh:
        parts.append("中文禁止说法：" + "、".join(forbidden_zh))
    if forbidden_en:
        parts.append("English forbidden claims: " + "; ".join(forbidden_en))
    return "\n".join(part for part in parts if part)


def refine_pickleball_rule_context_with_broadcast_fact(
    rule_context: dict | None,
    broadcast_fact: dict | None,
) -> dict:
    """
    Let visual live-action evidence override a coarse score/dead-ball log route.

    Analyzer score clips can include the final rally before the point ends.  If
    the visual fact pass sees serve/rally/volley/big shot, the prompt should
    describe that process first instead of using a dead-ball-only rule.
    """
    rule = deepcopy(rule_context or {})
    fact = broadcast_fact or {}
    action = str(fact.get("key_action") or "").lower()
    live_actions = {"serve", "return", "baseline_rally", "kitchen_volley", "big_reach_shot"}
    if action not in live_actions:
        return rule
    if rule.get("phase") not in {"dead_ball_score", "point_end", "unknown", ""} and not str(rule.get("rule_id", "")).startswith("score"):
        return rule

    action_label = {
        "serve": "发球开始",
        "return": "接发处理",
        "baseline_rally": "底线相持",
        "kitchen_volley": "网前处理",
        "big_reach_shot": "大幅度击球",
    }.get(action, "回合进行")
    rule["rule_id"] = "visual_live_score_sequence"
    rule["label"] = f"视觉确认有比赛过程/{action_label}"
    rule["phase"] = "live_score_sequence"
    rule["prompt"] = (
        "视觉事实识别确认：这条 score clip 不是纯死球片段，前半段包含真实比赛过程。"
        f"优先按时间顺序描述{action_label}、球路或网前/底线处理，再在最后保守交代这一分结束。"
        "不要只说“场上无飞行球/双方准备下一分”。如果具体出界或下网不清楚，仍然不要猜丢分原因。"
    )
    forbidden_zh = list(rule.get("forbidden_claims_zh", []) or [])
    forbidden_en = list(rule.get("forbidden_claims_en", []) or [])
    for item in ["发球后", "接发后", "迅速上网", "连续相持", "底线对拉", "网前截击"]:
        if item in forbidden_zh:
            forbidden_zh.remove(item)
    for item in ["off the serve", "after the return", "moves in", "long rally", "baseline exchange", "volley"]:
        if item in forbidden_en:
            forbidden_en.remove(item)
    rule["forbidden_claims_zh"] = forbidden_zh
    rule["forbidden_claims_en"] = forbidden_en
    rule["fallback_zh"] = "前面先有实打实的对抗，后面这分才真正定下来。"
    rule["fallback_en"] = "The clip shows a live exchange first, then the action stops and the point is over."
    return rule


def build_pickleball_outcome_guard(timeline_notes: str, rule_context: dict | None = None) -> dict:
    """
    Infer whether the final point reason is safe to say.

    The guard is intentionally conservative: unless the timeline notes clearly
    show a concrete outcome, commentary may say the point is over but should not
    explain why it was won or lost.
    """
    notes = _compact_text(timeline_notes)
    rule_context = rule_context or {}
    guard = {
        "outcome": "unknown",
        "confidence": "low",
        "allow_reason": False,
        "prompt": (
            "得分原因置信度：低。可以说“这一分结束/球落地/动作停住/双方准备下一分”，"
            "但禁止解释为什么得分，禁止写下网、出界、制胜、未及回防、未能回接、被迫失误。"
        ),
        "forbidden_claims_zh": ["下网", "未过网", "出界", "制胜", "未及回防", "未能回防", "未及回接", "未能回接", "未再回击", "未触球", "被迫失误"],
        "forbidden_claims_en": ["into the net", "fails to clear", "out of bounds", "winner", "fails to recover", "cannot recover", "fails to return", "does not return", "does not touch", "forced error"],
    }

    if any(term in notes for term in ("出界", "界外", "outofbounds", "outofplay")):
        guard.update(
            outcome="ball_out",
            confidence="medium",
            allow_reason=True,
            prompt="得分原因置信度：中。只有最终解说也能从视频确认球出界时，才可以说“出界”；不要补写未及回防或心理反应。",
            forbidden_claims_zh=["下网", "未过网", "制胜", "未及回防", "未能回防", "未及回接", "未能回接", "未再回击", "未触球", "被迫失误"],
            forbidden_claims_en=["into the net", "fails to clear", "winner", "fails to recover", "cannot recover", "fails to return", "does not return", "does not touch", "forced error"],
        )
        return guard

    if any(term in notes for term in ("下网", "落网", "未过网", "net")):
        guard.update(
            outcome="ball_in_net",
            confidence="medium",
            allow_reason=True,
            prompt="得分原因置信度：中。只有最终解说也能从视频确认球下网或未过网时，才可以说“下网/未过网”；不要补写未及回防或心理反应。",
            forbidden_claims_zh=["出界", "制胜", "未及回防", "未能回防", "未及回接", "未能回接", "未再回击", "未触球", "被迫失误"],
            forbidden_claims_en=["out of bounds", "winner", "fails to recover", "cannot recover", "fails to return", "does not return", "does not touch", "forced error"],
        )
        return guard

    if any(term in notes for term in ("球落地", "已落地", "球已落地", "落地", "balllands", "ballisdown")):
        guard.update(
            outcome="ball_landed",
            confidence="medium",
            allow_reason=False,
            prompt=(
                "得分原因置信度：中低。可以说“球落地后这一分结束”，"
                "但若没有清楚界内/界外/下网，不要解释为制胜、出界、下网或对手没接到。"
            ),
        )
        return guard

    if rule_context.get("phase") == "dead_ball_score":
        guard.update(
            outcome="dead_ball",
            confidence="medium",
            allow_reason=False,
            prompt="得分原因置信度：中低。画面是死球/判分/下一分准备，可以说这一分结束或裁判判分，但禁止倒推得分原因。",
        )
        return guard

    return guard


def format_pickleball_outcome_guard_prompt(outcome_guard: dict | None) -> str:
    if not outcome_guard:
        return ""
    parts = [str(outcome_guard.get("prompt") or "").strip()]
    zh = [x for x in outcome_guard.get("forbidden_claims_zh", []) if x]
    en = [x for x in outcome_guard.get("forbidden_claims_en", []) if x]
    if zh:
        parts.append("低置信得分原因时，中文禁止：" + "、".join(zh))
    if en:
        parts.append("When the scoring reason is low-confidence, English must not say: " + "; ".join(en))
    return "\n".join(part for part in parts if part)


def merge_pickleball_outcome_guard_with_broadcast_fact(
    outcome_guard: dict | None,
    broadcast_fact: dict | None,
) -> dict:
    """
    Let a dedicated visual fact pass unlock concrete scoring reasons.

    Timeline notes are intentionally conservative.  If the second visual pass
    can specifically confirm out/net, allow that exact reason while keeping
    story-like explanations such as "failed to recover" forbidden.
    """
    guard = deepcopy(outcome_guard or {})
    fact = broadcast_fact or {}
    reason = str(fact.get("scoring_reason") or "").lower()
    confidence = str(fact.get("scoring_reason_confidence") or "").lower()
    if reason not in {"ball_out", "ball_in_net"} or confidence not in {"high", "medium"}:
        return guard

    guard["outcome"] = reason
    guard["confidence"] = confidence
    guard["allow_reason"] = True
    if reason == "ball_out":
        guard["prompt"] = (
            "得分原因置信度：中高。独立视觉事实识别已确认球出界，"
            "最终解说可以说“回球出界/球出界”，但仍禁止补写未及回防、没接到、心理反应或战术意图。"
        )
        allow_zh = {"出界", "回球出界", "球出界"}
        allow_en = {"out of bounds", "goes out", "sends the ball out", "ball goes out"}
    else:
        guard["prompt"] = (
            "得分原因置信度：中高。独立视觉事实识别已确认球下网或未过网，"
            "最终解说可以说“回球下网/未过网”，但仍禁止补写未及回防、没接到、心理反应或战术意图。"
        )
        allow_zh = {"下网", "未过网", "回球下网", "回球未过网"}
        allow_en = {"into the net", "fails to clear", "catches the net", "does not clear the net"}

    guard["forbidden_claims_zh"] = [
        item for item in guard.get("forbidden_claims_zh", [])
        if item not in allow_zh
    ]
    guard["forbidden_claims_en"] = [
        item for item in guard.get("forbidden_claims_en", [])
        if item not in allow_en
    ]
    return guard


def _color_label_from_context(text: str, anchor_terms: tuple[str, ...]) -> str:
    """
    Extract a simple visible player label around an anchor term.

    This intentionally returns visible clothing labels instead of names, because
    the analyzer clips usually do not provide reliable player identity fields.
    """
    if not text:
        return ""
    color_patterns = [
        ("白衣选手", ("白衣", "白色", "全白")),
        ("紫衣选手", ("紫衣", "浅紫", "淡紫", "紫色", "lavender", "purple")),
        ("近端选手", ("近端",)),
        ("远端选手", ("远端",)),
    ]
    for anchor in anchor_terms:
        idx = text.find(anchor)
        if idx < 0:
            continue
        window = text[max(0, idx - 80): idx + 80]
        if anchor in {"庆祝", "举拍", "举起双臂", "面带笑容"}:
            negative_markers = ("未见", "没有", "无明确", "不可见", "not visible", "no clear", "no celebration")
            if any(marker in window.lower() for marker in negative_markers):
                continue
        if anchor in {"准备发球", "发球者手中", "持球"}:
            negative_markers = ("未见", "没有", "无明确", "不可见", "not visible", "no clear")
            if any(marker in window.lower() for marker in negative_markers):
                continue
        for label, markers in color_patterns:
            if any(marker in window for marker in markers):
                return label
    return ""


def _side_label(side: str, lang: str = "zh") -> str:
    side = str(side or "unknown").lower()
    zh = {
        "white": "白衣选手",
        "lavender": "紫衣选手",
        "near": "近端选手",
        "far": "远端选手",
        "unknown": "",
    }
    en = {
        "white": "the player in white",
        "lavender": "the player in lavender",
        "near": "the near-side player",
        "far": "the far-side player",
        "unknown": "",
    }
    return (en if lang == "en" else zh).get(side, "")


def _identity_label(color: str, side: str, lang: str = "zh") -> str:
    color = str(color or "unknown").lower()
    side = str(side or "unknown").lower()
    color_label = _side_label(color, lang)
    if color_label:
        return color_label
    return _side_label(side, lang)


def _identity_mode_from_label(label: str) -> str:
    label = str(label or "")
    if "白衣" in label or "紫衣" in label or "white" in label.lower() or "lavender" in label.lower():
        return "color"
    if "近端" in label or "远端" in label or "near-side" in label.lower() or "far-side" in label.lower():
        return "side"
    if re.search(r"[A-Za-z]", label):
        return "name"
    return "unknown"


def _identity_aliases(color: str, side: str, lang: str = "zh") -> list[str]:
    color = str(color or "unknown").lower()
    side = str(side or "unknown").lower()
    aliases: list[str] = []
    if lang == "zh":
        if color == "white":
            aliases.extend(["白衣选手", "白衣方", "白方", "白衣"])
        elif color == "lavender":
            aliases.extend(["紫衣选手", "紫衣方", "紫方", "紫衣", "粉衣选手", "粉衣方", "粉方", "粉衣"])
        if side == "near":
            aliases.extend(["近端选手", "近端", "近侧选手", "近侧"])
        elif side == "far":
            aliases.extend(["远端选手", "远端", "远侧选手", "远侧"])
    else:
        if color == "white":
            aliases.extend(["the player in white", "white side", "white"])
        elif color == "lavender":
            aliases.extend(["the player in lavender", "lavender side", "lavender", "purple side", "purple"])
        if side == "near":
            aliases.extend(["the near-side player", "near-side player", "near side", "near-side"])
        elif side == "far":
            aliases.extend(["the far-side player", "far-side player", "far side", "far-side"])
    return aliases


def _rewrite_identity_mentions(text: str, mapping: dict[str, str] | None, lang: str) -> str:
    text = str(text or "")
    mapping = mapping or {}
    if not text or not mapping:
        return text
    items = sorted(
        ((str(alias or ""), str(target or "")) for alias, target in mapping.items() if alias and target),
        key=lambda kv: len(kv[0]),
        reverse=True,
    )
    if lang == "zh":
        for alias, target in items:
            text = text.replace(alias, target)
        return text

    for alias, target in items:
        pattern = re.compile(rf"\b{re.escape(alias)}\b", flags=re.IGNORECASE)
        text = pattern.sub(target, text)
    return text


def _opposite_side(side: str) -> str:
    side = str(side or "unknown").lower()
    if side == "white":
        return "lavender"
    if side == "lavender":
        return "white"
    if side == "near":
        return "far"
    if side == "far":
        return "near"
    return "unknown"


def build_pickleball_broadcast_modules(
    ev: dict,
    timeline_notes: str = "",
    rule_context: dict | None = None,
    outcome_guard: dict | None = None,
    broadcast_fact: dict | None = None,
) -> dict:
    """
    Build a compact, non-narrative checklist of broadcast modules.

    The final prompt uses this as a checklist, not as wording to copy.  The goal
    is to preserve basic sports-broadcast information such as phase, visible
    server/next server, and visible scoring-side cues without turning every line
    into the same template.
    """
    notes = str(timeline_notes or "")
    # Log text is intentionally not used as module content.  It can route the
    # event type, but serve/scoring/reason modules must come from visual passes
    # (timeline notes or broadcast_fact) to avoid log-induced narration.
    combined = notes + "\n" + str((broadcast_fact or {}).get("evidence") or "")
    compact = _compact_text(combined)
    rule_context = rule_context or {}
    outcome_guard = outcome_guard or {}
    broadcast_fact = broadcast_fact or {}

    modules: dict[str, Any] = {
        "phase": rule_context.get("label") or "通用",
        "key_action": "",
        "current_server": "",
        "current_server_name": "",
        "next_server": "",
        "next_server_name": "",
        "scoring_side": "",
        "winner_player_name": "",
        "losing_side": "",
        "losing_player_name": "",
        "scoring_reason": "",
        "winner_fact": "unknown",
        "winner_confidence": "unknown",
        "reason_fact": "unknown",
        "reason_confidence": "unknown",
        "scoring_side_confidence": "unknown",
        "scoring_reason_confidence": "unknown",
        "can_say_scoring_side": False,
        "can_say_scoring_reason": False,
        "current_server_wording": "",
        "serve_wording": "",
        "score_wording": "",
        "reason_wording": "",
        "score_text_visible": "",
        "score_text_confidence": "unknown",
        "can_say_score_text": False,
        "score_text_wording": "",
        "score_after_text": "",
        "score_after_confidence": "unknown",
        "side_out_flag": False,
        "is_game_point": False,
        "is_match_point": False,
        "is_game_won": False,
        "is_match_won": False,
        "games_to_win": 2,
        "best_of": 3,
        "identity_mode": "unknown",
        "identity_rewrite_map_zh": {},
        "identity_rewrite_map_en": {},
        "avoid": [
            "不要把“下一分发球准备方”自动说成本分得分方，除非画面同时有庆祝/裁判判分/球落地后的明确得分状态。",
            "不要为了模块完整而每条都固定写“谁发球、谁得分”；只在信息清楚时自然带出。",
            "不要把走动、站姿、表情、裁判道具、回位放松写成主体内容，除非它们就是判分或庆祝动作本身。",
        ],
    }

    current_server_color = str(broadcast_fact.get("current_server_color") or "unknown").lower()
    current_server_side = str(broadcast_fact.get("current_server_side") or "unknown").lower()
    next_server_color = str(broadcast_fact.get("next_server_color") or "unknown").lower()
    next_server_side = str(broadcast_fact.get("next_server_side") or "unknown").lower()
    scorer_color = str(broadcast_fact.get("scoring_color") or "unknown").lower()
    scorer_side = str(broadcast_fact.get("scoring_side") or "unknown").lower()
    loser_color = str(broadcast_fact.get("losing_color") or "unknown").lower()
    loser_side = str(broadcast_fact.get("losing_side") or "unknown").lower()
    winner_fact = str(broadcast_fact.get("winner_fact") or "unknown").lower()
    winner_conf = str(broadcast_fact.get("winner_confidence") or "unknown").lower()
    reason_fact = str(broadcast_fact.get("reason_fact") or broadcast_fact.get("scoring_reason") or "unknown").lower()
    reason_conf = str(broadcast_fact.get("reason_confidence") or broadcast_fact.get("scoring_reason_confidence") or "unknown").lower()
    key_action_fact = str(broadcast_fact.get("key_action") or "unknown").lower()
    score_text_visible = str(broadcast_fact.get("score_text_visible") or "unknown").strip()
    score_text_conf = str(broadcast_fact.get("score_confidence") or "unknown").lower()
    current_server_name = str(broadcast_fact.get("current_server_name") or "").strip()
    scorebook_current_server_name = str(broadcast_fact.get("scorebook_current_server_name") or "").strip()
    next_server_name = str(broadcast_fact.get("next_server_name") or "").strip()
    scorebook_next_server_name = str(broadcast_fact.get("scorebook_next_server_name") or "").strip()
    winner_player_name = str(
        broadcast_fact.get("winner_player_name")
        or broadcast_fact.get("scoring_player_name")
        or ""
    ).strip()
    losing_player_name = str(broadcast_fact.get("losing_player_name") or "").strip()
    score_after_text = str(broadcast_fact.get("score_after_text") or "").strip()
    score_after_conf = str(broadcast_fact.get("score_after_confidence") or "unknown").lower()
    side_out_flag = bool(broadcast_fact.get("side_out_flag"))
    clip_event_type = str(ev.get("clip_event_type") or ev.get("event_type") or ev.get("event") or "").strip().lower()
    is_game_point = bool(broadcast_fact.get("is_game_point"))
    is_match_point = bool(broadcast_fact.get("is_match_point"))
    is_game_won = bool(broadcast_fact.get("is_game_won"))
    is_match_won = bool(broadcast_fact.get("is_match_won"))
    games_to_win = int(broadcast_fact.get("games_to_win") or 2)
    best_of = int(broadcast_fact.get("best_of") or 3)

    modules["is_game_point"] = is_game_point
    modules["is_match_point"] = is_match_point
    modules["is_game_won"] = is_game_won
    modules["is_match_won"] = is_match_won
    modules["games_to_win"] = games_to_win
    modules["best_of"] = best_of

    preferred_identity_mode = "unknown"
    if winner_player_name and winner_conf in {"medium", "high"}:
        preferred_identity_mode = "name"
    elif current_server_name and key_action_fact == "serve":
        preferred_identity_mode = "name"
    elif next_server_name and (side_out_flag or key_action_fact in {"point_over", "official_call", "celebration"}):
        preferred_identity_mode = "name"
    elif any(value != "unknown" for value in (scorer_color, current_server_color, next_server_color)):
        preferred_identity_mode = "color"
    elif any(value != "unknown" for value in (scorer_side, current_server_side, next_server_side)):
        preferred_identity_mode = "side"

    def _preferred_identity_label(color: str, side: str, name: str, allow_name_fallback: bool = True) -> str:
        name = str(name or "").strip()
        if preferred_identity_mode == "name":
            return name
        if preferred_identity_mode == "color":
            label = _identity_label(color, "", "zh")
            return label or (name if allow_name_fallback else "")
        if preferred_identity_mode == "side":
            label = _identity_label("", side, "zh")
            return label or (name if allow_name_fallback else "")
        label = _identity_label(color, side, "zh")
        return label or (name if allow_name_fallback else "")

    if preferred_identity_mode != "unknown":
        modules["identity_mode"] = preferred_identity_mode

    def _register_identity_rewrites(name: str, color: str, side: str) -> None:
        name = str(name or "").strip()
        if not name:
            return
        for alias in _identity_aliases(color, side, "zh"):
            modules["identity_rewrite_map_zh"][alias] = name
        for alias in _identity_aliases(color, side, "en"):
            modules["identity_rewrite_map_en"][alias] = name

    if key_action_fact in {"serve", "return", "baseline_rally", "kitchen_volley", "big_reach_shot", "official_call", "point_over", "celebration"}:
        modules["key_action"] = {
            "serve": "当前发球",
            "return": "接发处理",
            "baseline_rally": "底线相持",
            "kitchen_volley": "网前处理",
            "big_reach_shot": "大幅度击球",
            "official_call": "裁判判分",
            "point_over": "一分结束",
            "celebration": "得分后庆祝",
        }[key_action_fact]

    current_server_label = ""
    can_say_current_server = False
    current_server_name_for_modules = current_server_name or scorebook_current_server_name
    if key_action_fact == "serve" and current_server_name_for_modules and (
        current_server_color != "unknown" or current_server_side != "unknown"
    ):
        current_server_label = _preferred_identity_label(
            current_server_color,
            current_server_side,
            current_server_name_for_modules,
        )
    if current_server_label:
        can_say_current_server = True
        modules["current_server"] = current_server_label
        modules["identity_mode"] = _identity_mode_from_label(current_server_label)
        modules["current_server_wording"] = (
            f"画面支持说“这一分由{current_server_label}发球”或“{current_server_label}发球后进入这一拍”；"
            "只有片段确实从发球开始或发球动作清楚时才使用。"
        )

    next_server_name_for_modules = next_server_name or scorebook_next_server_name
    next_server_label = _preferred_identity_label(
        next_server_color,
        next_server_side,
        next_server_name_for_modules,
    )
    if next_server_label:
        modules["next_server"] = next_server_label
        if modules["identity_mode"] == "unknown":
            modules["identity_mode"] = _identity_mode_from_label(next_server_label)
        modules["serve_wording"] = (
            f"画面支持说“下一分由{next_server_label}准备发球”或“{next_server_label}持球准备下一分”；"
            "不要改写成上一分由他/她发球。"
        )

    scorer_label = _preferred_identity_label(
        scorer_color,
        scorer_side,
        winner_player_name,
        allow_name_fallback=True,
    )
    if scorer_label and winner_conf in {"high", "medium"}:
        modules["scoring_side"] = scorer_label
        # TODO: scorer_color is still color-based CV evidence before player-ID mapping.
        # Keep the normalized winner_fact side-based when we have to fall back.
        modules["winner_fact"] = winner_fact if winner_fact != "unknown" else scorer_side
        modules["winner_confidence"] = winner_conf
        modules["scoring_side_confidence"] = winner_conf
        modules["can_say_scoring_side"] = True
        modules["side_out_flag"] = side_out_flag
        if modules["identity_mode"] == "unknown":
            modules["identity_mode"] = _identity_mode_from_label(scorer_label)
        if side_out_flag:
            modules["score_wording"] = (
                f"优先说“{scorer_label}拿回发球权”或“{scorer_label}这一拍拿住了，发球权换过去”；"
                "不要把 side-out 误说成直接加分。"
            )
        else:
            modules["score_wording"] = (
                f"优先说“{scorer_label}拿下这一分”或“{scorer_label}把这分收下”；也可以顺带说“{scorer_label}这一分后庆祝”；"
                "如果得分原因模块为空，就不要解释具体怎么得分。"
            )

    loser_label = _preferred_identity_label(
        loser_color,
        loser_side,
        losing_player_name,
        allow_name_fallback=True,
    )
    if loser_label:
        modules["losing_side"] = loser_label

    if preferred_identity_mode == "name":
        _register_identity_rewrites(winner_player_name, scorer_color, scorer_side)
        _register_identity_rewrites(losing_player_name, loser_color, loser_side)

    if score_after_text and score_after_conf == "high":
        modules["score_after_text"] = score_after_text
        modules["score_after_confidence"] = score_after_conf
        if score_text_visible.lower() == "unknown":
            modules["score_text_visible"] = score_after_text
            modules["score_text_confidence"] = score_after_conf
            modules["can_say_score_text"] = True
            modules["score_text_wording"] = f"如果文案长度允许，可以自然带一句“比分来到 {score_after_text}”。"
    elif score_text_visible and score_text_visible.lower() != "unknown" and score_text_conf == "high":
        modules["score_text_visible"] = score_text_visible
        modules["score_text_confidence"] = score_text_conf
        modules["can_say_score_text"] = True
        modules["score_text_wording"] = f"如果文案长度允许，可以自然带一句“比分来到 {score_text_visible}”。"

    if reason_fact in {"ball_out", "ball_in_net"} and reason_conf == "high":
        modules["scoring_reason"] = reason_fact
        modules["reason_fact"] = reason_fact
        modules["reason_confidence"] = reason_conf
        modules["scoring_reason_confidence"] = reason_conf
        modules["can_say_scoring_reason"] = True
        if reason_fact == "ball_out":
            reason_text = f"{loser_label}回球出界" if loser_label else "回球出界"
            modules["reason_wording"] = f"画面支持说“{reason_text}”，这是高价值信息，优先于走动/站位等低价值细节。"
        else:
            reason_text = f"{loser_label}回球下网" if loser_label else "回球下网或未过网"
            modules["reason_wording"] = f"画面支持说“{reason_text}”，这是高价值信息，优先于走动/站位等低价值细节。"

    if _contains_any(compact, ("裁判", "判分", "判罚")):
        modules["key_action"] = "裁判判分/死球后准备"
    elif _contains_any(compact, ("低手截击", "网前", "截击")):
        modules["key_action"] = "网前处理"
    elif _contains_any(compact, ("大幅", "腾空", "挥拍", "扣杀")):
        modules["key_action"] = "大幅度击球"
    elif _contains_any(compact, ("发球", "接发", "底线", "相持")):
        modules["key_action"] = "发球或底线回合"
    elif _contains_any(compact, ("无飞行球", "球已落地", "已落地", "落地")):
        modules["key_action"] = "一分结束/无飞行球"

    if _contains_any(compact, ("准备发球", "发球者手中", "持球")) and not modules["next_server"]:
        modules["next_server"] = "持球一侧"
        modules["serve_wording"] = "画面只支持说“持球一侧准备下一分发球”，不要猜具体颜色或上一分发球方。"

    if modules["can_say_scoring_reason"]:
        modules["avoid"].append("得分原因已经由独立视觉事实确认，最终口播要优先说清楚，不要被无关细节挤掉。")
    elif outcome_guard.get("allow_reason"):
        modules["avoid"].append("若说具体得分原因，仍需和视频画面一致，不要只凭模块信息补剧情。")
    else:
        modules["avoid"].append("得分原因低置信时，只能说这一分结束/球落地/庆祝/准备下一分，不要解释为什么得分。")
        if modules["scoring_side"] and modules["losing_side"] and not modules["reason_wording"]:
            modules["reason_wording"] = (
                f"具体出界/下网原因未确认；可以说“{modules['losing_side']}最后一拍后，"
                f"{modules['scoring_side']}拿下这一分”，但不要写成出界、下网或未及回防。"
            )
    modules["can_say_current_server"] = can_say_current_server
    modules["current_server_name"] = current_server_name_for_modules if can_say_current_server else ""
    modules["next_server_name"] = next_server_name_for_modules
    modules["winner_player_name"] = winner_player_name
    modules["losing_player_name"] = losing_player_name
    return modules


def format_pickleball_broadcast_modules_prompt(modules: dict | None) -> str:
    if not modules:
        return ""
    lines = [
        f"阶段模块：{modules.get('phase') or '未确定'}",
    ]
    if modules.get("key_action"):
        lines.append(f"关键动作模块：{modules['key_action']}")
    if modules.get("current_server_wording"):
        lines.append(f"当前发球模块：{modules['current_server_wording']}")
    if modules.get("serve_wording"):
        lines.append(f"发球信息模块：{modules['serve_wording']}")
    if modules.get("score_wording"):
        lines.append(f"得分方模块：{modules['score_wording']}")
    if modules.get("score_text_wording"):
        lines.append(f"比分模块：{modules['score_text_wording']}")
    if modules.get("reason_wording"):
        lines.append(f"丢分原因模块：{modules['reason_wording']}")
    avoid = [x for x in modules.get("avoid", []) if x]
    if avoid:
        lines.append("模块使用限制：" + "；".join(avoid))
    lines.append(
        "时序限制：如果发球信息模块写的是“下一分/准备下一分”，它只能放在这一分结束之后，不能作为当前回合开头。"
    )
    if modules.get("score_wording") and modules.get("can_say_scoring_side"):
        lines.append("优先带出：必须自然带出得分方，例如“白衣方拿下这一分”；如果原因未确认，不要继续解释成出界或下网。")
    if modules.get("reason_wording") and modules.get("can_say_scoring_reason"):
        lines.append("最高优先级：如果丢分原因模块存在，最终解说必须自然带出该原因；不要用站位、走动、回位等低价值细节替代它。")
    elif modules.get("reason_wording"):
        lines.append("优先带出：可以交代得分方和失分方的最后一拍关系，但具体出界/下网原因未确认时不要硬说原因。")
    elif modules.get("current_server_wording"):
        lines.append("优先带出：如果画面确实从发球开始，可以自然带出当前发球方；不要把下一分准备发球方写成当前发球方。")
    elif modules.get("serve_wording"):
        lines.append("优先带出：可以在句尾自然带出下一分发球准备方，例如“紫衣方持球准备下一分”。")
    lines.append(
        "表达方式：把这些模块自然融入一条口播里，句式要变化；不要每条都按“谁发球、谁得分、怎么结束”的固定顺序模板化。"
    )
    return "\n".join(lines)


def _has_any_claim(text: str, claims: list[str]) -> bool:
    lower = text.lower()
    return any(claim and claim.lower() in lower for claim in claims)


def _phase_is_dead_ball(rule: dict | None) -> bool:
    rule = rule or {}
    phase = str(rule.get("phase") or "")
    rule_id = str(rule.get("rule_id") or "")
    return phase == "dead_ball_score" or rule_id in {"score_after_point", "score_official_call"}


def _looks_like_live_rally_zh(text: str) -> bool:
    return _has_any_claim(
        text,
        [
            "发球",
            "接发",
            "第三拍",
            "上网",
            "底线",
            "后场",
            "网前",
            "截击",
            "对搓",
            "快打",
            "相持",
            "压前",
            "回球",
            "厨房线",
        ],
    )


def _looks_like_live_rally_en(text: str) -> bool:
    return _has_any_claim(
        text,
        [
            " serves",
            "serve ",
            "return",
            "receives",
            "third shot",
            "moves in",
            "baseline",
            "backcourt",
            "kitchen",
            "volley",
            "exchange",
            "rally",
            "hands battle",
            "drive",
            "drop",
        ],
    )


def _looks_generic_placeholder(text: str, lang: str) -> bool:
    text = (text or "").strip()
    lowered = text.lower()
    if not text:
        return True
    if lang == "zh":
        generic_terms = ["球落地", "这一分结束", "准备下一分", "这分最后还是定下来了"]
        action_terms = ["发球", "接发", "底线", "网前", "截击", "对搓", "快打", "判分", "庆祝", "厨房线", "提速", "压线"]
        return any(term in text for term in generic_terms) and not any(term in text for term in action_terms)
    generic_terms = [
        "point is over",
        "player with the ball",
        "reset for the next one",
        "the official call leads into the next-point reset",
        "gets ready for the next serve",
    ]
    action_terms = [
        "serve",
        "return",
        "baseline",
        "kitchen",
        "volley",
        "exchange",
        "drive",
        "drop",
        "hands",
        "official",
        "signals the point",
    ]
    return any(term in lowered for term in generic_terms) and not any(term in lowered for term in action_terms)


def _normalize_zh_by_rule(text: str, rule: dict) -> str:
    text = (text or "").strip()
    if not text:
        return text

    rule_id = rule.get("rule_id", "")
    forbidden = list(rule.get("forbidden_claims_zh", []) or [])
    generic_forbidden = ["未及回防", "未能回防", "未能成功回防", "未及回接", "未能回接", "未再回击", "未触球", "没有反应"]
    if _has_any_claim(text, forbidden + generic_forbidden):
        return rule.get("fallback_zh") or "这一分结束，双方准备下一分。"

    if _phase_is_dead_ball(rule):
        live_terms = ["发球后", "接发后", "迅速上网", "连续相持", "底线对拉", "网前截击", "截击施压"]
        result_terms = ["回球下网", "回球出界", "打出制胜", "制胜分"]
        if _has_any_claim(text, live_terms + result_terms) or _looks_like_live_rally_zh(text):
            return rule.get("fallback_zh") or "这一分已经结束，双方准备下一分。"

    if rule_id in {"score_big_action", "score_general"}:
        high_risk_terms = ["回球下网", "回球未过网", "出界得分", "打出制胜", "制胜分", "对手回接", "后场大幅"]
        if _has_any_claim(text, high_risk_terms):
            return rule.get("fallback_zh") or "动作完成后，这一分结束。"

    return text


def _repair_zh_live_commentary(text: str) -> str:
    text = (text or "").strip()
    if not text:
        return text

    replacements = {
        "这段先出现一拍比赛处理": "前面这拍已经对上了",
        "画面里双方围绕当前这一拍完成处理": "双方先把这一拍对上",
        "双方围绕底线完成这一拍处理": "双方先在底线顶了几拍",
        "双方在网前完成这拍处理": "网前已经拼起来了",
        "画面里完成了一拍大幅度击球": "这一拍直接抡开了",
        "这一拍进入接发表现": "接发这一下先顶住了",
        "动作停住后，这一分结束": "这一拍打完，这分也定了",
        "随后动作停住，这一分结束": "这分也跟着定下来了",
        "最后动作停住，这一分结束": "最后这分定下来了",
        "场上已没有飞行球": "场上已经没活球了",
        "这一分已经结束": "这分已经定下来了",
        "这一分结束": "这分定下来了",
    }
    for old, new in replacements.items():
        text = text.replace(old, new)

    text = re.sub(r"^画面里", "", text)
    text = re.sub(r"^这段", "", text)
    text = re.sub(r"^随后", "", text)
    text = re.sub(r"^然后", "", text)
    text = re.sub(r"(?<!网前)完成这拍处理", "先把这一拍打出来", text)
    text = re.sub(r"完成处理", "打出来", text)
    text = re.sub(r"动作停住", "场面收住", text)
    text = re.sub(r"比赛转入下一分", "比赛马上转入下一分", text)
    text = re.sub(r"[，,]{2,}", "，", text)
    text = text.strip("，,、；; ")

    if re.search(r"(前面这拍已经对上了|双方先把这一拍对上|双方先在底线顶了几拍|网前已经拼起来了|这一拍直接抡开了|接发这一下先顶住了)$", text):
        text += "。"

    if not re.search(r"[。！？!?]$", text):
        if re.search(r"(漂亮|这一下|机会来了|直接收下|打成了|拿下了|拿住了|定下来了|给分了)$", text):
            text += "！"
        else:
            text += "。"

    return text


def _normalize_en_by_rule(text: str, rule: dict) -> str:
    text = (text or "").strip()
    if not text:
        return text

    rule_id = rule.get("rule_id", "")
    forbidden = list(rule.get("forbidden_claims_en", []) or [])
    generic_forbidden = ["fails to recover", "cannot recover", "fails to get back", "cannot get back", "fails to return", "does not return", "does not touch", "no touch", "no response"]
    if _has_any_claim(text, forbidden + generic_forbidden):
        return rule.get("fallback_en") or "The point is over, and both players reset for the next one."

    if _phase_is_dead_ball(rule):
        live_terms = ["off the serve", "after the return", "moves in", "long rally", "baseline exchange", "volley pressure"]
        result_terms = ["into the net", "out of bounds", "winner"]
        if _has_any_claim(text, live_terms + result_terms) or _looks_like_live_rally_en(text):
            return rule.get("fallback_en") or "The point is already over, and both players reset for the next one."

    if rule_id in {"score_big_action", "score_general"}:
        high_risk_terms = ["into the net", "fails to clear", "out of bounds", "winner", "the opponent returns"]
        if _has_any_claim(text, high_risk_terms):
            return rule.get("fallback_en") or "The shot is completed, the action settles, and the point is over."

    return text


def validate_pickleball_commentaries(commentaries: dict, rule_context: dict | None) -> dict:
    """
    Apply rule-based conservative fallbacks to generated commentary.

    The function preserves style labels and only touches zh/en text when a claim
    violates the selected pickleball rule context.
    """
    if not rule_context or not isinstance(commentaries, dict):
        return commentaries

    cleaned = deepcopy(commentaries)
    for style_id, payload in cleaned.items():
        if not isinstance(payload, dict):
            continue
        if "zh" in payload:
            payload["zh"] = _normalize_zh_by_rule(str(payload.get("zh") or ""), rule_context)
        if "en" in payload:
            payload["en"] = _normalize_en_by_rule(str(payload.get("en") or ""), rule_context)
    return cleaned


def validate_pickleball_commentaries_with_outcome_guard(
    commentaries: dict,
    rule_context: dict | None,
    outcome_guard: dict | None,
) -> dict:
    """Apply both the event rule guard and the scoring-reason guard."""
    effective_rule = deepcopy(rule_context or {})
    if outcome_guard and outcome_guard.get("allow_reason"):
        outcome = outcome_guard.get("outcome")
        if outcome == "ball_out":
            allow_zh = {"回球出界", "出界得分", "出界"}
            allow_en = {"out of bounds", "goes out", "sends the ball out", "ball goes out"}
        elif outcome == "ball_in_net":
            allow_zh = {"回球下网", "回球未过网", "下网", "未过网"}
            allow_en = {"into the net", "fails to clear", "catches the net", "does not clear the net"}
        else:
            allow_zh = set()
            allow_en = set()
        if allow_zh:
            effective_rule["forbidden_claims_zh"] = [
                item for item in effective_rule.get("forbidden_claims_zh", [])
                if item not in allow_zh
            ]
        if allow_en:
            effective_rule["forbidden_claims_en"] = [
                item for item in effective_rule.get("forbidden_claims_en", [])
                if item not in allow_en
            ]
    cleaned = validate_pickleball_commentaries(commentaries, effective_rule)
    if not outcome_guard or not isinstance(cleaned, dict):
        return cleaned
    guard_rule = {
        "rule_id": "outcome_guard",
        "phase": (rule_context or {}).get("phase", ""),
        "fallback_zh": _fallback_zh_for_outcome_guard(outcome_guard, rule_context),
        "fallback_en": _fallback_en_for_outcome_guard(outcome_guard, rule_context),
        "forbidden_claims_zh": outcome_guard.get("forbidden_claims_zh", []),
        "forbidden_claims_en": outcome_guard.get("forbidden_claims_en", []),
    }
    return validate_pickleball_commentaries(cleaned, guard_rule)


def _style1_zh_action_prefix(modules: dict) -> str:
    key_action = str(modules.get("key_action") or "").strip()
    current_server = str(modules.get("current_server") or "").strip()
    if current_server and ("发球" in key_action or "serve" in key_action.lower()):
        return f"{current_server}发球一出来，两边先对上了"
    if "接发" in key_action or "return" in key_action.lower():
        return "接发这一下先顶住了"
    if "网前" in key_action or "kitchen" in key_action.lower():
        return "网前已经拼起来了"
    if "底线" in key_action or "baseline" in key_action.lower() or "发球或底线回合" in key_action:
        return "底线先顶起来了"
    if "大幅度击球" in key_action or "big" in key_action.lower():
        return "这一下直接抡开了"
    if "裁判" in key_action or "official" in key_action.lower():
        return "裁判这边已经有动作了"
    return "前面这几拍先打起来了"


def _style1_zh_outcome_phrase(modules: dict) -> str:
    key_action = str(modules.get("key_action") or "").strip()
    scoring_side = str(modules.get("scoring_side") or "").strip()
    losing_side = str(modules.get("losing_side") or "").strip()
    can_score = bool(modules.get("can_say_scoring_side"))
    can_reason = bool(modules.get("can_say_scoring_reason"))
    reason = str(modules.get("reason_fact") or modules.get("scoring_reason") or "").strip()
    side_out_flag = bool(modules.get("side_out_flag"))

    if can_reason and reason == "ball_out":
        if losing_side and scoring_side:
            return f"漂亮，{losing_side}这一下打出界了，{scoring_side}把这分收下"
        if losing_side:
            return f"漂亮，{losing_side}这一下出界了"
        return "漂亮，这一下直接打出界了"
    if can_reason and reason == "ball_in_net":
        if losing_side and scoring_side:
            return f"这一下压得够狠，{losing_side}回球下网，{scoring_side}把这分收下"
        if losing_side:
            return f"这一下压得很低，{losing_side}回球下网"
        return "这一下压得很低，最后回球下网了"
    if can_score and scoring_side and side_out_flag:
        if "网前" in key_action or "kitchen" in key_action.lower():
            return f"网前这波拼下来，{scoring_side}把发球权抢回来了"
        if "发球" in key_action or "接发" in key_action or "底线" in key_action:
            return f"这一下顶住了，{scoring_side}把发球权抢回来了"
        return f"这边先把节奏拿住，{scoring_side}拿回发球权"
    if can_score and scoring_side:
        if "网前" in key_action or "kitchen" in key_action.lower():
            return f"漂亮，{scoring_side}把这分收下"
        if "大幅度击球" in key_action or "big" in key_action.lower():
            return f"这一下太果断了，{scoring_side}直接把这分收下"
        if "底线" in key_action or "baseline" in key_action.lower() or "发球或底线回合" in key_action:
            return f"顶住了，{scoring_side}把这分拿住"
        if "裁判" in key_action or "official" in key_action.lower():
            return f"这分给到{scoring_side}"
        return f"这一下打出来了，{scoring_side}把这分收下"
    return ""


def _safe_broadcast_text(modules: dict, lang: str, style_id: str | None = None) -> str:
    key_action = str(modules.get("key_action") or "").strip()
    current_server = str(modules.get("current_server") or "").strip()
    next_server = str(modules.get("next_server") or "").strip()
    scoring_side = str(modules.get("scoring_side") or "").strip()
    losing_side = str(modules.get("losing_side") or "").strip()
    can_score = bool(modules.get("can_say_scoring_side"))
    can_reason = bool(modules.get("can_say_scoring_reason"))
    reason = str(modules.get("reason_fact") or modules.get("scoring_reason") or "").strip()
    side_out_flag = bool(modules.get("side_out_flag"))
    score_text = str(modules.get("score_after_text") or modules.get("score_text_visible") or "").strip()
    score_text_zh = score_text.split(",", 1)[0].strip().replace(":", "比") if score_text else ""
    score_text_en = score_text.split(",", 1)[0].strip().replace(":", " to ") if score_text else ""

    if lang == "zh":
        parts: list[str] = []
        if current_server:
            parts.append(f"{current_server}发球后")
        elif key_action == "裁判判分":
            parts.append("裁判正在判分")

        action_map = {
            "接发处理": "接发这一下先顶住了",
            "底线相持": "双方先在底线顶了起来",
            "网前处理": "网前已经拼起来了",
            "大幅度击球": "这一拍直接抡开了",
            "一分结束": "这分已经定下来了",
            "一分结束/无飞行球": "场上已经没活球了",
            "得分后庆祝": "这边已经开始庆祝了",
            "裁判判分/死球后准备": "裁判这边已经示意给分",
        }
        action_text = action_map.get(key_action, "")
        if action_text:
            parts.append(action_text)

        if can_reason and reason == "ball_out":
            parts.append(f"{losing_side}回球出界" if losing_side else "最后一拍回球出界")
        elif can_reason and reason == "ball_in_net":
            parts.append(f"{losing_side}回球下网" if losing_side else "最后一拍回球下网")
        elif can_score and scoring_side and side_out_flag:
            parts.append(f"{scoring_side}拿回发球权")
        elif can_score and scoring_side:
            parts.append(f"{scoring_side}拿下这一分")
        elif not any("这一分" in part for part in parts):
            parts.append("这一分结束")

        if score_text_zh and can_score and not side_out_flag:
            parts.append(f"比分来到{score_text_zh}")
        if next_server and next_server != scoring_side and next_server not in {"持球一侧", "发球一侧"}:
            parts.append(f"{next_server}准备下一分发球")
        return _repair_zh_live_commentary("，".join(part.rstrip("。") for part in parts if part).strip("，"))

    parts_en: list[str] = []
    if current_server:
        parts_en.append(f"{_side_label_from_zh(current_server, 'en')} serves")
    elif key_action == "裁判判分":
        parts_en.append("The official makes the call")

    action_map_en = {
        "接发处理": "the return opens the exchange",
        "底线相持": "the rally stays back around the baseline",
        "网前处理": "the exchange tightens at the kitchen line",
        "大幅度击球": "a big swinging shot shows up",
        "一分结束": "the point settles there",
        "一分结束/无飞行球": "the ball is already dead",
        "得分后庆祝": "the celebration is already on",
        "裁判判分/死球后准备": "the official gives the point and the reset starts",
    }
    action_text_en = action_map_en.get(key_action, "")
    if action_text_en:
        parts_en.append(action_text_en)

    losing_en = _side_label_from_zh(losing_side, "en")
    scoring_en = _side_label_from_zh(scoring_side, "en")
    next_server_en = _side_label_from_zh(next_server, "en")
    if can_reason and reason == "ball_out":
        parts_en.append(f"{losing_en} sends the ball out" if losing_en else "the last ball goes out")
    elif can_reason and reason == "ball_in_net":
        parts_en.append(f"{losing_en} puts the ball into the net" if losing_en else "the last ball catches the net")
    elif can_score and scoring_en and side_out_flag:
        parts_en.append(f"{scoring_en} gets the side-out")
    elif can_score and scoring_en:
        parts_en.append(f"{scoring_en} gets it done on the point")
    elif not any("point" in part.lower() for part in parts_en):
        parts_en.append("the point is settled there")

    if score_text_en and can_score and not side_out_flag:
        parts_en.append(f"score {score_text_en}")
    if next_server_en and next_server_en != scoring_en and next_server_en != "the serving side":
        parts_en.append(f"{next_server_en} gets ready for the next serve")
    return ", ".join(part.strip().rstrip(".") for part in parts_en if part).strip(", ") + "."


def _safe_outcome_tail(modules: dict, lang: str, style_id: str | None = None) -> str:
    scoring_side = str(modules.get("scoring_side") or "").strip()
    can_score = bool(modules.get("can_say_scoring_side"))
    can_reason = bool(modules.get("can_say_scoring_reason"))
    reason = str(modules.get("reason_fact") or modules.get("scoring_reason") or "").strip()
    losing_side = str(modules.get("losing_side") or "").strip()
    side_out_flag = bool(modules.get("side_out_flag"))
    score_text = str(modules.get("score_after_text") or modules.get("score_text_visible") or "").strip()

    if lang == "zh":
        score_tail = ""
        if score_text and not side_out_flag:
            score_tail = f"，比分来到{score_text.replace(':', '比')}"
        if can_reason and reason == "ball_out":
            base = f"{losing_side}回球出界" if losing_side else "最后一拍回球出界"
            return f"{base}{score_tail}。"
        if can_reason and reason == "ball_in_net":
            base = f"{losing_side}回球下网" if losing_side else "最后一拍回球下网"
            return f"{base}{score_tail}。"
        if can_score and scoring_side and side_out_flag:
            return f"{scoring_side}拿回发球权。"
        if can_score and scoring_side:
            return f"{scoring_side}拿下这一分{score_tail}。"
        return "这分定下来了。"

    scoring_en = _side_label_from_zh(scoring_side, "en")
    losing_en = _side_label_from_zh(losing_side, "en")
    score_tail_en = ""
    if score_text and not side_out_flag:
        score_tail_en = f", score {score_text.split(',', 1)[0].strip().replace(':', ' to ')}"
    if can_reason and reason == "ball_out":
        base = f"{losing_en} sends the ball out" if losing_en else "the last ball goes out"
        return f"{base}{score_tail_en}."
    if can_reason and reason == "ball_in_net":
        base = f"{losing_en} puts the ball into the net" if losing_en else "the last ball catches the net"
        return f"{base}{score_tail_en}."
    if can_score and scoring_en and side_out_flag:
        return f"{scoring_en} gets the side-out."
    if can_score and scoring_en:
        return f"{scoring_en} takes the point{score_tail_en}."
    return "The point settles there."


def _has_action_content(text: str, lang: str) -> bool:
    text = str(text or "").strip()
    if not text:
        return False
    if lang == "zh":
        return bool(re.search(r"(发球|接发|底线|网前|对拉|提速|截击|挑高|压上|过渡|小球|厨房线|回球)", text))
    lowered = text.lower()
    return any(token in lowered for token in ("serve", "return", "baseline", "kitchen", "rally", "volley", "speed", "lob", "drive", "steps in"))


def _action_prefix_from_modules(modules: dict, lang: str) -> str:
    key_action = str(modules.get("key_action") or "").strip()
    current_server = str(modules.get("current_server") or "").strip()
    if lang == "zh":
        if current_server and "发球" in key_action:
            return f"{current_server}发球后，这几拍先在底线对上了"
        if "接发" in key_action:
            return "接发这一拍先顶住了"
        if "底线" in key_action or "发球或底线回合" in key_action:
            return "这几拍先在底线对上了"
        if "网前" in key_action:
            return "网前先拼起来了"
        if "大幅度击球" in key_action:
            return "前面先有一板大动作抡开"
        return "前面这几拍先打起来了"
    if current_server and "serve" in key_action.lower():
        return f"{_side_label_from_zh(current_server, 'en')} starts the exchange"
    if "return" in key_action.lower():
        return "The return starts it"
    if "baseline" in key_action.lower():
        return "A few shots trade from the baseline"
    if "kitchen" in key_action.lower():
        return "The exchange tightens up front"
    if "big" in key_action.lower():
        return "A big swing shows up first"
    return "The exchange gets started"


def _cleanup_preserved_broadcast_text(text: str, modules: dict, lang: str) -> str:
    text = str(text or "").strip()
    if not text:
        return text

    if lang == "zh":
        score_identity = str(modules.get("scoring_side") or "").strip()
        text = re.sub(r"[，,]+([。！？])", r"\1", text)
        text = re.sub(r"([。！？])[,，]+", r"\1", text)
        text = re.sub(r"([。！？]){2,}", r"\1", text)
        text = re.sub(r"(拿下这一分|拿下这分|把这分收下|把这一分收下|收下这一分)[。！!，,]*\1", r"\1", text)
        text = re.sub(
            r"(把这分收下|把这一分收下|收下这一分)[。！!]*[，,]?(?:白衣选手|紫衣选手|白方|紫方|Staksrud|Haworth)拿下这一分",
            r"\1",
            text,
        )
        if score_identity and any(
            token in text for token in (f"{score_identity}把这分收下", f"{score_identity}把这一分收下", f"{score_identity}拿下这一分")
        ):
            text = re.sub(r"[，,。！？!]*下一分继续由他发球", "", text)
            text = re.sub(r"[，,。！？!]*下一分由他准备发球", "", text)
            text = re.sub(rf"[，,。！？!]*{re.escape(score_identity)}拿下这一分[。！？!]*$", "。", text)
        text = re.sub(r"([A-Za-z]+|白衣选手|紫衣选手|白方|紫方)把这分收下了?[，,。！？!]*\1拿下这一分", r"\1把这分收下", text)
        text = re.sub(r"([A-Za-z]+|白衣选手|紫衣选手|白方|紫方)拿下这一分[，,。！？!]*\1拿下这一分", r"\1拿下这一分", text)
        return _repair_zh_live_commentary(text)

    text = re.sub(r",\s*,+", ", ", text)
    text = re.sub(r"\.\s*\.", ".", text)
    return text.strip()


def _salvage_broadcast_text(text: str, modules: dict, lang: str, style_id: str | None = None) -> str:
    text = str(text or "").strip()
    modules = modules or {}
    if not text:
        return _style_safe_broadcast_text(modules, lang, style_id=style_id)

    can_score = bool(modules.get("can_say_scoring_side"))
    can_reason = bool(modules.get("can_say_scoring_reason"))
    current_server = str(modules.get("current_server") or "")
    next_server = str(modules.get("next_server") or "")
    phase = str(modules.get("phase") or "")
    identity_mode = str(modules.get("identity_mode") or "unknown")
    rewrite_zh = dict(modules.get("identity_rewrite_map_zh") or {})
    rewrite_en = dict(modules.get("identity_rewrite_map_en") or {})

    if lang == "zh":
        forbidden_reason = ("出界", "下网", "未过网", "未及回防", "未能回防", "没接到", "被迫失误", "制胜")
        forbidden_winner = ("拿下这一分", "拿下这分", "把这分收下", "这分收下", "这分拿下", "收下这一分", "拿回发球权")
        live_markers = ("发球后", "接发后", "底线相持", "网前", "对拉", "第三拍", "截击", "提速", "压上")
        sentences = [seg.strip() for seg in re.split(r"(?<=[。！？!?])\s*", text) if seg.strip()]
        kept: list[str] = []
        for sent in sentences:
            cur = sent
            if identity_mode == "name":
                cur = _rewrite_identity_mentions(cur, rewrite_zh, "zh")
            if not can_reason and any(token in cur for token in forbidden_reason):
                continue
            if not can_score and any(token in cur for token in forbidden_winner):
                continue
            if not current_server and next_server and "发球" in cur and any(token in cur for token in ("准备下一分", "下一分")):
                continue
            if ("死球" in phase or "判分" in phase or "下一分准备" in phase) and any(token in cur for token in live_markers):
                continue
            kept.append(cur)

        salvaged = "".join(kept).strip()
        salvaged = _cleanup_preserved_broadcast_text(salvaged, modules, "zh")
        if not salvaged:
            return _safe_broadcast_text(modules, "zh")
        if can_score and not any(token in salvaged for token in forbidden_winner):
            salvaged = salvaged.rstrip("。！？!?，, ") + "，" + _safe_outcome_tail(modules, "zh").rstrip("。")
        return _cleanup_preserved_broadcast_text(salvaged, modules, "zh")

    forbidden_reason_en = ("out of bounds", "into the net", "fails to clear", "fails to recover", "forced error", "winner")
    forbidden_winner_en = ("wins the point", "takes the point", "comes through on the point", "gets it done", "closes it out", "seals it", "gets the side-out")
    live_markers_en = ("serves", "return", "baseline", "kitchen", "rally", "volley", "speed-up", "steps in")
    sentences = [seg.strip() for seg in re.split(r"(?<=[.!?])\s+", text) if seg.strip()]
    kept_en: list[str] = []
    for sent in sentences:
        cur = sent
        if identity_mode == "name":
            cur = _rewrite_identity_mentions(cur, rewrite_en, "en")
        lowered = cur.lower()
        if not can_reason and any(token in lowered for token in forbidden_reason_en):
            continue
        if not can_score and any(token in lowered for token in forbidden_winner_en):
            continue
        if not current_server and next_server and "serves" in lowered and "next" in lowered:
            continue
        if ("dead_ball" in phase or "判分" in phase or "下一分准备" in phase) and any(token in lowered for token in live_markers_en):
            continue
        kept_en.append(cur)

    salvaged_en = " ".join(kept_en).strip()
    salvaged_en = _cleanup_preserved_broadcast_text(salvaged_en, modules, "en")
    if not salvaged_en:
        return _safe_broadcast_text(modules, "en")
    if can_score and not any(token in salvaged_en.lower() for token in forbidden_winner_en):
        salvaged_en = salvaged_en.rstrip(".!? ,") + ", " + _safe_outcome_tail(modules, "en").rstrip(".")
    return _cleanup_preserved_broadcast_text(salvaged_en, modules, "en")


def validate_broadcast_identity_and_reason(commentaries: dict, modules: dict | None) -> dict:
    """Reject mixed identities and unsupported winner/reason claims."""
    if not modules or not isinstance(commentaries, dict):
        return commentaries

    cleaned = deepcopy(commentaries)
    can_score = bool(modules.get("can_say_scoring_side"))
    can_reason = bool(modules.get("can_say_scoring_reason"))
    current_server = str(modules.get("current_server") or "")
    next_server = str(modules.get("next_server") or "")
    phase = str(modules.get("phase") or "")
    identity_mode = str(modules.get("identity_mode") or "unknown")

    zh_color_terms = ("白衣", "紫衣", "白方", "紫方", "白衣方", "紫衣方", "粉衣", "粉方")
    zh_side_terms = ("近端", "远端")
    en_color_terms = ("player in white", "player in lavender")
    en_side_terms = ("near-side player", "far-side player")
    forbidden_reason_zh = ("出界", "下网", "未过网", "未及回防", "未能回防", "没接到", "被迫失误", "制胜")
    forbidden_reason_en = ("out of bounds", "into the net", "fails to clear", "fails to recover", "forced error", "winner")
    forbidden_winner_zh = ("拿下这一分", "拿下这分", "把这分收下", "这分收下", "这分拿下", "先把这分拿住", "先拿住了", "收下这一分")
    forbidden_winner_en = ("wins the point", "takes the point", "comes through on the point", "gets it done", "closes it out", "seals it")

    for style_id, payload in cleaned.items():
        if not isinstance(payload, dict):
            continue
        for lang in ("zh", "en"):
            text = str(payload.get(lang) or "").strip()
            if not text:
                continue
            lowered = text.lower()
            mixed_identity = False
            if lang == "zh":
                if any(term in text for term in zh_color_terms) and any(term in text for term in zh_side_terms):
                    mixed_identity = True
                if identity_mode == "name" and (
                    any(term in text for term in zh_color_terms)
                    or any(term in text for term in zh_side_terms)
                ):
                    mixed_identity = True
                illegal_winner = (not can_score) and any(term in text for term in forbidden_winner_zh)
                illegal_reason = (not can_reason) and any(term in text for term in forbidden_reason_zh)
                illegal_serve = (
                    not current_server
                    and next_server
                    and ("发球后" in text or text.startswith("白衣选手发球") or text.startswith("紫衣选手发球") or text.startswith("近端选手发球") or text.startswith("远端选手发球"))
                )
                generic_placeholder = _looks_generic_placeholder(text, "zh")
                dead_ball_live_mismatch = ("死球" in phase or "判分" in phase or "下一分准备" in phase) and _looks_like_live_rally_zh(text)
            else:
                if any(term in lowered for term in en_color_terms) and any(term in lowered for term in en_side_terms):
                    mixed_identity = True
                if identity_mode == "name" and (
                    any(term in lowered for term in en_color_terms)
                    or any(term in lowered for term in en_side_terms)
                ):
                    mixed_identity = True
                illegal_winner = (not can_score) and any(term in lowered for term in forbidden_winner_en)
                illegal_reason = (not can_reason) and any(term in lowered for term in forbidden_reason_en)
                illegal_serve = (
                    not current_server
                    and next_server
                    and (" serves" in lowered or lowered.startswith("the player in white serves") or lowered.startswith("the player in lavender serves"))
                )
                generic_placeholder = _looks_generic_placeholder(text, "en")
                dead_ball_live_mismatch = ("dead_ball" in phase or "判分" in phase or "下一分准备" in phase) and _looks_like_live_rally_en(text)
            if mixed_identity or illegal_winner or illegal_reason or illegal_serve or generic_placeholder or dead_ball_live_mismatch:
                payload[lang] = _style_salvage_broadcast_text(text, modules, lang, style_id=style_id)
            elif lang == "zh":
                payload[lang] = _repair_zh_live_commentary(text)
    return cleaned


def enforce_pickleball_broadcast_modules(commentaries: dict, modules: dict | None) -> dict:
    """
    Deterministically preserve high-value broadcast facts after LLM generation.

    Prompting alone often downgrades "who scored" into a vague celebration line.
    When a module is explicitly confirmed, we lightly rewrite the final text so
    important facts survive without asking the model to regenerate.
    """
    if not modules or not isinstance(commentaries, dict):
        return commentaries

    cleaned = deepcopy(commentaries)
    scoring_side = str(modules.get("scoring_side") or "").strip()
    losing_side = str(modules.get("losing_side") or "").strip()
    reason = str(modules.get("reason_fact") or modules.get("scoring_reason") or "").strip()
    current_server = str(modules.get("current_server") or "").strip()
    next_server = str(modules.get("next_server") or "").strip()
    can_score = bool(modules.get("can_say_scoring_side"))
    can_reason = bool(modules.get("can_say_scoring_reason"))
    can_current_server = bool(modules.get("can_say_current_server"))
    identity_mode = str(modules.get("identity_mode") or "unknown")
    rewrite_zh = dict(modules.get("identity_rewrite_map_zh") or {})
    rewrite_en = dict(modules.get("identity_rewrite_map_en") or {})
    phase = str(modules.get("phase") or "")
    side_out_flag = bool(modules.get("side_out_flag"))
    allow_next_server_tail = False

    for style_id, payload in cleaned.items():
        if not isinstance(payload, dict):
            continue
        zh = str(payload.get("zh") or "").strip()
        en = str(payload.get("en") or "").strip()

        if zh:
            if identity_mode == "name":
                zh = _rewrite_identity_mentions(zh, rewrite_zh, "zh")
            has_score_claim_zh = any(
                token in zh
                for token in (
                    "拿下这一分",
                    "拿下这分",
                    "把这分收下",
                    "把这一分收下",
                    "收下这一分",
                    "赢下这一分",
                    "笑到最后",
                    "拿回发球权",
                )
            )
            if can_score and scoring_side and side_out_flag and "拿回发球权" not in zh:
                if "这一分结束" in zh:
                    zh = zh.replace("这一分结束", f"{scoring_side}拿回发球权")
                else:
                    zh = zh.rstrip("。") + f"，{scoring_side}拿回发球权。"
            elif can_score and scoring_side and not has_score_claim_zh and "得分" not in zh:
                scoring_variants = [scoring_side]
                if scoring_side == "白衣选手":
                    scoring_variants.append("白衣方")
                if scoring_side == "紫衣选手":
                    scoring_variants.append("紫衣方")
                replaced = False
                for side_name in scoring_variants:
                    if f"{side_name}举拍庆祝" in zh:
                        zh = zh.replace(f"{side_name}举拍庆祝", f"{side_name}拿下这一分并举拍庆祝")
                        replaced = True
                        break
                    if f"{side_name}庆祝" in zh:
                        zh = zh.replace(f"{side_name}庆祝", f"{side_name}拿下这一分并庆祝")
                        replaced = True
                        break
                if replaced:
                    pass
                elif "这一分结束" in zh:
                    zh = zh.replace("这一分结束", f"{scoring_side}拿下这一分")
                else:
                    zh = zh.rstrip("。") + f"，{scoring_side}拿下这一分。"
            if can_reason and reason == "ball_out" and "出界" not in zh:
                reason_text = f"{losing_side}回球出界" if losing_side else "回球出界"
                zh = zh.replace("这一分结束", reason_text) if "这一分结束" in zh else zh.rstrip("。") + f"，{reason_text}。"
            if can_reason and reason == "ball_in_net" and "下网" not in zh and "未过网" not in zh:
                reason_text = f"{losing_side}回球下网" if losing_side else "回球下网"
                zh = zh.replace("这一分结束", reason_text) if "这一分结束" in zh else zh.rstrip("。") + f"，{reason_text}。"
            if can_current_server and current_server and "发球" not in zh and modules.get("current_server_wording"):
                zh = f"{current_server}发球后，" + zh
            if can_score and not side_out_flag and not _has_action_content(zh, "zh"):
                zh = f"{_action_prefix_from_modules(modules, 'zh')}，" + zh
            if identity_mode == "color":
                zh = zh.replace("近端选手", "").replace("远端选手", "")
            elif identity_mode == "side":
                zh = zh.replace("白衣选手", "").replace("紫衣选手", "")
            zh = re.sub(r"[，,]{2,}", "，", zh).replace("，。", "。").strip("， ")
            payload["zh"] = zh

        if en:
            if identity_mode == "name":
                en = _rewrite_identity_mentions(en, rewrite_en, "en")
            en_lower = en.lower()
            has_score_claim_en = any(
                token in en_lower
                for token in (
                    "wins the point",
                    "takes the point",
                    "gets it done",
                    "comes through on the point",
                    "gets the side-out",
                )
            )
            scoring_en = _side_label_from_zh(scoring_side, "en")
            losing_en = _side_label_from_zh(losing_side, "en")
            current_server_en = _side_label_from_zh(current_server, "en")
            next_server_en = _side_label_from_zh(next_server, "en")
            if can_score and scoring_en and not has_score_claim_en:
                if side_out_flag and "side-out" not in en_lower:
                    en = en.rstrip(".") + f", and {scoring_en} gets the side-out."
                elif "celebrate" in en_lower or "raises" in en_lower:
                    en = en.rstrip(".") + f", and {scoring_en} wins the point."
                else:
                    en = en.rstrip(".") + f", and {scoring_en} takes the point."
            if can_reason and reason == "ball_out" and "out" not in en.lower():
                reason_text = f"{losing_en} sends the ball out" if losing_en else "the ball goes out"
                en = en.rstrip(".") + f", as {reason_text}."
            if can_reason and reason == "ball_in_net" and "net" not in en.lower():
                reason_text = f"{losing_en} catches the net" if losing_en else "the reply catches the net"
                en = en.rstrip(".") + f", as {reason_text}."
            if can_current_server and current_server_en and "serve" not in en.lower() and modules.get("current_server_wording"):
                en = f"{current_server_en} serves, " + en[0].lower() + en[1:] if en else en
            if can_score and not side_out_flag and not _has_action_content(en, "en"):
                en = f"{_action_prefix_from_modules(modules, 'en')}, " + en[0].lower() + en[1:] if en else en
            if identity_mode == "color":
                en = re.sub(r"\bthe near-side player\b", "", en, flags=re.IGNORECASE)
                en = re.sub(r"\bthe far-side player\b", "", en, flags=re.IGNORECASE)
            elif identity_mode == "side":
                en = re.sub(r"\bthe player in white\b", "", en, flags=re.IGNORECASE)
                en = re.sub(r"\bthe player in lavender\b", "", en, flags=re.IGNORECASE)
            en = re.sub(r",\s*,+", ", ", en).replace(" ,", ",").strip(" ,")
            payload["en"] = en
    return cleaned


def _side_label_from_zh(label: str, lang: str = "en") -> str:
    label = str(label or "")
    if "白衣" in label:
        return _side_label("white", lang)
    if "紫衣" in label:
        return _side_label("lavender", lang)
    if "近端" in label:
        return _side_label("near", lang)
    if "远端" in label:
        return _side_label("far", lang)
    if "持球" in label:
        return "the serving side" if lang == "en" else "发球一侧"
    if re.search(r"[A-Za-z]", label):
        return label
    return label if lang == "zh" else ""


def _fallback_zh_for_outcome_guard(outcome_guard: dict, rule_context: dict | None) -> str:
    outcome = outcome_guard.get("outcome")
    if outcome == "dead_ball":
        return (rule_context or {}).get("fallback_zh") or "这分已经定下来了，双方马上准备下一分。"
    if outcome == "ball_landed":
        return "球落地之后，这分也就定下来了，双方马上准备下一分。"
    return (rule_context or {}).get("fallback_zh") or "这一拍打完，胜负已经出来了。"


def _fallback_en_for_outcome_guard(outcome_guard: dict, rule_context: dict | None) -> str:
    outcome = outcome_guard.get("outcome")
    if outcome == "dead_ball":
        return (rule_context or {}).get("fallback_en") or "The point is already over, and both players prepare for the next one."
    if outcome == "ball_landed":
        return "After the ball lands, the point is over and both players reset."
    return (rule_context or {}).get("fallback_en") or "The action stops, and the point is over."


def _style_safe_broadcast_text(modules: dict, lang: str, style_id: str | None = None) -> str:
    if lang != "zh" or style_id != "style1":
        return _safe_broadcast_text(modules, lang, style_id=style_id)

    scoring_side = str(modules.get("scoring_side") or "").strip()
    next_server = str(modules.get("next_server") or "").strip()
    can_score = bool(modules.get("can_say_scoring_side"))
    side_out_flag = bool(modules.get("side_out_flag"))
    score_text = str(modules.get("score_after_text") or modules.get("score_text_visible") or "").strip()
    score_text_zh = score_text.split(",", 1)[0].strip().replace(":", "比") if score_text else ""

    parts: list[str] = []
    prefix = _style1_zh_action_prefix(modules)
    if prefix:
        parts.append(prefix)

    energetic = _style1_zh_outcome_phrase(modules)
    if energetic:
        parts.append(energetic)
    else:
        parts.append(_safe_outcome_tail(modules, "zh").rstrip("。"))

    if score_text_zh and can_score and not side_out_flag:
        parts.append(f"比分来到{score_text_zh}")
    if next_server and next_server != scoring_side and next_server not in {"持球一侧", "发球一侧"}:
        parts.append(f"{next_server}准备下一分发球")
    return _repair_zh_live_commentary("，".join(part.rstrip("。") for part in parts if part).strip("，"))


def _style_safe_outcome_tail(modules: dict, lang: str, style_id: str | None = None) -> str:
    if lang == "zh" and style_id == "style1":
        score_text = str(modules.get("score_after_text") or modules.get("score_text_visible") or "").strip()
        side_out_flag = bool(modules.get("side_out_flag"))
        score_tail = ""
        if score_text and not side_out_flag:
            score_tail = f"，比分来到{score_text.replace(':', '比')}"
        energetic = _style1_zh_outcome_phrase(modules)
        if energetic:
            return f"{energetic}{score_tail}。"
    return _safe_outcome_tail(modules, lang, style_id=style_id)


def _style_salvage_broadcast_text(text: str, modules: dict, lang: str, style_id: str | None = None) -> str:
    salvaged = _salvage_broadcast_text(text, modules, lang, style_id=style_id)
    if lang == "zh" and style_id == "style1":
        if not _has_action_content(salvaged, "zh") and bool(modules.get("can_say_scoring_side")):
            prefix = _style1_zh_action_prefix(modules)
            if prefix:
                salvaged = _repair_zh_live_commentary(f"{prefix}，{salvaged}")
    return salvaged
