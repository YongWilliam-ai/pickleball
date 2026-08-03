"""
解说词 prompt 构建器

不再硬编码任何运动的 prompt，而是通过 sport_loader 加载对应运动的配置。
所有运动特定的文本都在 prompts/ 目录下。
"""

from string import Formatter

from config import get_duration_limits
from pipeline.sport_loader import load_sport, SportConfig


def _format_prompt_subset(template: str, **kwargs) -> str:
    """只替换模板里实际出现的 {name} 占位符，便于精简运动配置（省略不用的字段）。"""
    if not template:
        return ""
    names = {n for _, n, _, _ in Formatter().parse(template) if n is not None}
    sub = {k: v for k, v in kwargs.items() if k in names}
    return template.format(**sub)


# =============================================================================
# 默认运动（可通过 set_sport() 切换）
# =============================================================================
_current_sport: str = "pickleball"


def set_sport(sport_name: str):
    """设置当前运动（全局）"""
    global _current_sport
    # 验证能加载
    load_sport(sport_name)
    _current_sport = sport_name


def get_sport_config(sport: str = None) -> SportConfig:
    """获取运动配置对象"""
    return load_sport(sport or _current_sport)


# =============================================================================
# 公开 API（被 core_generator.py 调用）
# =============================================================================

def get_scene_prompt(
    scene_type: str,
    zh_max: int = 45,
    en_max: int = 35,
    sport: str = None,
    language: str = "zh",
) -> str:
    """获取场景对应的提示词，并填充字数限制"""
    config = get_sport_config(sport)
    return config.get_scene_prompt(scene_type, zh_max, en_max, language=language)


def detect_event_type_from_filename(filename: str, sport: str = None) -> str:
    """从文件名中提取事件类型"""
    config = get_sport_config(sport)
    return config.detect_event_type(filename)


def _build_known_facts_block(scene_info: dict, language: str = "zh") -> str:
    """
    若 scene_info 含 teams 与 scoring，返回一段「必须使用」的已知信息，否则返回空字符串。
    用于 CLIP 解说时强制使用确切队名与进球球员名。
    """
    lang = str(language or "zh").lower()
    is_en = lang.startswith("en")
    players = (scene_info or {}).get("players") or []
    players_str = "；".join(players) if players else ""

    teams = (scene_info or {}).get("teams")
    scoring = (scene_info or {}).get("scoring")
    if not teams or not scoring:
        if players_str:
            if is_en:
                return (
                    f"[Known facts for this clip, must use] Relevant players: {players_str}. "
                    "Prefer these names over colors or numbers when they are available. "
                    "If another player appears and the name is not clear, a color-plus-number description is allowed."
                )
            return (
                f"【本片段已知信息（必须使用）】已知相关球员：{players_str}。"
                "解说时优先使用上述球员姓名，不要用黑队/白队或号码来替代姓名；"
                "若画面出现其他球员且无法确认姓名，可再用颜色+号码描述。"
            )
        return ""

    home_name = (teams.get("home") or {}).get("name_en" if is_en else "name_zh", "Home team" if is_en else "主队")
    away_name = (teams.get("away") or {}).get("name_en" if is_en else "name_zh", "Away team" if is_en else "客队")
    side = "home" if scoring.get("team") == "home" else "away"
    side_label = "Home side" if is_en else "主队"
    team_name = home_name if scoring.get("team") == "home" else away_name
    player_name = scoring.get("player_name_en") if is_en else scoring.get("player_name_zh")
    player_name = player_name or scoring.get("player_name_en") or scoring.get("player_name_zh") or (
        f"{scoring.get('player_no', '')}" if scoring.get("player_no") else ("relevant player" if is_en else "相关球员")
    )
    if is_en:
        return (
            f"[Known facts for this clip, must use] Home team: {home_name}; Away team: {away_name}; "
            f"point winner: {side_label} ({team_name}); relevant player: {player_name}. "
            "Use the confirmed team and player names first. Do not switch to colors, numbers, or guesses when the names are already clear."
        )
    return (
        f"【本片段已知信息（必须使用）】主队：{home_name}；客队：{away_name}；"
        f"本分得分方：{side_label}（{team_name}）；相关球员：{player_name}。"
        "解说时必须优先使用上述已知队名与球员信息，不得在这些信息清晰可用时改成颜色、号码或猜测身份。"
    )


def _build_structured_facts_block(scene_info: dict, language: str = "zh") -> str:
    """Build a compact high-confidence structured facts block for prompt injection."""
    scene_info = scene_info or {}
    fact = scene_info.get("structured_fact") or {}
    if not fact:
        return ""

    lang = str(language or "zh").lower()
    is_en = lang.startswith("en")

    def _identity_label(color: str, side: str) -> str:
        color = str(color or "unknown").lower()
        side = str(side or "unknown").lower()
        if is_en:
            if color == "white":
                return "white-shirt player"
            if color == "lavender":
                return "lavender-shirt player"
            if side == "near":
                return "near-side player"
            if side == "far":
                return "far-side player"
            return ""
        if color == "white":
            return "白衣选手"
        if color == "lavender":
            return "紫衣选手"
        if side == "near":
            return "近端选手"
        if side == "far":
            return "远端选手"
        return ""

    prefer_name_identity = str(fact.get("winner_source") or "").startswith("scorebook") and bool(
        str(fact.get("winner_player_name") or "").strip()
    )

    def _preferred_label(color: str, side: str, name: str) -> str:
        name = str(name or "").strip()
        if prefer_name_identity and name:
            return name
        label = _identity_label(color, side)
        if label:
            return label
        return name

    if is_en:
        phase_map = {
            "live_rally": "live action",
            "point_end": "point end",
            "dead_ball": "dead-ball / setup",
            "official_call": "official call",
            "celebration": "post-point celebration",
        }
        key_event_map = {
            "serve": "serve",
            "return": "return",
            "baseline_rally": "baseline rally",
            "kitchen_exchange": "kitchen exchange",
            "big_action": "big-action shot",
            "official_call": "official call",
            "point_end": "point end",
        }
        reason_map = {
            "ball_out": "ball out",
            "ball_in_net": "ball into the net / did not clear the net",
            "official_call_only": "official call",
            "point_over_unknown": "point over",
        }
        lines = ["[Confirmed structured facts - high confidence only]"]
    else:
        phase_map = {
            "live_rally": "比赛过程",
            "point_end": "一分结束",
            "dead_ball": "死球准备阶段",
            "official_call": "裁判判分",
            "celebration": "得分后庆祝",
        }
        key_event_map = {
            "serve": "发球",
            "return": "接发",
            "baseline_rally": "底线相持",
            "kitchen_exchange": "网前处理",
            "big_action": "大动作击球",
            "official_call": "裁判判分",
            "point_end": "回合结束",
        }
        reason_map = {
            "ball_out": "回球出界",
            "ball_in_net": "回球下网/未过网",
            "official_call_only": "裁判判分",
            "point_over_unknown": "这一分结束",
        }
        lines = ["【已确认结构化事实（仅使用下列高置信字段）】"]

    phase = phase_map.get(str(fact.get("phase") or "").lower())
    key_event = key_event_map.get(str(fact.get("key_event") or "").lower())
    if phase:
        lines.append(f"- {'Current phase' if is_en else '当前阶段'}：{phase}")
    if key_event:
        lines.append(f"- {'Key event' if is_en else '关键事件'}：{key_event}")

    current_server_label = str(fact.get("current_server") or "").strip()
    if current_server_label:
        lines.append(f"- {'Current server' if is_en else '当前这分发球方'}：{current_server_label}")
    next_server_label = str(fact.get("next_server") or "").strip()
    if next_server_label:
        lines.append(f"- {'Next server' if is_en else '下一分准备发球方'}：{next_server_label}")

    winner_conf = str(fact.get("winner_confidence") or "low").lower()
    if winner_conf in {"medium", "high"}:
        # modules["scoring_side"] is already the resolved display label
        label = str(fact.get("scoring_side") or "").strip()
        if not label:
            label = str(fact.get("winner_player_name") or "").strip()
        if not label:
            winner_fact = str(fact.get("winner_fact") or "").lower()
            if winner_fact in {"near", "far"}:
                label = _identity_label("", winner_fact)
        if label:
            lines.append(f"- {'Point winner' if is_en else '本分得分方'}：{label}")

    reason_fact = str(fact.get("reason_fact") or "").lower()
    if str(fact.get("reason_confidence") or "low").lower() == "high" and reason_fact in reason_map:
        lines.append(f"- {'Point-ending reason' if is_en else '丢分原因'}：{reason_map[reason_fact]}")

    score_text = str(fact.get("score_text_visible") or "").strip()
    if score_text and score_text.lower() != "unknown" and str(fact.get("score_text_confidence") or "low").lower() == "high":
        lines.append(f"- {'Visible score' if is_en else '画面可见比分'}：{score_text}")
    score_after_text = str(fact.get("score_after_text") or "").strip()
    if score_after_text and str(fact.get("score_after_confidence") or "low").lower() == "high":
        lines.append(f"- {'Score after the point' if is_en else '记分状态显示：这分过后比分为'}：{score_after_text}" if is_en else f"- 记分状态显示：这分过后比分为 {score_after_text}")
    if fact.get("side_out_flag"):
        lines.append("- Side-out: yes" if is_en else "- 记分状态显示：这一拍之后发球权已经切换")

    if len(lines) == 1:
        return ""
    lines.append(
        "Use the facts above first; anything not listed here is unconfirmed and should not be invented."
        if is_en
        else "使用规则：优先使用以上字段；没有列出的信息一律视为未确认，不要自行补全。"
    )
    return "\n".join(lines)


def _is_short_score_scene(scene_info: dict | None) -> bool:
    scene_info = scene_info or {}
    if scene_info.get("short_score_mode"):
        return True
    clip_event_type = str(scene_info.get("clip_event_type") or "").lower()
    try:
        clip_duration = float(scene_info.get("end_time", 0) or 0) - float(scene_info.get("start_time", 0) or 0)
    except Exception:
        clip_duration = 0.0
    return clip_event_type == "score" and 7.0 <= clip_duration <= 9.5


def _build_short_score_facts_block(scene_info: dict, language: str = "zh") -> str:
    scene_info = scene_info or {}
    fact = scene_info.get("structured_fact") or {}
    if not fact:
        return ""

    is_en = str(language or "zh").lower().startswith("en")

    winner_name = str(
        fact.get("winner_player_name")
        or fact.get("scoring_player_name")
        or fact.get("next_server_name")
        or ""
    ).strip()
    score_after = str(fact.get("score_after_text") or "").strip()
    server_after = str(fact.get("next_server_name") or "").strip()
    side_out_flag = bool(fact.get("side_out_flag"))

    if is_en:
        lines = ["[Confirmed facts for this short score clip]"]
        if winner_name:
            lines.append(f"- Confirmed winner of the point: {winner_name}")
        if score_after and not side_out_flag:
            lines.append(f"- Confirmed score after the point: {score_after}")
        if side_out_flag and server_after:
            lines.append(f"- Confirmed next server after this play: {server_after}")
        elif server_after and winner_name and server_after != winner_name:
            lines.append(f"- Confirmed next server: {server_after}")
        lines.append("- These facts are for the result line only; the action line still has to come from the visible picture.")
        lines.append("- Do not reveal the result at the start just because the winner or score is already known.")
        return "\n".join(lines)

    lines = ["【短 score 片段已确认事实】"]
    if winner_name:
        lines.append(f"- 已确认本分结果归属：{winner_name}")
    if score_after and not side_out_flag:
        lines.append(f"- 已确认这分过后比分：{score_after}")
    if side_out_flag and server_after:
        lines.append(f"- 已确认这拍之后发球权切换到：{server_after}")
    elif server_after and winner_name and server_after != winner_name:
        lines.append(f"- 已确认下一分准备发球方：{server_after}")
    lines.append("- 上面这些事实只用于结果句，不用于动作句。动作过程仍然只能依据当前画面来讲。")
    lines.append("- 不要因为已经知道赢家或比分，就在开头提前剧透结果。")
    return "\n".join(lines)


def _build_short_score_language_guidance(scene_info: dict, language: str = "zh") -> tuple[str, str]:
    fact = (scene_info or {}).get("structured_fact") or {}
    winner_name = str(
        fact.get("winner_player_name")
        or fact.get("scoring_player_name")
        or fact.get("next_server_name")
        or ""
    ).strip()
    score_after = str(fact.get("score_after_text") or "").strip()
    is_en = str(language or "zh").lower().startswith("en")

    zh_lines = [
        "这是一个 8 秒左右的短 score clip。",
        "你这一轮只负责把当前画面里最明显的动作、位置和节奏讲清楚，不要自己决定谁得分、比分多少、下一分谁发球。",
        "中文必须像现场解说，使用现在时和跟着画面走的口吻，不要写成录像摘要。",
        "开头必须先落在动作或节奏变化上，不能一上来就说“这一分谁拿下”“比分来到”或“这分结束了”。",
        "不要在动作句里重复赢家、比分或下一分发球信息；这些结果会由代码层根据已确认事实补到结果句里。",
        "如果片段里动作信息不多，也要用实时口吻说当前最明显的处理，不要写“这段先出现”“画面里完成处理”“比赛转入下一分”这种摘要腔。",
    ]
    if winner_name:
        zh_lines.append(f"当前已确认赢家是 {winner_name}，但动作句里不要提前报出这个结果。")
    if score_after:
        zh_lines.append(f"当前已确认这分后比分是 {score_after}，但动作句里不要提前报分。")

    en_lines = [
        "This is a short score clip around eight seconds.",
        "Focus only on the visible action, pace, and court pressure in the clip. Do not decide the winner, score, or next server in the action line.",
        "Start with the live action, not with the result.",
        "Do not turn the line into a recap, a summary, or a reset note.",
    ]
    if winner_name and is_en:
        en_lines.append(f"The confirmed winner is {winner_name}, but do not reveal it in the action line.")
    if score_after and is_en:
        en_lines.append(f"The confirmed score after the point is {score_after}, but do not reveal it in the action line.")
    if is_en:
        return "", "\n".join(f"- {line}" for line in en_lines)
    return "\n".join(f"- {line}" for line in zh_lines), "\n".join(f"- {line}" for line in en_lines)


def build_prompt(
    duration: float,
    event_type: str = "通用",
    has_lineup: bool = False,
    lineup_info: str = "",
    scene_info: dict = None,
    sport: str = None,
    use_clip_prompt: bool = True,
    commentator_role: str = None,
    language: str = "zh",
    style_id: str = "style1",
) -> str:
    """
    构建自适应解说 prompt。

    参数:
        duration:          视频/场景时长（秒）
        event_type:        中文事件类型
        has_lineup:        是否有阵容信息
        lineup_info:       阵容文本
        scene_info:        场景详情 dict（来自时间轴分析），可选
        sport:             运动名称，None 则使用当前默认
        use_clip_prompt:   若 True，使用 CLIP_SCENE_COMMENTARY_PROMPT（切片/多模态 pipeline）；
                           模板可省略 raw_desc 等占位符（见 _format_prompt_subset）
        commentator_role:  覆盖运动配置中的解说员角色描述（多风格生成时使用）
    """
    config = get_sport_config(sport)
    lang = str(language or "zh").lower()
    is_en = lang.startswith("en")
    effective_role = commentator_role if commentator_role else (
        config.commentator_role_en if is_en and getattr(config, "commentator_role_en", None) else config.commentator_role
    )
    limits = get_duration_limits(duration)
    zh_max = limits["zh_max"]
    en_max = limits["en_max"]
    zh_target = limits.get("zh_target", zh_max)
    en_target = limits.get("en_target", en_max)
    zh_min = limits.get("zh_min", max(1, round(zh_target * 0.8)))
    en_min = limits.get("en_min", max(1, round(en_target * 0.8)))
    target_speech_seconds = limits.get("target_speech_seconds", round(duration * 0.88, 1))

    if has_lineup and lineup_info:
        if is_en:
            lineup_block = f"Lineup information:\n{lineup_info}"
            player_instruction = (
                "Use confirmed real English player names directly. "
                "When a real name is available, the first English sentence must start with that player's real surname. "
                "Keep the call anchored to that same player instead of opening with generic subjects like 'Both sides', "
                "'The rally', 'The exchange', or 'A higher ball'. "
                "Keep the surname-first rule, but vary the verb frame instead of falling into the same stock opener. "
                "Prefer a concrete visible hinge such as the deep return, the ball sitting up, the transition step, the kitchen arrival, or the first speed-up. "
                "Avoid stock abstractions like 'baseline pattern', 'higher ball', 'changes the rhythm', 'pattern settles again', or 'builds real pressure' unless the picture truly gives nothing more specific. "
                "Do not switch back to colors, side labels, or numbers when a real name is known. "
                "Every English sentence must be complete, with no fragments."
            )
        else:
            lineup_block = f"姣旇禌鍙屾柟闃靛淇℃伅锛歕n{lineup_info}"
            player_instruction = "鎻愬埌鐞冨憳鏃剁洿鎺ヨ浜哄悕锛屼笉闇€瑕佽鍙风爜"
    elif use_clip_prompt:
        lineup_block = ""
        if is_en:
            player_instruction = (
                "If the known facts block gives a confirmed real English player name, the first English sentence must start "
                "with that real surname and stay anchored to that player. "
                "Do not open with generic group subjects like 'Both sides', 'The rally', 'The exchange', or 'A higher ball' "
                "when a real name is available. "
                "Vary the wording across clips even when the timing hints look similar. "
                "Prefer one concrete visible hinge over stock abstractions like 'baseline pattern', 'higher ball', or 'changes the rhythm'. "
                "Only if no real name is confirmed may you fall back to a neutral role label. "
                "Never use sentence fragments."
            )
        else:
            player_instruction = (
                "鑻ヤ笅鏂规彁渚涘凡鐭ラ槦鍚嶆垨鐞冨憳淇℃伅锛屼紭鍏堜娇鐢ㄨ繖浜涘凡鐭ヤ俊鎭紱"
                "鍚﹀垯鍐嶆牴鎹悆琛ｉ鑹插垽鏂槦浼嶏紙濡傞粦闃熴€佺櫧闃熴€佽摑闃熴€佺孩闃熺瓑锛夛紝"
                "璇淬€岄粦闃?鍙风悆鍛樸€嶃€岀櫧闃?2鍙风悆鍛樸€嶈繖绉嶆牸寮忥紝涓嶈鍙鍙风爜"
            )
    else:
        lineup_block = ""
        if is_en:
            player_instruction = (
                "If a confirmed real English player name is available, start the first English sentence with that surname and "
                "keep the call from that player's angle. "
                "Even with that surname-first rule, keep the surface form varied and concrete. "
                "Avoid stock abstractions like 'baseline pattern', 'higher ball', 'changes the rhythm', or 'builds real pressure' unless nothing more specific is visible. "
                "Only if no real name can be confirmed may you fall back to a neutral role description. "
                "Do not invent names, and do not output sentence fragments."
            )
        else:
            player_instruction = (
                "鏍规嵁鐞冭。鍙风爜鍜岀敾闈㈠垽鏂悆鍛樿韩浠斤紝"
                "濡傛灉鏃犳硶纭畾鍏蜂綋浜哄悕鍙娇鐢ㄥ彿鐮佷唬鏇匡紙濡?7鍙风悆鍛?锛夛紝"
                "浣嗕笉瑕佺紪閫犱笉纭畾鐨勫悕瀛?"
            )

    scene_type = (scene_info or {}).get("scene_type", event_type)
    scene_prompt = config.get_scene_prompt(scene_type, zh_max, en_max, language=language)
    short_score_mode = _is_short_score_scene(scene_info)

    if use_clip_prompt and scene_info is not None:
        clip_base = config.clip_scene_commentary_prompt
        if is_en and getattr(config, "clip_scene_commentary_prompt_en", None):
            clip_base = config.clip_scene_commentary_prompt_en
        if clip_base is None:
            clip_base = config.scene_commentary_prompt_en if is_en and getattr(config, "scene_commentary_prompt_en", None) else config.scene_commentary_prompt
            raw_desc = scene_info.get("prompt_raw_desc") or scene_info.get("raw_desc", scene_info.get("description", ""))
        else:
            raw_desc = scene_info.get("prompt_raw_desc") or scene_info.get("raw_desc", scene_info.get("description", ""))

        if clip_base in {config.scene_commentary_prompt, getattr(config, "scene_commentary_prompt_en", None)}:
            base = _format_prompt_subset(
                clip_base,
                commentator_role=effective_role,
                scene_category=scene_info.get("scene_category", "进攻回合"),
                scene_type=scene_info.get("scene_type", event_type),
                start_time=scene_info.get("start_time", 0),
                end_time=scene_info.get("end_time", 0),
                key_moment=scene_info.get("key_moment", raw_desc),
                description=scene_info.get("description", raw_desc),
                players=", ".join(scene_info.get("players", [])),
                zh_max=zh_max,
                en_max=en_max,
                zh_target=zh_target,
                en_target=en_target,
                zh_min=zh_min,
                en_min=en_min,
                target_speech_seconds=target_speech_seconds,
                player_instruction=player_instruction,
                lineup_block=lineup_block,
            )
        else:
            prelude_max = min(10, zh_max)
            shot_max = min(15, zh_max)
            result_max = min(10, zh_max)
            style_examples_block = ""
            selector = getattr(config, "select_clip_style_examples", None)
            if callable(selector):
                try:
                    style_examples_block = selector(scene_info, language=language, style_id=style_id)
                except Exception:
                    style_examples_block = ""
            targeted_rule_zh_block = ""
            targeted_rule_en_block = ""
            rule_selector = getattr(config, "select_clip_rule_guidance", None)
            if callable(rule_selector):
                try:
                    targeted_rule_zh_block, targeted_rule_en_block = rule_selector(scene_info, language=language)
                except Exception:
                    targeted_rule_zh_block, targeted_rule_en_block = "", ""
            zh_prompt_block = ""
            en_prompt_block = ""
            language_builder = getattr(config, "build_clip_language_guidance", None)
            if callable(language_builder):
                try:
                    zh_prompt_block, en_prompt_block = language_builder(scene_info, language=language)
                except Exception:
                    zh_prompt_block, en_prompt_block = "", ""
            if short_score_mode:
                short_zh_block, short_en_block = _build_short_score_language_guidance(scene_info, language=language)
                zh_prompt_block = "\n".join(block for block in (short_zh_block, zh_prompt_block) if block)
                en_prompt_block = "\n".join(block for block in (short_en_block, en_prompt_block) if block)
                known_facts_block = _build_short_score_facts_block(scene_info, language=language)
            else:
                structured_fact_block = _build_structured_facts_block(scene_info, language=language)
                known_facts_block = "\n\n".join(
                    block for block in (
                        structured_fact_block,
                        _build_known_facts_block(scene_info, language=language),
                    ) if block
                )
            style_instructions_block = ""
            style_block_builder = getattr(config, "build_style_instructions_block", None)
            if callable(style_block_builder):
                try:
                    style_instructions_block = style_block_builder(style_id, language=language)
                except Exception:
                    style_instructions_block = ""
            base = _format_prompt_subset(
                clip_base,
                commentator_role=effective_role,
                scene_type=scene_info.get("scene_type", event_type),
                raw_desc=raw_desc,
                key_event_focus=scene_info.get("key_event_focus", ""),
                timeline_notes=scene_info.get("timeline_notes", ""),
                outcome_guard=scene_info.get("outcome_guard_prompt", ""),
                broadcast_modules=scene_info.get("broadcast_modules", ""),
                start_time=scene_info.get("start_time", 0),
                end_time=scene_info.get("end_time", 0),
                zh_max=zh_max,
                en_max=en_max,
                zh_target=zh_target,
                en_target=en_target,
                zh_min=zh_min,
                en_min=en_min,
                target_speech_seconds=target_speech_seconds,
                player_instruction=player_instruction,
                lineup_block=lineup_block,
                prelude_max=prelude_max,
                shot_max=shot_max,
                result_max=result_max,
                style_examples_block=style_examples_block,
                style_instructions_block=style_instructions_block,
                known_facts_block=known_facts_block,
                targeted_rule_zh_block=targeted_rule_zh_block,
                targeted_rule_en_block=targeted_rule_en_block,
                zh_prompt_block=zh_prompt_block,
                en_prompt_block=en_prompt_block,
                language=language,
            )
        prompt = base + "\n\n" + scene_prompt
        return prompt

    if scene_info is not None:
        base = _format_prompt_subset(
            config.scene_commentary_prompt_en if is_en and config.scene_commentary_prompt_en else config.scene_commentary_prompt,
            commentator_role=effective_role,
            scene_category=scene_info.get("scene_category", ""),
            scene_type=scene_info.get("scene_type", event_type),
            start_time=scene_info.get("start_time", 0),
            end_time=scene_info.get("end_time", 0),
            key_moment=scene_info.get("key_moment", ""),
            description=scene_info.get("description", ""),
            players=", ".join(scene_info.get("players", [])),
            zh_max=zh_max,
            en_max=en_max,
            zh_target=zh_target,
            en_target=en_target,
            zh_min=zh_min,
            en_min=en_min,
            target_speech_seconds=target_speech_seconds,
            player_instruction=player_instruction,
            lineup_block=lineup_block,
        )
        prompt = base + "\n\n" + scene_prompt
        return prompt

    return _format_prompt_subset(
        config.simple_prompt_en if is_en and config.simple_prompt_en else config.simple_prompt,
        commentator_role=effective_role,
        player_instruction=player_instruction,
        zh_max=zh_max,
        en_max=en_max,
        zh_target=zh_target,
        en_target=en_target,
        zh_min=zh_min,
        en_min=en_min,
        target_speech_seconds=target_speech_seconds,
        lineup_block=lineup_block,
        scene_prompt=scene_prompt,
        language=language,
    )
