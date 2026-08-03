"""
视频切片工具：根据 key_events 从全场视频中切出指定片段

支持：
- 从 event_data/*.log 加载 key_events（JSON 格式，可带 log 前缀）
- 按索引或条件筛选事件
- 使用 ffmpeg 切出指定时间段的视频
"""

import json
import re
import subprocess
import sys
from pathlib import Path
from typing import Optional

# raw_desc 到中文 scene_type 的历史兼容映射（仅 basketball 使用）
# 注意：匹配顺序很重要，越具体的 key 应该放在越前面。
RAW_DESC_TO_SCENE_TYPE = {
    # 明确的非得分事件 / 辅助事件（优先匹配）
    "offensive rebound": "进攻篮板",
    "offensive_rebound": "进攻篮板",
    "block": "盖帽",
    "steal": "抢断",
    "assist": "助攻",

    # 投篮 / 得分类（次优先）
    "3pt": "三分球",
    "2pt layup": "上篮",
    "2pt dunk": "扣篮",
    "2pt tip in": "补篮",
    "2pt driving layup": "上篮",
    "2pt floating jump shot": "投篮",
    "2pt pull up jump shot": "投篮",
    "2pt turn around jump shot": "投篮",
    "2pt jump shot": "投篮",
    "freethrow": "罚球",
}


def _map_raw_desc_to_scene_type(raw_desc: str) -> str:
    """将 raw_desc 映射为 basketball scene_type。"""
    lower = raw_desc.lower()
    for key, zh in RAW_DESC_TO_SCENE_TYPE.items():
        if key in lower:
            return zh
    return "投篮"  # 默认


def _parse_shot_from_raw_desc(raw_desc: str) -> dict:
    """
    从 raw_desc 中解析出手类型，补充到 scene_info 中。
    仅做模式匹配，不做任何“猜测”，解析不到就返回空 dict。
    返回字段示例:
      {
        "shot_category": "2pt" | "3pt" | "ft",
        "shot_subtype":  "jump_shot" / "pull_up_jump_shot" / "turn_around_jump_shot" /
                         "floating_jump_shot" / "hook_shot" / "fade_away" /
                         "driving_layup" / "reverse_layup" / "layup" /
                         "dunk" / "alley_oop_dunk",
        "shot_result":   "made" | "missed" | "unknown",
      }
    """
    if not raw_desc:
        return {}
    lower = raw_desc.lower()

    info: dict[str, str] = {}

    # 粗类：2分 / 3分 / 罚球
    if "3pt" in lower:
        info["shot_category"] = "3pt"
    elif "2pt" in lower:
        info["shot_category"] = "2pt"
    elif "freethrow" in lower or "free throw" in lower:
        info["shot_category"] = "ft"

    # 结果：made / missed
    if "made" in lower:
        info["shot_result"] = "made"
    elif "miss" in lower:
        info["shot_result"] = "missed"

    # 子类型（检查顺序从更具体到更泛化）
    subtype = None
    if "step back jump shot" in lower or "step-back jump shot" in lower:
        subtype = "step_back_jump_shot"
    elif "pull up jump shot" in lower or "pull-up jump shot" in lower:
        subtype = "pull_up_jump_shot"
    elif "turn around jump shot" in lower or "turnaround jump shot" in lower:
        subtype = "turn_around_jump_shot"
    elif "floating jump shot" in lower:
        subtype = "floating_jump_shot"
    elif "fade away" in lower or "fadeaway" in lower:
        subtype = "fade_away"
    elif "hook shot" in lower:
        subtype = "hook_shot"
    elif "jump shot" in lower:
        subtype = "jump_shot"
    elif "reverse layup" in lower:
        subtype = "reverse_layup"
    elif "driving layup" in lower:
        subtype = "driving_layup"
    elif "layup" in lower:
        subtype = "layup"
    elif "alley oop dunk" in lower or "alley-oop dunk" in lower:
        subtype = "alley_oop_dunk"
    elif "dunk" in lower:
        subtype = "dunk"

    if subtype:
        info["shot_subtype"] = subtype

    return info


def _is_v2_teams(teams: dict) -> bool:
    """判断是否为 v2 格式：teams 仅有 name_zh/name_en，无 home/away。"""
    if not teams or not isinstance(teams, dict):
        return False
    has_home_away = "home" in teams or "away" in teams
    has_name = "name_zh" in teams or "name_en" in teams
    return has_name and not has_home_away


def _infer_game_teams_from_events(events: list) -> dict:
    """
    从 v2 格式的 key_events 推断主客队。
    返回 {"home": { "name_zh", "name_en" }, "away": { "name_zh", "name_en" }}，缺的用空串。
    """
    home_team = {"name_zh": "", "name_en": ""}
    away_team = {"name_zh": "", "name_en": ""}
    for ev in events:
        teams = ev.get("teams")
        if not _is_v2_teams(teams):
            continue
        side = (ev.get("scoring") or {}).get("team")
        if side == "home" and (not home_team["name_zh"] and not home_team["name_en"]):
            home_team = {
                "name_zh": teams.get("name_zh", ""),
                "name_en": teams.get("name_en", ""),
            }
        elif side == "away" and (not away_team["name_zh"] and not away_team["name_en"]):
            away_team = {
                "name_zh": teams.get("name_zh", ""),
                "name_en": teams.get("name_en", ""),
            }
        if home_team.get("name_zh") or home_team.get("name_en"):
            if away_team.get("name_zh") or away_team.get("name_en"):
                break
    return {"home": home_team, "away": away_team}


def _normalize_events_teams(events: list) -> None:
    """
    若存在 v2 格式的 teams（仅 name_zh/name_en），则从 events 推断主客队，
    并将所有 v2 格式的 event.teams 统一为 { home: {...}, away: {...} }，原地修改。
    已有 home/away 的 event 不修改。
    """
    if not events:
        return
    has_v2 = any(_is_v2_teams(ev.get("teams")) for ev in events)
    if not has_v2:
        return
    game_teams = _infer_game_teams_from_events(events)
    for ev in events:
        teams = ev.get("teams")
        if _is_v2_teams(teams):
            ev["teams"] = {
                "home": game_teams["home"].copy(),
                "away": game_teams["away"].copy(),
            }
    return


def _normalize_top_level_events(events: list) -> list:
    """
    兼容 analyzer / scorebook 风格的顶层 events 数组。

    输入示例字段：
    - event / event_type
    - event_start_timestamp / event_end_timestamp
    - state_after
    - meta

    统一输出到项目现有事件结构，保留原字段，补齐：
    - event_type
    - start_timestamp
    - end_timestamp
    - raw_desc
    - score_after（如有 current_game_points）
    """
    normalized: list[dict] = []
    for item in events or []:
        if not isinstance(item, dict):
            continue

        raw_type = str(item.get("event_type") or item.get("event") or "event").strip() or "event"
        start_raw = item.get("start_timestamp", item.get("event_start_timestamp", 0))
        end_raw = item.get("end_timestamp", item.get("event_end_timestamp", start_raw))
        try:
            start_ts = float(start_raw or 0)
        except Exception:
            start_ts = 0.0
        try:
            end_ts = float(end_raw or start_ts)
        except Exception:
            end_ts = start_ts
        if end_ts < start_ts:
            end_ts = start_ts

        ev = dict(item)
        ev["event_type"] = raw_type
        ev["start_timestamp"] = start_ts
        ev["end_timestamp"] = end_ts
        ev.setdefault("game_time", "")
        ev.setdefault("raw_desc", str(item.get("raw_desc") or item.get("description") or ""))

        state_after = item.get("state_after")
        if isinstance(state_after, dict):
            ev["state_after"] = state_after
            points = state_after.get("current_game_points")
            if isinstance(points, dict) and ev.get("score_after") is None:
                ev["score_after"] = dict(points)
            players = state_after.get("players")
            if isinstance(players, dict) and ev.get("players") is None:
                ev["players"] = dict(players)

        normalized.append(ev)
    return normalized


def load_key_events(log_path: str) -> list:
    """
    从 event_data/*.log 加载 key_events。

    log 格式可能是：
    - 纯 JSON 对象
    - 带前缀的 JSON：如 "2026-03-01 21:48:25,475 | INFO | { ... }"

    key_events 支持两种 teams 格式，加载时会统一为 { home: { name_zh, name_en }, away: { ... } }：
    - 旧格式：teams 已含 home / away
    - v2 格式：teams 仅含 name_zh / name_en（本事件相关一队），会从全部事件推断主客队后补全

    返回: [{"event_type", "game_time", "start_timestamp", "end_timestamp", "source", "raw_desc", "teams?", "scoring?"}, ...]
    """
    path = Path(log_path)
    if not path.exists():
        raise FileNotFoundError(f"事件数据文件不存在: {log_path}")

    with open(path, "r", encoding="utf-8") as f:
        content = f.read()

    # 去掉 log 前缀（如 "2026-03-01 21:48:25,475 | INFO | "），提取第一个 JSON 对象
    match = re.search(r"\{[\s\S]*\}", content)
    if not match:
        raise ValueError("无法在文件中找到 JSON 对象")
    json_str = match.group(0)
    data = json.loads(json_str)

    # 兼容不同结构：递归查找任意层级的 key_events
    def _find_key_events(obj):
        if isinstance(obj, dict):
            if isinstance(obj.get("key_events"), list) and obj["key_events"]:
                return obj["key_events"]
            for v in obj.values():
                found = _find_key_events(v)
                if found:
                    return found
        elif isinstance(obj, list):
            for item in obj:
                found = _find_key_events(item)
                if found:
                    return found
        return None

    if isinstance(data, dict) and isinstance(data.get("events"), list) and data["events"]:
        events = _normalize_top_level_events(data["events"])
    elif isinstance(data, list) and data and any(isinstance(item, dict) for item in data):
        events = _normalize_top_level_events(data)
    else:
        events = _find_key_events(data) or []
    if not events:
        raise ValueError("key_events 为空或不存在")
    _normalize_events_teams(events)
    return events


def filter_events(
    events: list,
    indices: Optional[list[int]] = None,
    prompt: Optional[str] = None,
) -> list:
    """
    筛选事件。

    参数:
        events: 完整事件列表
        indices: 指定索引，如 [0, 4, 7] 表示第 1、5、8 个事件
        prompt: 通用筛选条件；会在 event_type / raw_desc / game_time 中做不区分大小写的包含匹配
    """
    if indices is not None:
        # 按给定索引精确选取事件，并在事件中记录原始索引（event_index），
        # 便于后续切片命名与 log 中的 key_events 索引一一对应。
        selected: list[dict] = []
        for idx in indices:
            if 0 <= idx < len(events):
                ev = dict(events[idx])
                ev["event_index"] = idx
                selected.append(ev)
        return selected

    if prompt:
        prompt_lower = prompt.lower()
        result = []
        for idx, ev in enumerate(events):
            raw = (ev.get("raw_desc") or "").lower()
            game_time = (ev.get("game_time") or "").lower()
            event_type = (ev.get("event_type") or "").lower()
            haystack = " ".join(x for x in (event_type, raw, game_time) if x)
            if prompt_lower in haystack:
                ev_copy = dict(ev)
                ev_copy["event_index"] = idx
                result.append(ev_copy)
        return result

    return events


def clip_segments(
    video_path: str,
    events: list,
    output_dir: str,
    prefix: str = "clip",
    accurate_duration: bool = True,
) -> list[str]:
    """
    使用 ffmpeg 从全场视频中切出每个事件对应的时间段。
    时间使用 event_data 的 start_timestamp / end_timestamp（视频内秒数）。

    参数:
        video_path: 全场视频路径
        events: 事件列表，每项需有 start_timestamp, end_timestamp
        output_dir: 输出目录
        prefix: 输出文件名前缀
        accurate_duration: 若 True（默认），使用重编码保证时长精确（解说卡点需要）
                         若 False，使用 -c copy 快速切片（可能因关键帧偏差多出几秒）

    返回: 切出的视频文件路径列表
    """
    out = Path(output_dir)
    out.mkdir(parents=True, exist_ok=True)
    video_path = Path(video_path).resolve()
    if not video_path.exists():
        raise FileNotFoundError(f"视频不存在: {video_path}")

    clips = []
    for i, ev in enumerate(events):
        start_ts = float(ev.get("start_timestamp", 0))
        end_ts = float(ev.get("end_timestamp", start_ts + 10))
        duration = end_ts - start_ts
        if duration <= 0:
            duration = 10.0

        # 命名规则: clip_05_event_704.80-715.30.mp4
        # clip 编号 = key_events 索引 + 1（log 中第 0 条事件 → clip_01）。
        clip_idx = int(ev.get("event_index", i)) + 1
        raw_event_type = ev.get("event_type", "event")
        # 规范化 event_type: 全小写，非字母数字替换为下划线，去掉首尾下划线
        safe_event_type = re.sub(r"[^a-z0-9]+", "_", str(raw_event_type).lower()).strip("_") or "event"
        start_label = f"{start_ts:.2f}"
        end_label = f"{end_ts:.2f}"

        # 固定使用 clip_ 前缀，生成 clip_XX_xxx_669.00-680.00.mp4 风格文件名
        out_name = f"clip_{clip_idx:02d}_{safe_event_type}_{start_label}-{end_label}.mp4"
        out_path = out / out_name

        # 已存在且大小 > 0 则跳过，避免重复切片
        if out_path.exists() and out_path.stat().st_size > 0:
            clips.append(str(out_path))
            print(f"    ⏭  {out_name} 已存在，跳过切片")
            continue

        if accurate_duration:
            # 重编码保证时长精确，便于解说与画面卡点
            cmd = [
                "ffmpeg", "-y", "-ss", str(start_ts),
                "-i", str(video_path), "-t", str(duration),
                "-c:v", "libx264", "-preset", "fast", "-c:a", "aac",
                str(out_path),
            ]
            proc = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
            if proc.returncode == 0 and out_path.exists():
                clips.append(str(out_path))
                print(f"    [ok] {out_name} ({duration:.1f}s, 精确切片)")
            else:
                err = (proc.stderr or proc.stdout or "")[-300:]
                print(f"    ✗ {out_name} 切片失败: {err}")
        else:
            # -c copy 快速切片（时长可能因关键帧偏差略长）
            cmd = [
                "ffmpeg", "-y", "-ss", str(start_ts),
                "-i", str(video_path), "-t", str(duration),
                "-c", "copy", "-avoid_negative_ts", "make_zero",
                str(out_path),
            ]
            proc = subprocess.run(cmd, capture_output=True, text=True, timeout=90)
            if proc.returncode == 0 and out_path.exists():
                clips.append(str(out_path))
                print(f"    [ok] {out_name} ({duration:.1f}s)")
            else:
                err = (proc.stderr or proc.stdout or "unknown")
                err_tail = err.strip().split("\n")[-5:] if err else []
                err_msg = "\n".join(err_tail) if err_tail else err[:300]
                print(f"    ✗ {out_name} 切片失败: {err_msg}")
                cmd_fallback = [
                    "ffmpeg", "-y", "-ss", str(start_ts),
                    "-i", str(video_path), "-t", str(duration),
                    "-c:v", "libx264", "-preset", "fast", "-c:a", "aac",
                    str(out_path),
                ]
                proc2 = subprocess.run(cmd_fallback, capture_output=True, text=True, timeout=120)
                if proc2.returncode == 0 and out_path.exists():
                    clips.append(str(out_path))
                    print(f"    [ok] {out_name} (重编码回退, {duration:.1f}s)")
                else:
                    err2 = (proc2.stderr or "").strip().split("\n")[-3:]
                    print(f"      重编码也失败: {' '.join(err2)}")

    return clips


def synthetic_event_for_clip_without_key_events(clip_path: str | Path, clip_duration: float) -> dict:
    """
    无 key_events / 无 raw_desc 时使用：仅保留时间戳（若文件名含 _start-end. 模式）与时长。
    多模态解说以画面为主，不依赖结构化事件。
    """
    p = Path(clip_path)
    ev: dict = {
        "raw_desc": "",
        "game_time": "",
        "start_timestamp": 0.0,
        "end_timestamp": float(clip_duration),
    }
    m = re.search(
        r"_(\d+(?:\.\d+)?)-(\d+(?:\.\d+)?)\.(mp4|mov|mkv|avi|flv|wmv)$",
        p.name,
        re.IGNORECASE,
    )
    if m:
        ev["start_timestamp"] = float(m.group(1))
        ev["end_timestamp"] = float(m.group(2))
    return ev


def slice_time_ranges(
    video_path: str,
    ranges: list[tuple[float, float]],
    output_dir: str,
    stem_prefix: str = "clip",
    accurate_duration: bool = True,
) -> list[str]:
    """
    从全场视频按 (start_sec, end_sec) 列表切出片段，命名 clip_XX_{start}-{end}.mp4。
    返回输出文件路径列表（与 ranges 顺序一致）。
    """
    out = Path(output_dir)
    out.mkdir(parents=True, exist_ok=True)
    video_path = Path(video_path).resolve()
    if not video_path.exists():
        raise FileNotFoundError(f"视频不存在: {video_path}")

    clips: list[str] = []
    for i, (start_ts, end_ts) in enumerate(ranges):
        start_ts = float(start_ts)
        end_ts = float(end_ts)
        duration = end_ts - start_ts
        if duration <= 0:
            duration = 1.0
            end_ts = start_ts + duration

        clip_idx = i + 1
        start_label = f"{start_ts:.2f}"
        end_label = f"{end_ts:.2f}"
        out_name = f"{stem_prefix}_{clip_idx:02d}_{start_label}-{end_label}.mp4"
        out_path = out / out_name

        if accurate_duration:
            cmd = [
                "ffmpeg", "-y", "-ss", str(start_ts),
                "-i", str(video_path), "-t", str(duration),
                "-c:v", "libx264", "-preset", "fast", "-c:a", "aac",
                str(out_path),
            ]
        else:
            cmd = [
                "ffmpeg", "-y", "-ss", str(start_ts),
                "-i", str(video_path), "-t", str(duration),
                "-c", "copy", "-avoid_negative_ts", "make_zero",
                str(out_path),
            ]
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=180)
        if proc.returncode == 0 and out_path.exists() and out_path.stat().st_size > 0:
            clips.append(str(out_path))
        else:
            err = (proc.stderr or proc.stdout or "")[-400:]
            raise RuntimeError(f"切片失败 {out_name}: {err}")

    return clips


def _sanitize_pickleball_raw_desc_for_prompt(raw_desc: str, event_type: str = "") -> str:
    """
    将 analyzer 的 raw_desc 清洗成“可见动作线索”。

    analyzer 日志里常同时包含画面描述、比分变化、确认得分等结论。对解说生成来说，
    比分/确认类结论容易让模型提前说结果，甚至覆盖真实画面；这里保留可见动作，
    删除比分、计分板、疑似制胜等推断性内容；保留“这一分结束/裁判判分”
    这类画面状态，避免把已结束的 score 片段误写成泛泛的间歇。
    """
    if not raw_desc or not raw_desc.strip():
        return ""

    text = raw_desc.strip()
    m = re.search(
        r"(?:画面描述支撑|画面描述)\s*[:：]\s*(.*?)(?:[;；]\s*比分变化支撑\s*[:：]|$)",
        text,
        flags=re.S,
    )
    if m:
        text = m.group(1).strip()
    else:
        text = re.split(r"[;；]\s*比分变化支撑\s*[:：]", text, maxsplit=1)[0].strip()
        text = re.sub(r"^\s*(?:画面描述支撑|画面描述)\s*[:：]\s*", "", text)

    remove_patterns = [
        r"计分板[^。；;]*[。；;]?",
        r"比分[^。；;]*(?:更新|增加|确认|严格|变为)[^。；;]*[。；;]?",
        r"得分时刻[^。；;]*[。；;]?",
        r"确认(?:该)?得分[^。；;]*[。；;]?",
        r"符合匹克球得分规则[^。；;]*[。；;]?",
        r"第二局分数[^。；;]*[。；;]?",
        r"疑似打出制胜分",
        r"结束回合",
        r"制胜分",
        r"得分已计入系统",
        r"该分已决出",
        r"[^。；;]*未能成功回防[^。；;]*[。；;]?",
        r"[^。；;]*未及回防[^。；;]*[。；;]?",
        r"[^。；;]*未能回防[^。；;]*[。；;]?",
    ]
    for pat in remove_patterns:
        text = re.sub(pat, "", text)

    replacements = {
        "明确的得分判罚手势": "明确的得分判罚手势",
        "得分判罚手势": "得分判罚手势",
        "得分后的调整阶段": "这一分结束后的调整阶段",
        "得分后调整阶段": "这一分结束后的调整阶段",
        "庆祝得分": "庆祝",
        "显露懊恼": "做出反应",
        "回合随即结束": "这一分随即结束",
        "回合结束": "这一分结束",
        "进入明确的回合间隙状态": "这一分结束后双方停止移动",
        "标志着": "显示出",
    }
    for old, new in replacements.items():
        text = text.replace(old, new)

    text = re.sub(r"双方明确的动作与肢体语言显示出[。；;，,]*\s*$", "", text)
    text = re.sub(r"显示出[。；;，,]*\s*$", "", text)
    text = re.sub(r"\s+", " ", text)
    text = re.sub(r"[，,]\s*[；;。]", "；", text)
    text = re.sub(r"[，,]\s*$", "", text)
    text = re.sub(r"[；;]\s*[；;]+", "；", text).strip(" ；;。")
    if not text:
        return ""
    phase_hints: list[str] = []
    ended_markers = [
        "已落地停止飞行",
        "场上无飞行球",
        "死球间隙",
        "持球准备发球",
        "下一分准备",
        "这一分结束后的调整",
    ]
    if any(marker in text for marker in ended_markers):
        phase_hints.append("片段画面已经是得分后/死球/下一分准备状态，禁止倒推发球、接发、上网或相持过程")
    if "得分判罚手势" in text or "裁判" in text and "判罚" in text:
        phase_hints.append("如果画面出现裁判判罚手势，应说明裁判正在判分/宣布得分")

    prefix = "可见动作线索（已去掉比分和计分板，只作时间顺序参考）"
    if str(event_type).lower() == "score":
        prefix += "；事件类型是 score，允许说这一分结束/裁判判分，但不要猜具体得分方式"
    if phase_hints:
        prefix += "；" + "；".join(phase_hints)
    return f"{prefix}：{text}"


def _infer_pickleball_key_event_focus(raw_desc: str, event_type: str = "") -> str:
    """
    从 analyzer 描述里提炼“这条 clip 最值得解说的关键事件”。

    这不是最终解说，只是给 prompt 一个焦点，避免模型把注意力浪费在回位、
    身体朝向、道具等低价值细节上。
    """
    text = _sanitize_pickleball_raw_desc_for_prompt(raw_desc, event_type)
    visible_text = text.split("：", 1)[-1] if "：" in text else text
    compact = visible_text.replace(" ", "")
    if not compact:
        return "先识别画面里最明显的击球、判分或庆祝动作，只围绕这个关键事件解说。"

    if "得分判罚手势" in compact or ("裁判" in compact and ("判分" in compact or "判罚" in compact)):
        return "关键事件：裁判判分后，持球选手回到底线附近，双方准备下一分。不要描述裁判道具或身体朝向。"

    if "低手截击" in compact or ("网前" in compact and "截击" in compact):
        if "庆祝" in compact:
            return "关键事件：白衣选手在网前完成低手截击后庆祝，这一分结束。重点说截击、球落地或庆祝，不要猜对手为什么丢分。"
        return "关键事件：网前截击后这一分结束。重点说截击和结束状态，不要倒推完整相持。"

    if "腾空" in compact or ("大幅度" in compact and "挥拍" in compact):
        return "关键事件：白衣选手前场大幅腾空伸展击球，随后落地回位，这一分结束。重点说这个大动作击球。"

    if "完成发球" in compact and ("底线" in compact or "相持" in compact):
        return "关键事件：发球后进入底线相持，随后球停在网前区域，这一分结束。重点说发球、相持和球停住。"

    if "已落地停止飞行" in compact or "场上无飞行球" in compact or "死球间隙" in compact:
        return "关键事件：球已经落地或场上无飞行球，这一分已经结束，双方准备下一分。不要倒推前面的击球过程。"

    if str(event_type).lower() == "score":
        return "关键事件：这是一个得分/一分结束片段。先找画面里最明确的结束动作或判分动作，不要猜具体得分方式。"

    return "关键事件：先找画面里最明显的击球、判分或庆祝动作，只围绕这个关键事件解说。"


def event_to_scene_info(ev: dict, clip_duration: float, sport: str = "basketball") -> dict:
    """
    将 key_event 转为解说生成所需的 scene_info 格式。
    含 raw_desc，供 CLIP_SCENE_COMMENTARY_PROMPT 使用。
    若 key_event 含 teams / scoring / score_after，一并传入供解说使用确切队名与进球球员。

    sport:
        - basketball: 使用 raw_desc 的篮球类映射与出手细分（历史行为）
        - pickleball: 不依赖事件细分，scene_type 固定为「通用」，不附加篮球 shot_* 字段
    """
    def _extract_players_from_raw_desc(s: str) -> list[str]:
        """
        从 SportsRadar 风格 raw_desc 中提取球员名。
        示例:
          "Turnover | player: Joseph LIN #1"
          "3pt Jump Shot made | player: Marcus FOSTER #17"
        可能出现多个 player 段，尽量全部提取。
        """
        if not s:
            return []
        players: list[str] = []
        # 匹配 player: Name #No（#No 可选）
        for m in re.finditer(r"player:\s*([^|#]+?)(?:\s*#(\d+))?(?:\s*\||\s*$)", s, flags=re.IGNORECASE):
            name = (m.group(1) or "").strip()
            no = (m.group(2) or "").strip()
            if not name:
                continue
            item = f"{name} #{no}" if no else name
            players.append(item)
        # 去重但保序
        seen = set()
        out = []
        for p in players:
            if p in seen:
                continue
            seen.add(p)
            out.append(p)
        return out

    raw_desc = ev.get("raw_desc", "") or ""
    game_time = ev.get("game_time", "") or ""
    sport_key = (sport or "basketball").strip().lower()
    prompt_raw_desc = raw_desc
    key_event_focus = ""

    if sport_key == "pickleball":
        scene_type = "通用"
        scene_category = "匹克球回合"
        shot_info = {}
        prompt_raw_desc = _sanitize_pickleball_raw_desc_for_prompt(raw_desc, ev.get("event_type", ""))
        key_event_focus = _infer_pickleball_key_event_focus(raw_desc, ev.get("event_type", ""))
    else:
        scene_type = _map_raw_desc_to_scene_type(raw_desc)
        scene_category = "进攻回合"
        shot_info = _parse_shot_from_raw_desc(raw_desc)

    if raw_desc.strip():
        key_moment = f"比赛时间 {game_time}，{raw_desc}" if game_time else raw_desc
        description = key_moment
    else:
        key_moment = "（无结构化事件数据；请完全依据本段视频画面解说）"
        description = key_moment

    out = {
        "start_time": 0,
        "end_time": clip_duration,
        "scene_type": scene_type,
        "scene_category": scene_category,
        "key_moment": key_moment,
        "description": description,
        "evidence": raw_desc.replace(" ", ""),
        "players": _extract_players_from_raw_desc(raw_desc),
        "raw_desc": raw_desc,  # 供 clip 解说 prompt 作为主要辅助信息
        "prompt_raw_desc": prompt_raw_desc,
        "key_event_focus": key_event_focus,
    }
    if shot_info:
        out.update(shot_info)

    if ev.get("teams"):
        out["teams"] = ev["teams"]
    if ev.get("scoring"):
        out["scoring"] = ev["scoring"]
    if ev.get("score_after") is not None:
        out["score_after"] = ev["score_after"]
    return out
