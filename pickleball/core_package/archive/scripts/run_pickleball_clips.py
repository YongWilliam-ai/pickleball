#!/usr/bin/env python3
"""
Clip commentary pipeline for pickleball and related sports workflows.

Legacy entry (archived). The supported workflow is run_simple_commentary.py
in the core_package root. Run this file only when you need the old multi-mode
pipeline (clips-only / slice / key_events integration with sport_loader prompts).

Location: core_package/archive/scripts/run_pickleball_clips.py — run from repo
docs in archive/README.md.
"""

from __future__ import annotations

import json
import os
import random
import re
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

# archive/scripts/ -> core_package/
_CORE_PACKAGE_DIR = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(_CORE_PACKAGE_DIR))


def _configure_console_output() -> None:
    """Avoid UnicodeEncodeError on legacy Windows terminals."""
    for stream_name in ("stdout", "stderr"):
        stream = getattr(sys, stream_name, None)
        if stream is None or not hasattr(stream, "reconfigure"):
            continue
        try:
            stream.reconfigure(errors="backslashreplace")
        except Exception:
            pass


_configure_console_output()

try:
    from dotenv import load_dotenv

    env_file = _CORE_PACKAGE_DIR / ".env"
    if env_file.exists():
        load_dotenv(env_file)
    else:
        load_dotenv()
except ImportError:
    pass

from config import (
    COMMENTARY_STYLES,
    NEW_VOICE_COMMENTARY_API_KEY,
    NEW_VOICE_COMMENTARY_BASE_URL,
    NEW_VOICE_COMMENTARY_MODEL,
)
from pipeline.clip import (
    event_to_scene_info,
    load_key_events,
    slice_time_ranges,
    synthetic_event_for_clip_without_key_events,
)
from pipeline.core_generator import VideoCommentaryGenerator
from pipeline.pickleball_rules import (
    build_pickleball_broadcast_modules,
    build_pickleball_outcome_guard,
    build_pickleball_rule_context,
    enforce_pickleball_broadcast_modules,
    merge_pickleball_outcome_guard_with_broadcast_fact,
    refine_pickleball_rule_context_with_broadcast_fact,
)
from pipeline.prompt_templates import get_sport_config, set_sport


VIDEO_EXTENSIONS = {".mp4", ".mov", ".mkv", ".avi", ".flv", ".wmv"}
PROJECT_ROOT = _CORE_PACKAGE_DIR.parent
DEFAULT_PROJECT_CLIPS_DIR = _CORE_PACKAGE_DIR / "clips"
DEFAULT_EXTERNAL_CLIPS_DIR_NAMES = ("clips_from_txt_times", "clips")
AUTO_EVENTS_FILE_GLOBS = (
    "key_events*.json",
    "*prediction_summary*.json",
    "*events*.json",
)
BALL_ANALYSIS_DIR_GLOBS = (
    "pred_results*",
    "ball_analysis*",
)


def _session_variant_offset() -> int:
    """Allow reproducible override while varying template picks across sessions."""
    raw = str(os.getenv("COMMENTARY_SESSION_VARIANT_OFFSET") or "").strip()
    if raw:
        try:
            return int(raw)
        except ValueError:
            pass
    return random.randint(0, 1_000_000)


COMMENTARY_SESSION_VARIANT_OFFSET = _session_variant_offset()
STYLE1_EMOTION_TOKENS_ZH = (
    "漂亮",
    "精彩",
    "太硬了",
    "太扎实了",
    "太果断了",
    "机会来了",
    "直接打成",
    "拿下这分",
    "这一分真硬",
)
BASE_GENERIC_IDENTITY_TERMS_ZH = (
    "白方",
    "紫方",
    "粉衣方",
    "红方",
    "蓝方",
    "黑方",
    "黄方",
    "绿方",
    "橙方",
    "白衣方",
    "紫衣方",
    "红衣方",
    "蓝衣方",
    "黑衣方",
    "黄衣方",
    "绿衣方",
    "橙衣方",
    "白衣",
    "紫衣",
    "粉衣",
    "红衣",
    "蓝衣",
    "黑衣",
    "黄衣",
    "绿衣",
    "橙衣",
    "粉方",
    "白队",
    "紫队",
    "红队",
    "蓝队",
    "黑队",
    "黄队",
    "绿队",
    "橙队",
    "近端",
    "远端",
    "近侧",
    "远侧",
    "淡紫色",
    "白色方",
    "紫色方",
    "红色方",
    "蓝色方",
    "黑色方",
    "黄色方",
    "绿色方",
    "橙色方",
)
# Keep the built-in alias map empty by default. Match-specific transliterations
# should be injected from scene metadata or environment configuration rather than
# hardcoded into the pipeline.
DEFAULT_PLAYER_ALIASES_ZH: dict[str, list[str]] = {}
ZH_EST_CHARS_PER_SECOND = 6.5
EN_EST_WORDS_PER_SECOND = 2.6
FACTS_FIRST_FILLER_BANK_ZH = {
    "serve_openers": [
        "这一拍先由{server}发起。",
        "{server}先把这一球发出来。",
        "这一分由{server}先开。",
        "{server}站到底线先发这一拍。",
        "{server}把这一分的发球带起来，节奏马上就立住了。",
    ],
    "pressure_builders": [
        "接发这一下压得很深，后面立刻就得接着处理。",
        "前面先把底线这口气顶住了，回合越打越有强度。",
        "第三拍往前一送，整段对抗马上就提速了。",
        "这几拍的压迫感很足，谁都不肯轻易松手。",
        "回球质量一直压得很实，节奏就在这里被推高了。",
        "前半段先把线路顶住，后面一下就往前压出来了。",
        "这球不是慢慢磨过去的，节奏从中段就已经抬起来了。",
        "前几拍先把场地宽度拉开，压力是一口一口推上来的。",
        # 口播化扩充
        "这几拍的对抗强度一下就顶上来了。",
        "中段开始明显提速了，压力在往上走。",
        "双方都不松，这一分的张力已经出来了。",
        "越打越紧，这几拍开始上强度了。",
        "节奏在往上提，这边已经开始施压了。",
        "{winner}这一端把压力顶出来了，节奏马上紧了。",
    ],
    "net_battle_fillers": [
        "网前这一下已经拼起来了，拍面一直在往前抢。",
        "厨房线附近的对抗很紧，谁先顶住谁就先占上风。",
        "这几拍都挤在网前解决，节奏一下就绷得很满。",
        "网前这一段越打越快，压力全在拍头速度上。",
        "双方在厨房线前都不肯让，这个强度已经顶上来了。",
        "网前这口气势很足，来回几拍都在抢高点。",
        "短兵相接的节奏已经出来了，这里拼的就是先手。",
        "网前一直在对上，谁先把线路压住谁就更主动。",
        # 口播化扩充
        "网前这一段，拍头速度全拉起来了。",
        "厨房线这里已经绷住了，节奏非常紧。",
        "两边都在抢先手，网前对抗完全打起来了。",
        "就在厨房线这儿，手速已经拼出来了。",
        "这一段就是纯网前对抗，谁都不让。",
        "{winner}在网前这里拍面一直在往前压。",
    ],
    "official_call_reset": [
        "裁判这边一示意，整段节奏还没完全掉下去。",
        "这一分虽然已经定了，但场上的张力还在。",
        "裁判确认很快，双方的比赛节奏也没有断开。",
        "判分一出来，场上的气势其实还在往前走。",
        "这一段已经进入判分，但比赛那口气还留在这里。",
        "死球状态很短，整个片段的强度没有一下散掉。",
        "裁判把结果定下来，场上的节奏还是连着的。",
        "这一分刚确认，整段片子的张力还挂得住。",
        # 口播化扩充（动作+推进）
        "裁判这边确认了，双方马上回位。",
        "分给出来了，双方迅速准备下一分。",
        "裁判判分，这边已经回到位置了。",
        "这一分落定，场上马上进入下一拍准备。",
        "判分结束，节奏还在，马上继续。",
    ],
    "critical_finish_energy": [
        "这一下的分量很重，谁都知道不能松。",
        "关键分的压力全压在这一拍上了。",
        "这一分的价值很大，场上的气势也完全拉满。",
        "这已经是重压之下的一拍了，强度明显不一样。",
        "关键时刻还能这样顶住，整段气势一下就炸起来了。",
        "这一拍的分量出来以后，现场感一下就上来了。",
        "到了这种分上，处理球的胆量和稳定都得顶住。",
        "关键分的味道很浓，这一下谁都不敢松半拍。",
        # 口播化扩充
        "这一分的分量，完全打出来了。",
        "关键时刻这一拍，太关键了。",
        "这一分的价值，在这一下体现出来了。",
        "这种关键分，打得很硬。",
        "这一拍在关键时刻，分量非常重。",
        "关键分上这一拍，{winner}执行得很到位。",
    ],
}
FACTS_FIRST_FILLER_BANK_EN = {
    "serve_openers": [
        "{server} starts the point on serve.",
        "{server} opens this one from the baseline.",
        "The serve comes first from {server}.",
        "{server} kicks this rally off with the serve.",
    ],
    "pressure_builders": [
        "The return lands deep and the next contact has to come from a tougher spot.",
        "One reply sits up just enough to bring the pressure forward.",
        "The third ball stays low and keeps the rally from opening early.",
        "Neither side finds much space through the middle of the exchange.",
        "{winner} keeps pushing the pressure through the middle of the exchange.",
        "{server} holds the opening depth and keeps the rally from opening early.",
        "{winner} finds the edge of the court and gives the next reply nowhere comfortable to land.",
    ],
    "net_battle_fillers": [
        "Both sides are right on the kitchen line and the hands are taking over.",
        "This is living in the kitchen now, with both sides volleying out in front.",
        "The exchange is right on top of the net and nobody is backing away.",
        "The volley pressure is happening almost on the tape.",
        "{winner} is right on the tape now and the volley battle is fully on.",
        "{winner} and the opponent are trading volleys almost on top of the net.",
        "{winner} gets established at the kitchen line and the hand fight takes over from there.",
    ],
    "official_call_reset": [
        "The official gives the point and both players reset.",
        "The call is made and the court settles for the next point.",
        "That point is awarded and play resets quickly.",
    ],
    "critical_finish_energy": [
        "This one carries real weight.",
        "That is a big point to finish.",
        "The pressure is fully on here.",
        "A clean finish matters a lot at this stage.",
        "{winner} is carrying the pressure shot by shot here.",
        "{winner} stays on top of a point that carries real weight.",
        "{winner} finishes a rally where every contact suddenly matters more.",
    ],
}
EN_ACTION_STOCK_PATTERNS: tuple[tuple[str, str], ...] = (
    ("baseline pattern", r"\bbaseline pattern\b"),
    ("handle a higher ball", r"\bhas to handle a higher ball\b"),
    ("deal with a higher ball", r"\bhas to deal with a higher ball\b"),
    ("higher ball changes the rhythm", r"\bhigher ball changes the rhythm\b"),
    ("changes the rhythm", r"\bchanges the rhythm\b"),
    ("pattern settles again", r"\bpattern settles again\b"),
    ("builds real pressure", r"\bbuilds real pressure\b"),
    ("develops in a measured way", r"\bdevelops in a measured way\b"),
    ("floating reply high contact", r"\bfloating reply\b.*\b(?:higher contact|higher ball|shoulder(?:-height| height)|strike zone)\b"),
    ("extra arc high contact", r"\bextra arc\b.*\b(?:higher contact|shoulder(?:-height| height)|strike zone)\b"),
    ("ball sits up high contact", r"\bball sits up\b.*\b(?:higher contact|strike zone)\b"),
)
FACTS_FIRST_SERVE_CLAUSES_ZH = [
    "这一分先由{server}发起。",
    "{server}先发这一球。",
    "{server}站到底线先开这一拍。",
    "这一球还是{server}先来。",
    "{server}把这一拍先送出来。",
    "发球权先在{server}手里。",
    "这一分轮到{server}先开。",
    "{server}先把这一分打响。",
]
FACTS_FIRST_SERVE_CLAUSES_EN = [
    "This point starts with {server} serving.",
    "We begin with {server} on the serve.",
    "{server} opens the point on serve here.",
    "It is {server} starting the rally with the serve.",
]
TIMING_AWARE_FILLER_BANK_ZH = {
    "serve_rhythm_fillers": [
        "刚一开球，回合就顺势接上。",
        "这一分从开球就不慢，接发马上给上压力。",
        "先是把球送进来，前两拍马上咬住。",
        "刚一开球，回合就往前推了。",
        "这球从开局开始就没拖，节奏马上起来了。",
        "刚开球，双方就把前两拍顶上了。",
    ],
    "rally_pulse_fillers": [
        "来回这几拍已经顶起来了，拍速在往上走。",
        "中段这口节奏很快，双方都在抢先手。",
        "这几拍对拉已经有强度了，谁都不想先退。",
        "网前这一口对抗感很足，拍面一直在往前压。",
        "这一段来回处理很紧，出手都很坚决。",
        "回合中间这几拍越打越快，压力一下就出来了。",
    ],
    "end_pressure_fillers": [
        "最后这一拍很关键。",
        "机会就在这里出来了。",
        "这一拍处理的质量很高。",
        "节奏已经顶到最后这一板了。",
        "就看最后这一下谁更稳。",
    ],
}


# ---- 路径、片段命名与基础元数据解析 ----


# Override the legacy mojibake banks with clean zh strings so runtime output
# stays readable and we can evolve style behavior without touching the damaged
# constants above.
FACTS_FIRST_FILLER_BANK_ZH = {
    "serve_openers": [
        "这一分先由{server}发球。",
        "{server}先把这一球开出来。",
        "先看{server}这边发球。",
        "{server}站到底线先发这一拍。",
    ],
    "pressure_builders": [
        "接发压得很深，后面这一拍马上就得跟上处理。",
        "底线这几拍先咬住了，回合的强度慢慢提起来了。",
        "第三拍往前一送，整段对抗马上就开始提速。",
        "这几拍的压迫感很足，谁都不肯先松。",
        "回球质量一直压得很实，节奏就在这里被推高了。",
        "前半段先把线路顶住，后面一下就往前压出来了。",
    ],
    "net_battle_fillers": [
        "网前这一下已经拼起来了，拍面一直在往前抢。",
        "厨房线附近的对抗很紧，谁先顶住谁就先占上风。",
        "这几拍都挤在网前解决，节奏一下就绷满了。",
        "网前这一段越打越快，压力全在拍头速度上。",
        "双方在厨房线前都不肯让，强度已经顶上来了。",
        "短兵相接的节奏已经出来了，这里拼的就是先手。",
    ],
    "official_call_reset": [
        "裁判这边一示意，这一分就定下来了。",
        "判分很快，双方也马上回到位上。",
        "裁判确认之后，场上立刻准备下一分。",
        "这一分落定，节奏没有完全掉下去。",
    ],
    "critical_finish_energy": [
        "这一分的分量很重，谁都知道不能松。",
        "关键分的压力全压在这一拍上了。",
        "这一分的价值很大，场上的气势也完全拉满。",
        "关键时刻还能这样顶住，整段气势一下就起来了。",
        "到了这种分上，处理球的胆量和稳定都得顶住。",
        "关键分的味道很浓，这一下谁都不敢松半拍。",
        "这一拍在关键时刻，分量非常重。",
        "关键分上这一拍，{winner}执行得很到位。",
    ],
}

FACTS_FIRST_SERVE_CLAUSES_ZH = [
    "这一分先由{server}发球。",
    "{server}先发这一球。",
    "{server}站到底线先开这一拍。",
    "这一球还是{server}先来。",
    "发球权先在{server}手里。",
    "这一分轮到{server}先开。",
]

TIMING_AWARE_FILLER_BANK_ZH = {
    "serve_rhythm_fillers": [
        "发球一开，接发马上给上压力。",
        "开球之后，前两拍立刻就咬住了。",
        "这一分从发球开始就不慢，接发跟得很紧。",
        "发球之后没有拖，前两拍马上对上了。",
    ],
    "rally_pulse_fillers": [
        "来回这几拍已经顶起来了，拍速在往上走。",
        "中段这口节奏很快，双方都在抢先手。",
        "这几拍对拉已经有强度了，谁都不想先退。",
        "网前这一下对抗感很足，拍面一直在往前压。",
        "这一段来回处理很紧，出手都很坚决。",
        "回合中间这几拍越打越快，压力一下就出来了。",
    ],
    "end_pressure_fillers": [
        "最后这一下很关键。",
        "机会就在这里出来了。",
        "这一拍处理的质量很高。",
        "节奏已经顶到最后这一板了。",
        "就看最后这一下谁更稳。",
    ],
}

def _existing_path(value: str | None) -> Path | None:
    """Resolve an env/config path only when it exists."""
    if not value:
        return None
    try:
        path = Path(value).expanduser().resolve()
    except Exception:
        return None
    return path if path.exists() else None


def _dedupe_paths(paths: list[Path]) -> list[Path]:
    seen: set[str] = set()
    unique: list[Path] = []
    for path in paths:
        try:
            key = str(path.resolve()).lower()
        except Exception:
            key = str(path).lower()
        if key in seen:
            continue
        seen.add(key)
        unique.append(path)
    return unique


def _runtime_search_roots(clips_dir: Path | None = None) -> list[Path]:
    roots: list[Path] = []
    if clips_dir:
        try:
            clips_dir = clips_dir.resolve()
        except Exception:
            pass
        roots.extend(
            [
                clips_dir,
                clips_dir.parent,
                clips_dir.parent.parent,
            ]
        )
    roots.extend(
        [
            Path.cwd(),
            _CORE_PACKAGE_DIR,
            PROJECT_ROOT,
        ]
    )
    return _dedupe_paths([root for root in roots if root])


def _discover_auto_events_file(clips_dir: Path | None = None) -> Path | None:
    """Find a nearby events file without binding defaults to one match name."""
    candidates: list[Path] = []
    env_path = _existing_path(os.getenv("PICKLEBALL_EVENTS_FILE"))
    if env_path:
        candidates.append(env_path)
    search_roots: list[Path] = []
    if clips_dir:
        clips_dir = clips_dir.resolve()
        search_roots.extend([clips_dir, clips_dir.parent, clips_dir.parent.parent])
    search_roots.append(_CORE_PACKAGE_DIR)
    for root in search_roots:
        if not root or not root.exists() or not root.is_dir():
            continue
        for pattern in AUTO_EVENTS_FILE_GLOBS:
            try:
                candidates.extend(sorted(root.glob(pattern)))
            except Exception:
                continue
    seen: set[str] = set()
    for candidate in candidates:
        key = str(candidate).lower()
        if key in seen:
            continue
        seen.add(key)
        if candidate.exists() and candidate.is_file():
            return candidate.resolve()
    for folder in filter(None, [clips_dir, clips_dir.parent if clips_dir else None, _CORE_PACKAGE_DIR]):
        try:
            for candidate in sorted(folder.glob("*key_events*.json")):
                if candidate.is_file():
                    return candidate.resolve()
        except Exception:
            continue
    return None


def _default_clips_dir() -> str:
    """返回默认片段目录，优先使用项目同级的外部 clips 数据目录。"""
    env_dir = _existing_path(os.getenv("PICKLEBALL_CLIPS_DIR"))
    if env_dir and env_dir.is_dir():
        return str(env_dir)
    for root in _runtime_search_roots():
        if not root.exists() or not root.is_dir():
            continue
        for name in DEFAULT_EXTERNAL_CLIPS_DIR_NAMES:
            candidate = root / name
            if candidate.exists() and candidate.is_dir():
                return str(candidate.resolve())
    return str(DEFAULT_PROJECT_CLIPS_DIR)


def _ffprobe_duration_seconds(path: str | Path) -> float:
    """调用 ffprobe 读取媒体时长，失败时返回 0。"""
    try:
        proc = subprocess.run(
            [
                "ffprobe",
                "-v",
                "error",
                "-show_entries",
                "format=duration",
                "-of",
                "default=noprint_wrappers=1:nokey=1",
                str(path),
            ],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=15,
        )
        if proc.returncode == 0 and proc.stdout.strip():
            return float(proc.stdout.strip())
    except Exception:
        pass
    return 0.0


def _extract_game_id_from_log_filename(log_path: Path) -> str:
    """从日志文件名中提取比赛或视频 id。"""
    stem = log_path.stem
    m = re.match(r"^\d{4}_(.+)$", stem)
    return m.group(1) if m else stem


def _extract_game_id_from_log_content(log_path: Path) -> str:
    """优先从日志 JSON 内容读取 video_id，失败再回退到文件名。"""
    try:
        content = log_path.read_text(encoding="utf-8")
        match = re.search(r"\{[\s\S]*\}", content)
        if not match:
            return _extract_game_id_from_log_filename(log_path)
        data = json.loads(match.group(0))
        video_id = (data.get("video_meta") or {}).get("video_id")
        return video_id or _extract_game_id_from_log_filename(log_path)
    except Exception:
        return _extract_game_id_from_log_filename(log_path)


def _clip_sort_key(path: Path) -> tuple[int, str]:
    """生成片段排序键，优先按 clip 编号排序。"""
    name = path.name
    num = _extract_clip_number_from_name(name)
    if num is None:
        return (1, name)
    return (0, f"{num:06d}")


def _list_video_clips_in_dir(clips_dir: Path, require_clip_prefix: bool = False) -> list[Path]:
    """扫描目录中的视频片段，并按统一规则排序返回。"""
    paths: list[Path] = []
    for path in clips_dir.iterdir():
        if not path.is_file():
            continue
        if path.suffix.lower() not in VIDEO_EXTENSIONS:
            continue
        if require_clip_prefix and not path.name.startswith("clip_"):
            continue
        paths.append(path.resolve())
    return sorted(paths, key=_clip_sort_key)


def _clip_stem(path: str | Path) -> str:
    """安全获取路径的 stem，异常时回退为字符串本身。"""
    try:
        return Path(path).stem
    except Exception:
        return str(path)


def _extract_clip_number_from_name(name: str) -> int | None:
    """从 `clip_001_xxx` 这类文件名中解析片段编号。"""
    m = re.match(r"^clip_(\d+)_", name)
    if not m:
        return None
    try:
        return int(m.group(1))
    except Exception:
        return None


def _extract_clip_event_type_from_name(name: str) -> str:
    """从片段文件名中解析事件类型标记。"""
    stem = Path(name).stem
    m = re.match(r"^clip_\d+_([a-z0-9_]+)_\d+(?:\.\d+)?-\d+(?:\.\d+)?$", stem, flags=re.IGNORECASE)
    if not m:
        return ""
    return m.group(1).lower()


def _parse_clip_time_token(token: str) -> float | None:
    """把文件名里的时间 token 解析为秒数。"""
    token = str(token or "").strip()
    if not token:
        return None
    mm_ss = re.fullmatch(r"(\d+)-(\d+(?:\.\d+)?)", token)
    if mm_ss:
        try:
            return int(mm_ss.group(1)) * 60.0 + float(mm_ss.group(2))
        except Exception:
            return None
    plain = re.fullmatch(r"\d+(?:\.\d+)?", token)
    if plain:
        try:
            return float(token)
        except Exception:
            return None
    return None


def _extract_clip_time_range_from_name(name: str) -> tuple[float, float] | None:
    """从片段文件名中提取起止时间范围。"""
    stem = Path(name).stem
    mm_ss_match = re.search(r"_(\d+-\d+(?:\.\d+)?)_(\d+-\d+(?:\.\d+)?)$", stem)
    if mm_ss_match:
        start = _parse_clip_time_token(mm_ss_match.group(1))
        end = _parse_clip_time_token(mm_ss_match.group(2))
        if start is not None and end is not None:
            return start, end
    m = re.search(r"_(\d+(?:\.\d+)?)-(\d+(?:\.\d+)?)$", stem)
    if not m:
        return None
    try:
        return float(m.group(1)), float(m.group(2))
    except Exception:
        return None


def _event_type_compatible(clip_event_type: str, event_type: str) -> bool:
    """判断片段事件类型与事件记录类型是否可视为同一类。"""
    clip_event_type = str(clip_event_type or "").strip().lower()
    event_type = str(event_type or "").strip().lower()
    if not clip_event_type or not event_type:
        return False
    if clip_event_type == event_type:
        return True
    score_family = {"score", "score_and_side_out", "side_out"}
    return clip_event_type in score_family and event_type in score_family


def _time_overlap_ratio(clip_range: tuple[float, float] | None, event_range: tuple[float, float] | None) -> float:
    """计算片段时间窗与事件时间窗的重叠比例。"""
    if not clip_range or not event_range:
        return 0.0
    a0, a1 = clip_range
    b0, b1 = event_range
    inter = max(0.0, min(a1, b1) - max(a0, b0))
    clip_len = max(a1 - a0, 0.001)
    return inter / clip_len


def _event_range(ev: dict) -> tuple[float, float]:
    """把事件字典统一转换成 `(start, end)` 时间范围。"""
    try:
        start = float(ev.get("start_timestamp", ev.get("event_start_timestamp", 0)) or 0.0)
    except Exception:
        start = 0.0
    try:
        end = float(ev.get("end_timestamp", ev.get("event_end_timestamp", start)) or start)
    except Exception:
        end = start
    if end < start:
        end = start
    return (start, end)


def _valid_ball_analysis_root(root: Path | None) -> bool:
    """判断目录是否包含可用的球轨迹分析产物。"""
    if not root:
        return False
    try:
        root = root.resolve()
    except Exception:
        return False
    return (
        root.exists()
        and root.is_dir()
        and ((root / "all_ball_analysis.json").exists() or (root / "prediction_summary.json").exists())
    )


def _detect_ball_analysis_root(clips_dir: Path | None, explicit_root: str | None = None) -> Path | None:
    """按项目相对路径和 clips 邻近目录自动定位球轨迹分析根目录。"""
    candidates: list[Path] = []
    if explicit_root:
        candidates.append(Path(explicit_root))
    env_root = _existing_path(os.getenv("PICKLEBALL_BALL_ANALYSIS_ROOT"))
    if env_root:
        candidates.append(env_root)
    candidates.extend(_runtime_search_roots(clips_dir))
    expanded: list[Path] = []
    for candidate in _dedupe_paths(candidates):
        expanded.append(candidate)
        if candidate.exists() and candidate.is_dir():
            for pattern in BALL_ANALYSIS_DIR_GLOBS:
                try:
                    for child in sorted(candidate.glob(pattern)):
                        expanded.append(child)
                        nested = child / child.name
                        if nested.exists():
                            expanded.append(nested)
                except Exception:
                    continue
    for candidate in expanded:
        if _valid_ball_analysis_root(candidate):
            return candidate.resolve()
    return None


def _safe_float(value: Any, default: float = 0.0) -> float:
    """安全转成 float，失败时回退默认值。"""
    try:
        if value is None:
            return default
        return float(value)
    except Exception:
        return default


def _clip_relative_seconds_from_frame(frame_value: Any, fps: float) -> float | None:
    """按 fps 把帧号换算成片段内部秒数。"""
    frame = _safe_float(frame_value, -1.0)
    if frame < 0 or fps <= 0:
        return None
    return round(frame / fps, 3)


def _normalize_ball_timing_entry(
    raw: dict[str, Any],
    clip_duration: float | None = None,
    prediction_meta: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """把原始 ball analysis 结果归一化成统一的时序特征结构。"""
    folder_idx_value = raw.get("folder_idx")
    if folder_idx_value is None:
        folder_idx_value = raw.get("segment_index", -1)
    try:
        folder_idx = int(folder_idx_value)
    except Exception:
        folder_idx = -1
    fps = _safe_float(raw.get("fps"), 60.0) or 60.0
    folder_time_info = dict(raw.get("folder_time_info") or {})
    vis_time_info = dict(raw.get("vis_time_info") or {})
    prediction_meta = dict(prediction_meta or {})

    duration_seconds = max(
        _safe_float(clip_duration, 0.0),
        _safe_float(folder_time_info.get("duration"), 0.0),
        _safe_float(prediction_meta.get("duration"), 0.0),
    )
    if duration_seconds <= 0:
        duration_seconds = max(_safe_float(vis_time_info.get("vis_end_clip_sec"), 0.0), 0.0)

    # Preserve the original ball-tracking rows so later stages can derive
    # semantic clues instead of only relying on flat counts.
    hit_points_raw = [dict(item) for item in list(raw.get("hit_points") or []) if isinstance(item, dict)]
    bounce_points_raw = [dict(item) for item in list(raw.get("bounce_points") or []) if isinstance(item, dict)]
    crossings_raw = [dict(item) for item in list(raw.get("crossings") or []) if isinstance(item, dict)]
    ball_paths_raw = [dict(item) for item in list(raw.get("ball_paths") or []) if isinstance(item, dict)]

    def _offsets(points: list[dict[str, Any]]) -> list[float]:
        values: list[float] = []
        for point in points or []:
            sec = _clip_relative_seconds_from_frame(point.get("frame"), fps)
            if sec is None:
                continue
            if duration_seconds > 0:
                sec = min(max(sec, 0.0), duration_seconds)
            values.append(sec)
        values.sort()
        dedup: list[float] = []
        for item in values:
            if not dedup or abs(item - dedup[-1]) > 0.025:
                dedup.append(round(item, 3))
        return dedup

    hit_offsets = _offsets(hit_points_raw)
    bounce_offsets = _offsets(bounce_points_raw)
    crossing_offsets = _offsets(crossings_raw)
    key_offsets = sorted({*hit_offsets, *bounce_offsets, *crossing_offsets})

    visible_start_sec = _safe_float(vis_time_info.get("vis_start_clip_sec"), key_offsets[0] if key_offsets else 0.0)
    visible_end_sec = _safe_float(vis_time_info.get("vis_end_clip_sec"), key_offsets[-1] if key_offsets else 0.0)
    if duration_seconds > 0:
        visible_start_sec = min(max(visible_start_sec, 0.0), duration_seconds)
        visible_end_sec = min(max(visible_end_sec, visible_start_sec), duration_seconds)
    visible_duration_sec = max(visible_end_sec - visible_start_sec, 0.0)
    last_live_offset_sec = max(key_offsets[-1], visible_end_sec) if key_offsets else visible_end_sec
    live_event_count = len(key_offsets)

    if visible_duration_sec < 0.8 or live_event_count == 0:
        timing_quality = "low"
    elif live_event_count >= 5 or visible_duration_sec >= max(duration_seconds * 0.45, 2.4):
        timing_quality = "high"
    else:
        timing_quality = "medium"

    last_bounce_raw = bounce_points_raw[-1] if bounce_points_raw else {}
    last_bounce_distance = _safe_float(last_bounce_raw.get("distance_to_line"), -1.0)
    valid_bounce_distances = [
        round(distance, 1)
        for distance in (_safe_float(item.get("distance_to_line"), -1.0) for item in bounce_points_raw)
        if 0.0 <= distance <= 500.0
    ]

    net_y = 370.0

    def _court_side(y_value: float | None) -> str | None:
        if y_value is None:
            return None
        return "far" if y_value < net_y else "near"

    hit_sides: list[str] = []
    for point in hit_points_raw:
        y_value = _safe_float(point.get("Y"), None)
        side = _court_side(y_value)
        if side:
            hit_sides.append(side)
    last_hit_side = hit_sides[-1] if hit_sides else None
    side_changes = sum(1 for left, right in zip(hit_sides, hit_sides[1:]) if left != right)
    first_hit_is_first_frame = bool(hit_points_raw and hit_points_raw[0].get("is_first_frame"))

    volley_count = sum(1 for item in ball_paths_raw if not bool(item.get("has_bounce", True)))
    groundstroke_count = sum(1 for item in ball_paths_raw if bool(item.get("has_bounce", True)))

    kitchen_bounces = sum(1 for distance in valid_bounce_distances if distance < 60.0)
    is_dink_rally = bool(valid_bounce_distances) and len(valid_bounce_distances) >= 3 and kitchen_bounces >= len(valid_bounce_distances) * 0.6

    path_durations = [
        _safe_float((item.get("path_time_info") or {}).get("path_duration_sec"), 0.0)
        for item in ball_paths_raw
    ]
    path_durations = [round(value, 3) for value in path_durations if value > 0.0]
    fast_shots = sum(1 for value in path_durations if 0.0 < value < 0.45)
    lob_shots = sum(1 for value in path_durations if value > 1.8)

    toward_down_count = sum(1 for item in crossings_raw if str(item.get("direction") or "").strip().lower() == "toward_down")
    toward_up_count = sum(1 for item in crossings_raw if str(item.get("direction") or "").strip().lower() == "toward_up")
    if toward_down_count > toward_up_count:
        dominant_direction = "toward_down"
    elif toward_up_count > toward_down_count:
        dominant_direction = "toward_up"
    else:
        dominant_direction = "balanced"

    total_frames = _safe_float(prediction_meta.get("total_frames"), _safe_float(raw.get("total_frames"), 0.0))
    visible_frames = _safe_float(prediction_meta.get("visible_frames"), _safe_float(vis_time_info.get("vis_frame_count"), 0.0))
    vis_ratio = round(visible_frames / total_frames, 3) if total_frames > 0 else 0.0
    tracking_reliable = vis_ratio >= 0.25

    # Arc windows are more faithful than deduped point offsets when we later
    # place action/outcome TTS on the timeline.
    arc_windows: list[dict[str, Any]] = []
    for item in ball_paths_raw:
        time_info = dict(item.get("path_time_info") or {})
        start_value = _safe_float(time_info.get("path_start_clip_sec"), None)
        end_value = _safe_float(time_info.get("path_end_clip_sec"), None)
        if start_value is None or end_value is None:
            continue
        if duration_seconds > 0:
            start_value = min(max(start_value, 0.0), duration_seconds)
            end_value = min(max(end_value, start_value), duration_seconds)
        arc_windows.append(
            {
                "start": round(start_value, 3),
                "end": round(end_value, 3),
                "duration": round(max(end_value - start_value, 0.0), 3),
                "has_bounce": bool(item.get("has_bounce", True)),
            }
        )

    return {
        "segment_index_zero_based": folder_idx,
        "fps": round(fps, 3),
        "clip_duration": round(duration_seconds, 3),
        "visible_start_sec": round(visible_start_sec, 3),
        "visible_end_sec": round(visible_end_sec, 3),
        "visible_duration_sec": round(visible_duration_sec, 3),
        "hit_offsets_sec": hit_offsets,
        "bounce_offsets_sec": bounce_offsets,
        "crossing_offsets_sec": crossing_offsets,
        "last_live_offset_sec": round(last_live_offset_sec, 3),
        "live_event_count": live_event_count,
        "timing_quality": timing_quality,
        "last_bounce_distance_to_net_px": round(last_bounce_distance, 1) if last_bounce_distance >= 0 else None,
        "bounce_distances_px": valid_bounce_distances,
        "kitchen_bounces": kitchen_bounces,
        "is_dink_rally": is_dink_rally,
        "hit_sides": hit_sides,
        "last_hit_side": last_hit_side,
        "side_changes": side_changes,
        "first_hit_is_first_frame": first_hit_is_first_frame,
        "volley_count": volley_count,
        "groundstroke_count": groundstroke_count,
        "path_durations_sec": path_durations,
        "fast_shots": fast_shots,
        "lob_shots": lob_shots,
        "dominant_direction": dominant_direction,
        "toward_down_count": toward_down_count,
        "toward_up_count": toward_up_count,
        "vis_ratio": vis_ratio,
        "tracking_reliable": tracking_reliable,
        "arc_windows": arc_windows,
        "hit_points_raw": hit_points_raw,
        "bounce_points_raw": bounce_points_raw,
        "crossings_raw": crossings_raw,
        "ball_paths_raw": ball_paths_raw,
        "prediction_summary": prediction_meta,
        "folder_time_info": folder_time_info,
        "vis_time_info": vis_time_info,
    }


# ---- 球轨迹时序语义归纳 ----


def _last_bounce_zone_label(distance_px: float | None, language: str = "zh") -> str:
    """根据最后一次落点到网的距离，生成可口播的区域标签。"""
    if distance_px is None:
        return "unknown"
    if language == "zh":
        if distance_px < 60:
            return "厨房线附近"
        if distance_px < 200:
            return "中前场"
        return "偏深后场"
    if distance_px < 60:
        return "near the kitchen"
    if distance_px < 200:
        return "mid to front court"
    return "deep toward the back court"


def _timing_pattern_label(timing: dict, language: str = "zh") -> str:
    """根据球路特征概括这段回合的节奏模式。"""
    timing = dict(timing or {})
    is_dink = bool(timing.get("is_dink_rally"))
    volley_count = int(timing.get("volley_count") or 0)
    fast_shots = int(timing.get("fast_shots") or 0)
    lob_shots = int(timing.get("lob_shots") or 0)
    if language == "zh":
        if is_dink:
            return "Dink对抗"
        if volley_count >= 2 and fast_shots >= 2:
            return "网前快节奏对攻"
        if fast_shots >= 3:
            return "快速对打"
        if lob_shots >= 1:
            return "有吊球变化的混合回合"
        if volley_count >= 1:
            return "有网前截击参与的回合"
        return "常规相持"
    if is_dink:
        return "dink exchange"
    if volley_count >= 2 and fast_shots >= 2:
        return "fast volley exchange"
    if fast_shots >= 3:
        return "fast-paced rally"
    if lob_shots >= 1:
        return "mixed rally with higher-arc balls"
    if volley_count >= 1:
        return "rally with a volley finish"
    return "standard rally"


def _build_semantic_timeline_lines(timing: dict, language: str = "zh") -> list[str]:
    """把 ball timing 特征转换成可读的语义时间线描述。"""
    timing = dict(timing or {})
    crossing_count = len(list(timing.get("crossing_offsets_sec") or []))
    hit_count = len(list(timing.get("hit_offsets_sec") or []))
    bounce_count = len(list(timing.get("bounce_offsets_sec") or []))
    visible_start = _safe_float(timing.get("visible_start_sec"), 0.0)
    visible_end = _safe_float(timing.get("visible_end_sec"), 0.0)
    visible_duration = _safe_float(timing.get("visible_duration_sec"), 0.0)
    exchanges = max(crossing_count // 2, 0)
    last_bounce_distance = timing.get("last_bounce_distance_to_net_px")
    is_dink = bool(timing.get("is_dink_rally"))
    volley_count = int(timing.get("volley_count") or 0)
    fast_shots = int(timing.get("fast_shots") or 0)
    lob_shots = int(timing.get("lob_shots") or 0)
    dominant_dir = str(timing.get("dominant_direction") or "balanced").lower()
    tracking_reliable = bool(timing.get("tracking_reliable", True))
    vis_ratio = _safe_float(timing.get("vis_ratio"), 0.0)
    pattern_label = _timing_pattern_label(timing, language)

    if language == "zh":
        lines: list[str] = [f"回合模式偏向{pattern_label}。"]
        if exchanges == 0:
            lines.append("回合极短，不足一次完整来回，可能发球后很快就结束。")
        elif exchanges <= 2:
            lines.append(f"回合较短，大约{exchanges}次来回就定下来。")
        else:
            lines.append(f"这一分打了大约{exchanges}次来回，强度是慢慢顶上来的。")
        if hit_count and bounce_count:
            lines.append(f"可见活球主要集中在 {visible_start:.2f}s 到 {visible_end:.2f}s，活球窗口约 {visible_duration:.2f}s。")
        if is_dink:
            lines.append("近网小球来回较多，节奏偏慢，更像厨房线附近的耐心消耗。")
        if volley_count >= 2:
            lines.append(f"出现{volley_count}次截击，说明双方至少有一段已经压到网前。")
        elif volley_count == 1:
            lines.append("出现1次截击，其中一方已经逼近厨房线。")
        if fast_shots >= 3:
            lines.append(f"有{fast_shots}次快速击球，拍速明显提起来了。")
        if lob_shots >= 1:
            lines.append(f"出现{lob_shots}次高弧度球，节奏里带着吊球或挑高的变化。")
        if last_bounce_distance is not None:
            lines.append(
                f"最后一次弹跳在{_last_bounce_zone_label(last_bounce_distance, 'zh')}，距网约 {last_bounce_distance:.1f}px。"
            )
        if not tracking_reliable:
            lines.append(f"[追踪数据较稀疏，可见帧占比约 {vis_ratio:.0%}，这些判断只作节奏参考。]")
        return lines

    lines = [f"The rally pattern looks like a {pattern_label}."]
    if exchanges == 0:
        lines.append("The point is extremely short, with less than one full exchange.")
    elif exchanges <= 2:
        lines.append(f"The point is short and settles after about {exchanges} exchanges.")
    else:
        lines.append(f"The rally builds through about {exchanges} exchanges before it ends.")
    if hit_count and bounce_count:
        lines.append(f"Visible live play sits mainly between {visible_start:.2f}s and {visible_end:.2f}s.")
    if is_dink:
        lines.append("A lot of the bounces sit close to the kitchen, suggesting patient soft-ball exchanges.")
    if volley_count >= 2:
        lines.append(f"There are {volley_count} volley contacts, so both sides likely press in toward the kitchen.")
    elif volley_count == 1:
        lines.append("There is one volley contact, suggesting at least one side steps in toward the kitchen.")
    if fast_shots >= 3:
        lines.append(f"There are {fast_shots} very quick ball flights, so the pace spikes noticeably.")
    if lob_shots >= 1:
        lines.append(f"There are {lob_shots} higher-arc balls, likely a lob or lifted change-up in the sequence.")
    if dominant_dir == "toward_down" and tracking_reliable:
        lines.append("The ball travels from the top of frame downward more often, so the near side absorbs more pressure.")
    elif dominant_dir == "toward_up" and tracking_reliable:
        lines.append("The ball travels upward from the bottom of frame more often, so the near side looks more aggressive.")
    if last_bounce_distance is not None:
        lines.append(
            f"The last bounce lands {_last_bounce_zone_label(last_bounce_distance, 'en')} at roughly {last_bounce_distance:.1f}px from the net."
        )
    if not tracking_reliable:
        lines.append(f"[Tracking is sparse at roughly {vis_ratio:.0%} visible-frame coverage, so use it only as a timing hint.]")
    return lines


def _derive_rally_fact_filler(timing: dict, language: str = "zh") -> str:
    """返回一个代表性的球路事实补充句。"""
    candidates = _derive_rally_fact_fillers(timing, language)
    return candidates[0] if candidates else ""


def _derive_rally_fact_fillers(timing: dict, language: str = "zh") -> list[str]:
    """Generate fact-based rally fillers from ball-tracking features."""
    timing = dict(timing or {})
    crossing_count = len(list(timing.get("crossing_offsets_sec") or []))
    exchanges = max(crossing_count // 2, 0)
    is_dink = bool(timing.get("is_dink_rally"))
    volley_count = int(timing.get("volley_count") or 0)
    fast_shots = int(timing.get("fast_shots") or 0)
    lob_shots = int(timing.get("lob_shots") or 0)
    dominant_dir = str(timing.get("dominant_direction") or "balanced").lower()
    tracking_reliable = bool(timing.get("tracking_reliable", True))
    last_bounce_distance = timing.get("last_bounce_distance_to_net_px")

    if language == "zh":
        candidates: list[str] = []
        if is_dink and exchanges >= 4:
            candidates.append(f"网前对推打了大约{exchanges}个来回，已经是小球消耗战了。")
        if volley_count >= 3:
            candidates.append(f"中间出现了{volley_count}次截击，双方都已经压到厨房线附近。")
        elif volley_count == 1:
            candidates.append("中间已经有一次截击出现，网前压力先顶上来了。")
        if lob_shots >= 1 and exchanges >= 2:
            candidates.append(f"中间还有{lob_shots}板高弧度球，把节奏稍微拉开了。")
        if fast_shots >= 4:
            candidates.append(f"这段对抗里有{fast_shots}次快速球，节奏非常紧。")
        if last_bounce_distance is not None and last_bounce_distance < 60:
            candidates.append("最后落点已经贴近厨房线，收口就在网前附近。")
        if dominant_dir == "toward_down" and tracking_reliable:
            candidates.append("这一段球路更多是往近端压，近端这边一直在扛压力。")
        elif dominant_dir == "toward_up" and tracking_reliable:
            candidates.append("这一段球路更多是往远端顶，近端这边的主动性更强。")
        if exchanges == 0:
            candidates.append("这一分发出去后很快就定下来了。")
        elif exchanges == 1:
            candidates.append("发球接发之后，两拍就把结果打出来了。")
        elif exchanges <= 3:
            candidates.append(f"来回大约{exchanges}个来回，节奏很干脆。")
        else:
            candidates.append(f"这一分打了大约{exchanges}个来回，强度已经顶起来了。")
        return candidates

    candidates_en: list[str] = []
    if is_dink and exchanges >= 4:
        candidates_en.append(f"It turns into roughly a {exchanges}-exchange dink battle at the kitchen.")
    if volley_count >= 3:
        candidates_en.append(f"There are {volley_count} volley contacts, so both sides are right on the kitchen line.")
    elif volley_count == 1:
        candidates_en.append("There is already a volley in the sequence, so the net pressure is on.")
    if lob_shots >= 1 and exchanges >= 2:
        candidates_en.append(f"There is at least {lob_shots} lifted defensive ball in the sequence, so someone has to give ground before the next reply.")
    if fast_shots >= 4:
        candidates_en.append(f"The pace spikes with {fast_shots} quick ball flights.")
    if last_bounce_distance is not None and last_bounce_distance < 60:
        candidates_en.append("The final bounce lands very close to the kitchen area.")
    if dominant_dir == "toward_down" and tracking_reliable:
        candidates_en.append("More of the traffic keeps coming back to the near half, so that side is absorbing the heavier contact.")
    elif dominant_dir == "toward_up" and tracking_reliable:
        candidates_en.append("More of the traffic is going to the far half, so the near side is the one pressing forward.")
    if exchanges == 0:
        candidates_en.extend(
            [
                "The point is over almost immediately off the serve.",
                "It ends almost as soon as the serve starts the rally.",
            ]
        )
    elif exchanges == 1:
        candidates_en.extend(
            [
                "Serve and return, then it is over quickly.",
                "It is settled right after the return comes back.",
            ]
        )
    elif exchanges <= 3:
        candidates_en.extend(
            [
                f"It is a sharp {exchanges}-exchange rally.",
                f"You only get about {exchanges} exchanges before the finish.",
            ]
        )
    else:
        candidates_en.extend(
            [
                f"The rally runs about {exchanges} exchanges before the point is decided.",
                f"It stretches to roughly {exchanges} exchanges before somebody breaks through.",
                f"You get around {exchanges} exchanges in the rally before the finish.",
            ]
        )
    return candidates_en


def _load_prediction_summary_index(root: Path) -> dict[int, dict[str, Any]]:
    """读取 prediction_summary 并按 segment index 建立索引。"""
    summary_path = root / "prediction_summary.json"
    if not summary_path.exists():
        return {}
    try:
        rows = json.loads(summary_path.read_text(encoding="utf-8"))
    except Exception:
        return {}
    if not isinstance(rows, list):
        return {}
    index: dict[int, dict[str, Any]] = {}
    for row in rows:
        if not isinstance(row, dict):
            continue
        idx = row.get("segment_index")
        try:
            idx_int = int(idx)
        except Exception:
            continue
        index[idx_int] = row
    return index


def _load_ball_timing_index(root: Path) -> dict[int, dict[str, Any]]:
    """加载球轨迹分析结果并整理成按 segment 查询的 timing 索引。"""
    prediction_index = _load_prediction_summary_index(root)
    all_path = root / "all_ball_analysis.json"
    timing_by_idx: dict[int, dict[str, Any]] = {}

    if all_path.exists():
        try:
            rows = json.loads(all_path.read_text(encoding="utf-8"))
        except Exception:
            rows = []
        if isinstance(rows, list):
            for row in rows:
                if not isinstance(row, dict):
                    continue
                idx_value = row.get("folder_idx")
                if idx_value is None:
                    idx_value = row.get("segment_index", -1)
                try:
                    idx = int(idx_value)
                except Exception:
                    idx = -1
                if idx < 0:
                    continue
                timing_by_idx[idx] = _normalize_ball_timing_entry(row, prediction_meta=prediction_index.get(idx) or {})

    if timing_by_idx:
        return timing_by_idx

    for child in sorted(root.glob("segment_*")):
        if not child.is_dir():
            continue
        match = re.search(r"segment_(\d+)$", child.name)
        if not match:
            continue
        idx = int(match.group(1))
        path = child / "ball_analysis.json"
        if not path.exists():
            continue
        try:
            row = json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            continue
        if not isinstance(row, dict):
            continue
        timing_by_idx[idx] = _normalize_ball_timing_entry(row, prediction_meta=prediction_index.get(idx) or {})
    return timing_by_idx


def _ball_segment_index_for_clip(clip_path: Path, ev: dict | None = None) -> int | None:
    """为当前 clip 推断对应的球轨迹 segment 编号。"""
    clip_number = _extract_clip_number_from_name(clip_path.name)
    if clip_number is not None:
        return clip_number - 1
    meta = dict((ev or {}).get("meta") or {})
    segment_index = meta.get("segment_index")
    try:
        if segment_index is not None:
            return int(segment_index)
    except Exception:
        pass
    return None


def _build_ball_timing_for_clip(
    clip_path: Path,
    ev: dict,
    clip_duration: float,
    ball_timing_index: dict[int, dict[str, Any]],
    ball_analysis_root: Path | None,
) -> tuple[dict[str, Any], dict[str, Any], str]:
    """为单个片段组装 ball timing 特征、调试信息和数据来源。"""
    segment_index = _ball_segment_index_for_clip(clip_path, ev)
    debug: dict[str, Any] = {
        "segment_index_zero_based": segment_index,
        "clip_number": _extract_clip_number_from_name(clip_path.name),
        "ball_analysis_root": str(ball_analysis_root) if ball_analysis_root else "",
        "timing_loaded": False,
    }
    if segment_index is None:
        debug["reason"] = "segment_index_unavailable"
        return {}, debug, ""

    timing = dict(ball_timing_index.get(segment_index) or {})
    if not timing:
        debug["reason"] = "segment_not_found"
        return {}, debug, ""

    timing["clip_duration"] = round(max(float(timing.get("clip_duration") or 0.0), clip_duration), 3)
    timing["segment_index_zero_based"] = segment_index
    debug["timing_loaded"] = True
    debug["timing_quality"] = timing.get("timing_quality")
    debug["visible_window"] = [
        timing.get("visible_start_sec"),
        timing.get("visible_end_sec"),
    ]
    debug["live_event_count"] = timing.get("live_event_count")
    debug["prediction_summary"] = timing.get("prediction_summary") or {}
    return timing, debug, "ball_analysis"


def _merge_commentary_json(existing_scenes: list, new_scenes: list) -> list:
    """按 clip stem 合并旧新 commentary 结果，避免同片段重复。"""
    merged_by_stem: dict[str, dict] = {}
    for scene in existing_scenes or []:
        key = _clip_stem(scene.get("clip_path", ""))
        if key:
            merged_by_stem[key] = scene
    for scene in new_scenes or []:
        key = _clip_stem(scene.get("clip_path", ""))
        if key:
            merged_by_stem[key] = scene
    merged = list(merged_by_stem.values())

    def _sort(scene: dict) -> tuple[int, str]:
        name = Path(scene.get("clip_path", "")).name if scene.get("clip_path") else ""
        num = _extract_clip_number_from_name(name)
        if num is None:
            return (1, name)
        return (0, f"{num:06d}")

    merged.sort(key=_sort)
    return merged


def _english_action_repetition_debug(scenes: list[dict]) -> dict[str, Any]:
    """Summarize repeated English action families across the current output batch."""
    by_style: dict[str, list[dict[str, Any]]] = {}
    for scene in scenes or []:
        clip_name = Path(str(scene.get("clip_path") or "")).name
        ff_debug = dict(scene.get("facts_first_mode_debug") or {})
        for style_id, style_debug in ff_debug.items():
            en_debug = dict((style_debug or {}).get("en") or {})
            action_clause = str(en_debug.get("action_clause") or "").strip()
            if not action_clause:
                continue
            by_style.setdefault(style_id, []).append(
                {
                    "clip": clip_name,
                    "action_clause": action_clause,
                    "skeleton": _english_action_skeleton(action_clause),
                    "stock_phrase_hits": _english_action_stock_hits(action_clause),
                }
            )

    summary: dict[str, Any] = {}
    for style_id, rows in by_style.items():
        skeleton_counts: dict[str, int] = {}
        exact_counts: dict[str, int] = {}
        stock_hits: list[dict[str, Any]] = []
        for row in rows:
            skeleton = str(row.get("skeleton") or "")
            action_clause = str(row.get("action_clause") or "")
            if skeleton:
                skeleton_counts[skeleton] = skeleton_counts.get(skeleton, 0) + 1
            if action_clause:
                exact_counts[action_clause] = exact_counts.get(action_clause, 0) + 1
            if row.get("stock_phrase_hits"):
                stock_hits.append(
                    {
                        "clip": row.get("clip"),
                        "hits": row.get("stock_phrase_hits"),
                        "action_clause": action_clause,
                    }
                )
        summary[style_id] = {
            "sample_count": len(rows),
            "stock_phrase_hit_count": len(stock_hits),
            "stock_phrase_hits": stock_hits,
            "repeated_skeletons": [
                {"skeleton": skeleton, "count": count}
                for skeleton, count in sorted(skeleton_counts.items(), key=lambda item: (-item[1], item[0]))
                if count > 1
            ],
            "exact_duplicates": [
                {"action_clause": text, "count": count}
                for text, count in sorted(exact_counts.items(), key=lambda item: (-item[1], item[0]))
                if count > 1
            ],
        }
    return summary


# ---- 片段与事件的读取、筛选和配对 ----


def _requested_clip_numbers_from_args(args) -> set[int]:
    """从命令行参数里整理出要处理的 clip 编号集合。"""
    requested: set[int] = set()
    if args.clip_idx:
        requested.update(int(x) for x in args.clip_idx)
    if args.clip_range:
        a, b = int(args.clip_range[0]), int(args.clip_range[1])
        lo, hi = (a, b) if a <= b else (b, a)
        requested.update(range(lo, hi + 1))
    return requested


def _iter_logs(log_dir: Path, only_log: str | None) -> list[Path]:
    """返回要处理的日志文件列表。"""
    if only_log:
        p = Path(only_log)
        if not p.is_absolute():
            p = log_dir / only_log
        return [p.resolve()]
    return sorted(log_dir.glob("*.log"))


def _parse_segments_payload(data) -> list[tuple[float, float]]:
    """兼容多种 JSON 结构，解析出切片时间段列表。"""
    if isinstance(data, dict):
        inner = data.get("segments") or data.get("ranges") or data.get("clips")
        if inner is not None:
            return _parse_segments_payload(inner)
        raise ValueError("JSON object must contain segments / ranges / clips")
    if not isinstance(data, list) or not data:
        raise ValueError("segments must be a non-empty list")
    first = data[0]
    if isinstance(first, dict):
        return [(float(item["start"]), float(item["end"])) for item in data]
    if isinstance(first, (list, tuple)) and len(first) >= 2:
        return [(float(item[0]), float(item[1])) for item in data]
    raise ValueError("unsupported segments JSON format")


def _load_segments_json(path: str | Path) -> list[tuple[float, float]]:
    """从文件读取并解析视频切片时间段配置。"""
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    return _parse_segments_payload(data)


def _pairs_from_clip_paths_only(clip_paths: list[Path]) -> list[tuple[Path, dict]]:
    """在没有事件文件时，为 clip 生成合成事件占位。"""
    pairs: list[tuple[Path, dict]] = []
    for clip_path in clip_paths:
        clip_dur = _ffprobe_duration_seconds(clip_path)
        if clip_dur <= 0:
            clip_dur = 10.0
        ev = synthetic_event_for_clip_without_key_events(clip_path, clip_dur)
        ev["matched_by"] = "synthetic"
        ev["match_confidence"] = "synthetic"
        pairs.append((clip_path, ev))
    return pairs


def _load_events_payload(path: str | Path) -> list[dict]:
    """读取 key events 或 scorebook 事件文件。"""
    return load_key_events(str(path))


def _annotate_events_with_state_before(events: list[dict]) -> list[dict]:
    """给每条事件补上发生前的 scorebook 状态快照。"""
    previous_state: dict | None = None
    last_index_with_state: int | None = None
    annotated: list[dict] = []
    for idx, ev in enumerate(events):
        item = dict(ev)
        event_type = str(item.get("event_type") or item.get("event") or "").lower()
        if previous_state is not None:
            item["scorebook_state_before"] = previous_state
            item["scorebook_state_before_event_index"] = last_index_with_state
        else:
            item["scorebook_state_before"] = None
            item["scorebook_state_before_event_index"] = None
        item["event_index"] = idx
        annotated.append(item)
        after = item.get("state_after")
        if isinstance(after, dict) and event_type != "replay":
            previous_state = after
            last_index_with_state = idx
    return annotated


def _pair_clips_events(clip_paths: list[Path], events: list[dict]) -> list[tuple[Path, dict]]:
    """按编号、类型和时间窗把片段与事件记录配对。"""
    paired: list[tuple[Path, dict]] = []
    if not clip_paths or not events:
        return paired

    for clip_path in clip_paths:
        name = clip_path.name
        clip_num = _extract_clip_number_from_name(name)
        clip_event_type = _extract_clip_event_type_from_name(name)
        clip_range = _extract_clip_time_range_from_name(name)

        selected: dict | None = None
        match_policy = "none"
        match_confidence = "low"
        rejected: list[dict[str, Any]] = []

        if clip_num is not None and 1 <= clip_num <= len(events):
            candidate = dict(events[clip_num - 1])
            cand_type = str(candidate.get("event_type") or candidate.get("event") or "").lower()
            cand_range = _event_range(candidate)
            overlap = _time_overlap_ratio(clip_range, cand_range)
            compatible = _event_type_compatible(clip_event_type, cand_type) if clip_event_type else True
            if compatible and (overlap >= 0.45 or clip_range is None):
                selected = candidate
                match_policy = "index_lock"
                match_confidence = "high" if overlap >= 0.75 or not clip_range else "medium"
            else:
                rejected.append(
                    {
                        "candidate_index": clip_num - 1,
                        "candidate_event_type": cand_type,
                        "compatible": compatible,
                        "overlap_ratio": round(overlap, 3),
                        "reason": "index_candidate_rejected",
                    }
                )

        if selected is None:
            best_key: tuple[int, float, float] | None = None
            best_candidate: dict | None = None
            for idx, ev in enumerate(events):
                cand_type = str(ev.get("event_type") or ev.get("event") or "").lower()
                if clip_event_type and not _event_type_compatible(clip_event_type, cand_type):
                    rejected.append(
                        {
                            "candidate_index": idx,
                            "candidate_event_type": cand_type,
                            "compatible": False,
                            "overlap_ratio": 0.0,
                            "reason": "event_type_conflict",
                        }
                    )
                    continue
                cand_range = _event_range(ev)
                overlap = _time_overlap_ratio(clip_range, cand_range)
                if clip_range and overlap < 0.45:
                    rejected.append(
                        {
                            "candidate_index": idx,
                            "candidate_event_type": cand_type,
                            "compatible": True,
                            "overlap_ratio": round(overlap, 3),
                            "reason": "overlap_too_small",
                        }
                    )
                    continue
                exact_type = 1 if clip_event_type and clip_event_type == cand_type else 0
                distance = abs((clip_num or idx + 1) - (idx + 1))
                key = (exact_type, overlap, -distance)
                if best_key is None or key > best_key:
                    best_key = key
                    best_candidate = dict(ev)
            if best_candidate is not None:
                selected = best_candidate
                match_policy = "time_overlap_fallback"
                match_confidence = "medium"

        if selected is None:
            print(f"  [skip] unmatched clip/event: {name}")
            continue

        selected["matched_by"] = match_policy
        selected["match_policy"] = match_policy
        selected["match_confidence"] = match_confidence
        selected["clip_event_type"] = clip_event_type
        selected["clip_time_range"] = clip_range
        selected["event_time_range"] = _event_range(selected)
        selected["scorebook_match_debug"] = {
            "clip_name": name,
            "clip_number": clip_num,
            "clip_event_type": clip_event_type,
            "clip_time_range": clip_range,
            "matched_event_index": selected.get("event_index"),
            "matched_event_type": selected.get("event_type") or selected.get("event"),
            "matched_event_range": _event_range(selected),
            "match_policy": match_policy,
            "match_confidence": match_confidence,
            "match_rejected_candidates": rejected[:20],
        }
        paired.append((clip_path, selected))

    return paired

def _safe_int(value: Any, default: int = 0) -> int:
    """安全转成 int，失败时回退默认值。"""
    try:
        return int(value)
    except Exception:
        return default


def _normalize_server_slot(value: Any) -> str:
    """把 server 标记统一成 `p1` / `p2`。"""
    if value in {"p1", 1, "1"}:
        return "p1"
    if value in {"p2", 2, "2"}:
        return "p2"
    return ""


def _score_text_from_state(state: dict | None) -> str:
    """从 scorebook state 提取 `p1:p2` 形式的当前比分。"""
    if not isinstance(state, dict):
        return ""
    points = state.get("current_game_points")
    if not isinstance(points, dict):
        return ""
    return f"{_safe_int(points.get('p1'))}:{_safe_int(points.get('p2'))}"


def _extract_set_wins_from_state(state: dict | None) -> tuple[int, int]:
    """从 scorebook state 中提取双方已赢局数。"""
    state = state or {}
    set_wins = state.get("set_wins")
    if isinstance(set_wins, dict):
        return _safe_int(set_wins.get("p1")), _safe_int(set_wins.get("p2"))
    return (0, 0)


def _parse_best_of(meta: dict | None) -> int:
    """尽量稳健地从 meta 中解析 best-of 赛制。"""
    meta = meta or {}
    # Prefer explicit structured keys first
    for key in ("best_of", "bestOf", "format_best_of"):
        val = meta.get(key)
        if val is not None:
            parsed = _safe_int(val, 0)
            if parsed > 0:
                return parsed
    # Fall back to searching nested format dict
    fmt = meta.get("format") or meta.get("match_format") or {}
    if isinstance(fmt, dict):
        for key in ("best_of", "bestOf"):
            val = fmt.get(key)
            if val is not None:
                parsed = _safe_int(val, 0)
                if parsed > 0:
                    return parsed
    # Last resort: free-text search (legacy support only)
    text = json.dumps(meta, ensure_ascii=False)
    m = re.search(r"best\s+of\s+(\d+)", text, flags=re.IGNORECASE)
    if m:
        return max(1, _safe_int(m.group(1), 3))
    return 3


def _parse_game_target(meta: dict | None) -> int:
    """解析单局目标分，常见为 11、15 或 21。"""
    meta = meta or {}
    for key in ("game_target", "gameTarget", "points_to_win", "pointsToWin"):
        val = meta.get(key)
        if val is not None:
            parsed = _safe_int(val, 0)
            if parsed > 0:
                return parsed
    fmt = meta.get("format") or meta.get("match_format") or {}
    if isinstance(fmt, dict):
        for key in ("game_target", "gameTarget", "points_to_win"):
            val = fmt.get(key)
            if val is not None:
                parsed = _safe_int(val, 0)
                if parsed > 0:
                    return parsed
    return 11  # Standard pickleball default


def _derive_scorebook_milestones(
    winner_slot: str,
    after_state: dict | None,
    meta: dict | None,
) -> dict[str, Any]:
    """根据记分簿状态推导局点、赛点、赢局和赢赛等里程碑。"""
    result = {
        "is_game_point": False,
        "is_match_point": False,
        "is_game_won": False,
        "is_match_won": False,
        "games_to_win": 2,
        "best_of": 3,
    }
    if winner_slot not in {"p1", "p2"} or not isinstance(after_state, dict):
        return result
    best_of = _parse_best_of(meta)
    games_to_win = best_of // 2 + 1
    result["best_of"] = best_of
    result["games_to_win"] = games_to_win

    points = after_state.get("current_game_points") or {}
    winner_points = _safe_int(points.get(winner_slot))
    loser_slot = "p1" if winner_slot == "p2" else "p2"
    loser_points = _safe_int(points.get(loser_slot))
    p1_sets, p2_sets = _extract_set_wins_from_state(after_state)
    winner_sets = p1_sets if winner_slot == "p1" else p2_sets

    game_target = _parse_game_target(meta)
    result["game_target"] = game_target

    # Game won: reached target AND leading by ≥2 (handles deuce at any target)
    if winner_points >= game_target and winner_points - loser_points >= 2:
        result["is_game_won"] = True
        projected_sets = winner_sets + 1
        if projected_sets >= games_to_win:
            result["is_match_won"] = True
    # Game point: one point away from target AND opponent has not also reached target-1
    # (avoids false game-point when both players are at deuce, e.g. 10-10)
    elif winner_points == game_target - 1 and loser_points < game_target - 1:
        result["is_game_point"] = True
        if winner_sets + 1 >= games_to_win:
            result["is_match_point"] = True
    return result


def _derive_scorebook_fact(ev: dict) -> dict:
    """从事件前后记分簿状态提炼可直接口播的客观事实。"""
    after_state = ev.get("state_after") if isinstance(ev.get("state_after"), dict) else {}
    before_state = ev.get("scorebook_state_before") if isinstance(ev.get("scorebook_state_before"), dict) else {}
    players = after_state.get("players") if isinstance(after_state.get("players"), dict) else {}
    meta = ev.get("meta") if isinstance(ev.get("meta"), dict) else {}

    before_points = before_state.get("current_game_points") if isinstance(before_state.get("current_game_points"), dict) else {}
    after_points = after_state.get("current_game_points") if isinstance(after_state.get("current_game_points"), dict) else {}
    p1_before = _safe_int(before_points.get("p1"))
    p2_before = _safe_int(before_points.get("p2"))
    p1_after = _safe_int(after_points.get("p1"))
    p2_after = _safe_int(after_points.get("p2"))
    delta_p1 = p1_after - p1_before
    delta_p2 = p2_after - p2_before

    winner_slot = ""
    winner_confidence = "low"
    if delta_p1 == 1 and delta_p2 == 0:
        winner_slot = "p1"
        winner_confidence = "high"
    elif delta_p2 == 1 and delta_p1 == 0:
        winner_slot = "p2"
        winner_confidence = "high"

    server_before_slot = _normalize_server_slot(before_state.get("server_side"))
    server_after_slot = _normalize_server_slot(after_state.get("server_side"))
    side_out_flag = bool(server_before_slot and server_after_slot and server_before_slot != server_after_slot)
    if not winner_slot and side_out_flag and server_after_slot in {"p1", "p2"}:
        winner_slot = server_after_slot
        winner_confidence = "high"

    winner_name = str(players.get(winner_slot) or "").strip() if winner_slot else ""
    loser_slot = "p1" if winner_slot == "p2" else "p2" if winner_slot == "p1" else ""
    losing_name = str(players.get(loser_slot) or "").strip() if loser_slot else ""
    next_server_name = str(players.get(server_after_slot) or "").strip() if server_after_slot else ""
    current_server_name = str(players.get(server_before_slot) or "").strip() if server_before_slot else ""
    score_after_text = _score_text_from_state(after_state)

    milestones = _derive_scorebook_milestones(winner_slot, after_state, meta)

    return {
        "winner_player_slot": winner_slot,
        "winner_from_state": winner_slot,
        "winner_from_state_confidence": winner_confidence,
        "winner_player_name": winner_name,
        "losing_player_name": losing_name,
        "winner_source": "scorebook" if winner_slot else "unknown",
        "server_before_slot": server_before_slot,
        "server_after_slot": server_after_slot,
        "current_server_name": current_server_name,
        "next_server_name": next_server_name,
        "side_out_flag": side_out_flag,
        "score_after_text": score_after_text,
        "score_after_confidence": "high" if score_after_text else "low",
        "score_delta_debug": {
            "before": {"p1": p1_before, "p2": p2_before},
            "after": {"p1": p1_after, "p2": p2_after},
            "delta": {"p1": delta_p1, "p2": delta_p2},
        },
        **milestones,
    }


def _merge_scorebook_fact_into_broadcast_fact(broadcast_fact: dict, scorebook_fact: dict) -> dict:
    """把记分簿事实合并进 broadcast fact，优先提升结果可信度。"""
    merged = dict(broadcast_fact or {})
    scorebook_fact = dict(scorebook_fact or {})
    if scorebook_fact.get("winner_player_name"):
        merged["winner_player_name"] = scorebook_fact["winner_player_name"]
        merged["winner_confidence"] = scorebook_fact.get("winner_from_state_confidence", "high")
    if scorebook_fact.get("losing_player_name"):
        merged["losing_player_name"] = scorebook_fact["losing_player_name"]
    if scorebook_fact.get("current_server_name"):
        merged["scorebook_current_server_name"] = scorebook_fact["current_server_name"]
    if scorebook_fact.get("next_server_name"):
        merged["next_server_name"] = scorebook_fact["next_server_name"]
        merged["scorebook_next_server_name"] = scorebook_fact["next_server_name"]
    if scorebook_fact.get("score_after_text"):
        merged["score_after_text"] = scorebook_fact["score_after_text"]
        merged["score_after_confidence"] = scorebook_fact.get("score_after_confidence", "high")
    merged["side_out_flag"] = bool(scorebook_fact.get("side_out_flag"))
    for key in ("is_game_point", "is_match_point", "is_game_won", "is_match_won", "games_to_win", "best_of"):
        if key in scorebook_fact:
            merged[key] = scorebook_fact[key]
    return merged


def _estimate_speech_seconds(text: str, language: str) -> float:
    """按语言用经验速率粗估一段文案的播报时长。"""
    text = (text or "").strip()
    if not text:
        return 0.0
    if language == "zh":
        compact = re.sub(r"\s+", "", text)
        return len(compact) / ZH_EST_CHARS_PER_SECOND
    words = len(re.findall(r"[A-Za-z0-9']+", text))
    return words / EN_EST_WORDS_PER_SECOND


def _style_voice_speed(style_id: str, language: str) -> float:
    """Read configured TTS speed so budgeting follows real playback more closely."""
    style_meta = COMMENTARY_STYLES.get(style_id or "", {}) or {}
    voice_cfg = style_meta.get(f"voice_{language}") or {}
    try:
        speed = float(voice_cfg.get("speed") or 1.0)
    except (TypeError, ValueError):
        speed = 1.0
    return speed if speed > 0 else 1.0


def _estimate_speech_seconds_styled(text: str, language: str, style_id: str) -> float:
    """Estimate real playback duration after style-specific TTS speed is applied."""
    base_seconds = _estimate_speech_seconds(text, language)
    return base_seconds / _style_voice_speed(style_id, language)


# ---- 文案清洗、姓名标准化与时长控制 ----


def _known_player_name_candidates(scene_info: dict | None) -> list[str]:
    """汇总场景中可能出现的球员姓名，供文本清洗阶段复用。"""
    scene_info = scene_info or {}
    fact = scene_info.get("structured_fact") or {}
    broadcast_fact = scene_info.get("pickleball_broadcast_fact") or {}
    names: list[str] = []
    for key in (
        "winner_player_name",
        "losing_player_name",
        "current_server_name",
        "next_server_name",
        "scorebook_current_server_name",
        "scorebook_next_server_name",
    ):
        for container in (fact, broadcast_fact):
            value = str(container.get(key) or "").strip()
            if value and value not in names:
                names.append(value)
    players = scene_info.get("players")
    if isinstance(players, list):
        for value in players:
            value = str(value).strip()
            if value and value not in names:
                names.append(value)
    if isinstance(scene_info.get("scorebook_state_after"), dict):
        sp = scene_info["scorebook_state_after"].get("players")
        if isinstance(sp, dict):
            for value in sp.values():
                value = str(value).strip()
                if value and value not in names:
                    names.append(value)
    return names


def _display_name(name: str) -> str:
    """返回姓名的 last name 部分（Title Case），用于解说口播显示。
    "CHRISTOPHER HAWORTH" -> "Haworth", "STAKSRUD" -> "Staksrud"
    """
    name = (name or "").strip()
    if not name:
        return name
    parts = name.split()
    last = parts[-1] if parts else name
    return last.title()


def _english_focus_player_candidates(scene_info: dict | None, segment_type: str | None = None) -> list[str]:
    """Pick stable real-name anchors for English commentary, ordered by relevance."""
    scene_info = scene_info or {}
    modules = scene_info.get("structured_fact") or {}
    broadcast_fact = scene_info.get("pickleball_broadcast_fact") or {}
    clip_event_type = str(
        scene_info.get("clip_event_type") or scene_info.get("scene_type") or scene_info.get("event_type") or ""
    ).lower()
    side_out_flag = bool(modules.get("side_out_flag"))

    preferred: list[str] = []
    if segment_type == "outcome" or clip_event_type in {"score", "score_and_side_out", "side_out", "official_call"}:
        preferred.extend(
            [
                str(modules.get("winner_player_name") or broadcast_fact.get("winner_player_name") or ""),
                str(modules.get("next_server_name") or broadcast_fact.get("next_server_name") or ""),
                str(modules.get("current_server_name") or broadcast_fact.get("current_server_name") or ""),
                str(modules.get("losing_player_name") or broadcast_fact.get("losing_player_name") or ""),
            ]
        )
    else:
        preferred.extend(
            [
                str(modules.get("current_server_name") or broadcast_fact.get("current_server_name") or ""),
                str(modules.get("winner_player_name") or broadcast_fact.get("winner_player_name") or ""),
                str(modules.get("next_server_name") or broadcast_fact.get("next_server_name") or ""),
                str(modules.get("losing_player_name") or broadcast_fact.get("losing_player_name") or ""),
            ]
        )
        if side_out_flag:
            preferred.insert(0, str(modules.get("winner_player_name") or broadcast_fact.get("winner_player_name") or ""))

    preferred.extend(_known_player_name_candidates(scene_info))

    candidates: list[str] = []
    seen: set[str] = set()
    for raw in preferred:
        name = _display_name(str(raw or "").strip())
        if not name or not re.search(r"[A-Za-z]", name):
            continue
        key = name.lower()
        if key in seen:
            continue
        seen.add(key)
        candidates.append(name)
    return candidates


def _english_focus_player_name(scene_info: dict | None, segment_type: str | None = None) -> str:
    candidates = _english_focus_player_candidates(scene_info, segment_type=segment_type)
    return candidates[0] if candidates else ""


def _starts_with_known_name_en(text: str, names: list[str] | None) -> bool:
    text = str(text or "").strip()
    if not text:
        return False
    names = names or []
    lead = re.sub(r"^[^A-Za-z]+", "", text)
    for name in names:
        if name and re.match(rf"{re.escape(name)}\b", lead, flags=re.IGNORECASE):
            return True
    return False


def _starts_with_focus_name_en(text: str, focus_name: str | None) -> bool:
    focus_name = _display_name(str(focus_name or "").strip())
    if not focus_name:
        return False
    return _starts_with_known_name_en(text, [focus_name])


def _sentence_mentions_focus_name_en(text: str, focus_name: str | None) -> bool:
    focus_name = _display_name(str(focus_name or "").strip())
    text = str(text or "").strip()
    if not focus_name or not text:
        return False
    return bool(re.search(rf"\b{re.escape(focus_name)}\b", text, flags=re.IGNORECASE))



def _console_safe_text(value: Any) -> str:
    """Render console text safely under cp936/gbk terminals without global print hacks."""
    text = str(value)
    encoding = getattr(sys.stdout, "encoding", None) or "utf-8"
    try:
        text.encode(encoding, errors="strict")
        return text
    except Exception:
        return text.encode(encoding, errors="backslashreplace").decode(encoding, errors="ignore")


def _normalize_known_player_names_zh(text: str, names: list[str]) -> str:
    """Deprecated shim kept for backward compatibility within this file."""
    return str(text or "")


def _strip_generic_identity_terms_zh(text: str) -> str:
    """Deprecated shim kept for backward compatibility within this file."""
    return str(text or "")


def _sentence_has_factual_content_zh(sentence: str, names: list[str] | None = None) -> bool:
    """判断中文句子是否包含比分、姓名或动作等事实信息。"""
    sentence = str(sentence or "").strip()
    if not sentence:
        return False
    names = names or []
    if any(name and name in sentence for name in names):
        return True
    if re.search(r"\d+\s*(?:比|:)\s*\d+", sentence):
        return True
    factual_terms = (
        "裁判",
        "判分",
        "给分",
        "死球",
        "发球",
        "接发",
        "底线",
        "网前",
        "厨房",
        "提速",
        "变线",
        "截击",
        "对拉",
        "回球",
        "出界",
        "下网",
        "没准备好",
        "准备下一分",
        "发球权",
        "比分",
        "拿下这一分",
        "把这分收下",
        "拿回发球权",
    )
    return any(term in sentence for term in factual_terms)


def _scene_player_aliases_zh(scene_info: dict | None = None) -> dict[str, list[str]]:
    """Build a scene-aware alias map instead of hardcoding names in the normalizer."""
    alias_map: dict[str, list[str]] = {}
    raw_aliases = {}
    if isinstance(scene_info, dict):
        candidate_aliases = scene_info.get("player_aliases_zh") or scene_info.get("player_aliases")
        if isinstance(candidate_aliases, dict):
            raw_aliases = candidate_aliases
    env_json = os.getenv("PICKLEBALL_PLAYER_ALIASES_ZH_JSON", "").strip()
    if env_json:
        try:
            parsed = json.loads(env_json)
            if isinstance(parsed, dict):
                raw_aliases = {**parsed, **raw_aliases}
        except Exception:
            pass

    names = _known_player_name_candidates(scene_info or {})
    for name in names:
        canonical = _display_name(name)
        candidates: list[str] = []
        if canonical in DEFAULT_PLAYER_ALIASES_ZH:
            candidates.extend(DEFAULT_PLAYER_ALIASES_ZH.get(canonical) or [])
        if name in DEFAULT_PLAYER_ALIASES_ZH:
            candidates.extend(DEFAULT_PLAYER_ALIASES_ZH.get(name) or [])
        if canonical in raw_aliases and isinstance(raw_aliases[canonical], list):
            candidates.extend(str(item).strip() for item in raw_aliases[canonical] if str(item).strip())
        if name in raw_aliases and isinstance(raw_aliases[name], list):
            candidates.extend(str(item).strip() for item in raw_aliases[name] if str(item).strip())
        if candidates:
            alias_map[canonical] = list(dict.fromkeys(candidates))
    return alias_map


def _generic_identity_terms_zh(scene_info: dict | None = None, extra_terms: list[str] | None = None) -> tuple[str, ...]:
    """Return base identity terms plus scene/env extensions for better portability."""
    terms = list(BASE_GENERIC_IDENTITY_TERMS_ZH)
    if isinstance(scene_info, dict):
        for key in ("generic_identity_terms_zh", "identity_terms_zh"):
            items = scene_info.get(key)
            if isinstance(items, (list, tuple, set)):
                terms.extend(str(item).strip() for item in items if str(item).strip())
    if extra_terms:
        terms.extend(str(item).strip() for item in extra_terms if str(item).strip())
    env_terms = os.getenv("PICKLEBALL_IDENTITY_TERMS_ZH", "").strip()
    if env_terms:
        terms.extend(item.strip() for item in re.split(r"[,\n;|]", env_terms) if item.strip())
    return tuple(dict.fromkeys(terms))


def _normalize_known_player_names_zh(
    text: str,
    names: list[str],
    aliases: dict[str, list[str]] | None = None,
) -> str:
    """Normalize scene-specific transliterations to canonical display names."""
    if not text:
        return text
    normalized = str(text)
    alias_map = aliases or {}
    for name in names:
        canonical = _display_name(name)
        for alias in alias_map.get(canonical, []):
            normalized = normalized.replace(alias, canonical)
    return normalized


def _strip_generic_identity_terms_zh(
    text: str,
    scene_info: dict | None = None,
    extra_terms: list[str] | None = None,
) -> str:
    """Strip generic color/side labels so commentary stays identity-clean."""
    normalized = str(text or "")
    for term in _generic_identity_terms_zh(scene_info, extra_terms):
        normalized = normalized.replace(term, "")
    normalized = re.sub(r"球员(?=[发接底网前正反挑截压提变回跟冲抽])", "", normalized)
    normalized = re.sub(r"[，,]{2,}", "，", normalized)
    normalized = normalized.replace("，。", "。").replace("。。", "。")
    normalized = re.sub(r"(^|[。！？])，", r"\1", normalized)
    return normalized.strip(" ，")


def _compress_low_info_replay_zh(text: str, scene_info: dict) -> str:
    """压缩 replay/判罚类低信息量中文解说，只保留关键事实。"""
    event_type = str(scene_info.get("clip_event_type") or scene_info.get("scene_type") or "").lower()
    if event_type not in {"replay", "official_call"}:
        return text
    sentences = [s.strip() for s in re.split(r"(?<=[。！？])", str(text or "").strip()) if s.strip()]
    if len(sentences) <= 1:
        return str(text or "").strip()
    names = [_display_name(name) for name in _known_player_name_candidates(scene_info) if name]
    factual = [s for s in sentences if _sentence_has_factual_content_zh(s, names)]
    if factual:
        return "".join(factual[:2]).strip()
    return sentences[0]


def _dedupe_adjacent_zh_sentences(text: str) -> str:
    """去掉相邻重复或近重复的中文句子。"""
    parts = [part.strip() for part in re.split(r"([。！？])", text) if part.strip()]
    if not parts:
        return text.strip()
    rebuilt: list[str] = []
    seen_plain: set[str] = set()
    idx = 0
    while idx < len(parts):
        body = parts[idx]
        punct = ""
        if idx + 1 < len(parts) and re.fullmatch(r"[。！？]", parts[idx + 1]):
            punct = parts[idx + 1]
            idx += 2
        else:
            idx += 1
        sentence = body + punct
        curr_plain = re.sub(r"[，,。！？!?\s]+", "", sentence)
        if curr_plain and curr_plain not in seen_plain:
            rebuilt.append(sentence)
            seen_plain.add(curr_plain)
    return "".join(rebuilt).strip()


def _zh_has_winner_claim(text: str, winner_name: str) -> bool:
    """判断文本里是否已经明确说出谁拿下这一分。"""
    if not text or not winner_name:
        return False
    patterns = [
        rf"{re.escape(winner_name)}[^。！？]*拿下这[一]*分",
        rf"{re.escape(winner_name)}[^。！？]*把这分收下",
        rf"{re.escape(winner_name)}[^。！？]*收下这一分",
        rf"{re.escape(winner_name)}[^。！？]*笑到最后",
        rf"{re.escape(winner_name)}[^。！？]*拿下这一局",
    ]
    return any(re.search(pattern, text) for pattern in patterns)


def _sentence_is_low_value_bridge_zh(text: str) -> bool:
    """识别信息量很低、可优先裁掉的中文过渡句。"""
    normalized = re.sub(r"\s+", "", text)
    low_value_terms = (
        "拿球回位",
        "下一拍紧跟着就来",
        "场上还在过渡",
        "马上转入下一分",
        "很快又接上了",
        "准备下一分发球",
        "双方重新站稳",
        "节奏还在往前走",
        "这一拍还在收",
    )
    return any(term in normalized for term in low_value_terms)


def _remove_low_value_bridge_tail_zh(text: str) -> str:
    """删除尾部低价值过渡句，为时长压缩腾空间。"""
    sentences = re.split(r"(?<=[。！？])", text.strip())
    kept: list[str] = []
    for sentence in sentences:
        sentence = sentence.strip()
        if not sentence:
            continue
        if _sentence_is_low_value_bridge_zh(sentence):
            continue
        kept.append(sentence)
    return "".join(kept).strip() or text.strip()


def _inject_server_name_zh(text: str, current_server: str, clip_event_type: str) -> str:
    """在需要时给中文文案补上发球人姓名。"""
    if not text or not current_server:
        return text
    if clip_event_type not in {"score", "score_and_side_out", "side_out", "official_call", "replay"}:
        return text
    if current_server in text:
        return text
    if text.startswith("发球") or text.startswith("接发"):
        return f"{current_server}{text}"
    return f"{current_server}发球，{text}"


def _ensure_winner_claim_zh(text: str, winner_name: str, score_after_text: str = "") -> str:
    """在中文结果句不明确时，补足得分方表达。"""
    if not text or not winner_name:
        return text
    if _zh_has_winner_claim(text, winner_name):
        return text
    tail = _stable_pick(
        f"{winner_name}-winner-tail-{score_after_text}",
        [
            f"{winner_name}把这分拿住了",
            f"{winner_name}把这一分稳住了",
            f"{winner_name}在这里把这分带走了",
            f"{winner_name}把这一拍关掉了",
        ],
    )
    if score_after_text:
        tail += f"，比分来到{score_after_text.replace(':', '比')}"
    if re.search(r"[。！？]$", text):
        return text[:-1] + f"，{tail}。"
    return text + f"，{tail}。"


def _hard_cap_text_to_available_time(text: str, available_seconds: float, language: str) -> str:
    """按可用时长硬裁文本，尽量保证 TTS 不超窗口。"""
    text = (text or "").strip()
    if not text or available_seconds <= 0:
        return text
    current = _estimate_speech_seconds(text, language)
    if current <= available_seconds + 0.02:
        return text

    if language == "zh":
        text = _remove_low_value_bridge_tail_zh(text)
        current = _estimate_speech_seconds(text, language)
        if current <= available_seconds + 0.02:
            return text
        sentences = [s.strip() for s in re.split(r"(?<=[。！？])", text) if s.strip()]
        while len(sentences) > 1 and _estimate_speech_seconds("".join(sentences), language) > available_seconds + 0.02:
            sentences.pop()
        text = "".join(sentences).strip()
        if not text:
            return text
        if _estimate_speech_seconds(text, language) <= available_seconds + 0.02:
            return text
        compact = re.sub(r"[，,]+", "，", text)
        clauses = compact.split("，")
        while len(clauses) > 1 and _estimate_speech_seconds("，".join(clauses), language) > available_seconds + 0.02:
            clauses.pop()
        text = "，".join(clause for clause in clauses if clause).strip("，")
        if text and not re.search(r"[。！？]$", text):
            text += "。"
        return text

    def _finalize_en(candidate: str) -> str:
        candidate = _repair_low_information_english(candidate)
        candidate = re.sub(r"\s+", " ", str(candidate or "").strip()).strip(" ,;:")
        if not candidate:
            return ""
        candidate = re.sub(
            r"(?:\s+(?:and|or|but|so|to|for|of|at|in|on|with|from|into|onto|after|before|through|around|the|a|an))+$",
            "",
            candidate,
            flags=re.IGNORECASE,
        ).strip(" ,;:")
        if not candidate:
            return ""
        return _ensure_sentence_ending(candidate, "en")

    sentences = [s.strip() for s in re.split(r"(?<=[.!?])\s+", text) if s.strip()]
    while len(sentences) > 1 and _estimate_speech_seconds(" ".join(sentences), language) > available_seconds + 0.02:
        sentences.pop()
    text = _finalize_en(" ".join(sentences).strip())
    if text and _estimate_speech_seconds(text, language) <= available_seconds + 0.02:
        return text
    clauses = [c.strip() for c in re.split(r"(?<=[,;:])\s+|(?<=\.)\s+", text) if c.strip()]
    while len(clauses) > 1 and _estimate_speech_seconds(" ".join(clauses), language) > available_seconds + 0.02:
        clauses.pop()
    text = _finalize_en(" ".join(clauses).strip())
    if text and _estimate_speech_seconds(text, language) <= available_seconds + 0.02:
        return text
    words = text.split()
    while len(words) > 3 and _estimate_speech_seconds(" ".join(words), language) > available_seconds + 0.02:
        words.pop()
    return _finalize_en(" ".join(words))


def _insert_style1_mid_sentence_emotion_zh(text: str, token: str) -> str:
    """把短情绪词插进句中关键位置，而不是机械地放在句首。"""
    text = str(text or "").strip()
    if not text or not token:
        return text

    replacements = [
        (r"(就在这里)(拿住了这一分)", rf"\1，{token}，\2"),
        (r"(拿住这一分)", rf"，{token}，\1"),
        (r"(直接把这一分带走了)", rf"，{token}，\1"),
        (r"(把这一分拿住了)", rf"，{token}，\1"),
        (r"(把这一分拿稳了)", rf"，{token}，\1"),
        (r"(把这一分收稳了)", rf"，{token}，\1"),
        (r"(把这分收下了)", rf"，{token}，\1"),
        (r"(把这一拍拿稳了)", rf"，{token}，\1"),
        (r"(把这一拍关掉了)", rf"，{token}，\1"),
        (r"(直接打成了)", rf"，{token}，\1"),
    ]
    for pattern, replacement in replacements:
        updated, count = re.subn(pattern, replacement, text, count=1)
        if count:
            return re.sub(r"，{2,}", "，", updated)
    return text


def _style_specific_target_seconds(style_id: str, language: str, available_seconds: float) -> float:
    """不同风格/语言按真实 TTS 特性收紧目标时长。"""
    target = max(float(available_seconds or 0.0), 0.1)
    target *= _style_voice_speed(style_id, language)
    if language == "zh" and style_id == "style3":
        return max(target * 0.72, 0.9)
    return target


def _finalize_identity_safe_text(
    text: str,
    language: str,
    scene_info: dict,
    style_id: str,
    clip_duration: float,
    segment_type: str | None = None,
    available_seconds: float | None = None,
) -> str:
    """执行姓名安全化、去重、补事实和时长压缩后的最终收口。"""
    text = (text or "").strip()
    if not text:
        return text

    modules = scene_info.get("structured_fact") or {}
    broadcast_fact = scene_info.get("pickleball_broadcast_fact") or {}

    if language == "zh":
        names = _known_player_name_candidates(scene_info)
        aliases = _scene_player_aliases_zh(scene_info)
        text = _normalize_known_player_names_zh(text, names, aliases=aliases)

        rewrite_map = dict(modules.get("identity_rewrite_map_zh") or {})
        banned_terms = _generic_identity_terms_zh(scene_info)
        winner_name = _display_name(str(modules.get("winner_player_name") or broadcast_fact.get("winner_player_name") or "").strip())
        current_server = _display_name(str(modules.get("current_server_name") or broadcast_fact.get("current_server_name") or "").strip())
        next_server = _display_name(str(modules.get("next_server_name") or broadcast_fact.get("next_server_name") or "").strip())
        can_say_current_server = bool(modules.get("can_say_current_server"))
        for alias, value in rewrite_map.items():
            if alias and value:
                text = text.replace(alias, value)
        facts_first_mode = bool(scene_info.get("facts_first_mode"))
        if facts_first_mode:
            text = _strip_generic_identity_terms_zh(text, scene_info=scene_info)
        elif winner_name:
            for term in banned_terms:
                text = text.replace(term, winner_name)
        elif current_server:
            for term in banned_terms:
                text = text.replace(term, current_server)
        else:
            text = _strip_generic_identity_terms_zh(text, scene_info=scene_info)

        text = _dedupe_adjacent_zh_sentences(text)
        text = _remove_low_value_bridge_tail_zh(text)
        event_type = str(scene_info.get("clip_event_type") or scene_info.get("scene_type") or "").lower()
        can_inject_server = segment_type in (None, "single", "action")
        can_inject_winner = segment_type in (None, "single", "outcome")
        can_boost_emotion = segment_type in (None, "single", "action", "outcome")
        if can_inject_server and can_say_current_server:
            text = _inject_server_name_zh(text, current_server, event_type)
        if not facts_first_mode and can_inject_winner and bool(modules.get("can_say_scoring_side")) and winner_name:
            text = _ensure_winner_claim_zh(text, winner_name, str(modules.get("score_after_text") or ""))
        elif not facts_first_mode and can_inject_winner and winner_name and str(scene_info.get("clip_event_type") or "").lower() == "score":
            text = _ensure_winner_claim_zh(text, winner_name, str(modules.get("score_after_text") or ""))
        elif segment_type in {None, "single", "setup"} and not winner_name and next_server and event_type in {"side_out", "score_and_side_out"}:
            if "发球" not in text:
                text += f" 下一分由{next_server}发球。"
        if can_boost_emotion and not (segment_type == "outcome" and available_seconds is not None and available_seconds <= 2.4):
            text = _emotion_boost_zh(text, style_id)
        text = _normalize_known_player_names_zh(text, names, aliases=aliases)
        text = _strip_generic_identity_terms_zh(text, scene_info=scene_info)
        text = _compress_low_info_replay_zh(text, scene_info)
        target_seconds = _style_specific_target_seconds(
            style_id,
            "zh",
            max((available_seconds if available_seconds is not None else clip_duration) - 0.05, 0.1),
        )
        text = _hard_cap_text_to_available_time(text, target_seconds, "zh")
        # Facts-first 的 score 赛道即使最终回退成单段，也必须把结果句保住，
        # 否则会出现“有发球和动作、但赢家和比分被裁掉”的假实时问题。
        if segment_type in {None, "single"} and _score_family_event_type(scene_info.get("clip_event_type")) and winner_name:
            include_score = _facts_first_should_include_score(scene_info, clip_duration)
            minimal_outcome = _hard_cap_text_to_available_time(
                _build_minimal_outcome_text(scene_info, "zh", include_score=include_score),
                min(max(target_seconds * 0.42, 1.0), target_seconds),
                "zh",
            )
            if style_id == "style1":
                minimal_outcome = _emotion_boost_zh(minimal_outcome, style_id)
            minimal_outcome = _repair_truncated_outcome_zh(
                minimal_outcome,
                scene_info,
                min(max(target_seconds * 0.42, 1.0), target_seconds),
                style_id=style_id,
                include_score=include_score,
            )
            outcome_markers = ("这一分", "这分", "发球权", "得分", "拿住", "带走", "收下", "拿稳", "拿下")
            if minimal_outcome and (
                winner_name not in text or not any(marker in text for marker in outcome_markers)
            ):
                action_budget = max(target_seconds - _estimate_speech_seconds(minimal_outcome, "zh"), 0.8)
                action_prefix = _hard_cap_text_to_available_time(
                    _extract_action_text(text, scene_info, "zh"),
                    action_budget,
                    "zh",
                )
                text = (action_prefix + minimal_outcome).strip()
        if segment_type == "outcome":
            minimal_outcome = _hard_cap_text_to_available_time(
                _build_minimal_outcome_text(scene_info, "zh", include_score=False),
                target_seconds,
                "zh",
            )
            if style_id == "style1":
                minimal_outcome = _emotion_boost_zh(minimal_outcome, style_id)
            minimal_outcome = _repair_truncated_outcome_zh(
                minimal_outcome,
                scene_info,
                target_seconds,
                style_id=style_id,
                include_score=False,
            )
            outcome_markers = ("这一分", "这分", "发球权", "得分", "拿住", "带走", "收下", "拿稳", "拿下")
            if winner_name and minimal_outcome and (
                winner_name not in text or not any(marker in text for marker in outcome_markers)
            ):
                text = minimal_outcome
        return text

    rewrite_map = dict(modules.get("identity_rewrite_map_en") or {})
    winner_name = _display_name(str(modules.get("winner_player_name") or broadcast_fact.get("winner_player_name") or "").strip())
    focus_name = _english_focus_player_name(scene_info, segment_type=segment_type)
    require_focus_mention = segment_type in {None, "single", "action", "follow", "setup", "tail_bridge"}
    preserve_score_outcome = bool(
        segment_type == "outcome"
        and winner_name
        and _facts_first_should_include_score(scene_info, clip_duration)
        and str(modules.get("score_after_text") or "").strip()
    )
    for alias, value in rewrite_map.items():
        if alias and value:
            text = re.sub(rf"\b{re.escape(alias)}\b", value, text, flags=re.IGNORECASE)
    text = _normalize_generic_actor_terms_en(text, scene_info)
    text = _repair_low_information_english(text)
    text = re.sub(r"\s+", " ", text).strip()
    if require_focus_mention and focus_name and not _sentence_mentions_focus_name_en(text, focus_name):
        text = _style_specific_action_fallback_en(scene_info, style_id)
    target_seconds = _style_specific_target_seconds(
        style_id,
        "en",
        max((available_seconds if available_seconds is not None else clip_duration) - 0.05, 0.1),
    )
    text = _hard_cap_text_to_available_time(text, target_seconds, "en")
    text = _repair_low_information_english(text)
    if segment_type in {None, "single"} and _score_family_event_type(scene_info.get("clip_event_type")) and winner_name:
        include_score = _facts_first_should_include_score(scene_info, clip_duration)
        minimal_outcome_text = _build_minimal_outcome_text(scene_info, "en", include_score=include_score)
        if include_score and _text_mentions_score(minimal_outcome_text, "en"):
            minimal_outcome = _repair_low_information_english(minimal_outcome_text)
        else:
            minimal_outcome = _hard_cap_text_to_available_time(
                minimal_outcome_text,
                min(max(target_seconds * 0.42, 1.0), target_seconds),
                "en",
            )
        action_prefix = _hard_cap_text_to_available_time(
            _extract_action_text(text, scene_info, "en"),
            max(target_seconds - _estimate_speech_seconds(minimal_outcome, "en"), 1.0),
            "en",
        )
        action_prefix = _repair_low_information_english(action_prefix)
        if not action_prefix or _is_low_information_action_en(action_prefix):
            action_prefix = _hard_cap_text_to_available_time(
                _style_specific_action_fallback_en(scene_info, style_id),
                max(target_seconds - _estimate_speech_seconds(minimal_outcome, "en"), 1.0),
                "en",
            )
        score_needed = include_score and not _text_mentions_score(text, "en")
        weak_result = winner_name.lower() not in text.lower() or not _english_has_clear_outcome_signal(text, winner_name)
        if minimal_outcome and (score_needed or weak_result):
            text = " ".join(part for part in (action_prefix, minimal_outcome) if part).strip()
    elif segment_type == "outcome" and winner_name:
        include_score = _facts_first_should_include_score(scene_info, clip_duration)
        minimal_outcome_text = _build_minimal_outcome_text(scene_info, "en", include_score=include_score)
        if include_score and _text_mentions_score(minimal_outcome_text, "en"):
            minimal_outcome = _repair_low_information_english(minimal_outcome_text)
        else:
            minimal_outcome = _hard_cap_text_to_available_time(
                minimal_outcome_text,
                target_seconds,
                "en",
            )
        if minimal_outcome and (
            winner_name.lower() not in text.lower()
            or (include_score and not _text_mentions_score(text, "en"))
            or not _english_has_clear_outcome_signal(text, winner_name)
        ):
            text = minimal_outcome
    if style_id == "style1" and (segment_type != "outcome" or not preserve_score_outcome):
        text = _emotion_boost_en(text, style_id, available_seconds=target_seconds)
        text = _hard_cap_text_to_available_time(text, target_seconds, "en")
    text = _repair_low_information_english(text)
    if require_focus_mention and focus_name and not _sentence_mentions_focus_name_en(text, focus_name):
        repair_text = _style_specific_action_fallback_en(scene_info, style_id)
        if segment_type in {None, "single"} and winner_name and _score_family_event_type(scene_info.get("clip_event_type")):
            minimal_outcome = _build_minimal_outcome_text(
                scene_info,
                "en",
                include_score=_facts_first_should_include_score(scene_info, clip_duration),
            )
            repair_text = " ".join(part for part in (repair_text, minimal_outcome) if part).strip()
        elif segment_type == "outcome" and winner_name:
            repair_text = _build_minimal_outcome_text(
                scene_info,
                "en",
                include_score=_facts_first_should_include_score(scene_info, clip_duration),
            )
        text = _hard_cap_text_to_available_time(repair_text, target_seconds, "en")
        text = _repair_low_information_english(text)
    if preserve_score_outcome:
        preferred_outcome = _build_outcome_text(scene_info, style_id, "en", include_score=True)
        preferred_outcome = _repair_low_information_english(preferred_outcome)
        minimal_score_outcome = _repair_low_information_english(
            _build_minimal_outcome_text(scene_info, "en", include_score=True)
        )
        if not _text_mentions_score(preferred_outcome, "en"):
            preferred_outcome = minimal_score_outcome
        if _text_mentions_score(minimal_score_outcome, "en"):
            current_has_score = _text_mentions_score(text, "en")
            current_has_winner = winner_name.lower() in text.lower()
            if not current_has_score or not current_has_winner:
                text = preferred_outcome or minimal_score_outcome
            else:
                fitted_preferred = _hard_cap_text_to_available_time(preferred_outcome, target_seconds, "en")
                if fitted_preferred and _text_mentions_score(fitted_preferred, "en"):
                    text = fitted_preferred
    return text


def _filter_clip_paths_by_duration_strict(
    clip_paths: list[Path],
    min_seconds: float | None = None,
    max_seconds: float | None = None,
) -> tuple[list[Path], list[dict[str, Any]]]:
    """严格按时长阈值过滤 clips，并记录跳过原因。"""
    kept: list[Path] = []
    skipped: list[dict[str, Any]] = []
    for clip_path in clip_paths:
        duration = _ffprobe_duration_seconds(clip_path)
        if min_seconds is not None and duration < min_seconds:
            skipped.append({"clip": str(clip_path), "duration": round(duration, 3), "reason": f"duration_lt_{min_seconds}"})
            continue
        if max_seconds is not None and duration > max_seconds:
            skipped.append({"clip": str(clip_path), "duration": round(duration, 3), "reason": f"duration_gt_{max_seconds}"})
            continue
        kept.append(clip_path)
    return kept, skipped


# ---- facts-first 模式、缓存与解说骨架拼装 ----


def _load_facts_cache(path: Path | None) -> dict[str, dict]:
    """读取 facts 缓存，并转成按 clip stem 查询的字典。"""
    if not path or not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(data, list):
            return {str(item.get("clip_stem") or _clip_stem(item.get("clip_path", ""))): item for item in data if isinstance(item, dict)}
        if isinstance(data, dict):
            return {str(k): v for k, v in data.items() if isinstance(v, dict)}
    except Exception:
        pass
    return {}


def _save_facts_cache(path: Path, facts: list[dict]) -> None:
    """合并并保存 facts 缓存，保证同一片段只保留最新版本。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    merged = _load_facts_cache(path)
    for item in facts:
        if not isinstance(item, dict):
            continue
        clip_stem = str(item.get("clip_stem") or _clip_stem(item.get("clip_path", ""))).strip()
        if clip_stem:
            merged[clip_stem] = item
    merged_items = list(merged.values())
    merged_items.sort(
        key=lambda item: (
            0 if _extract_clip_number_from_name(Path(str(item.get("clip_path") or "")).name or "") is not None else 1,
            f"{(_extract_clip_number_from_name(Path(str(item.get('clip_path') or '')).name or '') or 10**9):06d}",
            str(item.get("clip_path") or ""),
        )
    )
    path.write_text(json.dumps(merged_items, ensure_ascii=False, indent=2), encoding="utf-8")


def _compact_text(value: Any) -> str:
    """压缩文本空白，方便做规则匹配。"""
    return re.sub(r"\s+", "", str(value or ""))


def _stable_variant_index(seed: str, size: int) -> int:
    """基于 seed + session offset 生成稳定索引。"""
    if size <= 0:
        return 0
    return (sum(ord(ch) for ch in str(seed or "")) + COMMENTARY_SESSION_VARIANT_OFFSET) % size


def _stable_pick(seed: str, choices: list[str]) -> str:
    """从候选文案中做稳定选择，避免同 clip 多次运行结果抖动。"""
    if not choices:
        return ""
    return choices[_stable_variant_index(seed, len(choices))]


def _score_family_event_type(event_type: str) -> bool:
    """判断事件是否属于比分/换发这一类短结果事件。"""
    return str(event_type or "").lower() in {"score", "score_and_side_out", "side_out"}


def _use_facts_first_score_mode(scene_info: dict) -> bool:
    """判断当前场景是否应该走 facts-first 的比分解说模式。"""
    scene_info = scene_info or {}
    clip_event_type = str(scene_info.get("clip_event_type") or scene_info.get("event_type") or "").lower()
    if scene_info.get("facts_first_mode"):
        return True
    if _score_family_event_type(clip_event_type):
        return True
    return bool(scene_info.get("short_score_mode"))


def _emotion_boost_en(text: str, style_id: str, available_seconds: float | None = None) -> str:
    """Optionally add a short English style1 emotion beat when there is room for it."""
    text = (text or "").strip()
    if style_id != "style1" or not text:
        return text
    lowered = text.lower()
    if any(token in lowered for token in FINAL_STYLE1_EMOTION_TOKENS_EN):
        return text
    current_seconds = _estimate_speech_seconds(text, "en")
    if available_seconds is not None and current_seconds >= max(available_seconds - 0.75, 0.0):
        return text

    if re.search(r"\b(kitchen|dink|hands|volley)\b", lowered):
        token = _stable_pick(text, ["Beautiful hands there.", "Beautiful touch there.", "What a pickup there."])
    elif re.search(r"\b(reset|soften|absorb|adjust)\b", lowered):
        token = _stable_pick(text, ["Lovely reset there.", "Beautiful touch there."])
    else:
        token = _stable_pick(text, ["Beautiful shot there.", "What a pickup.", "Beautiful touch there."])

    variants = [text]
    sentences = [sentence.strip() for sentence in _split_sentences(text, "en") if sentence.strip()]
    if len(sentences) <= 1:
        variants.append((text + " " + token).strip())
    else:
        for insert_at in range(1, len(sentences) + 1):
            rebuilt = list(sentences)
            rebuilt.insert(insert_at, token)
            variants.append(" ".join(rebuilt).strip())

    if available_seconds is not None:
        filtered: list[str] = []
        for variant in variants:
            if _estimate_speech_seconds(variant, "en") <= available_seconds + 0.15:
                filtered.append(variant)
        if filtered:
            variants = filtered
        else:
            return text

    return _stable_pick(text + token, variants)


def _english_has_clear_outcome_signal(text: str, winner_name: str = "") -> bool:
    """Decide whether an English line already carries a clear point-result signal."""
    lowered = str(text or "").strip().lower()
    if not lowered:
        return False
    if _text_mentions_score(lowered, "en"):
        return True
    if winner_name and winner_name.lower() not in lowered:
        return False
    if "serve back" in lowered or "will serve" in lowered or "serves next" in lowered:
        return True
    return bool(
        re.search(
            r"\b(?:wins|takes|gets|moves|draws|pulls even|ties|levels|squares|jumps ahead|edges ahead|goes ahead|moves in front|opens it up|pushes it wider|stretches|adds daylight|trims|cuts the gap|claws one back|brings up game point|brings up match point|sets match point|cashes in|converts match point|seals|closes out|comes through|gets it done|in front|leads)\b",
            lowered,
            flags=re.IGNORECASE,
        )
    )


def _compact_facts_first_action_text_zh(text: str, scene_info: dict, clip_duration: float, style_id: str = "style1") -> str:
    """把 facts-first 中文动作句压缩成更适合短片段口播的版本。"""
    compact = _normalize_known_player_names_zh(
        str(text or "").strip(),
        _known_player_name_candidates(scene_info),
        aliases=_scene_player_aliases_zh(scene_info),
    )
    compact = _strip_generic_identity_terms_zh(compact, scene_info=scene_info)
    for phrase in [
        "先看发球，",
        "先看发球",
        "发球起手很干脆，",
        "发球起手很干脆",
        "发球一开出来，",
        "发球一开出来",
        "发球一开，",
        "发球一开",
        "这一分先由",
        "先从",
    ]:
        compact = compact.replace(phrase, "")
    compact = re.sub(
        r"(?:发球起手很干脆[^。！？；，,]*[。！？；，,]?|先看发球[^。！？；，,]*[。！？；，,]?|先看这一下发球[^。！？；，,]*[。！？；，,]?|发球一开出来[^。！？；，,]*[。！？；，,]?|发球一开[^。！？；，,]*[。！？；，,]?|这一分先由[^。！？；，,]*发球[^。！？；，,]*[。！？；，,]?|先从[^。！？；，,]*的发球看起[^。！？；，,]*[。！？；，,]?|刚一开球[^。！？；，,]*[。！？；，,]?|回合就往前推了[^。！？；，,]*[。！？；，,]?|球一开出来[^。！？；，,]*[。！？；，,]?|开局这一拍先把节奏带起来了[^。！？；，,]*[。！？；，,]?)",
        "",
        compact,
    )
    compact = re.sub(r"(?:比分来到[^。！？，,]*|拿下这一分[^。！？，,]*|把这分收下[^。！？，,]*|收下这一分[^。！？，,]*|拿回发球权[^。！？，,]*)", "", compact)
    compact = re.sub(r"(顺势转身|举拍庆祝|转身庆祝|直接庆祝)[。！？，,]*", "", compact)
    compact = re.sub(r"[，,]{2,}", "，", compact).strip("， ")
    if not compact:
        compact = _fallback_action_from_structured_analysis(scene_info, "zh")
    budget = 2.1 if clip_duration < 3.2 else 3.8 if clip_duration < 10 else 5.2
    if style_id == "style3":
        budget *= 0.72
    return _hard_cap_text_to_available_time(_ensure_sentence_ending(compact, "zh"), budget, "zh")


def _build_ultra_short_facts_first_commentary_zh(scene_info: dict) -> str:
    """为超短比分片段生成最小可用的中文解说。"""
    modules = scene_info.get("structured_fact") or {}
    scorebook_fact = scene_info.get("scorebook_fact_debug") or {}
    server_name = _display_name(str(modules.get("current_server_name") or scorebook_fact.get("current_server_name") or "").strip())
    winner_name = _display_name(
        str(
            modules.get("winner_player_name")
            or scorebook_fact.get("winner_player_name")
            or scorebook_fact.get("next_server_name")
            or ""
        ).strip()
    )
    side_out_flag = bool(modules.get("side_out_flag") or scorebook_fact.get("side_out_flag"))
    if server_name and winner_name and side_out_flag:
        return _ensure_sentence_ending(f"{server_name}发，{winner_name}换发球权", "zh")
    if server_name and winner_name:
        return _ensure_sentence_ending(f"{server_name}发，{winner_name}拿下这分", "zh")
    if winner_name and side_out_flag:
        return _ensure_sentence_ending(f"{winner_name}换发球权", "zh")
    if winner_name:
        return _ensure_sentence_ending(f"{winner_name}拿下这分", "zh")
    if server_name:
        return _ensure_sentence_ending(f"{server_name}发", "zh")
    return _ensure_sentence_ending("这一分定下来了", "zh")


def _analysis_key_action_to_broadcast_key_action(value: str) -> str:
    """把 structured analysis 的 key_action 映射到 broadcast fact 枚举。"""
    value = str(value or "").strip().lower()
    mapping = {
        "serve": "serve",
        "return": "return",
        "baseline_rally": "baseline_rally",
        "dink_exchange": "kitchen_volley",
        "kitchen_volley": "kitchen_volley",
        "big_action": "big_reach_shot",
        "official_call": "official_call",
    }
    return mapping.get(value, "unknown")


def _build_broadcast_fact_from_structured_analysis(structured_analysis: dict) -> dict:
    """把 structured analysis 整理成统一的 broadcast fact 结构。"""
    structured_analysis = dict(structured_analysis or {})
    reason = str(structured_analysis.get("point_end_reason") or "unknown").strip().lower()
    reason_conf = str(structured_analysis.get("point_end_reason_confidence") or "low").strip().lower()
    if reason not in {"ball_out", "ball_in_net"} or reason_conf not in {"high", "medium"}:
        reason = "unknown"
        reason_conf = "low"

    winner_side = str(structured_analysis.get("winner_side") or "unknown").strip().lower()
    winner_conf = str(structured_analysis.get("winner_confidence") or "low").strip().lower()
    # TODO: vision may still emit color labels before player-ID mapping exists.
    # Keep winner_fact side-based only so the normalized fact model is not bound
    # to one match's shirt colors.
    winner_fact = winner_side if winner_side in {"near", "far"} else "unknown"
    if winner_fact == "unknown":
        winner_conf = "low"

    score_visible = str(structured_analysis.get("score_visible") or "unknown").strip()
    if not score_visible or score_visible.lower() == "unknown":
        score_visible = "unknown"

    return {
        "current_server_color": "unknown",
        "current_server_side": "unknown",
        "next_server_color": "unknown",
        "next_server_side": "unknown",
        "scoring_color": "unknown",
        "scoring_side": "unknown",
        "losing_color": "unknown",
        "losing_side": "unknown",
        "winner_fact": winner_fact,
        "winner_fact_identity_todo": (
            "vision_winner_color_requires_player_id_mapping"
            if winner_side in {"white", "lavender"}
            else ""
        ),
        "winner_confidence": winner_conf if winner_conf in {"high", "medium", "low"} else "low",
        "winner_evidence": "；".join(structured_analysis.get("observable_actions") or [])[:300],
        "reason_fact": reason,
        "reason_confidence": reason_conf,
        "reason_evidence": str(structured_analysis.get("visible_outcome") or "")[:300],
        "key_action": _analysis_key_action_to_broadcast_key_action(structured_analysis.get("key_action")),
        "key_action_confidence": "high" if structured_analysis.get("key_action") else "low",
        "score_text_visible": score_visible,
        "score_confidence": str(structured_analysis.get("score_confidence") or "low").strip().lower(),
        "avoid_details": list(structured_analysis.get("forbidden_claims") or []),
        "evidence": "；".join(structured_analysis.get("observable_actions") or [])[:500],
        "structured_analysis": structured_analysis,
    }


def _trim_sub_events_for_facts_first(sub_events: list[dict[str, Any]], clip_duration: float) -> list[dict[str, Any]]:
    """在 facts-first 模式下裁掉多余子事件，保留最关键的播报窗口。"""
    trimmed: list[dict[str, Any]] = []
    sorted_events = sorted(sub_events or [], key=lambda x: (float(x.get("start_offset") or 0.0), float(x.get("end_offset") or 0.0)))
    setup_kept = False
    for item in sorted_events:
        phase = str(item.get("phase") or "")
        if phase == "next_serve_setup":
            if not setup_kept and not trimmed:
                setup_window = float(item.get("end_offset") or 0.0) - float(item.get("start_offset") or 0.0)
                if setup_window >= 0.25:
                    trimmed.append(dict(item))
                    setup_kept = True
            continue
        if phase == "live_rally_2":
            continue
        trimmed.append(dict(item))
        if phase in {"point_end", "official_call"}:
            break
    if trimmed:
        has_outcome = any(str(item.get("phase") or "") in {"point_end", "official_call"} for item in trimmed)
        if not has_outcome:
            outcome_start = round(max(min(clip_duration * 0.78, clip_duration - 1.8), 0.6), 3)
            if outcome_start < clip_duration - 0.35:
                last_item = trimmed[-1]
                last_start = float(last_item.get("start_offset") or 0.0)
                if float(last_item.get("end_offset") or 0.0) > outcome_start - 0.08:
                    last_item["end_offset"] = round(max(last_start, outcome_start - 0.08), 3)
                trimmed.append(
                    {
                        "phase": "point_end",
                        "key_event": "这一分定下来",
                        "start_offset": outcome_start,
                        "end_offset": round(clip_duration, 3),
                        "visible_outcome": "unknown",
                        "outcome_confidence": "low",
                        "server_name": "",
                        "winner_name": "",
                        "source_evidence": "facts_first_forced_outcome",
                    }
                )
        return trimmed
    return [
        {
            "phase": "live_rally",
            "key_event": "当前回合推进",
            "start_offset": 0.0,
            "end_offset": round(max(clip_duration * 0.7, 0.8), 3),
            "visible_outcome": "unknown",
            "outcome_confidence": "low",
            "server_name": "",
            "winner_name": "",
            "source_evidence": "facts_first_fallback_live",
        },
        {
            "phase": "point_end",
            "key_event": "这一分定下来",
            "start_offset": round(max(clip_duration * 0.7, 0.8), 3),
            "end_offset": round(clip_duration, 3),
            "visible_outcome": "unknown",
            "outcome_confidence": "low",
            "server_name": "",
            "winner_name": "",
            "source_evidence": "facts_first_fallback_outcome",
        },
    ]


def _ensure_sentence_ending(text: str, language: str) -> str:
    """为中英文文本补齐句末标点。"""
    text = str(text or "").strip()
    if not text:
        return ""
    if language == "zh":
        return text if re.search(r"[。！？]$", text) else text + "。"
    return text if re.search(r"[.!?]$", text) else text + "."




def _facts_first_fill_categories(scene_info: dict) -> list[str]:
    """根据场景类型选择可用的 facts-first 填充句类别。"""
    modules = scene_info.get("structured_fact") or {}
    structured_analysis = scene_info.get("structured_analysis") or {}
    key_action = str(structured_analysis.get("key_action") or modules.get("key_action") or "").lower()
    categories: list[str] = []
    if key_action in {"dink_exchange", "kitchen_volley"}:
        categories.append("net_battle_fillers")
    elif key_action == "official_call":
        categories.append("official_call_reset")
    else:
        categories.append("pressure_builders")
    if any(bool(modules.get(flag)) for flag in ("is_game_point", "is_match_point", "is_game_won", "is_match_won")):
        categories.append("critical_finish_energy")
    return categories


def _timing_aware_fill_categories(scene_info: dict) -> list[str]:
    """依据 ball timing 质量与节奏，选择时序型填充句类别。"""
    timing = dict(scene_info.get("ball_timing") or {})
    if str(timing.get("timing_quality") or "low").lower() not in {"medium", "high"}:
        return []
    categories: list[str] = []
    if float(timing.get("visible_start_sec") or 0.0) > 0.45 or len(list(timing.get("hit_offsets_sec") or [])) >= 1:
        categories.append("serve_rhythm_fillers")
    live_events = int(timing.get("live_event_count") or 0)
    if live_events >= 3 or len(list(timing.get("bounce_offsets_sec") or [])) >= 2:
        categories.append("rally_pulse_fillers")
    if live_events >= 4 or (float(timing.get("clip_duration") or 0.0) - float(timing.get("last_live_offset_sec") or 0.0)) >= 0.6:
        categories.append("end_pressure_fillers")
    return categories


def _facts_first_fill_candidates(scene_info: dict, style_id: str, language: str) -> list[str]:
    """汇总 facts-first 模式下可用的填充句候选。"""
    lang = str(language or "zh").lower()
    modules = scene_info.get("structured_fact") or {}
    winner = _display_name(str(modules.get("winner_player_name") or "").strip())
    server = _display_name(str(modules.get("current_server_name") or "").strip())
    seen: set[str] = set()
    candidates: list[str] = []
    bank = FACTS_FIRST_FILLER_BANK_EN if lang.startswith("en") else FACTS_FIRST_FILLER_BANK_ZH
    for filler in _derive_rally_fact_fillers(scene_info.get("ball_timing") or {}, language):
        fact_filler = _ensure_sentence_ending(filler, language)
        if lang.startswith("en") and _english_action_stock_hits(fact_filler):
            continue
        compact_fact = re.sub(r"\s+", "", fact_filler)
        if len(compact_fact) < 5 or fact_filler in seen:
            continue
        seen.add(fact_filler)
        candidates.append(fact_filler)

    for category in _facts_first_fill_categories(scene_info):
        for item in bank.get(category, []):
            try:
                text = item.format(winner=winner, server=server) if ("{winner}" in item or "{server}" in item) else item
            except (KeyError, IndexError):
                text = item
            if "{winner}" in text or "{server}" in text:
                continue
            text = _ensure_sentence_ending(text, language)
            if lang.startswith("en") and _english_action_stock_hits(text):
                continue
            compact = re.sub(r"\s+", "", text)
            if len(compact) < 5 or text in seen:
                continue
            seen.add(text)
            candidates.append(text)
    return candidates


def _fallback_action_from_structured_analysis(scene_info: dict, language: str) -> str:
    """在 action 文案缺失时，用 structured analysis 兜底生成一句。"""
    structured_analysis = scene_info.get("structured_analysis") or {}
    timing = scene_info.get("ball_timing") or {}
    actions = [str(item).strip() for item in (structured_analysis.get("observable_actions") or []) if str(item or "").strip()]
    if language == "zh":
        if not actions:
            key_action = str(structured_analysis.get("key_action") or "").lower()
            mapping = {
                "serve": "发球起手先把这拍带起来了",
                "return": "接发这一下先把节奏顶住了",
                "baseline_rally": "底线这几拍先把回合立住了",
                "kitchen_volley": "网前这一下已经拼起来了",
                "dink_exchange": "厨房线附近先磨出了节奏",
                "big_action": "这一拍明显是大幅度发力处理",
                "official_call": "裁判这边正在确认结果",
            }
            return _ensure_sentence_ending(mapping.get(key_action, "这一拍的比赛过程先展开了"), "zh")
        return _ensure_sentence_ending("，".join(actions[:3]), "zh")
    def _translate_action_hint_en(item: str) -> str:
        raw = str(item or "").strip()
        if not raw:
            return ""
        if not re.search(r"[\u4e00-\u9fff]", raw):
            return raw
        if any(token in raw for token in ("准备下一分", "转身准备", "回位", "庆祝")):
            return ""
        if any(token in raw for token in ("下网", "出界", "落地得分", "飞出", "压线")):
            return ""
        if "发球" in raw:
            return "The serve starts it."
        if "接发" in raw:
            return "The return comes back deep."
        if any(token in raw for token in ("厨房", "网前", "对搓", "小球", "dink")):
            return "A soft kitchen exchange develops first."
        if any(token in raw for token in ("底线", "对拉", "多拍回合", "相持", "回合")):
            return "Both sides settle into a baseline exchange."
        if any(token in raw for token in ("截击", "凌空")):
            return "A volley steps in and changes the pace."
        if any(token in raw for token in ("扣杀", "大幅度击球", "强冲", "提速")):
            return "A bigger swing changes the tempo."
        if any(token in raw for token in ("挑高", "高球", "吊球")):
            return "One lifted reply forces the next shot to be played while backing up."
        return ""
    actions_en = [item for item in actions if not re.search(r"[\u4e00-\u9fff]", item)]
    translated_en: list[str] = []
    for item in actions:
        translated = _translate_action_hint_en(item)
        if translated and translated not in translated_en:
            translated_en.append(translated)
    exchanges = max(len(list(timing.get("crossing_offsets_sec") or [])) // 2, 0)
    is_dink = bool(timing.get("is_dink_rally"))
    volley_count = int(timing.get("volley_count") or 0)
    lob_shots = int(timing.get("lob_shots") or 0)
    timing_hint = ""
    if is_dink:
        timing_hint = "A soft kitchen exchange develops first."
    elif volley_count >= 1:
        timing_hint = "The battle jumps right up to the kitchen line."
    elif exchanges >= 2:
        timing_hint = "Both sides settle into a baseline exchange."
    elif lob_shots >= 1:
        timing_hint = "One lifted reply forces the next shot to be played while backing up."
    if timing_hint and timing_hint not in translated_en:
        if not translated_en or translated_en == ["The serve starts it."]:
            translated_en.append(timing_hint)
    if translated_en:
        return _ensure_sentence_ending(" ".join(translated_en[:2]), "en")
    if not actions_en:
        key_action = str(structured_analysis.get("key_action") or "").lower()
        mapping_en = {
            "serve": "The serve starts the point.",
            "return": "The return comes back deep.",
            "baseline_rally": "The point opens with deep baseline exchanges.",
            "kitchen_volley": "The battle jumps right to the kitchen line.",
            "dink_exchange": "A soft kitchen exchange develops first.",
            "big_action": "A bigger swing changes the tempo.",
            "official_call": "The official is confirming the end of the point.",
        }
        return _ensure_sentence_ending(mapping_en.get(key_action, "The rally develops first."), "en")
    return _ensure_sentence_ending(", ".join(actions_en[:3]), "en")




# ---- 时间线笔记与子事件切分 ----


def _parse_timeline_notes(timeline_notes: str) -> list[dict[str, Any]]:
    """把时间线笔记解析成 `offset + text` 的结构化列表。"""
    notes: list[dict[str, Any]] = []
    for raw_line in str(timeline_notes or "").splitlines():
        line = raw_line.strip()
        if not line:
            continue
        match = re.match(r"^\s*(\d+(?:\.\d+)?)\s*s[:：]\s*(.+)$", line, flags=re.IGNORECASE)
        if not match:
            continue
        notes.append({"offset": float(match.group(1)), "text": match.group(2).strip()})
    return notes


def _note_has_live_action(text: str) -> bool:
    """判断时间线笔记是否描述活球阶段动作。"""
    compact = _compact_text(text)
    return any(
        term in compact
        for term in (
            "发球",
            "接发",
            "相持",
            "对拉",
            "底线",
            "网前",
            "截击",
            "提速",
            "变线",
            "击球",
            "过渡",
            "厨房",
            "挑高",
            "扣杀",
            "小球",
        )
    ) and "无飞行球" not in compact


def _note_has_dead_ball(text: str) -> bool:
    """判断时间线笔记是否描述死球或回合结束。"""
    compact = _compact_text(text)
    return any(
        term in compact
        for term in (
            "无飞行球",
            "球已落地",
            "已落地",
            "动作停住",
            "这一分结束",
            "这分结束",
            "死球",
            "庆祝",
            "球落地",
            "pointover",
        )
    )


def _note_has_setup(text: str) -> bool:
    """判断时间线笔记是否描述下一分准备阶段。"""
    compact = _compact_text(text)
    return any(
        term in compact
        for term in (
            "准备发球",
            "站到底线",
            "回到位上",
            "持球准备",
            "下一分",
            "重新站位",
            "底线拿球",
            "回位",
        )
    )


def _note_has_official_call(text: str) -> bool:
    """判断时间线笔记是否描述裁判判罚或确认。"""
    compact = _compact_text(text)
    return any(term in compact for term in ("裁判", "判分", "示意", "记分"))


def _make_sub_event(
    phase: str,
    start_offset: float,
    end_offset: float,
    *,
    key_event: str,
    visible_outcome: str = "unknown",
    outcome_confidence: str = "low",
    server_name: str = "",
    winner_name: str = "",
    source_evidence: str = "",
) -> dict[str, Any]:
    """构造统一格式的子事件对象。"""
    return {
        "phase": phase,
        "key_event": key_event,
        "start_offset": round(max(0.0, start_offset), 3),
        "end_offset": round(max(start_offset, end_offset), 3),
        "visible_outcome": visible_outcome,
        "outcome_confidence": outcome_confidence,
        "server_name": server_name,
        "winner_name": winner_name,
        "source_evidence": source_evidence,
    }


def _cluster_ball_offsets(offsets: list[float], gap_threshold: float) -> list[list[float]]:
    """按时间间隔把球轨迹关键点聚成多个簇。"""
    clusters: list[list[float]] = []
    for item in sorted(float(x) for x in offsets if x is not None):
        if not clusters or item - clusters[-1][-1] > gap_threshold:
            clusters.append([round(item, 3)])
        else:
            clusters[-1].append(round(item, 3))
    return clusters


def _build_sub_events_from_ball_timing(
    scene_info: dict,
    clip_duration: float,
    notes: list[dict[str, Any]],
    current_server_name: str,
    next_server_name: str,
    winner_name: str,
    visible_outcome: str,
    outcome_confidence: str,
) -> tuple[list[dict[str, Any]], dict[str, Any]] | None:
    """优先依据 ball timing 把片段切分成多个可播报子事件窗口。"""
    ball_timing = dict(scene_info.get("ball_timing") or {})
    timing_quality = str(ball_timing.get("timing_quality") or "low").lower()
    if timing_quality not in {"medium", "high"}:
        return None

    hit_offsets = [float(x) for x in (ball_timing.get("hit_offsets_sec") or [])]
    bounce_offsets = [float(x) for x in (ball_timing.get("bounce_offsets_sec") or [])]
    crossing_offsets = [float(x) for x in (ball_timing.get("crossing_offsets_sec") or [])]
    arc_windows = [
        {
            "start": float(item.get("start") or 0.0),
            "end": float(item.get("end") or 0.0),
            "duration": float(item.get("duration") or 0.0),
            "has_bounce": bool(item.get("has_bounce", True)),
        }
        for item in (ball_timing.get("arc_windows") or [])
        if isinstance(item, dict)
    ]
    key_offsets = sorted(
        {
            round(x, 3)
            for x in hit_offsets + bounce_offsets + crossing_offsets
            if 0.0 <= float(x) <= clip_duration
        }
    )
    if not key_offsets and not arc_windows:
        return None

    visible_start = float(ball_timing.get("visible_start_sec") or (arc_windows[0]["start"] if arc_windows else key_offsets[0]))
    visible_end = float(ball_timing.get("visible_end_sec") or (arc_windows[-1]["end"] if arc_windows else key_offsets[-1]))
    gap_threshold = max(0.75, min(1.1, clip_duration * 0.1))
    clusters = _cluster_ball_offsets(key_offsets, gap_threshold)
    if not clusters and not arc_windows:
        return None

    arc_clusters: list[dict[str, Any]] = []
    if arc_windows:
        current_cluster: dict[str, Any] | None = None
        for window in sorted(arc_windows, key=lambda item: (item["start"], item["end"])):
            if current_cluster is None:
                current_cluster = {
                    "start": window["start"],
                    "end": window["end"],
                    "windows": [window],
                }
                continue
            if window["start"] - current_cluster["end"] <= gap_threshold:
                current_cluster["end"] = max(current_cluster["end"], window["end"])
                current_cluster["windows"].append(window)
            else:
                arc_clusters.append(current_cluster)
                current_cluster = {
                    "start": window["start"],
                    "end": window["end"],
                    "windows": [window],
                }
        if current_cluster is not None:
            arc_clusters.append(current_cluster)

    setup_offsets = [note["offset"] for note in notes if _note_has_setup(note["text"])]
    official_offsets = [note["offset"] for note in notes if _note_has_official_call(note["text"])]
    debug: dict[str, Any] = {
        "source": "ball_timing",
        "timing_quality": timing_quality,
        "visible_window": [round(visible_start, 3), round(visible_end, 3)],
        "hit_offsets_sec": [round(x, 3) for x in hit_offsets],
        "bounce_offsets_sec": [round(x, 3) for x in bounce_offsets],
        "crossing_offsets_sec": [round(x, 3) for x in crossing_offsets],
        "clusters": [[round(x, 3) for x in cluster] for cluster in clusters],
        "arc_windows": arc_windows,
        "arc_clusters": [
            {
                "start": round(cluster["start"], 3),
                "end": round(cluster["end"], 3),
                "window_count": len(cluster["windows"]),
            }
            for cluster in arc_clusters
        ],
        "multi_event_confidence": "medium" if len(arc_clusters or clusters) >= 2 else "low",
    }

    sub_events: list[dict[str, Any]] = []
    first_key_offset = key_offsets[0] if key_offsets else (arc_windows[0]["start"] if arc_windows else 0.0)
    first_live_offset = min(visible_start, first_key_offset) if visible_start > 0 else first_key_offset
    if first_live_offset > 0.45:
        setup_end = max(0.35, min(first_live_offset - 0.08, clip_duration))
        if setup_end >= 0.35:
            sub_events.append(
                _make_sub_event(
                    "next_serve_setup",
                    0.0,
                    setup_end,
                    key_event="发球前的准备节奏",
                    server_name=current_server_name or next_server_name,
                    winner_name=winner_name,
                    source_evidence="ball_timing_visible_start",
                )
            )

    # Prefer arc windows from the tracker because they align better with real
    # ball flight than a flat cluster of point timestamps.
    cluster_ranges = []
    if arc_clusters:
        for cluster in arc_clusters:
            cluster_ranges.append(
                (
                    max(0.0, cluster["start"] - 0.03),
                    min(clip_duration, cluster["end"] + 0.08),
                )
            )
    else:
        for cluster in clusters:
            cluster_ranges.append(
                (
                    max(0.0, cluster[0] - 0.06),
                    min(clip_duration, cluster[-1] + 0.18),
                )
            )

    previous_cluster_end = None
    for cluster_index, (cluster_start, cluster_end) in enumerate(cluster_ranges[:2], start=1):
        if previous_cluster_end is not None and cluster_start - previous_cluster_end >= 0.45:
            point_end_start = min(max(previous_cluster_end + 0.08, 0.0), clip_duration)
            point_end_end = min(cluster_start - 0.06, clip_duration)
            if point_end_end - point_end_start >= 0.35:
                phase = "official_call" if official_offsets and official_offsets[0] <= point_end_end else "point_end"
                sub_events.append(
                    _make_sub_event(
                        phase,
                        point_end_start,
                        point_end_end,
                        key_event="这一分的结果开始落下来了",
                        visible_outcome=visible_outcome,
                        outcome_confidence=outcome_confidence,
                        winner_name=winner_name,
                        source_evidence="ball_timing_gap",
                    )
                )

        phase = "live_rally" if cluster_index == 1 else "live_rally_2"
        if cluster_end - cluster_start >= 0.35:
            sub_events.append(
                _make_sub_event(
                    phase,
                    cluster_start,
                    cluster_end,
                    key_event="当前回合的可见活球段",
                    server_name=current_server_name if cluster_index == 1 else (next_server_name or current_server_name),
                    winner_name=winner_name,
                    source_evidence="ball_timing_cluster",
                )
            )
        previous_cluster_end = cluster_end

    last_live_offset = min(
        clip_duration,
        max(
            float(ball_timing.get("last_live_offset_sec") or 0.0),
            previous_cluster_end or 0.0,
            visible_end,
        ),
    )
    outcome_start = min(max(last_live_offset + 0.12, 0.0), clip_duration)
    if clip_duration - outcome_start >= 0.35:
        sub_events.append(
            _make_sub_event(
                "point_end" if not official_offsets else "official_call",
                outcome_start,
                clip_duration,
                key_event="这一分的结果出来了",
                visible_outcome=visible_outcome,
                outcome_confidence=outcome_confidence,
                winner_name=winner_name,
                source_evidence="ball_timing_outcome_tail",
            )
        )

    if len(cluster_ranges) == 1:
        long_gap_after_live = clip_duration - last_live_offset
        if long_gap_after_live >= 1.0 and setup_offsets:
            setup_start = max(last_live_offset + 0.12, setup_offsets[0] - 0.1)
            setup_end = min(clip_duration, max(setup_start + 0.45, clip_duration - 0.05))
            if setup_end - setup_start >= 0.35:
                sub_events.append(
                    _make_sub_event(
                        "next_serve_setup",
                        setup_start,
                        setup_end,
                        key_event="下一分发球前的准备",
                        server_name=next_server_name or current_server_name,
                        winner_name=winner_name,
                        source_evidence="timeline_setup_after_ball_timing",
                    )
                )

    filtered: list[dict[str, Any]] = []
    for sub_event in sorted(sub_events, key=lambda item: (item["start_offset"], item["end_offset"])):
        if filtered and sub_event["start_offset"] < filtered[-1]["end_offset"]:
            sub_event["start_offset"] = round(filtered[-1]["end_offset"], 3)
        if sub_event["end_offset"] - sub_event["start_offset"] < 0.35:
            continue
        filtered.append(sub_event)

    if not filtered:
        return None
    if len(filtered) >= 3:
        debug["multi_event_confidence"] = "high"
    return filtered[:4], debug


def _build_sub_events_from_scene(scene_info: dict, clip_duration: float) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """综合 timeline notes 和 ball timing 推断场景子事件切分。"""
    clip_event_type = str(scene_info.get("clip_event_type") or scene_info.get("event_type") or "").lower()
    modules = scene_info.get("structured_fact") or {}
    fact = scene_info.get("pickleball_broadcast_fact") or {}
    notes = _parse_timeline_notes(scene_info.get("timeline_notes") or "")

    current_server_name = str(modules.get("current_server_name") or fact.get("current_server_name") or "").strip()
    next_server_name = str(modules.get("next_server_name") or fact.get("next_server_name") or "").strip()
    winner_name = str(modules.get("winner_player_name") or fact.get("winner_player_name") or "").strip()
    visible_outcome = str(fact.get("reason_fact") or "unknown").strip().lower()
    outcome_confidence = str(fact.get("reason_confidence") or "low").strip().lower()

    action_offsets = [note["offset"] for note in notes if _note_has_live_action(note["text"])]
    dead_offsets = [note["offset"] for note in notes if _note_has_dead_ball(note["text"])]
    setup_offsets = [note["offset"] for note in notes if _note_has_setup(note["text"])]
    official_offsets = [note["offset"] for note in notes if _note_has_official_call(note["text"])]

    sub_events: list[dict[str, Any]] = []
    debug: dict[str, Any] = {
        "parsed_timeline_notes": notes,
        "action_offsets": action_offsets,
        "dead_offsets": dead_offsets,
        "setup_offsets": setup_offsets,
        "official_offsets": official_offsets,
        "multi_event_confidence": "low",
    }

    timing_result = _build_sub_events_from_ball_timing(
        scene_info,
        clip_duration,
        notes,
        current_server_name,
        next_server_name,
        winner_name,
        visible_outcome,
        outcome_confidence,
    )
    if timing_result is not None:
        sub_events, timing_debug = timing_result
        debug["ball_timing_debug"] = timing_debug
        debug["multi_event_confidence"] = timing_debug.get("multi_event_confidence", debug["multi_event_confidence"])
        return sub_events, debug

    if not _score_family_event_type(clip_event_type) or clip_duration > 20:
        phase = "official_call" if official_offsets else "live_rally"
        key_event = "裁判判分" if phase == "official_call" else "当前回合推进"
        sub_events.append(
            _make_sub_event(
                phase,
                0.0,
                clip_duration,
                key_event=key_event,
                visible_outcome=visible_outcome,
                outcome_confidence=outcome_confidence,
                server_name=current_server_name or next_server_name,
                winner_name=winner_name,
                source_evidence="single_event_default",
            )
        )
        return sub_events, debug

    first_dead = dead_offsets[0] if dead_offsets else None
    first_setup_after_dead = None
    if first_dead is not None:
        for offset in setup_offsets:
            if offset > first_dead + 0.35:
                first_setup_after_dead = offset
                break
    second_live_offset = None
    if first_setup_after_dead is not None:
        for offset in action_offsets:
            if offset > first_setup_after_dead + 0.45:
                second_live_offset = offset
                break

    if action_offsets:
        live_end = first_dead if first_dead is not None else min(max(action_offsets[-1] + 0.9, clip_duration * 0.58), clip_duration * 0.72)
        live_end = max(0.9, min(live_end, clip_duration))
        sub_events.append(
            _make_sub_event(
                "live_rally",
                0.0,
                live_end,
                key_event="前半段比赛过程",
                server_name=current_server_name,
                winner_name=winner_name,
                source_evidence="timeline_live_action",
            )
        )
    elif first_dead is None and clip_duration <= 9.5:
        sub_events.append(
            _make_sub_event(
                "live_rally",
                0.0,
                clip_duration,
                key_event="短回合推进",
                server_name=current_server_name,
                winner_name=winner_name,
                source_evidence="short_score_default",
            )
        )

    if first_dead is not None:
        outcome_end = first_setup_after_dead if first_setup_after_dead is not None else min(clip_duration, max(first_dead + 1.0, clip_duration * 0.78))
        sub_events.append(
            _make_sub_event(
                "official_call" if official_offsets and official_offsets[0] <= first_dead + 0.8 else "point_end",
                first_dead,
                outcome_end,
                key_event="这一分定下来",
                visible_outcome=visible_outcome,
                outcome_confidence=outcome_confidence,
                winner_name=winner_name,
                source_evidence="timeline_dead_ball",
            )
        )

    if first_setup_after_dead is not None or (clip_duration >= 10.0 and next_server_name and (clip_duration - (first_dead or 0.0)) > 1.0):
        setup_start = first_setup_after_dead if first_setup_after_dead is not None else max(first_dead or clip_duration * 0.72, clip_duration * 0.76)
        setup_end = second_live_offset if second_live_offset is not None else min(clip_duration, setup_start + max(1.0, clip_duration * 0.12))
        if setup_end - setup_start >= 0.45:
            sub_events.append(
                _make_sub_event(
                    "next_serve_setup",
                    setup_start,
                    setup_end,
                    key_event="下一分发球准备",
                    server_name=next_server_name,
                    winner_name=winner_name,
                    source_evidence="timeline_setup",
                )
            )

    if second_live_offset is not None and clip_duration - second_live_offset >= 0.55:
        sub_events.append(
            _make_sub_event(
                "live_rally_2",
                second_live_offset,
                clip_duration,
                key_event="后半段重新开打",
                server_name=next_server_name or current_server_name,
                winner_name="",
                source_evidence="timeline_second_live",
            )
        )

    if not sub_events:
        heuristic_mid = clip_duration * 0.62
        sub_events = [
            _make_sub_event(
                "live_rally",
                0.0,
                heuristic_mid,
                key_event="前半段比赛过程",
                server_name=current_server_name,
                winner_name=winner_name,
                source_evidence="heuristic_live",
            ),
            _make_sub_event(
                "point_end",
                heuristic_mid,
                clip_duration,
                key_event="这一分定下来",
                visible_outcome=visible_outcome,
                outcome_confidence=outcome_confidence,
                winner_name=winner_name,
                source_evidence="heuristic_point_end",
            ),
        ]
        debug["multi_event_confidence"] = "medium"

    filtered: list[dict[str, Any]] = []
    for sub_event in sorted(sub_events, key=lambda item: (item["start_offset"], item["end_offset"])):
        if filtered and sub_event["start_offset"] < filtered[-1]["end_offset"]:
            sub_event["start_offset"] = filtered[-1]["end_offset"]
        if sub_event["end_offset"] - sub_event["start_offset"] < 0.35:
            continue
        filtered.append(sub_event)

    if len(filtered) >= 3 and notes:
        debug["multi_event_confidence"] = "high"
    elif len(filtered) >= 2:
        debug["multi_event_confidence"] = "medium"

    return filtered[:4], debug


# ---- 多段解说拼装、桥接文案与音频生成 ----


def _split_sentences(text: str, language: str) -> list[str]:
    """按中英文标点切分句子。"""
    text = (text or "").strip()
    if not text:
        return []
    if language == "zh":
        return [part.strip() for part in re.split(r"(?<=[。！？])", text) if part.strip()]
    return [part.strip() for part in re.split(r"(?<=[.!?])", text) if part.strip()]


def _text_mentions_score(text: str, language: str) -> bool:
    """Decide whether text already contains explicit score information."""
    text = str(text or "")
    if language == "zh":
        return "比分" in text or bool(re.search(r"\d+\s*比\s*\d+", text)) or bool(re.search(r"\d+\s*:\s*\d+", text))
    score_word = r"(?:zero|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|thirteen|fourteen|fifteen|sixteen|seventeen|eighteen|nineteen|twenty(?:-[a-z]+)?|thirty(?:-[a-z]+)?|forty(?:-[a-z]+)?|fifty(?:-[a-z]+)?|sixty(?:-[a-z]+)?|seventy(?:-[a-z]+)?|eighty(?:-[a-z]+)?|ninety(?:-[a-z]+)?|\d+)"
    return (
        "score" in text.lower()
        or bool(re.search(r"\b\d+\s*-\s*\d+\b", text))
        or bool(re.search(r"\b\d+\s*:\s*\d+\b", text))
        or bool(re.search(rf"\b{score_word}\s+to\s+{score_word}\b", text, flags=re.IGNORECASE))
    )
def _segments_mention_score(segments: list[dict[str, Any]], language: str) -> bool:
    """判断一组分段文案里是否已经包含比分信息。"""
    return any(_text_mentions_score(segment.get("text", ""), language) for segment in segments)


def _sentence_has_outcome(sentence: str, scene_info: dict, language: str) -> bool:
    """判断句子是否已经进入结果表达阶段。"""
    winner_name = str((scene_info.get("structured_fact") or {}).get("winner_player_name") or "").strip()
    if language == "zh":
        if _text_mentions_score(sentence, language):
            return True
        if any(term in sentence for term in ("拿下这一分", "把这分收下", "收下这一分", "拿回发球权", "笑到最后")):
            return True
        return bool(winner_name and winner_name in sentence and any(term in sentence for term in ("拿下", "收下", "笑到最后", "发球权")))
    sentence_lower = sentence.lower()
    if _text_mentions_score(sentence, language):
        return True
    if any(term in sentence_lower for term in ("takes the point", "wins the point", "gets the point", "side out", "next serve", "takes it", "makes it", "gets it done", "comes through")):
        return True
    return bool(
        winner_name
        and winner_name.lower() in sentence_lower
        and (
            "point" in sentence_lower
            or "score" in sentence_lower
            or bool(re.search(r"\b\d+\s*[:\-]\s*\d+\b", sentence_lower))
            or "takes it" in sentence_lower
            or "makes it" in sentence_lower
        )
    )


def _extract_action_text(base_text: str, scene_info: dict, language: str) -> str:
    """从整段解说里截取动作过程部分，不包含结果尾句。"""
    sentences = _split_sentences(base_text, language)
    if not sentences:
        return str(base_text or "").strip()
    kept: list[str] = []
    for sentence in sentences:
        if _sentence_has_outcome(sentence, scene_info, language):
            break
        kept.append(sentence)
    if not kept:
        kept = [sentences[0]]
    joiner = "" if language == "zh" else " "
    return joiner.join(kept).strip()


def _format_score_text_zh(score_text: str) -> str:
    """把 `:` 形式的比分转换成更适合中文口播的写法。"""
    return str(score_text or "").replace(":", "比")


def _number_to_words_en(value: int) -> str:
    value = int(value)
    small = {
        0: "zero",
        1: "one",
        2: "two",
        3: "three",
        4: "four",
        5: "five",
        6: "six",
        7: "seven",
        8: "eight",
        9: "nine",
        10: "ten",
        11: "eleven",
        12: "twelve",
        13: "thirteen",
        14: "fourteen",
        15: "fifteen",
        16: "sixteen",
        17: "seventeen",
        18: "eighteen",
        19: "nineteen",
    }
    tens = {
        20: "twenty",
        30: "thirty",
        40: "forty",
        50: "fifty",
        60: "sixty",
        70: "seventy",
        80: "eighty",
        90: "ninety",
    }
    if value in small:
        return small[value]
    if value in tens:
        return tens[value]
    if 20 < value < 100:
        head = (value // 10) * 10
        tail = value % 10
        return f"{tens.get(head, str(head))}-{small.get(tail, str(tail))}"
    return str(value)


def _normalize_score_text_en(score_text: str) -> str:
    text = str(score_text or "").strip()
    if not text:
        return ""
    numbers = re.findall(r"\d+", text)
    if len(numbers) >= 2:
        return f"{_number_to_words_en(int(numbers[0]))} to {_number_to_words_en(int(numbers[1]))}"
    text = re.sub(r"\s+", "", text)
    text = re.sub(r"[:?]+", "-", text)
    text = re.sub(r"-{2,}", "-", text)
    text = text.strip("-")
    text = re.sub(r"(?<=\d)-(?=\d)", " to ", text)
    return text
def _build_bridge_text_candidates(scene_info: dict, language: str, style_id: str, purpose: str = "tail") -> list[str]:
    """Generate setup / tail / second-live bridge lines without leaking result facts."""
    modules = scene_info.get("structured_fact") or {}
    rule_context = scene_info.get("pickleball_rule_context") or {}
    winner_name = _display_name(str(modules.get("winner_player_name") or "").strip())
    next_server_name = _display_name(str(modules.get("next_server_name") or "").strip())
    side_out_flag = bool(modules.get("side_out_flag"))
    phase = str(rule_context.get("phase") or "")

    if language == "zh":
        candidates: list[str] = []
        timing_fact_candidates = [
            _ensure_sentence_ending(item, "zh")
            for item in _derive_rally_fact_fillers(scene_info.get("ball_timing") or {}, "zh")[:3]
            if str(item or "").strip()
        ]
        timing_fillers: list[str] = []
        if purpose == "second_live":
            timing_fillers.extend(TIMING_AWARE_FILLER_BANK_ZH.get("rally_pulse_fillers") or [])
        elif purpose == "tail":
            timing_fillers.extend(TIMING_AWARE_FILLER_BANK_ZH.get("end_pressure_fillers") or [])
            for filler in timing_fact_candidates:
                if filler not in candidates:
                    candidates.append(filler)
        for filler in timing_fillers:
            filler = str(filler or "").strip()
            if filler and filler not in candidates:
                candidates.append(filler)

        if purpose == "setup":
            setup_candidates: list[str] = []
            if next_server_name and not side_out_flag:
                setup_candidates.extend(
                    [
                        f"下一拍轮到{next_server_name}发球。",
                        f"发球权还在{next_server_name}手里。",
                    ]
                )
            if phase == "dead_ball_score":
                setup_candidates.extend(
                    [
                        "裁判这边已经示意完了。",
                        "裁判确认之后，双方立刻回到位上。",
                    ]
                )
            for item in setup_candidates:
                if item not in candidates:
                    candidates.append(item)
            return candidates

        if purpose == "second_live":
            if next_server_name and not side_out_flag:
                return [
                    f"{next_server_name}再把发球开出来，场上又续上了。",
                    "前两拍一接上，双方又重新对上了。",
                ]
            return ["下一段对抗马上又接起来了。"]

        if next_server_name and not side_out_flag:
            candidates.extend(
                [
                    f"下一拍轮到{next_server_name}发球。",
                    f"{next_server_name}已经站到底线准备开球了。",
                ]
            )
        if winner_name:
            candidates.extend(
                [
                    f"漂亮，{winner_name}这一分打得真硬。",
                    f"精彩，{winner_name}这一分的处理更扎实。",
                ]
            )
        if phase == "dead_ball_score":
            candidates.append("裁判确认之后，双方立刻回到位上。")
        return candidates

    candidates_en: list[str] = []
    if purpose == "setup":
        if next_server_name and not side_out_flag:
            candidates_en.extend(
                [
                    f"The next serve belongs to {next_server_name}.",
                    f"{next_server_name} is already set at the baseline for the next serve.",
                ]
            )
        if phase == "dead_ball_score":
            candidates_en.extend(
                [
                    "The official finishes the signal and both players reset.",
                    "The call is confirmed and both players get back into position.",
                ]
            )
        return candidates_en
    if purpose == "second_live":
        if next_server_name and not side_out_flag:
            return [
                f"{next_server_name} puts the next serve in play and the rally starts again.",
                "The next serve is in and the exchange picks right back up.",
            ]
        return ["The next exchange starts quickly."]
    if next_server_name and not side_out_flag:
        candidates_en.append(f"The next serve goes to {next_server_name}.")
    if winner_name:
        candidates_en.extend(
            [
                f"That is a huge lift for {winner_name}.",
                "The intensity of the point really comes through there.",
            ]
        )
    if phase == "dead_ball_score":
        candidates_en.append("The official wraps up the call and the players reset.")
    candidates_en.extend(
        [
            "That sequence really raises the intensity of the clip.",
            "You can feel the energy of the exchange right there.",
        ]
    )
    return candidates_en


def _viable_bridge_text_candidates(scene_info: dict, language: str, style_id: str, purpose: str = "tail") -> list[str]:
    """过滤出时长和内容都更适合实际使用的桥接句。"""
    seen: set[str] = set()
    viable: list[str] = []
    for candidate in _build_bridge_text_candidates(scene_info, language, style_id, purpose=purpose):
        candidate = str(candidate or "").strip()
        if not candidate:
            continue
        compact = re.sub(r"\s+", "", candidate)
        if len(compact) < 5:
            continue
        if _estimate_speech_seconds(candidate, language) < 0.9:
            continue
        if candidate in seen:
            continue
        seen.add(candidate)
        viable.append(candidate)
    return viable


MAX_INTERNAL_SILENCE_SECONDS = 1.0


def _is_safe_bridge_text_zh(text: str) -> bool:
    """Basic safety checks for short Chinese bridge lines."""
    text = str(text or "").strip()
    if not text:
        return False
    if _text_mentions_score(text, "zh"):
        return False
    compact = re.sub(r"\s+", "", text)
    if len(compact) < 4:
        return False
    if re.search(r"(这个时候|然后|接下来|此时此刻)[，。！？]?$", text):
        return False
    return True


def _gap_prompt_style_label(style_id: str, language: str) -> str:
    if language == "zh":
        return {
            "style1": "热烈、有现场感",
            "style2": "克制、流畅",
            "style3": "凝练、画面感强",
        }.get(style_id, "自然、现场感")
    return {
        "style1": "energetic and live",
        "style2": "measured and smooth",
        "style3": "crisp and visual",
    }.get(style_id, "natural and live")


def _gap_prompt_rally_cues(scene_info: dict, language: str) -> str:
    timing = scene_info.get("ball_timing") or {}
    crossing_count = len(list(timing.get("crossing_offsets_sec") or []))
    exchanges = max(crossing_count // 2, 0)
    cues: list[str] = []
    if bool(timing.get("is_dink_rally")):
        cues.append("kitchen exchange" if language == "en" else "厨房线小球")
    if int(timing.get("volley_count") or 0) >= 1:
        cues.append("quick hands" if language == "en" else "快手对抗")
    if int(timing.get("lob_shots") or 0) >= 1:
        cues.append("higher ball in the rally" if language == "en" else "有高球变化")
    if int(timing.get("fast_shots") or 0) >= 2:
        cues.append("pace jumps" if language == "en" else "节奏加快")
    if exchanges >= 2:
        cues.append(f"about {exchanges} exchanges" if language == "en" else f"大约{exchanges}拍来回")
    return ", ".join(cues[:3])


def _parse_ai_bridge_lines(raw: str) -> list[str]:
    lines: list[str] = []
    for piece in re.split(r"[\r\n]+", str(raw or "").strip()):
        piece = re.sub(r"^[\-\*\d\.\)\(、\s]+", "", piece).strip().strip("\"'“”")
        if not piece:
            continue
        lines.append(piece)
    if not lines and raw:
        lines = [str(raw).strip()]
    return lines


def _generate_ai_gap_bridge_candidates(
    gen: VideoCommentaryGenerator,
    scene_info: dict,
    style_id: str,
    language: str,
    left_text: str,
    right_text: str,
    gap_window: float,
    *,
    ultra_short: bool = False,
) -> list[str]:
    """Ask the text LLM for short, non-boilerplate bridge lines for silent gaps."""
    language = str(language or "en").lower()
    cache = scene_info.setdefault("_ai_gap_bridge_cache", {})
    cache_key = f"{language}|{style_id}|{round(gap_window, 2)}|{int(ultra_short)}|{left_text}|{right_text}"
    if cache_key in cache:
        return list(cache.get(cache_key) or [])

    names = [_display_name(name) for name in _known_player_name_candidates(scene_info) if re.search(r"[A-Za-z\u4e00-\u9fff]", str(name or ""))]
    names = [name for name in names if name]
    style_label = _gap_prompt_style_label(style_id, language)
    rally_cues = _gap_prompt_rally_cues(scene_info, language)
    focus_name = _english_focus_player_name(scene_info, segment_type="action")
    max_words = (
        (4 if gap_window <= 1.25 else 5) if ultra_short else (7 if gap_window <= 1.35 else 9)
    ) if language == "en" else (
        (6 if gap_window <= 1.1 else 8) if ultra_short else (12 if gap_window <= 1.2 else 16)
    )

    if language == "zh":
        if ultra_short:
            prompt = (
                "你是匹克球现场解说。现在视频中间有一个很短的静默缝，需要补一句超短感叹句。\n"
                "请写 5 句不同的中文短句，每句单独一行。\n"
                "要求：\n"
                f"- 风格：{style_label}\n"
                "- 每句都必须是完整短句，像现场反应或气口\n"
                "- 不要播报比分\n"
                "- 不要重复前后两句原话\n"
                "- 不要写模板腔，比如“这个时候”“接下来”\n"
                f"- 最多 {max_words} 个字左右，适合 {gap_window:.1f} 秒内播完\n"
                "- 要短、脆、完整，不要半截结构\n"
                f"- 如果提人名，只能用这些真实名字：{', '.join(names) if names else '尽量不提人名'}\n"
                f"- 前一句：{left_text or '无'}\n"
                f"- 后一句：{right_text or '无'}\n"
                f"- 画面线索：{rally_cues or '回合还在顶着'}\n"
                "只输出 5 句，不要解释。"
            )
        else:
            prompt = (
                "你是匹克球现场解说。现在视频中间有一小段静默，需要补一句很短的过桥解说。\n"
                "请写 3 句不同的中文短句，每句单独一行。\n"
                "要求：\n"
                f"- 风格：{style_label}\n"
                "- 每句都必须是完整短句\n"
                "- 不要播报比分\n"
                "- 不要重复前后两句的原话\n"
                "- 不要写模板腔，比如“这个时候”“接下来”\n"
                f"- 最多 {max_words} 个字左右，适合 {gap_window:.1f} 秒内播完\n"
                f"- 如果提人名，只能用这些真实名字：{', '.join(names) if names else '尽量不提人名'}\n"
                f"- 前一句：{left_text or '无'}\n"
                f"- 后一句：{right_text or '无'}\n"
                f"- 画面线索：{rally_cues or '回合继续推进'}\n"
                "只输出 3 句，不要解释。"
            )
    else:
        if ultra_short:
            prompt = (
                "You are writing live pickleball commentary. There is a very short silence seam in the middle of a clip.\n"
                "Write 5 ultra-short English bridge lines, one per line.\n"
                "Requirements:\n"
                f"- style: {style_label}\n"
                "- each line must be a complete sentence, like a sharp reaction beat\n"
                "- no score\n"
                "- do not repeat the surrounding wording\n"
                "- avoid boilerplate like 'here we go' or 'and now'\n"
                "- do not end with open phrases like 'with', 'to', 'at', 'for', 'is', or 'are'\n"
                f"- keep each line under {max_words} words and short enough for about {gap_window:.1f} seconds of speech\n"
                "- prefer vivid, punchy reactions over descriptive clauses\n"
                f"- if you mention a player, use only these real surnames: {', '.join(names) if names else (focus_name or 'avoid naming a player')}\n"
                f"- line before: {left_text or 'none'}\n"
                f"- line after: {right_text or 'none'}\n"
                f"- rally cues: {rally_cues or 'the pressure is still climbing'}\n"
                "Return only the 5 lines."
            )
        else:
            prompt = (
                "You are writing live pickleball commentary. There is a brief silence gap in the middle of a clip.\n"
                "Write 3 different short English bridge lines, one per line.\n"
                "Requirements:\n"
                f"- style: {style_label}\n"
                "- each line must be one complete sentence\n"
                "- make each line self-contained, like a reaction or momentum beat\n"
                "- no score\n"
                "- do not repeat the exact wording of the surrounding lines\n"
                "- avoid boilerplate like 'here we go' or 'and now'\n"
                "- do not end with open phrases like 'with', 'to', 'at', 'for', 'is', or 'are'\n"
                f"- keep each line under {max_words} words and short enough for about {gap_window:.1f} seconds of speech\n"
                f"- if you mention a player, use only these real surnames: {', '.join(names) if names else (focus_name or 'avoid naming a player')}\n"
                f"- line before: {left_text or 'none'}\n"
                f"- line after: {right_text or 'none'}\n"
                f"- rally cues: {rally_cues or 'the rally pressure is still building'}\n"
                "Return only the 3 lines."
            )

    candidates: list[str] = []
    try:
        raw = gen._call_text_llm(prompt, temperature=0.95)
    except Exception:
        raw = ""

    for line in _parse_ai_bridge_lines(raw):
        if language == "zh":
            line = _ensure_sentence_ending(str(line or "").strip(), "zh")
            line = _normalize_generic_actor_terms_zh(line)
            if not _is_safe_bridge_text_zh(line):
                continue
        else:
            line = _ensure_sentence_ending(str(line or "").strip(), "en")
            line = _normalize_generic_actor_terms_en(line, scene_info)
            line = _repair_low_information_english(line)
            if _text_mentions_score(line, "en") or not _is_safe_bridge_text_en(line):
                continue
        if line not in candidates:
            candidates.append(line)

    cache[cache_key] = list(candidates)
    return candidates


def _gap_bridge_candidates(
    gen: VideoCommentaryGenerator,
    scene_info: dict,
    style_id: str,
    language: str,
    left_track: dict[str, Any],
    right_track: dict[str, Any],
    gap_window: float,
) -> list[str]:
    """Prefer AI-written bridge lines, then fall back to rule-based safe candidates."""
    left_text = str(left_track.get("text") or "").strip()
    right_text = str(right_track.get("text") or "").strip()
    candidates: list[str] = []
    for candidate in _generate_ai_gap_bridge_candidates(gen, scene_info, style_id, language, left_text, right_text, gap_window):
        if candidate not in candidates:
            candidates.append(candidate)
    for candidate in _generate_ai_gap_bridge_candidates(
        gen,
        scene_info,
        style_id,
        language,
        left_text,
        right_text,
        gap_window,
        ultra_short=True,
    ):
        if candidate not in candidates:
            candidates.append(candidate)
    for purpose in (["tail"] if str(right_track.get("type") or "") == "outcome" else ["tail", "second_live"]):
        for candidate in _viable_bridge_text_candidates(scene_info, language, style_id, purpose=purpose):
            if candidate not in candidates:
                candidates.append(candidate)
    return candidates


def _maybe_extend_text_to_target_coverage(
    text: str,
    scene_info: dict,
    clip_duration: float,
    language: str,
    style_id: str,
) -> tuple[str, dict[str, Any]]:
    """在不超时的前提下补桥接句，提高语音覆盖率。"""
    text = str(text or "").strip()
    debug: dict[str, Any] = {
        "original_text": text,
        "bridge_added": "",
        "estimated_seconds_before": round(_estimate_speech_seconds(text, language), 3),
    }
    if not text:
        debug["estimated_seconds_after"] = 0.0
        return text, debug
    if scene_info.get("facts_first_mode"):
        debug["estimated_seconds_after"] = round(_estimate_speech_seconds(text, language), 3)
        debug["bridge_added"] = ""
        return text, debug

    current = _estimate_speech_seconds(text, language)
    target_lower = clip_duration * 0.8
    remaining = clip_duration - current
    if current >= target_lower or remaining <= 0.5 or _text_mentions_score(text, language):
        debug["estimated_seconds_after"] = round(current, 3)
        return text, debug

    candidates = _viable_bridge_text_candidates(scene_info, language, style_id, purpose="tail")
    if not candidates:
        debug["estimated_seconds_after"] = round(current, 3)
        return text, debug

    best_text = text
    best_bridges: list[str] = []
    best_score = current
    joiner = "" if language == "zh" else " "
    working_text = text
    working_score = current
    used_candidates: list[str] = []
    for _ in range(3):
        round_best_text = working_text
        round_best_bridge = ""
        round_best_score = working_score
        for candidate in candidates:
            if candidate in used_candidates:
                continue
            candidate_text = (working_text + joiner + candidate).strip()
            estimated = _estimate_speech_seconds(candidate_text, language)
            if estimated > clip_duration + 0.02:
                continue
            if abs(target_lower - estimated) < abs(target_lower - round_best_score):
                round_best_text = candidate_text
                round_best_bridge = candidate
                round_best_score = estimated
        if not round_best_bridge:
            break
        working_text = round_best_text
        working_score = round_best_score
        used_candidates.append(round_best_bridge)
        if abs(target_lower - working_score) < abs(target_lower - best_score):
            best_text = working_text
            best_score = working_score
            best_bridges = list(used_candidates)
        if working_score >= target_lower:
            break

    debug["bridge_added"] = " ".join(best_bridges).strip()
    debug["estimated_seconds_after"] = round(best_score, 3)
    return best_text, debug



def _segment_extension_candidates(
    scene_info: dict,
    language: str,
    style_id: str,
    segment_type: str,
) -> list[str]:
    seen: set[str] = set()
    candidates: list[str] = []
    raw_candidates: list[str] = []
    if segment_type == "action":
        raw_candidates.extend(_facts_first_fill_candidates(scene_info, style_id, language))
        raw_candidates.extend(_viable_bridge_text_candidates(scene_info, language, style_id, purpose="second_live"))
        raw_candidates.extend(_viable_bridge_text_candidates(scene_info, language, style_id, purpose="tail"))
    elif segment_type == "setup":
        raw_candidates.extend(_viable_bridge_text_candidates(scene_info, language, style_id, purpose="setup"))
        raw_candidates.extend(_viable_bridge_text_candidates(scene_info, language, style_id, purpose="tail"))
    else:
        raw_candidates.extend(_viable_bridge_text_candidates(scene_info, language, style_id, purpose="tail"))

    for candidate in raw_candidates:
        candidate = str(candidate or "").strip()
        if not candidate or _text_mentions_score(candidate, language):
            continue
        if language == "en":
            candidate = _normalize_generic_actor_terms_en(candidate, scene_info)
            candidate = _repair_low_information_english(candidate)
            if not candidate or _is_low_information_action_en(candidate):
                continue
        else:
            candidate = _normalize_generic_actor_terms_zh(candidate)
        key = " ".join(candidate.split()).lower()
        if key in seen:
            continue
        seen.add(key)
        candidates.append(candidate)
    return candidates


def _maybe_extend_segment_text_to_target_window(
    text: str,
    scene_info: dict,
    window_seconds: float,
    language: str,
    style_id: str,
    segment_type: str,
) -> tuple[str, dict[str, Any]]:
    text = str(text or "").strip()
    current = _estimate_speech_seconds(text, language) if text else 0.0
    debug: dict[str, Any] = {
        "original_text": text,
        "bridge_added": "",
        "estimated_seconds_before": round(current, 3),
        "estimated_seconds_after": round(current, 3),
    }
    if not text or window_seconds <= 0 or segment_type == "outcome":
        return text, debug

    target_lower = window_seconds * (0.88 if language == "en" and segment_type == "action" else 0.74 if segment_type == "action" else 0.68)
    if current >= target_lower or (window_seconds - current) <= 0.6:
        return text, debug

    candidates = _segment_extension_candidates(scene_info, language, style_id, segment_type)
    if not candidates:
        return text, debug

    joiner = "" if language == "zh" else " "
    final_cap = max(window_seconds - 0.05, 0.15)
    working_text = text
    working_score = current
    added: list[str] = []
    for _ in range(2):
        round_best_text = working_text
        round_best_score = working_score
        round_best_bridge = ""
        for candidate in candidates:
            if candidate in added:
                continue
            if language == "en" and segment_type == "action" and _english_lines_sound_too_close(working_text, candidate):
                continue
            candidate_text = (working_text + joiner + candidate).strip()
            evaluated_text = candidate_text
            soft_cap = window_seconds + (0.75 if language == "en" and segment_type in {"action", "setup", "follow"} else 0.02)
            if language == "en" and segment_type == "action":
                soft_cap = final_cap + 0.02
                evaluated_text = _hard_cap_text_to_available_time(candidate_text, final_cap, language)
                evaluated_text = _repair_low_information_english(evaluated_text)
                if not evaluated_text or evaluated_text == working_text:
                    continue
                if _is_low_information_action_en(evaluated_text):
                    continue
            estimated = _estimate_speech_seconds(evaluated_text, language)
            if estimated > soft_cap:
                continue
            if abs(target_lower - estimated) < abs(target_lower - round_best_score):
                round_best_text = evaluated_text
                round_best_score = estimated
                round_best_bridge = candidate
        if not round_best_bridge:
            break
        working_text = round_best_text
        working_score = round_best_score
        added.append(round_best_bridge)
        if working_score >= target_lower:
            break

    debug["bridge_added"] = " ".join(added).strip()
    debug["estimated_seconds_after"] = round(working_score, 3)
    return working_text, debug


def _audio_track_coverage_stats(segment_tracks: list[dict[str, Any]], clip_duration: float) -> dict[str, float]:
    if clip_duration <= 0 or not segment_tracks:
        return {"voiced_end": 0.0, "voiced_seconds": 0.0, "coverage_ratio": 0.0, "max_gap_seconds": 0.0}
    intervals: list[tuple[float, float]] = []
    for track in segment_tracks:
        start = max(float(track.get("start_offset") or 0.0), 0.0)
        end = min(start + max(float(track.get("audio_seconds") or 0.0), 0.0), clip_duration)
        if end - start >= 0.02:
            intervals.append((start, end))
    if not intervals:
        return {"voiced_end": 0.0, "voiced_seconds": 0.0, "coverage_ratio": 0.0, "max_gap_seconds": round(clip_duration, 3)}
    intervals.sort()
    merged: list[list[float]] = [[intervals[0][0], intervals[0][1]]]
    for start, end in intervals[1:]:
        if start <= merged[-1][1] + 0.02:
            merged[-1][1] = max(merged[-1][1], end)
        else:
            merged.append([start, end])
    voiced_seconds = sum(end - start for start, end in merged)
    voiced_end = max(end for _, end in merged)
    max_gap = merged[0][0]
    for (_, prev_end), (next_start, _) in zip(merged, merged[1:]):
        max_gap = max(max_gap, next_start - prev_end)
    max_gap = max(max_gap, clip_duration - merged[-1][1])
    return {
        "voiced_end": round(voiced_end, 3),
        "voiced_seconds": round(voiced_seconds, 3),
        "coverage_ratio": round(min(voiced_seconds / clip_duration, 1.0), 3),
        "max_gap_seconds": round(max_gap, 3),
    }


def _maybe_extend_score_family_single_text(
    text: str,
    scene_info: dict,
    clip_duration: float,
    language: str,
    style_id: str,
) -> tuple[str, dict[str, Any]]:
    text = str(text or "").strip()
    current = _estimate_speech_seconds(text, language) if text else 0.0
    debug: dict[str, Any] = {
        "original_text": text,
        "action_extension": "",
        "estimated_seconds_before": round(current, 3),
        "estimated_seconds_after": round(current, 3),
    }
    if not text or clip_duration <= 0 or not _score_family_event_type(scene_info.get("clip_event_type")):
        return text, debug
    if not _facts_first_should_include_score(scene_info, clip_duration):
        return text, debug

    outcome_text = _build_minimal_outcome_text(scene_info, language, include_score=True).strip()
    if not outcome_text or not _text_mentions_score(outcome_text, language):
        return text, debug
    if language == "en":
        outcome_text = _repair_low_information_english(outcome_text)

    action_text = _extract_action_text(text, scene_info, language).strip()
    if not action_text:
        action_text = _style_specific_action_fallback_en(scene_info, style_id) if language == "en" else _fallback_action_from_structured_analysis(scene_info, language)
    if language == "en":
        action_text = _repair_low_information_english(action_text)

    action_budget = max(clip_duration - _estimate_speech_seconds(outcome_text, language) - 0.08, 0.8)
    extended_action, action_debug = _maybe_extend_segment_text_to_target_window(
        action_text,
        scene_info,
        action_budget,
        language,
        style_id,
        "action",
    )
    joiner = "" if language == "zh" else " "
    candidate_text = joiner.join(part for part in (extended_action, outcome_text) if part).strip()
    candidate_seconds = _estimate_speech_seconds(candidate_text, language)
    if not candidate_text or candidate_seconds > clip_duration + 0.02:
        return text, debug
    if candidate_seconds <= current + 0.35:
        return text, debug

    debug["action_extension"] = str(action_debug.get("bridge_added") or "")
    debug["estimated_seconds_after"] = round(candidate_seconds, 3)
    return candidate_text, debug









def _repair_truncated_outcome_zh(
    text: str,
    scene_info: dict,
    available_seconds: float,
    style_id: str = "style1",
    include_score: bool = False,
) -> str:
    """结果句被压成残句时，回退到仍然带最小信息的短结果句。"""
    text = _ensure_sentence_ending(str(text or "").strip(), "zh")
    modules = scene_info.get("structured_fact") or {}
    winner_name = _display_name(str(modules.get("winner_player_name") or "").strip())
    next_server_name = _display_name(str(modules.get("next_server_name") or "").strip())
    side_out_flag = bool(modules.get("side_out_flag"))
    markers = ("这一分", "这分", "发球权", "得分", "拿住", "带走", "收下", "拿稳", "拿下")
    if winner_name and winner_name in text and any(marker in text for marker in markers):
        return text

    candidates: list[str] = []
    if side_out_flag and winner_name and next_server_name == winner_name:
        candidates.extend([
            f"{winner_name}拿回发球权。",
            f"{winner_name}把发球权拿回来了。",
        ])
    elif winner_name:
        if style_id == "style1":
            candidates.extend([
                f"{winner_name}拿住这分。",
                f"{winner_name}把这分收下。",
                f"{winner_name}这下拿住了。",
            ])
        else:
            candidates.extend([
                f"{winner_name}拿住这分。",
                f"{winner_name}把这分拿住了。",
            ])
    elif next_server_name and side_out_flag:
        candidates.append(f"发球权回到{next_server_name}。")
    else:
        candidates.append("这一分定下来了。")

    for candidate in candidates:
        compact = _hard_cap_text_to_available_time(candidate, max(available_seconds, 0.15), "zh")
        if winner_name:
            if winner_name in compact and any(marker in compact for marker in markers):
                return compact
        elif compact:
            return compact
    return text


def _join_segments_text(segments: list[dict[str, Any]], language: str) -> str:
    """按语言把多个 segment 文本重新拼成整段解说。"""
    ordered_segments = sorted(
        [segment for segment in segments if str(segment.get("text") or "").strip()],
        key=lambda item: float(item.get("start_offset") or 0.0),
    )
    texts = [str(segment.get("text") or "").strip() for segment in ordered_segments]
    if language == "zh":
        return "".join(texts).strip()
    return " ".join(texts).strip()


def _estimate_segment_voice_end(segments: list[dict[str, Any]], language: str, style_id: str | None = None) -> float:
    """粗估分段解说会播报到片段时间轴的哪个位置。"""
    voice_end = 0.0
    for segment in segments:
        text = str(segment.get("text") or "").strip()
        if not text:
            continue
        start_offset = float(segment.get("start_offset") or 0.0)
        if style_id:
            estimated = _estimate_speech_seconds_styled(text, language, style_id)
        else:
            estimated = _estimate_speech_seconds(text, language)
        voice_end = max(voice_end, start_offset + estimated)
    return round(voice_end, 3)


def _maybe_add_tail_bridge_segment(
    segments: list[dict[str, Any]],
    scene_info: dict,
    clip_duration: float,
    language: str,
    style_id: str,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """在末尾仍有空间时追加一个桥接 segment 来补覆盖。"""
    debug = {"tail_bridge_added": "", "estimated_coverage_before": 0.0, "estimated_coverage_after": 0.0}
    total_estimated = sum(_estimate_speech_seconds(str(segment.get("text") or ""), language) for segment in segments)
    debug["estimated_coverage_before"] = round(total_estimated / clip_duration, 3) if clip_duration > 0 else 0.0
    if scene_info.get("facts_first_mode"):
        debug["estimated_coverage_after"] = debug["estimated_coverage_before"]
        return segments, debug
    if clip_duration <= 0 or total_estimated >= clip_duration * 0.8 or _segments_mention_score(segments, language):
        debug["estimated_coverage_after"] = debug["estimated_coverage_before"]
        return segments, debug

    last_end = max((float(segment.get("end_offset") or 0.0) for segment in segments), default=0.0)
    available = clip_duration - last_end
    if available <= 0.5:
        debug["estimated_coverage_after"] = debug["estimated_coverage_before"]
        return segments, debug

    candidates = _viable_bridge_text_candidates(scene_info, language, style_id, purpose="tail")
    if not candidates:
        debug["estimated_coverage_after"] = debug["estimated_coverage_before"]
        return segments, debug

    seed = f"{scene_info.get('clip_path','')}-{language}-tail"
    candidate = _stable_pick(seed, candidates)
    candidate = _hard_cap_text_to_available_time(candidate, max(available - 0.05, 0.2), language)
    if not candidate:
        debug["estimated_coverage_after"] = debug["estimated_coverage_before"]
        return segments, debug

    start_offset = max(last_end + 0.08, clip_duration - max(_estimate_speech_seconds(candidate, language) + 0.1, 0.8))
    if start_offset >= clip_duration - 0.25:
        debug["estimated_coverage_after"] = debug["estimated_coverage_before"]
        return segments, debug

    segments = list(segments) + [
        {
            "start_offset": round(start_offset, 3),
            "end_offset": round(clip_duration, 3),
            "type": "tail_bridge",
            "text": candidate,
        }
    ]
    total_after = total_estimated + _estimate_speech_seconds(candidate, language)
    debug["tail_bridge_added"] = candidate
    debug["estimated_coverage_after"] = round(total_after / clip_duration, 3) if clip_duration > 0 else 0.0
    return segments, debug


def _generate_audio_with_retry(
    gen: VideoCommentaryGenerator,
    text: str,
    output_path: Path,
    language: str,
    voice_config: dict | None,
    retries: int = 2,
) -> tuple[bool, str]:
    """调用 TTS 生成音频，并在失败时做简单重试。"""
    last_reason = ""
    for attempt in range(retries + 1):
        ok, reason = gen.generate_audio(text, str(output_path), language, voice_config=voice_config)
        if ok:
            return True, reason
        last_reason = reason
        if attempt < retries:
            time.sleep(0.8 * (attempt + 1))
    return False, last_reason


def _ensure_segment_audio_fits(
    gen: VideoCommentaryGenerator,
    text: str,
    output_path: Path,
    language: str,
    voice_config: dict | None,
    window_seconds: float,
) -> tuple[bool, str, float, int]:
    """反复裁剪单段文案，直到生成的音频长度装进目标窗口。"""
    fitted_text = _hard_cap_text_to_available_time(text, max(window_seconds - 0.05, 0.15), language)
    retries = 0
    ok, _ = _generate_audio_with_retry(gen, fitted_text, output_path, language, voice_config, retries=2)
    if not ok:
        return False, fitted_text, 0.0, retries
    audio_seconds = _ffprobe_duration_seconds(output_path)
    while audio_seconds > window_seconds + 0.02 and retries < 4:
        retries += 1
        fitted_text = _hard_cap_text_to_available_time(fitted_text, max(window_seconds - 0.08 * (retries + 1), 0.12), language)
        ok, _ = _generate_audio_with_retry(gen, fitted_text, output_path, language, voice_config, retries=1)
        if not ok:
            return False, fitted_text, 0.0, retries
        audio_seconds = _ffprobe_duration_seconds(output_path)
    return audio_seconds <= window_seconds + 0.02, fitted_text, audio_seconds, retries


def _generate_segment_audio_without_truncation(
    gen: VideoCommentaryGenerator,
    text: str,
    output_path: Path,
    language: str,
    voice_config: dict | None,
    window_seconds: float,
) -> tuple[bool, str, float, int]:
    """Generate audio for a segment as-is; reject it if the full line does not fit."""
    original_text = str(text or "").strip()
    if not original_text or window_seconds <= 0:
        return False, original_text, 0.0, 0
    ok, _ = _generate_audio_with_retry(gen, original_text, output_path, language, voice_config, retries=2)
    if not ok:
        return False, original_text, 0.0, 0
    audio_seconds = _ffprobe_duration_seconds(output_path)
    return audio_seconds <= window_seconds + 0.02, original_text, audio_seconds, 0


def _compose_segmented_audio(segment_tracks: list[dict[str, Any]], output_path: Path, clip_duration: float) -> bool:
    """用 ffmpeg 按时间偏移混合多段音频轨。"""
    if not segment_tracks:
        return False
    cmd = ["ffmpeg", "-y"]
    filter_parts: list[str] = []
    mix_inputs: list[str] = []
    for index, track in enumerate(segment_tracks):
        cmd.extend(["-i", str(track["path"])])
        delay_ms = max(0, int(round(float(track.get("start_offset") or 0.0) * 1000)))
        filter_parts.append(f"[{index}:a]adelay={delay_ms}:all=1,apad[a{index}]")
        mix_inputs.append(f"[a{index}]")
    filter_parts.append(f"{''.join(mix_inputs)}amix=inputs={len(segment_tracks)}:normalize=0,atrim=0:{clip_duration}[mix]")
    cmd.extend(
        [
            "-filter_complex",
            ";".join(filter_parts),
            "-map",
            "[mix]",
            "-c:a",
            "libmp3lame",
            "-b:a",
            "192k",
            str(output_path),
        ]
    )
    proc = subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=120,
    )
    return proc.returncode == 0 and output_path.exists()

# ---- 场景准备、批处理主流程与 CLI 入口 ----


def _prepare_pickleball_scene(
    gen: VideoCommentaryGenerator,
    ev: dict,
    scene_info: dict,
    clip_path: Path,
    clip_duration: float,
    batch_mode: str,
    use_facts_db: bool,
    facts_cache_by_stem: dict[str, dict],
    facts_to_save: list[dict],
    ball_analysis_root: Path | None = None,
    ball_timing_index: dict[int, dict[str, Any]] | None = None,
) -> dict:
    """为 pickleball 片段补齐规则事实、球路时序和子事件上下文。"""
    rule_context = build_pickleball_rule_context(ev)
    clip_event_type = str(ev.get("clip_event_type") or ev.get("event_type") or ev.get("event") or "").lower()
    facts_first_mode = _score_family_event_type(clip_event_type) or bool(scene_info.get("short_score_mode"))
    ball_timing_index = ball_timing_index or {}
    ball_timing, ball_timing_debug, timing_source = _build_ball_timing_for_clip(
        clip_path,
        ev,
        clip_duration,
        ball_timing_index,
        ball_analysis_root,
    )
    if ball_timing:
        scene_info["ball_timing"] = ball_timing
        visible_start = float(ball_timing.get("visible_start_sec") or 0.0)
        visible_end = float(ball_timing.get("visible_end_sec") or clip_duration)
        key_offsets = sorted(
            {
                round(float(item), 3)
                for item in (
                    list(ball_timing.get("hit_offsets_sec") or [])
                    + list(ball_timing.get("bounce_offsets_sec") or [])
                    + list(ball_timing.get("crossing_offsets_sec") or [])
                )
                if item is not None
            }
        )[:4]
        scene_info["timing_hints_debug"] = {
            "visible_window": [round(visible_start, 3), round(visible_end, 3)],
            "hit_count": len(list(ball_timing.get("hit_offsets_sec") or [])),
            "bounce_count": len(list(ball_timing.get("bounce_offsets_sec") or [])),
            "crossing_count": len(list(ball_timing.get("crossing_offsets_sec") or [])),
            "key_offsets": key_offsets,
            "timing_quality": ball_timing.get("timing_quality"),
        }
    if ball_timing_debug:
        scene_info["ball_timing_debug"] = ball_timing_debug
    if timing_source:
        scene_info["timing_source"] = timing_source
    scene_info["realtime_timing_mode"] = bool(
        ball_timing and str(ball_timing.get("timing_quality") or "").lower() in {"medium", "high"}
    )
    timeline_notes = ""
    need_timeline_notes = not facts_first_mode and (
        batch_mode == "accurate" or (
        batch_mode == "balanced" and _score_family_event_type(clip_event_type) and clip_duration <= 20
        )
    )
    if need_timeline_notes:
        try:
            timeline_notes = gen.generate_timeline_notes(str(clip_path), scene_info, duration=clip_duration)
        except Exception as exc:
            print(f"    [warn] timeline notes failed: {exc}")

    clip_stem = clip_path.stem
    broadcast_fact = {}
    scorebook_fact = _derive_scorebook_fact(ev)
    structured_analysis: dict[str, Any] = {}
    cached_facts = dict(facts_cache_by_stem.get(clip_stem) or {})
    if facts_first_mode:
        if cached_facts:
            structured_analysis = dict(cached_facts.get("structured_analysis") or {})
            broadcast_fact = {k: v for k, v in cached_facts.items() if k not in {"clip_path", "clip_stem", "structured_analysis"}}
        if not structured_analysis:
            try:
                structured_analysis = gen.generate_structured_analysis(
                    str(clip_path),
                    {
                        **scene_info,
                        "event_prompt_key": rule_context.get("rule_id"),
                        "event_type": ev.get("event_type") or ev.get("event"),
                        "scorebook_fact_debug": scorebook_fact,
                    },
                    duration=clip_duration,
                )
            except Exception as exc:
                print(f"    [warn] structured analysis failed: {exc}")
                structured_analysis = {}
        if not broadcast_fact:
            broadcast_fact = _build_broadcast_fact_from_structured_analysis(structured_analysis)
    else:
        if use_facts_db and clip_stem in facts_cache_by_stem:
            broadcast_fact = dict(facts_cache_by_stem[clip_stem])
        elif use_facts_db:
            try:
                broadcast_fact = gen.generate_broadcast_facts(
                    str(clip_path),
                    {
                        **scene_info,
                        "event_prompt_key": rule_context.get("rule_id"),
                        "timeline_notes": timeline_notes,
                        "event_type": ev.get("event_type") or ev.get("event"),
                    },
                    duration=clip_duration,
                    reason_judge_policy="auto" if batch_mode != "fast" else "never",
                )
            except Exception as exc:
                print(f"    [warn] broadcast facts failed: {exc}")
                broadcast_fact = {}

    if scorebook_fact:
        broadcast_fact = _merge_scorebook_fact_into_broadcast_fact(broadcast_fact, scorebook_fact)
    if structured_analysis:
        broadcast_fact["structured_analysis"] = structured_analysis

    if use_facts_db:
        facts_item = dict(broadcast_fact)
        facts_item["clip_path"] = str(clip_path)
        facts_item["clip_stem"] = clip_stem
        facts_to_save.append(facts_item)

    refined_rule = refine_pickleball_rule_context_with_broadcast_fact(rule_context, broadcast_fact)
    outcome_guard = build_pickleball_outcome_guard(timeline_notes, refined_rule)
    outcome_guard = merge_pickleball_outcome_guard_with_broadcast_fact(outcome_guard, broadcast_fact)
    modules = build_pickleball_broadcast_modules(
        ev,
        timeline_notes=timeline_notes,
        rule_context=refined_rule,
        outcome_guard=outcome_guard,
        broadcast_fact=broadcast_fact,
    )

    scene_info["event_prompt_key"] = refined_rule.get("rule_id")
    scene_info["timeline_notes"] = timeline_notes
    scene_info["pickleball_rule_context"] = refined_rule
    scene_info["pickleball_outcome_guard"] = outcome_guard
    scene_info["pickleball_broadcast_fact"] = broadcast_fact
    scene_info["structured_fact"] = modules
    scene_info["structured_analysis"] = structured_analysis
    scene_info["structured_analysis_debug"] = structured_analysis
    scene_info["facts_first_mode"] = facts_first_mode
    scene_info["scorebook_fact_debug"] = scorebook_fact
    scene_info["scorebook_state_before"] = ev.get("scorebook_state_before")
    scene_info["scorebook_state_after"] = ev.get("state_after")
    scene_info["clip_event_type"] = ev.get("clip_event_type") or ev.get("event_type") or ev.get("event")
    sub_events, sub_events_debug = _build_sub_events_from_scene(scene_info, clip_duration)
    if facts_first_mode:
        sub_events = _trim_sub_events_for_facts_first(sub_events, clip_duration)
        sub_events_debug = dict(sub_events_debug or {})
        sub_events_debug["facts_first_trimmed"] = True
    scene_info["sub_events"] = sub_events
    scene_info["sub_events_debug"] = sub_events_debug
    return scene_info


def _process_clip_pairs(
    gen: VideoCommentaryGenerator,
    pairs: list[tuple[Path, dict]],
    args,
    sport_cfg,
    style_ids: list[str],
    languages: list[str],
    game_out: Path,
    game_id: str,
) -> list:
    """批量处理 clip/event 对，产出解说 JSON、音频和成品视频。"""
    videos_dir = game_out / "videos"
    videos_dir.mkdir(parents=True, exist_ok=True)
    audio_dir = game_out / "audio"
    audio_dir.mkdir(parents=True, exist_ok=True)

    facts_dir = game_out / "facts"
    facts_dir.mkdir(parents=True, exist_ok=True)
    facts_path = facts_dir / "facts.json"
    facts_debug_path = facts_dir / "facts_debug.json"
    cache_source = Path(args.reuse_facts).resolve() if args.reuse_facts else facts_path
    facts_cache_by_stem = _load_facts_cache(cache_source)
    facts_to_save: list[dict] = []
    facts_debug_to_save: list[dict] = []

    scenes: list[dict] = []
    timings: list[dict] = []
    skipped: list[dict] = []
    use_facts_db = not args.no_facts_db and args.batch_mode != "fast"
    ball_analysis_root = _detect_ball_analysis_root(Path(args.clips_dir).resolve() if getattr(args, "clips_dir", None) else None, getattr(args, "ball_analysis_root", None))
    ball_timing_index: dict[int, dict[str, Any]] = {}
    if ball_analysis_root:
        try:
            ball_timing_index = _load_ball_timing_index(ball_analysis_root)
            print(f"  ball_timing: {ball_analysis_root} ({len(ball_timing_index)} segment(s))")
        except Exception as exc:
            print(f"  [warn] failed to load ball timing index: {exc}")
            ball_analysis_root = None
            ball_timing_index = {}

    for idx, (clip_path, ev) in enumerate(pairs, start=1):
        clip_duration = _ffprobe_duration_seconds(clip_path)
        if clip_duration <= 0:
            event_range = _event_range(ev)
            clip_duration = max(event_range[1] - event_range[0], 8.7)

        if args.max_clip_seconds is not None and clip_duration > args.max_clip_seconds:
            skipped.append({"clip": str(clip_path), "duration": round(clip_duration, 3), "reason": "duration_cap"})
            print(f"\n  [skip] {clip_path.name}: {clip_duration:.1f}s > {args.max_clip_seconds:.1f}s")
            continue

        scene_start = time.perf_counter()
        scene_info = event_to_scene_info(ev, clip_duration, sport=args.sport)
        scene_info["clip_path"] = str(clip_path)
        scene_info["start_time"] = float(ev.get("start_timestamp", 0))
        scene_info["end_time"] = float(ev.get("end_timestamp", clip_duration))
        scene_info["language"] = str(args.lang or "zh").lower()
        scene_info["video_only_commentary"] = not bool((ev.get("raw_desc") or "").strip())
        scene_info["match_confidence"] = ev.get("match_confidence")
        scene_info["match_policy"] = ev.get("match_policy")
        scene_info["scorebook_match_debug"] = ev.get("scorebook_match_debug")
        scene_info["event_type"] = ev.get("event_type") or ev.get("event")
        scene_info["event_index"] = ev.get("event_index")

        print(f"\n  片段 {idx}/{len(pairs)}: {clip_path.name}")

        if args.sport == "pickleball":
            scene_info = _prepare_pickleball_scene(
                gen,
                ev,
                scene_info,
                clip_path,
                clip_duration,
                batch_mode=args.batch_mode,
                use_facts_db=use_facts_db,
                facts_cache_by_stem=facts_cache_by_stem,
                facts_to_save=facts_to_save,
                ball_analysis_root=ball_analysis_root,
                ball_timing_index=ball_timing_index,
            )
            facts_debug_to_save.append(
                {
                    "clip_path": str(clip_path),
                    "clip_stem": clip_path.stem,
                    "clip_duration": round(clip_duration, 3),
                    "clip_event_type": scene_info.get("clip_event_type"),
                    "match_policy": scene_info.get("match_policy"),
                    "match_confidence": scene_info.get("match_confidence"),
                    "scorebook_match_debug": scene_info.get("scorebook_match_debug"),
                    "scorebook_fact_debug": scene_info.get("scorebook_fact_debug"),
                    "pickleball_rule_context": scene_info.get("pickleball_rule_context"),
                    "timeline_notes": scene_info.get("timeline_notes"),
                    "pickleball_outcome_guard": scene_info.get("pickleball_outcome_guard"),
                    "pickleball_broadcast_fact": scene_info.get("pickleball_broadcast_fact"),
                    "structured_analysis": scene_info.get("structured_analysis"),
                    "structured_fact": scene_info.get("structured_fact"),
                    "facts_first_mode": scene_info.get("facts_first_mode"),
                    "timing_source": scene_info.get("timing_source"),
                    "realtime_timing_mode": scene_info.get("realtime_timing_mode"),
                    "ball_timing": scene_info.get("ball_timing"),
                    "ball_timing_debug": scene_info.get("ball_timing_debug"),
                    "timing_hints_debug": scene_info.get("timing_hints_debug"),
                    "sub_events": scene_info.get("sub_events"),
                    "sub_events_debug": scene_info.get("sub_events_debug"),
                }
            )

        if args.facts_only:
            scene_info["commentaries"] = {}
            scene_info["commentary"] = {"zh": "", "en": ""}
            scenes.append(scene_info)
            timings.append(
                {
                    "clip": clip_path.name,
                    "scene_ms": round((time.perf_counter() - scene_start) * 1000, 1),
                    "facts_only": True,
                }
            )
            continue

        if args.sport == "pickleball" and scene_info.get("facts_first_mode"):
            scene_language = str(args.lang or "zh").lower()
            action_payloads = gen.generate_facts_first_action_all_styles(
                scene_info,
                duration=clip_duration,
                sport=args.sport,
                style_ids=style_ids,
                language=scene_language,
            )
            all_commentaries: dict[str, dict[str, Any]] = {}
            commentary_assembly_debug: dict[str, Any] = {}
            for style_id, payload in action_payloads.items():
                payload = dict(payload or {})
                if scene_language.startswith("en"):
                    cleaned_action_en = _repair_low_information_english(
                        _normalize_generic_actor_terms_en(str(payload.get("action_en") or ""), scene_info)
                    )
                    if not cleaned_action_en or _is_low_information_action_en(cleaned_action_en):
                        cleaned_action_en = _style_specific_action_fallback_en(scene_info, style_id)
                    payload["action_en"] = cleaned_action_en
                if scene_language.startswith("en"):
                    zh_text, zh_debug = "", {"skipped": True, "language": scene_language}
                    en_text, en_debug = _assemble_facts_first_commentary(
                        str(payload.get("action_en") or ""),
                        scene_info,
                        style_id,
                        "en",
                        clip_duration,
                    )
                else:
                    zh_text, zh_debug = _assemble_facts_first_commentary(
                        str(payload.get("action_zh") or ""),
                        scene_info,
                        style_id,
                        "zh",
                        clip_duration,
                    )
                    en_text, en_debug = _assemble_facts_first_commentary(
                        str(payload.get("action_en") or ""),
                        scene_info,
                        style_id,
                        "en",
                        clip_duration,
                    )
                all_commentaries[style_id] = {
                    "label": payload.get("label", style_id),
                    "zh": zh_text,
                    "en": en_text,
                }
                commentary_assembly_debug[style_id] = {
                    "action_payload": payload,
                    "zh": zh_debug,
                    "en": en_debug,
                }
            scene_info["facts_first_mode"] = True
            scene_info["facts_first_mode_debug"] = commentary_assembly_debug
            scene_info["coverage_fill_debug"] = commentary_assembly_debug
            scene_info["serve_fact_debug"] = {
                "source": "scorebook",
                "current_server_name": str((scene_info.get("scorebook_fact_debug") or {}).get("current_server_name") or ""),
            }
            scene_info["winner_fact_debug"] = {
                "source": "scorebook",
                "winner_player_name": str((scene_info.get("scorebook_fact_debug") or {}).get("winner_player_name") or ""),
                "score_after_text": str((scene_info.get("scorebook_fact_debug") or {}).get("score_after_text") or ""),
            }
            scene_info["outcome_template_debug"] = {
                "side_out_flag": bool((scene_info.get("structured_fact") or {}).get("side_out_flag")),
                "is_game_point": bool((scene_info.get("structured_fact") or {}).get("is_game_point")),
                "is_match_point": bool((scene_info.get("structured_fact") or {}).get("is_match_point")),
                "is_game_won": bool((scene_info.get("structured_fact") or {}).get("is_game_won")),
                "is_match_won": bool((scene_info.get("structured_fact") or {}).get("is_match_won")),
            }
        else:
            all_commentaries = gen.generate_commentary_all_styles(
                str(clip_path),
                scene_info,
                lineup_info="",
                duration=clip_duration,
                use_clip_prompt=True,
                sport=args.sport,
                style_ids=style_ids,
                language=str(args.lang or "zh").lower(),
            )

        if args.sport == "pickleball" and not scene_info.get("facts_first_mode"):
            all_commentaries = enforce_pickleball_broadcast_modules(all_commentaries, scene_info.get("structured_fact"))

        commentary_segments_by_style: dict[str, dict[str, list[dict[str, Any]]]] = {}
        segment_fit_debug_by_style: dict[str, dict[str, Any]] = {}
        for style_id, payload in all_commentaries.items():
            if not isinstance(payload, dict):
                continue
            sub_events = list(scene_info.get("sub_events") or [])
            style_segments, style_segment_debug = _compose_commentary_segments_for_style(
                style_id,
                payload,
                scene_info,
                sub_events,
                clip_duration,
            )
            finalized_style_segments: dict[str, list[dict[str, Any]]] = {"zh": [], "en": []}
            style_segment_debug = dict(style_segment_debug or {})
            for lang in ("zh", "en"):
                finalized_segments: list[dict[str, Any]] = []
                for segment in list(style_segments.get(lang) or []):
                    start_offset = float(segment.get("start_offset") or 0.0)
                    end_offset = float(segment.get("end_offset") or clip_duration)
                    available_seconds = max(end_offset - start_offset, 0.2)
                    finalized_text = _finalize_identity_safe_text(
                        str(segment.get("text") or ""),
                        lang,
                        scene_info,
                        style_id,
                        clip_duration,
                        segment_type=str(segment.get("type") or "single"),
                        available_seconds=available_seconds,
                    )
                    if not finalized_text:
                        continue
                    finalized_segments.append(
                        {
                            **segment,
                            "start_offset": round(start_offset, 3),
                            "end_offset": round(end_offset, 3),
                            "text": finalized_text,
                        }
                    )

                if not finalized_segments:
                    base_text = _finalize_identity_safe_text(
                        str(payload.get(lang) or ""),
                        lang,
                        scene_info,
                        style_id,
                        clip_duration,
                        segment_type="single",
                        available_seconds=clip_duration,
                    )
                    base_text, single_debug = _maybe_extend_text_to_target_coverage(
                        base_text,
                        scene_info,
                        clip_duration,
                        lang,
                        style_id,
                    )
                    base_text = _finalize_identity_safe_text(
                        base_text,
                        lang,
                        scene_info,
                        style_id,
                        clip_duration,
                        segment_type="single",
                        available_seconds=clip_duration,
                    )
                    if base_text:
                        finalized_segments = [
                            {
                                "start_offset": 0.0,
                                "end_offset": round(clip_duration, 3),
                                "type": "single",
                                "text": base_text,
                            }
                        ]
                        lang_debug = dict(style_segment_debug.get(lang) or {})
                        lang_debug["single_fallback_debug"] = single_debug
                        style_segment_debug[lang] = lang_debug

                payload[lang] = _join_segments_text(finalized_segments, lang)
                finalized_style_segments[lang] = finalized_segments
                lang_debug = dict(style_segment_debug.get(lang) or {})
                lang_debug["estimated_voice_end_seconds"] = _estimate_segment_voice_end(finalized_segments, lang, style_id=style_id)
                lang_debug["estimated_coverage_ratio"] = (
                    round(lang_debug["estimated_voice_end_seconds"] / clip_duration, 3) if clip_duration > 0 else 0.0
                )
                style_segment_debug[lang] = lang_debug

            commentary_segments_by_style[style_id] = finalized_style_segments
            segment_fit_debug_by_style[style_id] = style_segment_debug
            for lang in ("zh", "en"):
                finalized_joined = _join_segments_text(finalized_style_segments.get(lang) or [], lang)
                if finalized_joined:
                    all_commentaries.setdefault(style_id, {})[lang] = finalized_joined

        scene_info["commentaries"] = all_commentaries
        scene_info["commentary_segments"] = commentary_segments_by_style
        scene_info["segment_fit_debug"] = segment_fit_debug_by_style
        if "style1" in all_commentaries:
            scene_info["commentary"] = {
                "zh": all_commentaries["style1"].get("zh", ""),
                "en": all_commentaries["style1"].get("en", ""),
            }
        else:
            first_style = next(iter(all_commentaries.values()), {})
            scene_info["commentary"] = {
                "zh": first_style.get("zh", ""),
                "en": first_style.get("en", ""),
            }

        scene_info["duration_fit_debug"] = {
            "clip_duration": round(clip_duration, 3),
            "style1_zh_est_seconds": round(_estimate_speech_seconds_styled(scene_info["commentary"].get("zh", ""), "zh", "style1"), 3),
            "style1_en_est_seconds": round(_estimate_speech_seconds_styled(scene_info["commentary"].get("en", ""), "en", "style1"), 3),
            "style1_zh_est_voice_end_seconds": (
                segment_fit_debug_by_style.get("style1", {}).get("zh", {}).get("estimated_voice_end_seconds", 0.0)
            ),
            "style1_en_est_voice_end_seconds": (
                segment_fit_debug_by_style.get("style1", {}).get("en", {}).get("estimated_voice_end_seconds", 0.0)
            ),
        }
        scene_info["coverage_ratio_debug"] = {
            "style1_zh_estimated": (
                segment_fit_debug_by_style.get("style1", {}).get("zh", {}).get("estimated_coverage_ratio", 0.0)
            ),
            "style1_en_estimated": (
                segment_fit_debug_by_style.get("style1", {}).get("en", {}).get("estimated_coverage_ratio", 0.0)
            ),
        }
        scenes.append(scene_info)

        for sid, payload in all_commentaries.items():
            label = payload.get("label", sid)
            active_lang = str(args.lang or "zh").lower()
            if active_lang.startswith("en"):
                preview_text = str(payload.get("en") or "")
                preview_lang = "en"
            elif active_lang.startswith("zh"):
                preview_text = str(payload.get("zh") or "")
                preview_lang = "zh"
            else:
                preview_text = str(payload.get("zh") or payload.get("en") or "")
                preview_lang = "zh" if payload.get("zh") else "en"
            print(f"    [{label}] {preview_lang}: {preview_text[:60]}...")

        if not args.no_mux:
            for style_id in style_ids:
                style_meta = COMMENTARY_STYLES.get(style_id, {})
                style_label = style_meta.get("label", style_id)
                style_commentary = scene_info["commentaries"].get(style_id, {})
                style_segments = scene_info.get("commentary_segments", {}).get(style_id, {})
                for lang in languages:
                    text = str(style_commentary.get(lang) or "").strip()
                    if len(text) < 5:
                        continue
                    voice_cfg = style_meta.get(f"voice_{lang}")
                    can_audio, reason = gen.can_generate_audio(lang, voice_cfg)
                    if not can_audio:
                        print(f"    [warn] [{style_label}/{lang}] skip audio: {reason}")
                        continue
                    style_audio_dir = audio_dir / style_id / lang
                    style_audio_dir.mkdir(parents=True, exist_ok=True)
                    audio_path = style_audio_dir / f"{clip_path.stem}.mp3"
                    segments = [dict(item) for item in list(style_segments.get(lang) or []) if str(item.get("text") or "").strip()]
                    audio_debug = {"mode": "single"}
                    coverage_ratio = 0.0
                    real_audio_seconds = 0.0

                    if len(segments) > 1:
                        segment_dir = style_audio_dir / "_segments" / clip_path.stem
                        segment_dir.mkdir(parents=True, exist_ok=True)
                        segment_tracks: list[dict[str, Any]] = []
                        segment_audio_debug: list[dict[str, Any]] = []
                        segmented_ok = True

                        for seg_index, segment in enumerate(segments, start=1):
                            start_offset = float(segment.get("start_offset") or 0.0)
                            end_offset = float(segment.get("end_offset") or clip_duration)
                            window_seconds = max(end_offset - start_offset, 0.2)
                            segment_audio_path = segment_dir / f"{seg_index:02d}_{segment.get('type','segment')}.mp3"
                            segment_text_input = str(segment.get("text") or "")
                            ok = False
                            fitted_text = segment_text_input
                            seg_audio_seconds = 0.0
                            retry_count = 0
                            if (
                                lang == "en"
                                and str(segment.get("type") or "") == "outcome"
                                and _text_mentions_score(segment_text_input, "en")
                            ):
                                score_fit_candidates = _build_score_fit_candidates_en(scene_info, style_id=style_id)
                                tried_candidates: list[str] = []
                                for score_candidate in ([segment_text_input] + score_fit_candidates):
                                    score_candidate = str(score_candidate or "").strip()
                                    if not score_candidate or score_candidate in tried_candidates:
                                        continue
                                    tried_candidates.append(score_candidate)
                                    ok, fitted_text, seg_audio_seconds, retry_count = _ensure_segment_audio_fits(
                                        gen,
                                        score_candidate,
                                        segment_audio_path,
                                        lang,
                                        voice_cfg,
                                        window_seconds,
                                    )
                                    if ok and _text_mentions_score(fitted_text, "en"):
                                        break
                                else:
                                    ok = False
                            else:
                                ok, fitted_text, seg_audio_seconds, retry_count = _ensure_segment_audio_fits(
                                    gen,
                                    segment_text_input,
                                    segment_audio_path,
                                    lang,
                                    voice_cfg,
                                    window_seconds,
                                )
                            if not ok:
                                segmented_ok = False
                                break
                            segment["text"] = fitted_text
                            segment_tracks.append(
                                {
                                    "path": segment_audio_path,
                                    "start_offset": start_offset,
                                    "audio_seconds": seg_audio_seconds,
                                    "window_seconds": window_seconds,
                                    "type": segment.get("type"),
                                    "text": fitted_text,
                                }
                            )
                            segment_audio_debug.append(
                                {
                                    "type": segment.get("type"),
                                    "start_offset": round(start_offset, 3),
                                    "window_seconds": round(window_seconds, 3),
                                    "audio_seconds": round(seg_audio_seconds, 3),
                                    "retry_count": retry_count,
                                }
                            )

                        if segmented_ok and segment_tracks:
                            total_gap_bridges = 0
                            while len(segment_tracks) >= 2 and total_gap_bridges < 4:
                                ordered_tracks = sorted(segment_tracks, key=lambda item: float(item.get("start_offset") or 0.0))
                                gap_bridge_added = False
                                for left_track, right_track in zip(ordered_tracks, ordered_tracks[1:]):
                                    left_end = float(left_track.get("start_offset") or 0.0) + float(left_track.get("audio_seconds") or 0.0)
                                    right_start = float(right_track.get("start_offset") or 0.0)
                                    gap_window = right_start - left_end
                                    if gap_window <= MAX_INTERNAL_SILENCE_SECONDS + 0.02:
                                        continue

                                    bridge_candidates = _gap_bridge_candidates(
                                        gen,
                                        scene_info,
                                        style_id,
                                        lang,
                                        left_track,
                                        right_track,
                                        gap_window,
                                    )
                                    bridge_window = max(min(gap_window - 0.08, 1.9 if lang == "en" else 1.5), 0.35)
                                    for bridge_candidate in bridge_candidates[:6]:
                                        bridge_text = str(bridge_candidate or "").strip()
                                        if not bridge_text:
                                            continue
                                        if lang == "en":
                                            bridge_text = _ensure_sentence_ending(
                                                _repair_low_information_english(
                                                    _normalize_generic_actor_terms_en(bridge_text, scene_info)
                                                ),
                                                lang,
                                            )
                                            bridge_text = _repair_low_information_english(bridge_text)
                                            if not _is_safe_bridge_text_en(bridge_text):
                                                continue
                                        else:
                                            bridge_text = _ensure_sentence_ending(
                                                _normalize_generic_actor_terms_zh(bridge_text),
                                                lang,
                                            )
                                            if not _is_safe_bridge_text_zh(bridge_text):
                                                continue
                                        if _estimate_speech_seconds(bridge_text, lang) > bridge_window + 0.05:
                                            continue
                                        if not bridge_text:
                                            continue

                                        bridge_audio_path = segment_dir / f"{len(segment_tracks)+1:02d}_gap_bridge.mp3"
                                        ok, fitted_bridge, bridge_audio_seconds, retry_count = _generate_segment_audio_without_truncation(
                                            gen,
                                            bridge_text,
                                            bridge_audio_path,
                                            lang,
                                            voice_cfg,
                                            max(gap_window - 0.06, 0.18),
                                        )
                                        if not ok:
                                            continue
                                        if lang == "en":
                                            fitted_bridge = _ensure_sentence_ending(
                                                _repair_low_information_english(fitted_bridge),
                                                lang,
                                            )
                                            if not _is_safe_bridge_text_en(fitted_bridge):
                                                continue
                                        else:
                                            fitted_bridge = _ensure_sentence_ending(fitted_bridge, lang)
                                            if not _is_safe_bridge_text_zh(fitted_bridge):
                                                continue

                                        bridge_start_min = max(left_end + 0.03, 0.0)
                                        bridge_start_max = right_start - bridge_audio_seconds - 0.03
                                        if bridge_start_max < bridge_start_min:
                                            continue
                                        bridge_start = max(
                                            bridge_start_min,
                                            min((bridge_start_min + bridge_start_max) / 2.0, bridge_start_max),
                                        )
                                        bridge_end = min(bridge_start + bridge_audio_seconds, clip_duration)

                                        segment_tracks.append(
                                            {
                                                "path": bridge_audio_path,
                                                "start_offset": bridge_start,
                                                "audio_seconds": bridge_audio_seconds,
                                                "window_seconds": gap_window,
                                                "type": "gap_bridge",
                                                "text": fitted_bridge,
                                            }
                                        )
                                        segment_audio_debug.append(
                                            {
                                                "type": "gap_bridge",
                                                "start_offset": round(bridge_start, 3),
                                                "window_seconds": round(gap_window, 3),
                                                "audio_seconds": round(bridge_audio_seconds, 3),
                                                "retry_count": retry_count,
                                            }
                                        )
                                        segments.append(
                                            {
                                                "start_offset": round(bridge_start, 3),
                                                "end_offset": round(bridge_end, 3),
                                                "type": "gap_bridge",
                                                "text": fitted_bridge,
                                            }
                                        )
                                        segments.sort(key=lambda item: float(item.get("start_offset") or 0.0))
                                        scene_info["commentaries"][style_id][lang] = _join_segments_text(segments, lang)
                                        if style_id == "style1":
                                            scene_info["commentary"][lang] = scene_info["commentaries"][style_id][lang]
                                        gap_bridge_added = True
                                        total_gap_bridges += 1
                                        break
                                    if gap_bridge_added:
                                        break
                                if not gap_bridge_added:
                                    break

                            coverage_stats = _audio_track_coverage_stats(segment_tracks, clip_duration)
                            voiced_end = float(coverage_stats.get("voiced_end") or 0.0)
                            coverage_ratio = float(coverage_stats.get("coverage_ratio") or 0.0)
                            if clip_duration > 0 and coverage_ratio < 0.8 and not _segments_mention_score(segments, lang):
                                tail_candidates = _viable_bridge_text_candidates(scene_info, lang, style_id, purpose="tail")
                                for tail_candidate in tail_candidates[:3]:
                                    tail_window = max(clip_duration - voiced_end - 0.05, 0.0)
                                    if tail_window <= 0.5 or coverage_ratio >= 0.8:
                                        break
                                    tail_text = _finalize_identity_safe_text(
                                        tail_candidate,
                                        lang,
                                        scene_info,
                                        style_id,
                                        clip_duration,
                                        segment_type="tail_bridge",
                                        available_seconds=tail_window,
                                    )
                                    tail_text = _hard_cap_text_to_available_time(tail_text, tail_window, lang)
                                    if not tail_text:
                                        continue
                                    tail_audio_path = segment_dir / f"{len(segment_tracks)+1:02d}_tail_bridge.mp3"
                                    ok, fitted_tail, tail_audio_seconds, retry_count = _ensure_segment_audio_fits(
                                        gen,
                                        tail_text,
                                        tail_audio_path,
                                        lang,
                                        voice_cfg,
                                        tail_window,
                                    )
                                    if not ok:
                                        continue
                                    tail_start = max(voiced_end + 0.06, clip_duration - tail_audio_seconds - 0.02)
                                    tail_start = max(0.0, min(tail_start, clip_duration - tail_audio_seconds))
                                    segment_tracks.append(
                                        {
                                            "path": tail_audio_path,
                                            "start_offset": tail_start,
                                            "audio_seconds": tail_audio_seconds,
                                            "window_seconds": tail_window,
                                            "type": "tail_bridge",
                                            "text": fitted_tail,
                                        }
                                    )
                                    segment_audio_debug.append(
                                        {
                                            "type": "tail_bridge",
                                            "start_offset": round(tail_start, 3),
                                            "window_seconds": round(tail_window, 3),
                                            "audio_seconds": round(tail_audio_seconds, 3),
                                            "retry_count": retry_count,
                                        }
                                    )
                                    segments.append(
                                        {
                                            "start_offset": round(tail_start, 3),
                                            "end_offset": round(clip_duration, 3),
                                            "type": "tail_bridge",
                                            "text": fitted_tail,
                                        }
                                    )
                                    scene_info["commentaries"][style_id][lang] = _join_segments_text(segments, lang)
                                    if style_id == "style1":
                                        scene_info["commentary"][lang] = scene_info["commentaries"][style_id][lang]
                                    coverage_stats = _audio_track_coverage_stats(segment_tracks, clip_duration)
                                    voiced_end = float(coverage_stats.get("voiced_end") or 0.0)
                                    coverage_ratio = float(coverage_stats.get("coverage_ratio") or 0.0)

                            composed_ok = _compose_segmented_audio(segment_tracks, audio_path, clip_duration)
                            if composed_ok:
                                real_audio_seconds = max(
                                    (
                                        float(track.get("start_offset") or 0.0)
                                        + float(track.get("audio_seconds") or 0.0)
                                    )
                                    for track in segment_tracks
                                )
                                scene_info.setdefault("commentary_segments", {}).setdefault(style_id, {})[lang] = segments
                                scene_info["commentaries"][style_id][lang] = _join_segments_text(segments, lang)
                                if style_id == "style1":
                                    scene_info["commentary"][lang] = scene_info["commentaries"][style_id][lang]
                                scene_info.setdefault("segment_fit_debug", {}).setdefault(style_id, {}).setdefault(lang, {})[
                                    "audio_segments"
                                ] = segment_audio_debug
                                audio_debug = {
                                    "mode": "segmented",
                                    "audio_seconds": round(real_audio_seconds, 3),
                                    "clip_seconds": round(clip_duration, 3),
                                    "coverage_ratio": coverage_ratio,
                                    "max_gap_seconds": float(coverage_stats.get("max_gap_seconds") or 0.0),
                                    "segment_count": len(segment_tracks),
                                    "retry_count": sum(int(item.get("retry_count") or 0) for item in segment_audio_debug),
                                }
                            else:
                                segmented_ok = False

                        if segmented_ok and segment_tracks and real_audio_seconds > 0:
                            scene_info.setdefault("audio_fit_debug", {})[f"{style_id}_{lang}"] = audio_debug
                            scene_info.setdefault("coverage_ratio_debug", {})[f"{style_id}_{lang}_actual"] = coverage_ratio
                            out_video = videos_dir / f"{clip_path.stem}_{style_id}_{lang}.mp4"
                            gen.mux_audio_to_video(str(clip_path), str(audio_path), str(out_video))
                            print(f"    [ok] [{style_label}][{lang}] -> {out_video.name}")
                            continue

                    actual_text = _finalize_identity_safe_text(
                        text,
                        lang,
                        scene_info,
                        style_id,
                        clip_duration,
                        segment_type="single",
                        available_seconds=clip_duration,
                    )
                    actual_text, extend_debug = _maybe_extend_text_to_target_coverage(
                        actual_text,
                        scene_info,
                        clip_duration,
                        lang,
                        style_id,
                    )
                    actual_text = _finalize_identity_safe_text(
                        actual_text,
                        lang,
                        scene_info,
                        style_id,
                        clip_duration,
                        segment_type="single",
                        available_seconds=clip_duration,
                    )
                    scene_info["commentaries"][style_id][lang] = actual_text
                    if style_id == "style1":
                        scene_info["commentary"][lang] = actual_text

                    ok, _ = _generate_audio_with_retry(gen, actual_text, audio_path, lang, voice_cfg, retries=2)
                    if not ok:
                        continue

                    real_audio_seconds = _ffprobe_duration_seconds(audio_path)
                    retry_count = 0
                    while real_audio_seconds > clip_duration + 0.02 and retry_count < 2:
                        retry_count += 1
                        actual_text = _hard_cap_text_to_available_time(
                            actual_text,
                            max(clip_duration - 0.08 * retry_count, 0.1),
                            lang,
                        )
                        ok, _ = _generate_audio_with_retry(gen, actual_text, audio_path, lang, voice_cfg, retries=1)
                        if not ok:
                            break
                        real_audio_seconds = _ffprobe_duration_seconds(audio_path)

                    if (
                        real_audio_seconds > clip_duration + 0.02
                        and lang == "zh"
                        and style_id == "style3"
                        and _score_family_event_type(scene_info.get("clip_event_type"))
                    ):
                        compact_action = _hard_cap_text_to_available_time(
                            _extract_action_text(actual_text, scene_info, "zh"),
                            max(clip_duration * 0.34, 0.8),
                            "zh",
                        )
                        compact_outcome = _hard_cap_text_to_available_time(
                            _build_minimal_outcome_text(scene_info, "zh", include_score=False),
                            max(clip_duration * 0.20, 0.9),
                            "zh",
                        )
                        forced_compact = (compact_action + compact_outcome).strip() or compact_outcome
                        forced_compact = _finalize_identity_safe_text(
                            forced_compact,
                            "zh",
                            scene_info,
                            style_id,
                            clip_duration,
                            segment_type="single",
                            available_seconds=max(clip_duration * 0.62, 1.2),
                        )
                        ok, _ = _generate_audio_with_retry(gen, forced_compact, audio_path, lang, voice_cfg, retries=1)
                        if ok:
                            actual_text = forced_compact
                            real_audio_seconds = _ffprobe_duration_seconds(audio_path)
                            scene_info["commentaries"][style_id][lang] = actual_text
                            if style_id == "style1":
                                scene_info["commentary"][lang] = actual_text

                    if clip_duration > 0 and real_audio_seconds < clip_duration * 0.8:
                        if _score_family_event_type(scene_info.get("clip_event_type")) and _facts_first_should_include_score(scene_info, clip_duration):
                            extended_text, second_extend_debug = _maybe_extend_score_family_single_text(
                                actual_text,
                                scene_info,
                                clip_duration,
                                lang,
                                style_id,
                            )
                        else:
                            extended_text, second_extend_debug = _maybe_extend_text_to_target_coverage(
                                actual_text,
                                scene_info,
                                clip_duration,
                                lang,
                                style_id,
                            )
                        if extended_text and extended_text != actual_text:
                            extended_budget = clip_duration
                            if lang == "en" and _score_family_event_type(scene_info.get("clip_event_type")):
                                extended_budget = clip_duration + 0.6
                            extended_text = _finalize_identity_safe_text(
                                extended_text,
                                lang,
                                scene_info,
                                style_id,
                                clip_duration,
                                segment_type="single",
                                available_seconds=extended_budget,
                            )
                            ok, _ = _generate_audio_with_retry(gen, extended_text, audio_path, lang, voice_cfg, retries=1)
                            if ok:
                                actual_text = extended_text
                                real_audio_seconds = _ffprobe_duration_seconds(audio_path)
                                extend_debug["second_pass"] = second_extend_debug
                                scene_info["commentaries"][style_id][lang] = actual_text
                                if style_id == "style1":
                                    scene_info["commentary"][lang] = actual_text

                    coverage_ratio = round(real_audio_seconds / clip_duration, 3) if clip_duration > 0 else 0.0
                    scene_info.setdefault("audio_fit_debug", {})[f"{style_id}_{lang}"] = {
                        "mode": "single",
                        "audio_seconds": round(real_audio_seconds, 3),
                        "clip_seconds": round(clip_duration, 3),
                        "coverage_ratio": coverage_ratio,
                        "retry_count": retry_count,
                        "extend_debug": extend_debug,
                    }
                    scene_info.setdefault("coverage_ratio_debug", {})[f"{style_id}_{lang}_actual"] = coverage_ratio

                    if real_audio_seconds > clip_duration + 0.02:
                        print(f"    [warn] [{style_label}/{lang}] audio still too long, skip mux")
                        continue

                    out_video = videos_dir / f"{clip_path.stem}_{style_id}_{lang}.mp4"
                    gen.mux_audio_to_video(str(clip_path), str(audio_path), str(out_video))
                    print(f"    [ok] [{style_label}][{lang}] -> {out_video.name}")

        timings.append(
            {
                "clip": clip_path.name,
                "scene_ms": round((time.perf_counter() - scene_start) * 1000, 1),
            }
        )

    json_path = game_out / f"{game_id}_commentary.json"
    if args.update_json and json_path.exists():
        try:
            existing = json.loads(json_path.read_text(encoding="utf-8"))
            scenes_to_write = _merge_commentary_json(existing if isinstance(existing, list) else [], scenes)
        except Exception as exc:
            print(f"  [warn] failed to merge existing commentary json: {exc}")
            scenes_to_write = scenes
    else:
        scenes_to_write = scenes

    english_action_repeat_debug = _english_action_repetition_debug(scenes_to_write)
    json_path.write_text(json.dumps(scenes_to_write, ensure_ascii=False, indent=2), encoding="utf-8")
    (game_out / "timings.json").write_text(json.dumps(timings, ensure_ascii=False, indent=2), encoding="utf-8")
    (game_out / "english_action_repetition_debug.json").write_text(
        json.dumps(english_action_repeat_debug, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    if skipped:
        (game_out / "skipped_clips_debug.json").write_text(json.dumps(skipped, ensure_ascii=False, indent=2), encoding="utf-8")
    if facts_to_save:
        _save_facts_cache(facts_path, facts_to_save)
    if facts_debug_to_save:
        facts_debug_path.write_text(json.dumps(facts_debug_to_save, ensure_ascii=False, indent=2), encoding="utf-8")

    print(f"\n  [ok] {game_id}: commentary json saved to {_console_safe_text(json_path)}")
    if args.no_mux:
        print("  [info] --no-mux enabled: skipped audio/video generation")
    return scenes_to_write

def main():
    """命令行入口：解析参数并选择片段来源与处理模式。"""
    import argparse

    def _rerun_tts_from_commentary_json(
        gen: "VideoCommentaryGenerator",
        scenes: list[dict[str, Any]],
        style_ids: list[str],
        languages: list[str],
        game_out: Path,
        only_missing: bool = True,
        do_mux: bool = False,
    ) -> None:
        """Re-generate audio (and optionally mux) from an existing commentary json."""
        videos_dir = game_out / "videos"
        videos_dir.mkdir(parents=True, exist_ok=True)
        audio_dir = game_out / "audio"
        audio_dir.mkdir(parents=True, exist_ok=True)

        for idx, scene_info in enumerate(scenes, start=1):
            clip_path_raw = scene_info.get("clip_path") or ""
            clip_path = Path(str(clip_path_raw))
            if not clip_path.exists():
                print(f"  [warn] rerun-tts: missing clip_path for scene {idx}: {_console_safe_text(clip_path_raw)}")
                continue
            clip_duration = max(float(scene_info.get("end_time", 0) or 0) - float(scene_info.get("start_time", 0) or 0), 0.0)

            for style_id in style_ids:
                style_meta = COMMENTARY_STYLES.get(style_id, {})
                style_label = style_meta.get("label", style_id)
                style_commentary = dict((scene_info.get("commentaries") or {}).get(style_id) or {})
                style_segments = dict((scene_info.get("commentary_segments") or {}).get(style_id) or {})
                if not style_commentary:
                    continue

                for lang in languages:
                    text = str(style_commentary.get(lang) or "").strip()
                    if len(text) < 5:
                        continue
                    voice_cfg = style_meta.get(f"voice_{lang}")
                    can_audio, reason = gen.can_generate_audio(lang, voice_cfg)
                    if not can_audio:
                        print(f"  [warn] rerun-tts: [{style_label}/{lang}] skip audio: {reason}")
                        continue

                    style_audio_dir = audio_dir / style_id / lang
                    style_audio_dir.mkdir(parents=True, exist_ok=True)
                    audio_path = style_audio_dir / f"{clip_path.stem}.mp3"

                    if only_missing and audio_path.exists() and audio_path.stat().st_size > 1024:
                        continue

                    # Reuse the same segmented-audio logic when segments exist.
                    segments = [dict(item) for item in list(style_segments.get(lang) or []) if str(item.get("text") or "").strip()]
                    if len(segments) > 1:
                        segment_dir = style_audio_dir / "_segments" / clip_path.stem
                        segment_dir.mkdir(parents=True, exist_ok=True)
                        segment_tracks: list[dict[str, Any]] = []
                        segmented_ok = True

                        for seg_index, segment in enumerate(segments, start=1):
                            start_offset = float(segment.get("start_offset") or 0.0)
                            end_offset = float(segment.get("end_offset") or clip_duration)
                            window_seconds = max(end_offset - start_offset, 0.2)
                            segment_audio_path = segment_dir / f"{seg_index:02d}_{segment.get('type','segment')}.mp3"
                            segment_text_input = str(segment.get("text") or "")

                            ok, fitted_text, seg_audio_seconds, _retry_count = _ensure_segment_audio_fits(
                                gen,
                                segment_text_input,
                                segment_audio_path,
                                lang,
                                voice_cfg,
                                window_seconds,
                            )
                            if not ok:
                                segmented_ok = False
                                break
                            segment["text"] = fitted_text
                            segment_tracks.append(
                                {
                                    "path": segment_audio_path,
                                    "start_offset": start_offset,
                                    "audio_seconds": seg_audio_seconds,
                                    "window_seconds": window_seconds,
                                    "type": segment.get("type"),
                                    "text": fitted_text,
                                }
                            )

                        if segmented_ok and segment_tracks:
                            composed_ok = _compose_segmented_audio(segment_tracks, audio_path, clip_duration)
                            if not composed_ok:
                                print(f"  [warn] rerun-tts: [{style_label}/{lang}] failed composing segmented audio")
                                continue
                        else:
                            print(f"  [warn] rerun-tts: [{style_label}/{lang}] segmented tts failed")
                            continue
                    else:
                        ok, _reason = _generate_audio_with_retry(gen, text, audio_path, lang, voice_cfg, retries=2)
                        if not ok:
                            print(f"  [warn] rerun-tts: [{style_label}/{lang}] tts failed for {_console_safe_text(clip_path.name)}")
                            continue

                    print(f"  [ok] rerun-tts: [{style_label}][{lang}] -> {audio_path.relative_to(game_out)}")

                    if do_mux:
                        out_video = videos_dir / f"{clip_path.stem}_{style_id}_{lang}.mp4"
                        gen.mux_audio_to_video(str(clip_path), str(audio_path), str(out_video))
                        print(f"  [ok] rerun-mux: [{style_label}][{lang}] -> {out_video.name}")

    parser = argparse.ArgumentParser(
        prog="run_pickleball_clips.py",
        description="Generate commentary for pre-cut clips, clips+events, or source-video segments.",
        formatter_class=argparse.ArgumentDefaultsHelpFormatter,
    )
    parser.add_argument("--easl-dir", default=str(_CORE_PACKAGE_DIR / "clips"))
    parser.add_argument("--log-dir", default=str(_CORE_PACKAGE_DIR / "timeline"))
    parser.add_argument("--log", default=None)
    parser.add_argument("--clips-only", action="store_true", help="Process an existing clips directory directly.")
    parser.add_argument("--clips-dir", default=_default_clips_dir(), help="Directory containing clip video files.")
    parser.add_argument("--events-file", default=None, help="Optional events / scorebook file to pair with --clips-dir clips.")
    parser.add_argument("--require-clip-prefix", action="store_true", help="Only use files starting with clip_.")
    parser.add_argument("--source-video", default=None)
    parser.add_argument("--segments-json", default=None)
    parser.add_argument("--slice-output-dir", default=None)
    parser.add_argument("--job-id", default=None)
    parser.add_argument("--sport", default="pickleball")
    parser.add_argument("--lang", default="en", choices=["zh", "en", "both"])
    parser.add_argument("--output", default="output")
    parser.add_argument("--event-type", nargs="+", default=None)
    parser.add_argument("--exclude-event-type", nargs="+", default=None)
    parser.add_argument("--clip-idx", nargs="+", type=int, default=None)
    parser.add_argument("--clip-range", nargs=2, type=int, default=None)
    parser.add_argument("--update-json", action="store_true")
    parser.add_argument("--no-mux", action="store_true", help="Only output commentary JSON.")
    parser.add_argument("--styles", nargs="+", default=None)
    parser.add_argument("--batch-mode", choices=["balanced", "fast", "accurate"], default="balanced")
    parser.add_argument("--facts-only", action="store_true", help="Only generate facts / scene json, skip commentary and mux.")
    parser.add_argument("--reuse-facts", default=None, help="Reuse a facts.json file instead of regenerating broadcast facts.")
    parser.add_argument("--no-facts-db", action="store_true", help="Disable the structured facts pass.")
    parser.add_argument("--max-clip-seconds", type=float, default=None, help="Skip clips longer than this duration.")
    parser.add_argument("--min-clip-seconds", type=float, default=None, help="Skip clips shorter than this duration.")
    parser.add_argument("--ball-analysis-root", default=None, help="Optional root containing ball-analysis timing data.")
    parser.add_argument("--rerun-tts", action="store_true", help="Re-generate TTS audio from an existing commentary json (no LLM).")
    parser.add_argument("--rerun-tts-json", default=None, help="Path to an existing *_commentary.json. Defaults to output/<job_id>/<job_id>_commentary.json")
    parser.add_argument("--rerun-tts-only-missing", action="store_true", help="Only generate audio when the target mp3 is missing/small.")
    parser.add_argument("--rerun-mux", action="store_true", help="When used with --rerun-tts, mux regenerated audio into mp4 again.")
    args = parser.parse_args()

    use_source = bool(args.source_video)
    use_clips_only = bool(args.clips_only)

    if use_source and not args.segments_json:
        print("[error] --source-video requires --segments-json")
        sys.exit(1)

    output_root = Path(args.output).resolve()
    output_root.mkdir(parents=True, exist_ok=True)

    set_sport(args.sport)
    gen = VideoCommentaryGenerator(
        text_commentary_api_key=NEW_VOICE_COMMENTARY_API_KEY,
        text_commentary_base_url=NEW_VOICE_COMMENTARY_BASE_URL,
        text_commentary_model=NEW_VOICE_COMMENTARY_MODEL,
        use_isolated_commentary_config=True,
    )

    languages = ["zh", "en"] if args.lang == "both" else [args.lang]
    sport_cfg = get_sport_config(args.sport)
    style_ids = [style["id"] for style in sport_cfg.commentator_styles]
    if args.styles:
        requested = set(args.styles)
        style_ids = [style_id for style_id in style_ids if style_id in requested]
        if not style_ids:
            print(f"[error] invalid --styles: {sorted(requested)}")
            sys.exit(1)

    print("=" * 60)
    print("  run_pickleball_clips")
    print("=" * 60)
    print(f"  sport      : {args.sport}")
    print(f"  output     : {_console_safe_text(output_root)}")
    print(f"  batch_mode : {args.batch_mode}")
    print(f"  clips_dir  : {_console_safe_text(args.clips_dir)}")
    detected_ball_root = _detect_ball_analysis_root(Path(args.clips_dir).resolve() if args.clips_dir else None, args.ball_analysis_root)
    if detected_ball_root:
        print(f"  ball_root  : {_console_safe_text(detected_ball_root)}")

    # ------------------------------------------------------------
    # Rerun TTS only (no LLM): load an existing commentary json.
    # ------------------------------------------------------------
    if args.rerun_tts:
        job_id = args.job_id or "job"
        game_out = output_root / job_id
        game_out.mkdir(parents=True, exist_ok=True)
        default_json = game_out / f"{job_id}_commentary.json"
        json_path = Path(args.rerun_tts_json).resolve() if args.rerun_tts_json else default_json
        if not json_path.exists():
            print(f"[error] --rerun-tts: commentary json not found: {json_path}")
            sys.exit(1)
        try:
            scenes = json.loads(json_path.read_text(encoding="utf-8"))
        except Exception as exc:
            print(f"[error] --rerun-tts: failed to read json: {exc}")
            sys.exit(1)
        if not isinstance(scenes, list):
            print(f"[error] --rerun-tts: invalid json format (expected list): {json_path}")
            sys.exit(1)
        only_missing = bool(args.rerun_tts_only_missing)
        print(f"\n[info] rerun-tts: {len(scenes)} scene(s) from {_console_safe_text(json_path)}")
        _rerun_tts_from_commentary_json(
            gen=gen,
            scenes=scenes,
            style_ids=style_ids,
            languages=languages,
            game_out=game_out,
            only_missing=only_missing,
            do_mux=bool(args.rerun_mux),
        )
        print("\n" + "=" * 60)
        print("done (rerun-tts)")
        print("=" * 60)
        return

    if use_source:
        video_path = Path(args.source_video).resolve()
        if not video_path.exists():
            print(f"[error] source video not found: {video_path}")
            sys.exit(1)
        job_id = args.job_id or video_path.stem
        try:
            ranges = _load_segments_json(args.segments_json)
        except Exception as exc:
            print(f"[error] failed to parse segments json: {exc}")
            sys.exit(1)

        slice_out = Path(args.slice_output_dir).resolve() if args.slice_output_dir else (output_root / job_id / "_sliced_clips")
        slice_out.mkdir(parents=True, exist_ok=True)
        print(f"\n[info] slicing {len(ranges)} ranges -> {slice_out}")
        try:
            out_paths = slice_time_ranges(str(video_path), ranges, str(slice_out))
        except Exception as exc:
            print(f"[error] ffmpeg slicing failed: {exc}")
            sys.exit(1)

        clip_paths = [Path(path) for path in out_paths]
        clip_paths, skipped_by_duration = _filter_clip_paths_by_duration_strict(
            clip_paths,
            min_seconds=args.min_clip_seconds,
            max_seconds=args.max_clip_seconds,
        )
        pairs = _pairs_from_clip_paths_only(clip_paths)
        game_out = output_root / job_id
        game_out.mkdir(parents=True, exist_ok=True)
        if skipped_by_duration:
            (game_out / "skipped_clips_debug.json").write_text(json.dumps(skipped_by_duration, ensure_ascii=False, indent=2), encoding="utf-8")
        _process_clip_pairs(gen, pairs, args, sport_cfg, style_ids, languages, game_out, job_id)
        print("\n" + "=" * 60)
        print("done")
        print("=" * 60)
        return

    if use_clips_only:
        clips_dir = Path(args.clips_dir).resolve()
        if not clips_dir.exists():
            print(f"[error] clips directory not found: {clips_dir}")
            sys.exit(1)

        if not args.events_file:
            auto_events_file = _discover_auto_events_file(clips_dir)
            if auto_events_file:
                args.events_file = str(auto_events_file.resolve())
                print(f"[auto] attached scorebook: {args.events_file}")

        job_id = args.job_id or clips_dir.name
        clip_paths = _list_video_clips_in_dir(clips_dir, args.require_clip_prefix)
        if not clip_paths:
            print(f"[error] no clip videos found under: {clips_dir}")
            sys.exit(1)

        requested = _requested_clip_numbers_from_args(args)
        if requested:
            filtered = []
            for number in sorted(requested):
                matches = [path for path in clip_paths if _extract_clip_number_from_name(path.name) == number]
                if matches:
                    filtered.append(matches[0])
                else:
                    print(f"  [skip] clip_{number:03d} not found")
            if filtered:
                clip_paths = filtered

        clip_paths, skipped_by_duration = _filter_clip_paths_by_duration_strict(
            clip_paths,
            min_seconds=args.min_clip_seconds,
            max_seconds=args.max_clip_seconds,
        )
        if not clip_paths:
            print("[error] no clips left after duration filtering")
            sys.exit(1)

        if args.events_file:
            events = _annotate_events_with_state_before(_load_events_payload(args.events_file))
            allow = set(x.strip() for x in (args.event_type or []) if str(x).strip())
            deny = set(x.strip() for x in (args.exclude_event_type or []) if str(x).strip())
            if allow or deny:
                kept: list[dict] = []
                for ev in events:
                    event_type = str(ev.get("event_type") or ev.get("event") or "").strip()
                    if allow and event_type not in allow:
                        continue
                    if deny and event_type in deny:
                        continue
                    kept.append(ev)
                events = kept
            pairs = _pair_clips_events(clip_paths, events)
        else:
            pairs = _pairs_from_clip_paths_only(clip_paths)

        game_out = output_root / job_id
        game_out.mkdir(parents=True, exist_ok=True)
        if skipped_by_duration:
            (game_out / "skipped_clips_debug.json").write_text(json.dumps(skipped_by_duration, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"\n[info] {job_id}: {len(pairs)} clip(s)")
        _process_clip_pairs(gen, pairs, args, sport_cfg, style_ids, languages, game_out, job_id)
        print("\n" + "=" * 60)
        print("done")
        print("=" * 60)
        return

    easl_dir = Path(args.easl_dir).resolve()
    log_dir = Path(args.log_dir).resolve()
    if not easl_dir.exists():
        print(f"[error] easl dir not found: {easl_dir}")
        sys.exit(1)
    if not log_dir.exists():
        print(f"[error] log dir not found: {log_dir}")
        sys.exit(1)

    logs = _iter_logs(log_dir, args.log)
    if not logs:
        print(f"[error] no logs found: {log_dir}")
        sys.exit(1)

    print(f"  easl_dir   : {easl_dir}")
    print(f"  log_dir    : {log_dir}")

    for log_path in logs:
        game_id = _extract_game_id_from_log_content(log_path)
        clips_dir = easl_dir / game_id
        if not clips_dir.exists():
            fallback = _extract_game_id_from_log_filename(log_path)
            if (easl_dir / fallback).exists():
                clips_dir = easl_dir / fallback
                game_id = fallback
        if not clips_dir.exists():
            print(f"\n[skip] clips dir not found for {log_path.name}: {clips_dir}")
            continue

        clip_paths = _list_video_clips_in_dir(clips_dir, require_clip_prefix=True)
        if not clip_paths:
            print(f"\n[skip] no clip_*.mp4 in {clips_dir}")
            continue

        requested = _requested_clip_numbers_from_args(args)
        events = _annotate_events_with_state_before(_load_events_payload(log_path))
        if requested:
            valid_positions = []
            for raw in sorted(requested):
                pos = raw - 1
                if pos < 0 or pos >= len(clip_paths):
                    print(f"  [skip] clip index out of range: {raw}")
                    continue
                if pos >= len(events):
                    print(f"  [skip] event index out of range: {raw}")
                    continue
                valid_positions.append(pos)
            clip_paths = [clip_paths[i] for i in valid_positions]
            events = [events[i] for i in valid_positions]

        allow = set(x.strip() for x in (args.event_type or []) if str(x).strip())
        deny = set(x.strip() for x in (args.exclude_event_type or []) if str(x).strip())
        if allow or deny:
            kept_clips: list[Path] = []
            kept_events: list[dict] = []
            for clip_path, ev in zip(clip_paths, events):
                event_type = str(ev.get("event_type") or ev.get("event") or "").strip()
                if allow and event_type not in allow:
                    continue
                if deny and event_type in deny:
                    continue
                kept_clips.append(clip_path)
                kept_events.append(ev)
            clip_paths = kept_clips
            events = kept_events
        clip_paths, skipped_by_duration = _filter_clip_paths_by_duration_strict(
            clip_paths,
            min_seconds=args.min_clip_seconds,
            max_seconds=args.max_clip_seconds,
        )

        pairs = list(zip(clip_paths, events))
        game_out = output_root / game_id
        game_out.mkdir(parents=True, exist_ok=True)
        if skipped_by_duration:
            (game_out / "skipped_clips_debug.json").write_text(json.dumps(skipped_by_duration, ensure_ascii=False, indent=2), encoding="utf-8")
        _process_clip_pairs(gen, pairs, args, sport_cfg, style_ids, languages, game_out, game_id)

    print("\n" + "=" * 60)
    print("done")
    print("=" * 60)


# Final clean overrides for style differentiation. These sit near module end
# so they win over earlier legacy definitions without disturbing the current
# working pipeline.
STYLE_SPECIFIC_SERVE_CLAUSES_ZH = {
    "style1": [
        "{server}先发这一球。",
        "{server}这边先开这一拍。",
        "这一分由{server}先发。",
        "还是{server}先起手。",
    ],
    "style2": [
        "这一分先由{server}发球。",
        "发球权先在{server}手里。",
        "{server}先开这一拍。",
        "先看{server}这边发球。",
    ],
    "style3": [
        "{server}先发。",
        "这一拍由{server}先开。",
        "{server}先把这一拍发出。",
        "发球先从{server}这边起。",
    ],
}

STYLE_SPECIFIC_SERVE_CLAUSES_EN = {
    "style1": [
        "{server} to serve.",
        "{server} opens this point.",
        "We start with {server} on the serve.",
        "{server} gets this one underway.",
    ],
    "style2": [
        "{server} starts the point on serve.",
        "{server} opens the rally on serve.",
        "{server} puts this point in play from the baseline.",
        "{server} begins here with the serve.",
    ],
    "style3": [
        "{server} begins this point on serve.",
        "{server} opens the exchange on serve.",
        "{server} starts on serve and sets the first pattern.",
        "{server} puts the first ball in play here.",
    ],
}


def _normalize_generic_actor_terms_zh(text: str) -> str:
    """Strip low-value generic actor nouns so names stay primary."""
    text = str(text or "")
    text = re.sub(r"(?:这名|这位)?选手", "", text)
    text = re.sub(r"(?:这名|这位)?球员", "", text)
    text = re.sub(r"对面选手", "对面", text)
    text = re.sub(r"双方球员", "双方", text)
    text = re.sub(r"([，。！？])\s*", r"\1", text)
    text = re.sub(r"\s+", "", text)
    text = re.sub(r"([，。！？]){2,}", r"\1", text)
    return text.strip()


def _resolve_near_far_name_map_en(scene_info: dict | None) -> dict[str, str]:
    """Resolve near/far labels into player names when winner-side facts are reliable."""
    scene_info = scene_info or {}
    modules = scene_info.get("structured_fact") or {}
    winner_side = str(modules.get("winner_fact") or "").strip().lower()
    winner_name = _display_name(str(modules.get("winner_player_name") or "").strip())
    losing_name = _display_name(
        str(modules.get("losing_player_name") or modules.get("opponent_player_name") or "").strip()
    )
    if winner_side == "near" and winner_name and losing_name:
        return {"near": winner_name, "far": losing_name}
    if winner_side == "far" and winner_name and losing_name:
        return {"near": losing_name, "far": winner_name}
    return {}


def _normalize_generic_actor_terms_en(text: str, scene_info: dict | None = None) -> str:
    """Reduce generic actor nouns so English stays direct and broadcast-like."""
    text = str(text or "")
    side_name_map = _resolve_near_far_name_map_en(scene_info)
    near_name = side_name_map.get("near") or ""
    far_name = side_name_map.get("far") or ""
    text = re.sub(r"\bboth players\b", "both sides", text, flags=re.IGNORECASE)
    text = re.sub(r"\bthe players\b", "both sides", text, flags=re.IGNORECASE)
    text = re.sub(r"\bthe player\b", "that side", text, flags=re.IGNORECASE)
    text = re.sub(r"\bone player\b", "one side", text, flags=re.IGNORECASE)
    if near_name:
        text = re.sub(r"\bthe near player\b", near_name, text, flags=re.IGNORECASE)
        text = re.sub(r"\bnear player\b", near_name, text, flags=re.IGNORECASE)
        text = re.sub(r"\bthe near-side player\b", near_name, text, flags=re.IGNORECASE)
        text = re.sub(r"\bnear-side player\b", near_name, text, flags=re.IGNORECASE)
        text = re.sub(r"\bthe near side\b", near_name, text, flags=re.IGNORECASE)
        text = re.sub(r"\bnear side\b", near_name, text, flags=re.IGNORECASE)
        text = re.sub(r"\bnear-side\b", near_name, text, flags=re.IGNORECASE)
    if far_name:
        text = re.sub(r"\bthe far player\b", far_name, text, flags=re.IGNORECASE)
        text = re.sub(r"\bfar player\b", far_name, text, flags=re.IGNORECASE)
        text = re.sub(r"\bthe far-side player\b", far_name, text, flags=re.IGNORECASE)
        text = re.sub(r"\bfar-side player\b", far_name, text, flags=re.IGNORECASE)
        text = re.sub(r"\bthe far side\b", far_name, text, flags=re.IGNORECASE)
        text = re.sub(r"\bfar side\b", far_name, text, flags=re.IGNORECASE)
        text = re.sub(r"\bfar-side\b", far_name, text, flags=re.IGNORECASE)
    # Strip color-based identity crutches from older model outputs.
    text = re.sub(
        r"\bwhite at the baseline fires a steady forehand,?\s*purple responds\.?",
        "A steady forehand comes off the baseline, and the reply comes back.",
        text,
        flags=re.IGNORECASE,
    )
    text = re.sub(
        r"\b(?:white shirt player|that side in white|player in white)\s+hits a forehand from the baseline\.?",
        "A forehand comes off the baseline.",
        text,
        flags=re.IGNORECASE,
    )
    text = re.sub(
        r"\b(?:white-shirt player|purple-shirt player|lavender-shirt player)\b",
        "that side",
        text,
        flags=re.IGNORECASE,
    )
    text = re.sub(
        r"\b(?:white shirt player|that side in white|player in white)\b",
        "that side",
        text,
        flags=re.IGNORECASE,
    )
    text = re.sub(
        r"\b(?:purple shirt player|that side in purple|player in purple|purple)\s+responds\.?",
        "the reply comes back.",
        text,
        flags=re.IGNORECASE,
    )
    text = re.sub(r"\b(?:white|purple|lavender)(?:-shirt| shirt)?\b", "", text, flags=re.IGNORECASE)
    text = re.sub(r"\b-shirt(?:\s+player)?\b", "", text, flags=re.IGNORECASE)
    text = re.sub(r"\bthat side drops a soft dink at the kitchen\b", "A soft dink drops at the kitchen line", text, flags=re.IGNORECASE)
    text = re.sub(r"\bthat side sets up a soft dink\b", "A soft dink settles near the kitchen line", text, flags=re.IGNORECASE)
    text = re.sub(r"\bthat side steps in with a sharp volley\b", "A sharp volley steps in at the kitchen line", text, flags=re.IGNORECASE)
    text = re.sub(r"\s+", " ", text)
    return text.strip()




def _facts_first_should_include_score(scene_info: dict, clip_duration: float) -> bool:
    """Mention the score more often on confirmed score-family clips."""
    modules = scene_info.get("structured_fact") or {}
    if any(bool(modules.get(flag)) for flag in ("is_game_point", "is_match_point", "is_game_won", "is_match_won")):
        return True
    clip_event_type = str(scene_info.get("clip_event_type") or scene_info.get("event_type") or "").lower()
    if clip_event_type == "score":
        return clip_duration >= 6.0
    if clip_event_type == "score_and_side_out":
        return clip_duration >= 6.0
    if clip_event_type == "side_out":
        return clip_duration >= 7.0
    return clip_duration >= 9.0










def _strip_leading_serve_clauses_zh(text: str, scene_info: dict) -> str:
    """Remove duplicated serve-opening sentences from action text."""
    text = str(text or "").strip()
    if not text:
        return text
    modules = scene_info.get("structured_fact") or {}
    broadcast_fact = scene_info.get("pickleball_broadcast_fact") or {}
    scorebook_fact = scene_info.get("scorebook_fact_debug") or {}
    server_name = _display_name(
        str(
            modules.get("current_server_name")
            or broadcast_fact.get("scorebook_current_server_name")
            or scorebook_fact.get("current_server_name")
            or ""
        ).strip()
    )
    sentences = [s.strip() for s in re.split(r"(?<=[。！？])", text) if s.strip()]
    cleaned: list[str] = []
    removed = 0
    for idx, sentence in enumerate(sentences):
        stripped = sentence.strip()
        serve_like = (
            ("发球" in stripped or "先发" in stripped or "先开" in stripped or "发球权" in stripped)
            and (
                (server_name and server_name in stripped)
                or any(marker in stripped for marker in ("这一分", "这一球", "这一拍", "下一拍", "轮到"))
            )
        )
        if idx < 2 and serve_like:
            removed += 1
            continue
        cleaned.append(stripped)
    text = "".join(cleaned) if removed else text
    text = re.sub(
        r"^(?:先看发球，?|这一分先由[ A-Za-z]+发球。?|[A-Za-z]+先发这一球。?|[A-Za-z]+先发。?|发球权先在[ A-Za-z]+手里。?|这一拍由[ A-Za-z]+先开。?|下一拍轮到[ A-Za-z]+发球。?|这一分轮到[ A-Za-z]+先开。?)+",
        "",
        text,
    ).strip()
    return text


def _insert_style1_mid_sentence_emotion_zh(text: str, token: str) -> str:
    """Insert one short emotion token inside the key payoff clause."""
    text = str(text or "").strip()
    if not text or not token:
        return text
    replacements = [
        (r"(就在这里)(拿住了这一分)", rf"\1，{token}，\2"),
        (r"(把这分收下了)", rf"\1，{token}"),
        (r"(把这一分收下了)", rf"\1，{token}"),
        (r"(把这分拿住了)", rf"\1，{token}"),
        (r"(把这一分拿住了)", rf"\1，{token}"),
        (r"(把这一拍关掉了)", rf"\1，{token}"),
        (r"(拿回发球权了)", rf"\1，{token}"),
        (r"(把发球权顺势拿回来了)", rf"\1，{token}"),
        (r"(比分来到[^。！？]+)", rf"{token}，\1"),
        (r"(直接打成了)", rf"\1，{token}"),
        (r"(终结了这一分)", rf"\1，{token}"),
    ]
    for pattern, replacement in replacements:
        updated, count = re.subn(pattern, replacement, text, count=1)
        if count:
            return re.sub(r"([，]){2,}", "，", updated)
    return text


def _emotion_boost_zh(text: str, style_id: str) -> str:
    """Give style1 a stronger but still controlled broadcast snap."""
    text = (text or "").strip()
    if style_id != "style1" or not text:
        return text
    if any(token in text for token in STYLE1_EMOTION_TOKENS_ZH):
        return text
    first_clause = re.split(r"[。！？，]", text)[0]
    if "发球" in first_clause or "先发" in first_clause or re.search(r"[A-Za-z]+发", first_clause):
        # Don't front-load emotion onto serve clauses.
        pass
    if re.search(r"(拿住了这一分|把这分收下了|把这一分收下了|把这分拿住了|把这一分拿住了|把这一拍关掉了|拿回发球权了|把发球权顺势拿回来了|比分来到)", text):
        token = _stable_pick(text, ["漂亮", "精彩", "真硬"])
        boosted = _insert_style1_mid_sentence_emotion_zh(text, token)
        if boosted != text:
            return boosted
    if re.search(r"(网前|对拉|提速|压深|第三拍|厨房线|截击)", text):
        token = _stable_pick(text, ["漂亮", "精彩"])
        updated, count = re.subn(r"(，)([^，。！？]{4,18})(。?)$", rf"\1\2，{token}\3", text, count=1)
        if count:
            return updated
    return text


def _compact_facts_first_action_text_zh(text: str, scene_info: dict, clip_duration: float, style_id: str = "style1") -> str:
    """Trim action text while removing serve-clause duplication and flat tails."""
    compact = _normalize_known_player_names_zh(
        str(text or "").strip(),
        _known_player_name_candidates(scene_info),
        aliases=_scene_player_aliases_zh(scene_info),
    )
    compact = _strip_generic_identity_terms_zh(compact, scene_info=scene_info)
    compact = _strip_leading_serve_clauses_zh(compact, scene_info)
    for phrase in [
        "先看发球，",
        "先看发球",
        "发球一开出来，",
        "发球一开出来",
        "发球一开，",
        "发球一开",
        "刚一开球，",
        "开球之后，",
        "回合就往前推了。",
        "球路一直往画面上方推。",
        "球路一直往画面下方推。",
    ]:
        compact = compact.replace(phrase, "")
    compact = re.sub(
        r"(?:比分来到[^。！？，,]*|拿下这一分[^。！？，,]*|把这分收下[^。！？，,]*|收下这一分[^。！？，,]*|拿回发球权[^。！？，,]*)",
        "",
        compact,
    )
    compact = re.sub(r"(顺势转身|举拍庆祝|转身庆祝|直接庆祝)[。！？，,]*", "", compact)
    compact = re.sub(r"[，]{2,}", "，", compact).strip("， ")
    if not compact:
        compact = _fallback_action_from_structured_analysis(scene_info, "zh")
    budget = 2.2 if clip_duration < 3.2 else 4.1 if clip_duration < 10 else 5.1
    if style_id == "style3":
        budget *= 0.82
    return _hard_cap_text_to_available_time(_ensure_sentence_ending(compact, "zh"), budget, "zh")


def _english_action_stock_hits(text: str) -> list[str]:
    lowered = str(text or "").strip().lower()
    if not lowered:
        return []
    hits: list[str] = []
    for label, pattern in EN_ACTION_STOCK_PATTERNS:
        if re.search(pattern, lowered, flags=re.IGNORECASE) and label not in hits:
            hits.append(label)
    return hits


def _english_action_skeleton(text: str) -> str:
    lowered = str(text or "").strip().lower()
    lowered = re.sub(r"^[a-z]+(?:\s+[a-z]+)?\s+", "", lowered)
    lowered = re.sub(r"[^a-z0-9\s-]", " ", lowered)
    stopwords = {
        "the", "a", "an", "and", "or", "but", "to", "of", "for", "with", "into", "onto", "on",
        "in", "at", "from", "through", "then", "that", "this", "it", "is", "are", "was", "were",
        "be", "been", "being", "as", "up", "down", "out", "back", "again", "both", "side", "sides",
    }
    tokens = [token for token in re.findall(r"[a-z0-9-]+", lowered) if token not in stopwords]
    return " ".join(tokens[:8])


def _english_action_family_markers(text: str) -> set[str]:
    lowered = str(text or "").strip().lower()
    markers = set(_english_action_stock_hits(lowered))
    if re.search(r"\b(?:floating reply|extra arc|sits up)\b", lowered) and re.search(
        r"\b(?:higher contact|higher ball|shoulder(?:-height| height)|strike zone)\b",
        lowered,
    ):
        markers.add("high-contact-family")
    if re.search(r"\bkitchen\b", lowered) and re.search(r"\b(?:hand battle|hands take over|speed-up|volley pressure)\b", lowered):
        markers.add("kitchen-pressure-family")
    if re.search(r"\bbaseline\b", lowered) and re.search(r"\b(?:trade|exchange|groundstroke|return|third ball)\b", lowered):
        markers.add("baseline-build-family")
    if re.search(r"\btransition\b", lowered):
        markers.add("transition-family")
    return markers


def _english_lines_sound_too_close(base_text: str, candidate_text: str) -> bool:
    base = str(base_text or "").strip()
    candidate = str(candidate_text or "").strip()
    if not base or not candidate:
        return False
    base_markers = _english_action_family_markers(base)
    candidate_markers = _english_action_family_markers(candidate)
    if base_markers and candidate_markers and base_markers.intersection(candidate_markers):
        return True

    base_tokens = set(_english_action_skeleton(base).split())
    candidate_tokens = set(_english_action_skeleton(candidate).split())
    if not base_tokens or not candidate_tokens:
        return False
    overlap = base_tokens.intersection(candidate_tokens)
    if len(overlap) >= 4:
        return True
    smaller = min(len(base_tokens), len(candidate_tokens))
    return smaller >= 4 and len(overlap) >= smaller - 1


def _repair_low_information_english(text: str) -> str:
    """Patch common truncated English fragments after aggressive fitting."""
    text = str(text or "").strip()
    if not text:
        return text
    replacements = {
        " settles the.": " settles it.",
        " handles the.": " handles it.",
        " takes the.": " takes it.",
        " wins the.": " wins it.",
        " closes the.": " closes it.",
    }
    for src, dst in replacements.items():
        text = text.replace(src, dst)
    text = re.sub(r"\b([A-Z][a-z]+) is already set at the baseline for the\.$", r"\1 is set at the baseline.", text)
    text = re.sub(r"\b([A-Z][a-z]+) is already set at\.$", r"\1 is set.", text)
    text = re.sub(r"\b([A-Z][a-z]+) is already set at the baseline\.$", r"\1 is set at the baseline.", text)
    text = re.sub(r"\bends as the ball\.$", "ends there.", text, flags=re.IGNORECASE)
    text = re.sub(r"\bends as\.$", ".", text, flags=re.IGNORECASE)
    text = re.sub(r"\bcuts off\.$", "cuts it off.", text, flags=re.IGNORECASE)
    text = re.sub(r"\bbefore the deep\.$", ".", text, flags=re.IGNORECASE)
    text = re.sub(r"\bbefore the near\.$", ".", text, flags=re.IGNORECASE)
    text = re.sub(r"\bbefore the far\.$", ".", text, flags=re.IGNORECASE)
    text = re.sub(r"\bbefore (?:a|an) [a-z-]+\.$", ".", text, flags=re.IGNORECASE)
    text = re.sub(r"\bbefore the final\.$", ".", text, flags=re.IGNORECASE)
    text = re.sub(r"\bbefore a high\.$", ".", text, flags=re.IGNORECASE)
    text = re.sub(r"\bbefore the [a-z-]+\.$", ".", text, flags=re.IGNORECASE)
    text = re.sub(r"\bbefore the -shirted(?: player)?\.$", ".", text, flags=re.IGNORECASE)
    text = re.sub(r"\bbefore the [a-z-]*shirted(?: player)?\.$", ".", text, flags=re.IGNORECASE)
    text = re.sub(r"\buntil\.$", ".", text, flags=re.IGNORECASE)
    text = re.sub(r"\bthat\.$", ".", text, flags=re.IGNORECASE)
    text = re.sub(r"\bforces\.$", ".", text, flags=re.IGNORECASE)
    text = re.sub(r"\bsends\.$", ".", text, flags=re.IGNORECASE)
    text = re.sub(r"\bdrifts\.$", ".", text, flags=re.IGNORECASE)
    text = re.sub(r"\bas the near-side\.$", ".", text, flags=re.IGNORECASE)
    text = re.sub(r"\bas the far-side\.$", ".", text, flags=re.IGNORECASE)
    text = re.sub(r"\bafter\.$", ".", text, flags=re.IGNORECASE)
    text = re.sub(r"\bfor the\.$", ".", text, flags=re.IGNORECASE)
    text = re.sub(r"\bat the\.$", ".", text, flags=re.IGNORECASE)
    text = re.sub(r"\bwith the\.$", ".", text, flags=re.IGNORECASE)
    text = re.sub(r"^(?:here|there)\.\s*", "", text, flags=re.IGNORECASE)
    text = re.sub(r"\b-shirted(?: player)?\b", "that side", text, flags=re.IGNORECASE)
    text = re.sub(r"(^|[.!?]\s+)both sides", lambda m: m.group(1) + "Both sides", text)
    text = re.sub(r"\bthen a sharp\.$", "", text, flags=re.IGNORECASE)
    text = re.sub(r"\bthen a clean\.$", "", text, flags=re.IGNORECASE)
    text = re.sub(r"\bthe near player\.$", "", text, flags=re.IGNORECASE)
    text = re.sub(r"\bthe far player\.$", "", text, flags=re.IGNORECASE)
    text = re.sub(r"\bcatches the opponent off\.$", "catches the opponent off guard.", text, flags=re.IGNORECASE)
    text = re.sub(r"\bcatches that side off\.$", "catches that side off guard.", text, flags=re.IGNORECASE)
    text = re.sub(r"\bcatches them off\.$", "catches them off guard.", text, flags=re.IGNORECASE)
    text = re.sub(r"\btempo keeps\.$", ".", text, flags=re.IGNORECASE)
    text = re.sub(r"\bsets up\.$", ".", text, flags=re.IGNORECASE)
    text = re.sub(r"\bpushes\.$", ".", text, flags=re.IGNORECASE)
    text = re.sub(r"\b([A-Z][a-z]+) extends\.$", r"\1 leads.", text)
    text = re.sub(r"\b([A-Z][a-z]+) gets\.$", r"\1 serves next.", text)
    text = re.sub(r"\b([A-Z][a-z]+) moves\.$", r"\1 moves ahead.", text)
    text = re.sub(r"\b([A-Z][a-z]+) draws\.$", r"\1 draws level.", text)
    text = re.sub(r"\b([A-Z][a-z]+) takes\.$", r"\1 takes it.", text)
    text = re.sub(r"\bnear\.$", ".", text, flags=re.IGNORECASE)
    text = re.sub(r"\bfar\.$", ".", text, flags=re.IGNORECASE)
    text = re.sub(r"\s+\.", ".", text)
    text = re.sub(r"\s{2,}", " ", text).strip()
    return text


def _is_low_information_action_en(text: str) -> bool:
    """Detect English action fragments that are too thin to keep."""
    text = str(text or "").strip()
    if not text:
        return True
    lower = text.lower().strip(" .")
    if lower in {
        "here",
        "there",
        "on serve",
        "serves here",
        "serve with",
        "is set",
        "is already set",
        "ready to serve",
        "at the net",
        "at the kitchen line",
        "from the baseline",
        "up top",
    }:
        return True
    if lower.startswith("after a series of"):
        return True
    if text[:1].islower():
        return True
    if "before the ball" in lower or "before the final" in lower or "before a high" in lower or "cuts off the ball near" in lower:
        return True
    if "tempo keeps" in lower or lower.endswith("sets up") or lower.endswith("pushes"):
        return True
    if "-shirted" in lower or "shirted player" in lower:
        return True
    if "near-side" in lower or "far-side" in lower or "near player" in lower or "far player" in lower:
        return True
    if lower.startswith("after a steady baseline exchange"):
        return True
    if lower.endswith("until"):
        return True
    if re.search(r"\b(?:that|forces|sends|drifts)\.?$", lower):
        return True
    if re.search(r"\b(?:is|are|was|were|be|been|being|feels|looks|sounds)\.?$", lower):
        return True
    if "gets this one underway" in lower:
        return True
    if "before the near" in lower or "before the far" in lower:
        return True
    if re.search(r"\b(?:gets|comes|goes|stays|steps|works|settles|moves) right\.?$", lower):
        return True
    if re.search(r"\b(?:rally|point|exchange) right\.?$", lower):
        return True
    if re.search(r"\bbefore the [a-z-]+\.?$", lower):
        return True
    if re.search(r"\bbefore (?:a|an) [a-z-]+\.?$", lower):
        return True
    if re.search(r"\b(?:with|for|at|into|to|from|before|after|as|the|a|an)\.?$", lower):
        return True
    if re.fullmatch(r"(?:at|from|into|toward) the (?:net|kitchen line|baseline)\.?", text, flags=re.IGNORECASE):
        return True
    if re.fullmatch(r"[A-Z][a-z]+ is (?:set|ready)(?: at the baseline)?\.?", text):
        return True
    if re.fullmatch(r"[A-Z][a-z]+ (?:begins|starts|opens) (?:the point|this point|the rally|this exchange|this one)(?: on serve| from the baseline)?\.?", text, flags=re.IGNORECASE):
        return True
    if re.fullmatch(r"[A-Z][a-z]+ gets this one underway\.?", text, flags=re.IGNORECASE):
        return True
    if re.fullmatch(r"(?:serve with|service begins with|[A-Z][a-z]+ on serve|[A-Z][a-z]+ serves here|[A-Z][a-z]+ serves|[A-Z][a-z]+ starts this exchange on serve|[A-Z][a-z]+ starts on serve|[A-Z][a-z]+ opens from the baseline)\s+[A-Z][a-z]+\.?", text, flags=re.IGNORECASE):
        return True
    if re.fullmatch(r"(?:serve with [A-Z][a-z]+|service begins with [A-Z][a-z]+|[A-Z][a-z]+ on serve|[A-Z][a-z]+ serves here|[A-Z][a-z]+ serves|[A-Z][a-z]+ starts this exchange on serve|[A-Z][a-z]+ starts on serve|[A-Z][a-z]+ opens from the baseline|[A-Z][a-z]+ begins the point on serve|[A-Z][a-z]+ starts the rally from the baseline)\.?", text, flags=re.IGNORECASE):
        return True
    words = re.findall(r"[A-Za-z0-9:]+", text)
    return len(words) <= 2


def _is_safe_bridge_text_en(text: str) -> bool:
    """Allow only complete, non-dangling English bridge lines into the final mix."""
    text = _repair_low_information_english(text)
    if not text or _is_low_information_action_en(text):
        return False
    words = re.findall(r"[A-Za-z0-9'-]+", text)
    if len(words) < 4:
        return False
    if not re.search(r"[.!?]$", text):
        return False
    lower = text.lower().strip(" .!?")
    if re.search(r"\b(?:gets right|gets|takes|comes|goes|looks|stays|sits|lands|starts|puts|keeps|builds|feels|tries|turns|settles|works|moves|steps|sets|cuts|draws|brings|forces|sends|drifts|is|are|was|were|be|been|being|sounds)$", lower):
        return False
    if re.search(r"\b(?:with|for|at|to|into|through|from|as)\s+[a-z-]+$", lower):
        return False
    if re.search(r"\b(?:with|for|at|into|to|from|before|after|as|the|a|an|and|but|or|of)$", lower):
        return False
    return True


def _style_specific_action_fallback_en(scene_info: dict, style_id: str) -> str:
    """Build a compact, style-aware English fallback from ball timing + structured hints."""
    timing = scene_info.get("ball_timing") or {}
    structured = scene_info.get("structured_analysis") or {}
    observable_hints = " ".join(str(item or "").strip().lower() for item in (structured.get("observable_actions") or []))
    exchanges = max(len(list(timing.get("crossing_offsets_sec") or [])) // 2, 0)
    volley_count = int(timing.get("volley_count") or 0)
    lob_shots = int(timing.get("lob_shots") or 0)
    fast_shots = int(timing.get("fast_shots") or 0)
    is_dink = bool(timing.get("is_dink_rally"))
    key_action = str(structured.get("key_action") or "").lower()
    structured_kitchen = (
        key_action in {"dink_exchange", "kitchen_volley"}
        or "kitchen" in observable_hints
        or "dink" in observable_hints
        or "soft" in observable_hints and "exchange" in observable_hints
    )
    focus_name = _english_focus_player_name(scene_info, segment_type="action")
    seed_base = f"{scene_info.get('clip_path','')}-{style_id}-action-fallback"

    def choose(tag: str, named_options: list[str], neutral_options: list[str]) -> str:
        options = [item.format(name=focus_name) for item in named_options] if focus_name else list(neutral_options)
        return _stable_pick(f"{seed_base}-{tag}", options)

    if style_id == "style1":
        if volley_count >= 1 and is_dink:
            return choose(
                "s1-dink",
                [
                    "{name} steps into a tight kitchen exchange right away.",
                    "{name} brings the point straight into a quick hand battle at the kitchen.",
                    "{name} takes this rally right up to the kitchen and the hands take over.",
                ],
                [
                    "Quick hands take it straight to the kitchen line.",
                    "The point jumps right into a tight kitchen exchange.",
                    "It goes straight to a fast hand battle at the kitchen.",
                ],
            )
        if structured_kitchen:
            return choose(
                "s1-structured-kitchen",
                [
                    "{name} works the rally into the kitchen and then jumps on the first ball that sits up.",
                    "{name} settles into the soft kitchen exchange before snapping on the first opening.",
                    "{name} brings it into the dink pattern and then turns the first short reply into pace.",
                ],
                [
                    "The rally works right into the kitchen before the first short ball gets attacked.",
                    "It settles into a soft kitchen exchange and then turns sharp on the first opening.",
                    "The dink pattern holds for a beat before one reply gets jumped on.",
                ],
            )
        if volley_count >= 1:
            return choose(
                "s1-volley",
                [
                    "{name} drives the rally forward and the pressure spikes at the kitchen.",
                    "{name} presses up the court and turns it into a fast exchange up front.",
                    "{name} forces the point forward and the kitchen pressure comes on quickly.",
                ],
                [
                    "The rally surges forward and the pressure spikes at the kitchen.",
                    "The point moves up the court and turns sharp at the kitchen line.",
                    "Pressure builds quickly once the exchange reaches the kitchen.",
                ],
            )
        if lob_shots >= 1:
            return choose(
                "s1-lob",
                [
                    "{name} has to back up on the lifted reply before driving the next ball back down.",
                    "{name} reads the lob early, gives ground, and strikes the next shot on the drop.",
                    "{name} retreats on the higher defensive ball and resets the point from deeper court position.",
                ],
                [
                    "A lifted defensive ball forces a retreat before the next reply can come down.",
                    "The lob pushes the court position backward for a beat before the rally resets.",
                    "One higher defensive reply sends the next contact deeper in the court.",
                ],
            )
        if fast_shots >= 2:
            return choose(
                "s1-fast",
                [
                    "{name} feels the pace jump fast and has to react on the move.",
                    "{name} gets dragged into a quicker rhythm and has to answer on the run.",
                    "{name} sees the speed come up quickly and has to stay reactive.",
                ],
                [
                    "The pace jumps quickly and both sides have to react on the move.",
                    "Speed comes into the rally in a hurry and the reactions have to match it.",
                    "The exchange speeds up fast and the footwork has to keep up.",
                ],
            )
        if exchanges >= 2:
            return choose(
                "s1-baseline",
                [
                    "{name} trades from the baseline and the tempo keeps climbing.",
                    "{name} works through the baseline exchange and the pace starts to build.",
                    "{name} settles into the rally from the back before the tempo rises.",
                ],
                [
                    "Both sides trade from the baseline and the tempo keeps climbing.",
                    "The baseline exchange holds first, then the pace starts to rise.",
                    "The rally begins from the baseline and gradually picks up speed.",
                ],
            )
        if key_action == "return":
            return choose(
                "s1-return",
                [
                    "{name} drives the return deep and puts the rally under pressure.",
                    "{name} sends a deep return back and forces the point to stay heavy.",
                    "{name} gets the return down deep and starts the rally on the front foot.",
                ],
                [
                    "The return comes back deep and puts the rally under pressure.",
                    "A deep return sets a heavier tone for the rally straight away.",
                    "The return lands deep and forces the point into a tougher pattern.",
                ],
            )
        return choose(
            "s1-default",
            [
                "{name} gets the rally started and the tempo rises quickly.",
                "{name} starts the point cleanly and the speed picks up right after that.",
                "{name} gets the exchange moving and the rally sharpens almost immediately.",
            ],
            [
                "The rally starts clean and the tempo rises quickly.",
                "The point gets moving right away and the pace starts to sharpen.",
                "It starts in control and then the tempo quickly builds.",
            ],
        )

    if style_id == "style2":
        if volley_count >= 1 and is_dink:
            return choose(
                "s2-dink",
                [
                    "{name} settles into a controlled kitchen exchange.",
                    "{name} eases the rally into a measured kitchen pattern.",
                    "{name} brings the point into a patient kitchen exchange.",
                ],
                [
                    "The rally settles into a controlled kitchen exchange.",
                    "It turns into a measured kitchen pattern.",
                    "The point settles into a patient exchange at the kitchen line.",
                ],
            )
        if structured_kitchen:
            return choose(
                "s2-structured-kitchen",
                [
                    "{name} works the point into a patient kitchen exchange before the first opening appears.",
                    "{name} settles at the kitchen line and waits for a short reply to change the pace.",
                    "{name} keeps the soft exchange under control until the first higher reply changes the point.",
                ],
                [
                    "The point settles into a patient kitchen exchange before the first opening appears.",
                    "It stays soft at the kitchen line until one shorter reply changes the pace.",
                    "The kitchen exchange stays controlled until the first higher reply alters the point.",
                ],
            )
        if volley_count >= 1:
            return choose(
                "s2-volley",
                [
                    "{name} works forward and turns it into a measured exchange at the kitchen line.",
                    "{name} brings the rally up the court and settles it near the kitchen.",
                    "{name} moves the point forward and makes it more controlled up front.",
                ],
                [
                    "The point works forward and turns into a measured exchange at the kitchen line.",
                    "The rally moves up the court and settles into a calmer pattern at the kitchen.",
                    "It shifts forward and becomes more measured near the kitchen line.",
                ],
            )
        if lob_shots >= 1:
            return choose(
                "s2-lob",
                [
                    "{name} has to back up on the lob and play the next ball from deeper court position.",
                    "{name} adjusts to the lifted reply, then rebuilds the point from behind the kitchen line.",
                    "{name} gives ground on the higher defensive ball before the exchange settles again from deeper court.",
                ],
                [
                    "A lifted reply pushes the next contact deeper in the court.",
                    "One higher defensive ball briefly sends the rally backward before it settles again.",
                    "The lob changes court position for a beat before the exchange comes back down.",
                ],
            )
        if exchanges >= 2:
            return choose(
                "s2-baseline",
                [
                    "{name} trades measured baseline shots and builds the point patiently.",
                    "{name} stays patient through the baseline exchange and lets the rally develop.",
                    "{name} works the point from the baseline without forcing the pace too early.",
                ],
                [
                    "Both sides trade measured baseline shots and build the point patiently.",
                    "The baseline exchange develops with a more patient rhythm.",
                    "It builds from the baseline with both sides staying measured.",
                ],
            )
        if key_action == "return":
            return choose(
                "s2-return",
                [
                    "{name} keeps the return deep and leaves the server under pressure.",
                    "{name} lands the return deep and makes the server play from behind the point.",
                    "{name} keeps depth on the return and forces a tougher first reply.",
                ],
                [
                    "The return stays deep and keeps the server under pressure.",
                    "A deep return makes the server play a tougher next ball.",
                    "The return keeps its depth and leaves the server under early pressure.",
                ],
            )
        return choose(
            "s2-default",
            [
                "{name} keeps the opening phase calm and readable.",
                "{name} keeps the opening phase calm and lets the point build.",
                "{name} starts in control and gives the rally room to develop.",
            ],
            [
                "The opening phase stays calm and readable.",
                "The point starts under control and builds gradually.",
                "It opens in a calmer rhythm before the pressure builds.",
            ],
        )

    if volley_count >= 1 and is_dink:
        return choose(
            "s3-dink",
            [
                "{name} settles the exchange at the kitchen line, with soft hands controlling the tempo.",
                "{name} brings it to the kitchen and keeps the touch shots in charge of the pace.",
                "{name} slows the point into a soft-handed exchange at the kitchen.",
            ],
            [
                "The exchange settles at the kitchen line, with soft hands controlling the tempo.",
                "It becomes a touch exchange at the kitchen, with soft hands setting the rhythm.",
                "The kitchen line takes over and the soft game controls the pace.",
            ],
        )
    if structured_kitchen:
        return choose(
            "s3-structured-kitchen",
            [
                "{name} establishes the kitchen exchange first, then attacks the first reply that sits short.",
                "{name} brings the point into touch play at the kitchen before the first opening is taken early.",
                "{name} settles the soft exchange up front and then changes the point on the first attackable reply.",
            ],
            [
                "The point settles into touch play at the kitchen before the first short reply gets attacked.",
                "The kitchen exchange is established first, then one opening changes the point.",
                "The soft game holds at the line until the first attackable ball is taken early.",
            ],
        )
    if volley_count >= 1:
        return choose(
            "s3-volley",
            [
                "{name} moves the rally off the back line and brings the pressure right to the kitchen line.",
                "{name} changes the shape of the point by bringing the pressure forward.",
                "{name} takes the rally out of the backcourt and into pressure up front.",
            ],
            [
                "The exchange leaves the backcourt and the pressure shows up at the kitchen line.",
                "The shape of the point changes once the pressure comes forward.",
                "The rally moves out of the backcourt and into pressure up front.",
            ],
        )
    if lob_shots >= 1:
        return choose(
            "s3-lob",
            [
                "{name} yields a step to the lifted ball, then has to rebuild position on the next contact.",
                "{name} reads the defensive lob, backs off it, and re-forms the rally from deeper court.",
                "{name} is forced off the line by the higher defensive ball before the exchange settles again.",
            ],
            [
                "A lifted defensive ball sends the next contact a step farther back.",
                "The defensive lob changes court position for one beat before the rally resets.",
                "One higher defensive reply pushes the exchange away from the line for a moment.",
            ],
        )
    if fast_shots >= 2:
        return choose(
            "s3-fast",
            [
                "{name} stays back early, then the pace accelerates once the contact gets firmer.",
                "{name} holds the shape of the rally at first before the speed suddenly jumps.",
                "{name} keeps the point steady early and then has to answer once the pace jumps through the ball.",
            ],
            [
                "The rally stays back at first, then the pace accelerates through contact.",
                "The rally starts steady before the speed jumps through the ball.",
                "The shape of the exchange holds early and then the pace comes up sharply.",
            ],
        )
    if exchanges >= 2:
        return choose(
            "s3-baseline",
            [
                "{name} works from the baseline first before the rally begins to shift forward.",
                "{name} builds the point from the back before the exchange starts to move up the court.",
                "{name} stays patient from the baseline while the rally slowly changes shape.",
            ],
            [
                "The rally works from the baseline first before it begins to shift forward.",
                "The point builds from the backcourt before it starts to move forward.",
                "It takes shape from the baseline before the exchange changes its look.",
            ],
        )
    if key_action == "return":
        return choose(
            "s3-return",
            [
                "{name} lands the return deep and keeps the server from stepping forward.",
                "{name} drives the return deep enough to hold the server back.",
                "{name} uses the depth on the return to stop the server getting on top of the point.",
            ],
            [
                "The return lands deep and keeps the server from stepping forward.",
                "A deep return holds the server behind the point.",
                "The depth on the return keeps the server from gaining early ground.",
            ],
        )
    return choose(
        "s3-default",
        [
            "{name} builds the rally through steady backcourt control.",
            "{name} shapes the point through a steady baseline exchange.",
            "{name} keeps the early phase of the rally under control from the backcourt.",
        ],
        [
            "The rally takes shape through steady backcourt control.",
            "It builds through a steady baseline exchange.",
            "The early phase of the rally stays controlled from the backcourt.",
        ],
    )


def _compact_facts_first_action_text_zh(text: str, scene_info: dict, clip_duration: float, style_id: str = "style1") -> str:
    """Final zh action cleanup: remove serve repeats and dangling emotion words."""
    compact = _normalize_known_player_names_zh(
        str(text or "").strip(),
        _known_player_name_candidates(scene_info),
        aliases=_scene_player_aliases_zh(scene_info),
    )
    compact = _strip_generic_identity_terms_zh(compact, scene_info=scene_info)
    compact = _normalize_generic_actor_terms_zh(compact)
    compact = _strip_leading_serve_clauses_zh(compact, scene_info)
    for phrase in [
        "先看发球，",
        "先看发球",
        "发球一开出来，",
        "发球一开出来",
        "发球一开，",
        "发球一开",
        "刚一开球，",
        "开球之后，",
        "回合就往前推了。",
        "球路一直往画面上方推。",
        "球路一直往画面下方推。",
    ]:
        compact = compact.replace(phrase, "")
    compact = re.sub(r"(?:比分来到[^。！？，,]*|拿下这一分[^。！？，,]*|把这分收下[^。！？，,]*|收下这一分[^。！？，,]*|拿回发球权[^。！？，,]*)", "", compact)
    compact = re.sub(r"[，,](漂亮|精彩|真硬|真敢打|太硬了)[。！]?$", "。", compact)
    compact = re.sub(r"(漂亮|精彩|真硬|真敢打|太硬了)[。！]?$", "", compact)
    compact = re.sub(r"(顺势转身|举拍庆祝|转身庆祝|直接庆祝)[。！？，,]*", "", compact)
    compact = re.sub(r"[，]{2,}", "，", compact).strip("， ")
    if not compact:
        compact = _fallback_action_from_structured_analysis(scene_info, "zh")
    budget = 2.2 if clip_duration < 3.2 else 4.1 if clip_duration < 10 else 5.1
    if style_id == "style3":
        budget *= 0.82
    return _hard_cap_text_to_available_time(_ensure_sentence_ending(compact, "zh"), budget, "zh")


def _compact_facts_first_action_text_en(
    text: str,
    scene_info: dict,
    clip_duration: float,
    style_id: str = "style1",
    available_seconds: float | None = None,
) -> str:
    """Final en action cleanup: remove serve repeats and low-info fragments."""
    timing = scene_info.get("ball_timing") or {}
    focus_name = _english_focus_player_name(scene_info, segment_type="action")
    compact = _normalize_generic_actor_terms_en(str(text or "").strip(), scene_info)
    compact = re.sub(r"[\u4e00-\u9fff]+", " ", compact)
    compact = re.sub(
        r"^(?:we start with [A-Za-z]+ on the serve\.?\s*|[A-Za-z]+ to serve\.?\s*|this point starts with [A-Za-z]+ serving\.?\s*|service stays with [A-Za-z]+\.?\s*|service begins with [A-Za-z]+\.?\s*|[A-Za-z]+ serves\.?\s*|[A-Za-z]+ serves here\.?\s*|[A-Za-z]+ on serve\.?\s*|serve with [A-Za-z]+\.?\s*|[A-Za-z]+ starts on serve\.?\s*|[A-Za-z]+ starts this exchange on serve\.?\s*|[A-Za-z]+ opens this point\.?\s*|[A-Za-z]+ opens on serve\.?\s*|[A-Za-z]+ opens from the baseline\.?\s*|serve starts here with [A-Za-z]+\.?\s*|[A-Za-z]+ begins (?:this point|the rally|this exchange) on serve\.?\s*)+",
        "",
        compact,
        flags=re.IGNORECASE,
    ).strip()
    compact = re.sub(
        r"^(?:[A-Z][a-z]+ is already set(?: at the baseline)?\.?\s*|[A-Z][a-z]+ is set(?: at the baseline)?\.?\s*)+",
        "",
        compact,
        flags=re.IGNORECASE,
    ).strip()
    compact = re.sub(
        r"(?:the score moves to [^.!?,]*|takes the point[^.!?,]*|gets the serve back[^.!?,]*|wins the rally[^.!?,]*|takes it to [^.!?,]*|makes it [^.!?,]*|comes through on [^.!?,]*|gets it done [^.!?,]*)",
        "",
        compact,
        flags=re.IGNORECASE,
    )
    compact = re.sub(r"(?:,\s*)?(beautiful|brilliant|what a finish|clean finish)[.!?]?$", ".", compact, flags=re.IGNORECASE)
    compact = _repair_low_information_english(compact)
    filtered_sentences: list[str] = []
    for sentence in _split_sentences(compact, "en"):
        sentence = _repair_low_information_english(sentence)
        if re.search(r"[\u4e00-\u9fff]", sentence):
            continue
        if _is_low_information_action_en(sentence):
            continue
        if re.search(r"\b(?:ends as|after|before|for the|at the|with the)\.?$", sentence, flags=re.IGNORECASE):
            continue
        filtered_sentences.append(sentence)
    if filtered_sentences:
        compact = " ".join(filtered_sentences)
    first_safe_sentence = filtered_sentences[0] if filtered_sentences else ""
    compact = re.sub(r"\s{2,}", " ", compact).strip(" ,.")
    if focus_name:
        compact_sentences = _split_sentences(compact, "en")
        anchored_sentences = [
            sentence for sentence in compact_sentences
            if _starts_with_focus_name_en(sentence, focus_name)
        ]
        mentioned_sentences = [
            sentence for sentence in compact_sentences
            if _sentence_mentions_focus_name_en(sentence, focus_name)
        ]
        if anchored_sentences:
            compact = " ".join(anchored_sentences + [sentence for sentence in mentioned_sentences if sentence not in anchored_sentences])
        elif mentioned_sentences:
            compact = " ".join(mentioned_sentences)
    if not compact or _is_low_information_action_en(compact) or re.search(r"[\u4e00-\u9fff]", compact):
        compact = _style_specific_action_fallback_en(scene_info, style_id)
        compact = _repair_low_information_english(compact)
    visible_duration = float((timing.get("visible_duration_sec") or 0.0) or 0.0)
    clip_duration = float(clip_duration or 0.0)
    if available_seconds is not None and available_seconds > 0:
        budget_candidates = [float(available_seconds)]
        if visible_duration > 0:
            budget_candidates.append(visible_duration)
        if clip_duration > 0:
            budget_candidates.append(clip_duration)
        budget_source = min(budget_candidates)
    else:
        budget_source = visible_duration if visible_duration > 0 else clip_duration
    if budget_source < 3.2:
        budget_real = 2.2
    elif budget_source < 10:
        budget_real = min(max(budget_source * 0.52, 4.4), 6.0)
    else:
        budget_real = min(max(budget_source * 0.58, 6.4), 8.2)
    if style_id == "style3":
        budget_real *= 0.84
    elif style_id == "style2":
        budget_real *= 0.93
    budget = _style_specific_target_seconds(style_id, "en", budget_real)
    compact = _hard_cap_text_to_available_time(_ensure_sentence_ending(compact, "en"), budget, "en")
    compact = _repair_low_information_english(compact)
    if _english_action_stock_hits(compact):
        if first_safe_sentence and not _english_action_stock_hits(first_safe_sentence):
            preserved_sentence = _hard_cap_text_to_available_time(_ensure_sentence_ending(first_safe_sentence, "en"), budget, "en")
            preserved_sentence = _repair_low_information_english(preserved_sentence)
            if preserved_sentence and not _is_low_information_action_en(preserved_sentence):
                if not focus_name or _sentence_mentions_focus_name_en(preserved_sentence, focus_name):
                    compact = preserved_sentence
        replacement_candidates = [
            _style_specific_action_fallback_en(scene_info, style_id),
            _fallback_action_from_structured_analysis(scene_info, "en"),
        ]
        for candidate in replacement_candidates:
            candidate = _hard_cap_text_to_available_time(_ensure_sentence_ending(candidate, "en"), budget, "en")
            candidate = _repair_low_information_english(candidate)
            if not candidate or _is_low_information_action_en(candidate) or re.search(r"[\u4e00-\u9fff]", candidate):
                continue
            if focus_name and not _sentence_mentions_focus_name_en(candidate, focus_name):
                continue
            if not _english_action_stock_hits(candidate):
                compact = candidate
                break
    timing_only_fallback = ""
    exchanges = max(len(list(timing.get("crossing_offsets_sec") or [])) // 2, 0)
    if bool(timing.get("is_dink_rally")):
        timing_only_fallback = "A soft kitchen exchange develops first."
    elif exchanges >= 2:
        timing_only_fallback = "Both sides settle into a baseline exchange."
    elif int(timing.get("volley_count") or 0) >= 1:
        timing_only_fallback = "The battle jumps right up to the kitchen line."
    if compact.lower().strip() in {"the serve starts it.", "the serve starts it"} and timing_only_fallback:
        compact = _hard_cap_text_to_available_time(timing_only_fallback, budget, "en")
    if style_id == "style1":
        compact = re.sub(r"^They trade groundstrokes deep\.?$", "Both sides trade deep from the baseline.", compact, flags=re.IGNORECASE)
        compact = re.sub(r"^Both sides trade deep baseline shots\.?$", "Both sides trade deep from the baseline and the pace climbs.", compact, flags=re.IGNORECASE)
        compact = re.sub(r"^A soft dink drops at the kitchen line\.?$", "A soft dink lands at the kitchen line and the pressure jumps.", compact, flags=re.IGNORECASE)
    elif style_id == "style2":
        compact = re.sub(r"^Both sides trade measured baseline shots and build the point\.?$", "Both sides trade measured baseline shots and build the point patiently.", compact, flags=re.IGNORECASE)
    elif style_id == "style3":
        compact = re.sub(r"^A soft dink settles near the kitchen line\.?$", "A soft dink settles near the kitchen line and slows the exchange into control play.", compact, flags=re.IGNORECASE)
    if style_id == "style3":
        compact = re.sub(
            r"\ba tense dink exchange(?: near)?\.?$",
            "a tense dink exchange at the kitchen line.",
            compact,
            flags=re.IGNORECASE,
        )
        compact = re.sub(
            r"\ba soft dink exchange(?: near)?\.?$",
            "a soft dink exchange at the kitchen line.",
            compact,
            flags=re.IGNORECASE,
        )
    if _is_low_information_action_en(compact):
        fallback = _hard_cap_text_to_available_time(
            _ensure_sentence_ending(_style_specific_action_fallback_en(scene_info, style_id), "en"),
            budget,
            "en",
        )
        if fallback:
            compact = fallback
    compact = _repair_low_information_english(compact)
    if _is_low_information_action_en(compact):
        compact = _hard_cap_text_to_available_time(
            _ensure_sentence_ending(_fallback_action_from_structured_analysis(scene_info, "en"), "en"),
            budget,
            "en",
        )
        compact = _repair_low_information_english(compact)
    if re.search(r"[\u4e00-\u9fff]", compact):
        compact = _hard_cap_text_to_available_time(
            _ensure_sentence_ending(_style_specific_action_fallback_en(scene_info, style_id), "en"),
            budget,
            "en",
        )
    if focus_name and not _sentence_mentions_focus_name_en(compact, focus_name):
        compact = _hard_cap_text_to_available_time(
            _ensure_sentence_ending(_style_specific_action_fallback_en(scene_info, style_id), "en"),
            budget,
            "en",
        )
        compact = _repair_low_information_english(compact)
    if _english_action_stock_hits(compact):
        detemplated_fallback = _hard_cap_text_to_available_time(
            _ensure_sentence_ending(_fallback_action_from_structured_analysis(scene_info, "en"), "en"),
            budget,
            "en",
        )
        detemplated_fallback = _repair_low_information_english(detemplated_fallback)
        if detemplated_fallback and not _is_low_information_action_en(detemplated_fallback) and not _english_action_stock_hits(detemplated_fallback):
            if not focus_name or _sentence_mentions_focus_name_en(detemplated_fallback, focus_name):
                compact = detemplated_fallback
    compact = _emotion_boost_en(compact, style_id, available_seconds=budget + (0.35 if style_id == "style1" else 0.0))
    compact = _hard_cap_text_to_available_time(compact, budget + (0.35 if style_id == "style1" else 0.0), "en")
    compact = _repair_low_information_english(compact)
    return compact


def _build_facts_first_serve_clause(scene_info: dict, style_id: str, language: str) -> str:
    """Final style-aware serve clause builder for zh/en."""
    modules = scene_info.get("structured_fact") or {}
    broadcast_fact = scene_info.get("pickleball_broadcast_fact") or {}
    scorebook_fact = scene_info.get("scorebook_fact_debug") or {}
    server_name = str(
        modules.get("current_server_name")
        or broadcast_fact.get("scorebook_current_server_name")
        or scorebook_fact.get("current_server_name")
        or ""
    ).strip()
    if not server_name:
        return ""
    server_name = _display_name(server_name)
    seed = f"{scene_info.get('clip_path','')}-{style_id}-{language}-serve"
    if language == "zh":
        choices = STYLE_SPECIFIC_SERVE_CLAUSES_ZH.get(style_id) or STYLE_SPECIFIC_SERVE_CLAUSES_ZH["style1"]
        return _ensure_sentence_ending(_stable_pick(seed, choices).format(server=server_name), "zh")
    choices = STYLE_SPECIFIC_SERVE_CLAUSES_EN.get(style_id) or STYLE_SPECIFIC_SERVE_CLAUSES_EN["style1"]
    return _ensure_sentence_ending(_stable_pick(seed, choices).format(server=server_name), "en")




FINAL_STYLE1_EMOTION_TOKENS_ZH = ("漂亮", "精彩", "真敢打", "打出来了", "太果断了", "真硬")
FINAL_STYLE1_EMOTION_TOKENS_EN = (
    "what a finish",
    "that is clean",
    "there it is",
    "beautifully",
    "clean finish",
    "beautiful touch",
    "beautiful hands",
    "what a pickup",
    "lovely reset",
    "beautiful shot",
)


def _final_has_emotion_token_zh(text: str) -> bool:
    return any(token in str(text or "") for token in FINAL_STYLE1_EMOTION_TOKENS_ZH)


def _final_has_emotion_token_en(text: str) -> bool:
    lowered = str(text or "").lower()
    return any(token in lowered for token in FINAL_STYLE1_EMOTION_TOKENS_EN)


def _derive_score_context_en(scene_info: dict, winner_name: str) -> dict[str, Any]:
    """Derive a small score-state summary for English score-aware outcome lines."""
    modules = scene_info.get("structured_fact") or {}
    scorebook_fact = scene_info.get("scorebook_fact_debug") or {}
    before_state = scene_info.get("scorebook_state_before") or {}
    after_state = scene_info.get("scorebook_state_after") or {}
    delta_debug = scorebook_fact.get("score_delta_debug") or {}
    before = delta_debug.get("before") if isinstance(delta_debug.get("before"), dict) else {}
    after = delta_debug.get("after") if isinstance(delta_debug.get("after"), dict) else {}
    players = {}
    if isinstance(after_state.get("players"), dict):
        players = after_state.get("players") or {}
    elif isinstance(before_state.get("players"), dict):
        players = before_state.get("players") or {}

    winner_slot = str(modules.get("winner_player_slot") or scorebook_fact.get("winner_player_slot") or "").strip()
    if winner_slot not in {"p1", "p2"} and winner_name:
        for slot in ("p1", "p2"):
            slot_name = _display_name(str(players.get(slot) or "").strip())
            if slot_name and slot_name == winner_name:
                winner_slot = slot
                break
    loser_slot = "p1" if winner_slot == "p2" else "p2" if winner_slot == "p1" else ""

    if winner_slot not in {"p1", "p2"} or loser_slot not in {"p1", "p2"}:
        return {
            "winner_slot": winner_slot,
            "winner_before": None,
            "winner_after": None,
            "loser_before": None,
            "loser_after": None,
            "lead_before": None,
            "lead_after": None,
            "draws_level": False,
            "moves_ahead": False,
            "extends_lead": False,
            "cuts_deficit": False,
            "comeback_to_level": False,
            "comeback_to_lead": False,
        }

    winner_before = _safe_int(before.get(winner_slot), -999)
    winner_after = _safe_int(after.get(winner_slot), -999)
    loser_before = _safe_int(before.get(loser_slot), -999)
    loser_after = _safe_int(after.get(loser_slot), -999)
    if min(winner_before, winner_after, loser_before, loser_after) < 0:
        return {
            "winner_slot": winner_slot,
            "winner_before": None,
            "winner_after": None,
            "loser_before": None,
            "loser_after": None,
            "lead_before": None,
            "lead_after": None,
            "draws_level": False,
            "moves_ahead": False,
            "extends_lead": False,
            "cuts_deficit": False,
            "comeback_to_level": False,
            "comeback_to_lead": False,
        }

    lead_before = winner_before - loser_before
    lead_after = winner_after - loser_after
    comeback_to_level = lead_before <= -2 and lead_after == 0
    comeback_to_lead = lead_before <= -2 and lead_after > 0

    return {
        "winner_slot": winner_slot,
        "winner_before": winner_before,
        "winner_after": winner_after,
        "loser_before": loser_before,
        "loser_after": loser_after,
        "lead_before": lead_before,
        "lead_after": lead_after,
        "draws_level": lead_before < 0 and lead_after == 0,
        "moves_ahead": lead_before <= 0 and lead_after > 0,
        "extends_lead": lead_before > 0 and lead_after > lead_before,
        "cuts_deficit": lead_before < 0 and lead_after < 0 and lead_after > lead_before,
        "comeback_to_level": comeback_to_level,
        "comeback_to_lead": comeback_to_lead,
    }


def _build_score_context_line_en(
    scene_info: dict,
    winner_name: str,
    score_text_en: str,
    *,
    side_out_flag: bool = False,
    style_id: str = "style1",
    minimal: bool = False,
) -> str:
    """Turn scorebook deltas into short, score-first English closes."""
    if not winner_name or not score_text_en:
        return ""
    context = _derive_score_context_en(scene_info, winner_name)
    draws_level = bool(context.get("draws_level"))
    moves_ahead = bool(context.get("moves_ahead"))
    extends_lead = bool(context.get("extends_lead"))
    cuts_deficit = bool(context.get("cuts_deficit"))
    comeback_to_level = bool(context.get("comeback_to_level"))
    comeback_to_lead = bool(context.get("comeback_to_lead"))
    style_key = style_id if style_id in {"style1", "style2", "style3"} else "style2"

    def choose(tag: str, style1_variants: list[str], style2_variants: list[str], style3_variants: list[str]) -> str:
        table = {
            "style1": style1_variants,
            "style2": style2_variants,
            "style3": style3_variants,
        }
        variants = table.get(style_key) or style2_variants
        return _stable_pick(f"{scene_info.get('clip_path','')}-{style_key}-{tag}", variants)

    if minimal:
        if side_out_flag:
            if comeback_to_lead:
                return choose(
                    "score-min-sideout-comeback-lead",
                    [
                        f"{winner_name} snatches the side out and goes ahead at {score_text_en}.",
                        f"{winner_name} rips the serve back and turns it around at {score_text_en}.",
                        f"{winner_name} jumps in front with the side out at {score_text_en}.",
                    ],
                    [
                        f"{winner_name} wins the side out and moves ahead at {score_text_en}.",
                        f"{winner_name} takes the serve back and goes in front at {score_text_en}.",
                        f"{winner_name} gets the side out and turns it around at {score_text_en}.",
                    ],
                    [
                        f"{winner_name} secures the side out and takes the lead at {score_text_en}.",
                        f"{winner_name} wins the serve back and flips the scoreboard at {score_text_en}.",
                        f"{winner_name} takes over the serve and moves ahead at {score_text_en}.",
                    ],
                )
            if comeback_to_level or draws_level:
                return choose(
                    "score-min-sideout-level",
                    [
                        f"{winner_name} steals the side out and levels it at {score_text_en}.",
                        f"{winner_name} grabs the serve back and ties it at {score_text_en}.",
                        f"{winner_name} gets the side out and pulls even at {score_text_en}.",
                    ],
                    [
                        f"{winner_name} wins the side out and pulls even at {score_text_en}.",
                        f"{winner_name} takes the serve back and levels it at {score_text_en}.",
                        f"{winner_name} gets the side out and draws level at {score_text_en}.",
                    ],
                    [
                        f"{winner_name} secures the side out and brings it level at {score_text_en}.",
                        f"{winner_name} wins the serve back and restores parity at {score_text_en}.",
                        f"{winner_name} takes over the serve and draws level at {score_text_en}.",
                    ],
                )
            if moves_ahead:
                return choose(
                    "score-min-sideout-ahead",
                    [
                        f"{winner_name} grabs the side out and edges ahead at {score_text_en}.",
                        f"{winner_name} takes the serve back and noses in front at {score_text_en}.",
                        f"{winner_name} snatches the serve and gets ahead at {score_text_en}.",
                    ],
                    [
                        f"{winner_name} wins the side out and moves in front at {score_text_en}.",
                        f"{winner_name} takes the serve back and edges ahead at {score_text_en}.",
                        f"{winner_name} gets the side out and is in front at {score_text_en}.",
                    ],
                    [
                        f"{winner_name} secures the side out and moves in front at {score_text_en}.",
                        f"{winner_name} wins the serve back and establishes the lead at {score_text_en}.",
                        f"{winner_name} takes over the serve and edges in front at {score_text_en}.",
                    ],
                )
            if extends_lead:
                return choose(
                    "score-min-sideout-extends",
                    [
                        f"{winner_name} wins the side out and opens it up at {score_text_en}.",
                        f"{winner_name} snatches the serve back and stretches it to {score_text_en}.",
                        f"{winner_name} grabs the side out and adds daylight at {score_text_en}.",
                    ],
                    [
                        f"{winner_name} wins the side out and stretches the lead to {score_text_en}.",
                        f"{winner_name} takes the serve back and pushes the margin to {score_text_en}.",
                        f"{winner_name} grabs the side out and stays up at {score_text_en}.",
                    ],
                    [
                        f"{winner_name} secures the side out and builds the lead to {score_text_en}.",
                        f"{winner_name} wins the serve back and extends the cushion to {score_text_en}.",
                        f"{winner_name} takes over the serve and stays clear at {score_text_en}.",
                    ],
                )
            if cuts_deficit:
                return choose(
                    "score-min-sideout-cuts",
                    [
                        f"{winner_name} gets the side out and claws one back at {score_text_en}.",
                        f"{winner_name} takes the serve back and trims it to {score_text_en}.",
                        f"{winner_name} snatches the serve and chips away to {score_text_en}.",
                    ],
                    [
                        f"{winner_name} wins the side out and trims it to {score_text_en}.",
                        f"{winner_name} takes the serve back and pulls one back to {score_text_en}.",
                        f"{winner_name} gets the side out and narrows it to {score_text_en}.",
                    ],
                    [
                        f"{winner_name} secures the side out and cuts into it at {score_text_en}.",
                        f"{winner_name} wins the serve back and reduces the gap at {score_text_en}.",
                        f"{winner_name} takes over the serve and pulls one back at {score_text_en}.",
                    ],
                )
            return choose(
                "score-min-sideout-neutral",
                [
                    f"{winner_name} wins the side out and serves next at {score_text_en}.",
                    f"{winner_name} gets the serve back and goes again at {score_text_en}.",
                    f"{winner_name} takes the side out and serves at {score_text_en}.",
                ],
                [
                    f"{winner_name} wins the side out and will serve at {score_text_en}.",
                    f"{winner_name} takes the serve back and serves next at {score_text_en}.",
                    f"{winner_name} gets the side out and goes back on serve at {score_text_en}.",
                ],
                [
                    f"{winner_name} secures the side out and serves next at {score_text_en}.",
                    f"{winner_name} takes over the serve at {score_text_en}.",
                    f"{winner_name} wins the serve back and resumes on serve at {score_text_en}.",
                ],
            )

        if comeback_to_lead:
            return choose(
                "score-min-comeback-lead",
                [
                    f"{winner_name} turns it around to {score_text_en}.",
                    f"{winner_name} storms back in front at {score_text_en}.",
                    f"{winner_name} swings it back to {score_text_en}.",
                ],
                [
                    f"{winner_name} turns it around to {score_text_en}.",
                    f"{winner_name} completes the swing and moves in front at {score_text_en}.",
                    f"{winner_name} comes all the way back to lead at {score_text_en}.",
                ],
                [
                    f"{winner_name} completes the turnaround at {score_text_en}.",
                    f"{winner_name} flips the scoreboard and leads at {score_text_en}.",
                    f"{winner_name} works back in front at {score_text_en}.",
                ],
            )
        if comeback_to_level or draws_level:
            return choose(
                "score-min-level",
                [
                    f"{winner_name} ties it at {score_text_en}.",
                    f"{winner_name} pulls even at {score_text_en}.",
                    f"{winner_name} squares it at {score_text_en}.",
                ],
                [
                    f"{winner_name} even at {score_text_en}.",
                    f"{winner_name} pulls even at {score_text_en}.",
                    f"{winner_name} draws level at {score_text_en}.",
                ],
                [
                    f"{winner_name} brings it level at {score_text_en}.",
                    f"{winner_name} restores parity at {score_text_en}.",
                    f"{winner_name} draws it even at {score_text_en}.",
                ],
            )
        if moves_ahead:
            return choose(
                "score-min-ahead",
                [
                    f"{winner_name} jumps ahead at {score_text_en}.",
                    f"{winner_name} edges in front at {score_text_en}.",
                    f"{winner_name} gets the nose ahead at {score_text_en}.",
                ],
                [
                    f"{winner_name} goes ahead at {score_text_en}.",
                    f"{winner_name} moves in front at {score_text_en}.",
                    f"{winner_name} edges ahead at {score_text_en}.",
                ],
                [
                    f"{winner_name} moves in front at {score_text_en}.",
                    f"{winner_name} establishes the lead at {score_text_en}.",
                    f"{winner_name} shades ahead at {score_text_en}.",
                ],
            )
        if extends_lead:
            return choose(
                "score-min-extends",
                [
                    f"{winner_name} opens it up to {score_text_en}.",
                    f"{winner_name} pushes it wider at {score_text_en}.",
                    f"{winner_name} stretches it out to {score_text_en}.",
                ],
                [
                    f"{winner_name} stretches the lead to {score_text_en}.",
                    f"{winner_name} opens the margin to {score_text_en}.",
                    f"{winner_name} makes the lead {score_text_en}.",
                ],
                [
                    f"{winner_name} extends the advantage to {score_text_en}.",
                    f"{winner_name} builds the margin to {score_text_en}.",
                    f"{winner_name} adds separation at {score_text_en}.",
                ],
            )
        if cuts_deficit:
            return choose(
                "score-min-cuts",
                [
                    f"{winner_name} chips it back to {score_text_en}.",
                    f"{winner_name} trims it to {score_text_en}.",
                    f"{winner_name} claws one back to {score_text_en}.",
                ],
                [
                    f"{winner_name} cuts it to {score_text_en}.",
                    f"{winner_name} trims it to {score_text_en}.",
                    f"{winner_name} pulls one back to {score_text_en}.",
                ],
                [
                    f"{winner_name} narrows it to {score_text_en}.",
                    f"{winner_name} cuts into the gap at {score_text_en}.",
                    f"{winner_name} works one back at {score_text_en}.",
                ],
            )
        return choose(
            "score-min-neutral",
            [
                f"{winner_name} puts it at {score_text_en}.",
                f"{winner_name} makes it {score_text_en}.",
                f"{winner_name} moves it to {score_text_en}.",
            ],
            [
                f"{winner_name} makes it {score_text_en}.",
                f"{winner_name} moves it to {score_text_en}.",
                f"{winner_name} takes it to {score_text_en}.",
            ],
            [
                f"{winner_name} pushes it to {score_text_en}.",
                f"{winner_name} moves the score to {score_text_en}.",
                f"{winner_name} sets it at {score_text_en}.",
            ],
        )

    if side_out_flag:
        if comeback_to_lead:
            return choose(
                "score-sideout-comeback-lead",
                [
                    f"{winner_name} rips the serve back and turns it around at {score_text_en}.",
                    f"{winner_name} snatches the side out and jumps in front at {score_text_en}.",
                ],
                [
                    f"{winner_name} wins the serve back and turns it around at {score_text_en}.",
                    f"{winner_name} takes the serve back and flips it around at {score_text_en}.",
                ],
                [
                    f"{winner_name} secures the serve back and flips the scoreboard at {score_text_en}.",
                    f"{winner_name} takes over the serve and turns the match in front at {score_text_en}.",
                ],
            )
        if comeback_to_level or draws_level:
            return choose(
                "score-sideout-level",
                [
                    f"{winner_name} grabs the serve back and ties it at {score_text_en}.",
                    f"{winner_name} steals the side out and levels it at {score_text_en}.",
                ],
                [
                    f"{winner_name} wins the serve back and levels it at {score_text_en}.",
                    f"{winner_name} takes the serve back and brings it level at {score_text_en}.",
                ],
                [
                    f"{winner_name} secures the serve back and restores parity at {score_text_en}.",
                    f"{winner_name} takes over the serve and draws level at {score_text_en}.",
                ],
            )
        if moves_ahead:
            return choose(
                "score-sideout-ahead",
                [
                    f"{winner_name} grabs the serve back and edges ahead at {score_text_en}.",
                    f"{winner_name} snatches the side out and jumps in front at {score_text_en}.",
                ],
                [
                    f"{winner_name} wins the serve back and moves ahead at {score_text_en}.",
                    f"{winner_name} takes the serve back and pushes in front at {score_text_en}.",
                ],
                [
                    f"{winner_name} secures the serve back and moves in front at {score_text_en}.",
                    f"{winner_name} takes over the serve and establishes the lead at {score_text_en}.",
                ],
            )
        if extends_lead:
            return choose(
                "score-sideout-extends",
                [
                    f"{winner_name} wins the serve back and opens it up at {score_text_en}.",
                    f"{winner_name} snatches the side out and adds daylight at {score_text_en}.",
                ],
                [
                    f"{winner_name} wins the serve back and stretches it to {score_text_en}.",
                    f"{winner_name} takes the serve back and grows the margin to {score_text_en}.",
                ],
                [
                    f"{winner_name} secures the serve back and extends the cushion to {score_text_en}.",
                    f"{winner_name} takes over the serve and builds the lead to {score_text_en}.",
                ],
            )
        if cuts_deficit:
            return choose(
                "score-sideout-cuts",
                [
                    f"{winner_name} wins the serve back and claws one back at {score_text_en}.",
                    f"{winner_name} grabs the side out and trims it to {score_text_en}.",
                ],
                [
                    f"{winner_name} wins the serve back and trims it to {score_text_en}.",
                    f"{winner_name} takes the serve back and cuts the gap to {score_text_en}.",
                ],
                [
                    f"{winner_name} secures the serve back and reduces the gap at {score_text_en}.",
                    f"{winner_name} takes over the serve and cuts into it at {score_text_en}.",
                ],
            )
        return choose(
            "score-sideout-neutral",
            [
                f"{winner_name} wins the serve back and serves next at {score_text_en}.",
                f"{winner_name} gets the side out and goes again at {score_text_en}.",
            ],
            [
                f"{winner_name} wins the serve back and will serve at {score_text_en}.",
                f"{winner_name} takes the serve back and serves next at {score_text_en}.",
            ],
            [
                f"{winner_name} secures the serve back and resumes on serve at {score_text_en}.",
                f"{winner_name} takes over the serve at {score_text_en}.",
            ],
        )

    if comeback_to_lead:
        return choose(
            "score-normal-comeback-lead",
            [
                f"{winner_name} turns it around at {score_text_en}.",
                f"{winner_name} storms back in front at {score_text_en}.",
            ],
            [
                f"{winner_name} turns it around at {score_text_en}.",
                f"{winner_name} completes the comeback and moves in front at {score_text_en}.",
            ],
            [
                f"{winner_name} completes the turnaround at {score_text_en}.",
                f"{winner_name} flips the scoreboard and moves in front at {score_text_en}.",
            ],
        )
    if comeback_to_level or draws_level:
        return choose(
            "score-normal-level",
            [
                f"{winner_name} ties it at {score_text_en}.",
                f"{winner_name} pulls even at {score_text_en}.",
            ],
            [
                f"{winner_name} draws level at {score_text_en}.",
                f"{winner_name} pulls even at {score_text_en}.",
            ],
            [
                f"{winner_name} restores parity at {score_text_en}.",
                f"{winner_name} brings it level at {score_text_en}.",
            ],
        )
    if moves_ahead:
        return choose(
            "score-normal-ahead",
            [
                f"{winner_name} jumps ahead at {score_text_en}.",
                f"{winner_name} edges in front at {score_text_en}.",
            ],
            [
                f"{winner_name} goes ahead at {score_text_en}.",
                f"{winner_name} moves in front at {score_text_en}.",
            ],
            [
                f"{winner_name} establishes the lead at {score_text_en}.",
                f"{winner_name} moves in front at {score_text_en}.",
            ],
        )
    if extends_lead:
        return choose(
            "score-normal-extends",
            [
                f"{winner_name} opens it up to {score_text_en}.",
                f"{winner_name} stretches it out to {score_text_en}.",
                f"{winner_name} adds daylight at {score_text_en}.",
            ],
            [
                f"{winner_name} extends the lead to {score_text_en}.",
                f"{winner_name} grows the margin to {score_text_en}.",
                f"{winner_name} opens more daylight at {score_text_en}.",
            ],
            [
                f"{winner_name} extends the advantage to {score_text_en}.",
                f"{winner_name} builds the margin to {score_text_en}.",
                f"{winner_name} creates more separation at {score_text_en}.",
            ],
        )
    if cuts_deficit:
        return choose(
            "score-normal-cuts",
            [
                f"{winner_name} claws one back at {score_text_en}.",
                f"{winner_name} chips it down to {score_text_en}.",
                f"{winner_name} trims it to {score_text_en}.",
            ],
            [
                f"{winner_name} cuts the gap to {score_text_en}.",
                f"{winner_name} trims it back to {score_text_en}.",
                f"{winner_name} pulls one back to {score_text_en}.",
            ],
            [
                f"{winner_name} reduces the deficit at {score_text_en}.",
                f"{winner_name} cuts into the gap at {score_text_en}.",
                f"{winner_name} pulls one back to {score_text_en}.",
            ],
        )
    return choose(
        "score-normal-neutral",
        [
            f"{winner_name} puts it at {score_text_en}.",
            f"{winner_name} pushes it to {score_text_en}.",
            f"{winner_name} makes it {score_text_en}.",
        ],
        [
            f"{winner_name} moves it to {score_text_en}.",
            f"{winner_name} pushes the score to {score_text_en}.",
            f"{winner_name} makes it {score_text_en}.",
        ],
        [
            f"{winner_name} moves the score to {score_text_en}.",
            f"{winner_name} sets it at {score_text_en}.",
            f"{winner_name} pushes it to {score_text_en}.",
        ],
    )


def _build_score_fit_candidates_en(
    scene_info: dict,
    style_id: str = "style1",
) -> list[str]:
    """Build a shortest-first English score line ladder for TTS fitting."""
    modules = scene_info.get("structured_fact") or {}
    winner_name = _display_name(str(modules.get("winner_player_name") or "").strip())
    score_after_text = str(modules.get("score_after_text") or "").strip()
    score_text_en = _normalize_score_text_en(score_after_text)
    side_out_flag = bool(modules.get("side_out_flag"))
    if not winner_name or not score_text_en:
        return []

    context = _derive_score_context_en(scene_info, winner_name)
    draws_level = bool(context.get("draws_level"))
    moves_ahead = bool(context.get("moves_ahead"))
    extends_lead = bool(context.get("extends_lead"))
    cuts_deficit = bool(context.get("cuts_deficit"))
    comeback_to_level = bool(context.get("comeback_to_level"))
    comeback_to_lead = bool(context.get("comeback_to_lead"))
    style_key = style_id if style_id in {"style1", "style2", "style3"} else "style2"

    variants: list[str] = []

    def add(*items: str) -> None:
        for item in items:
            item = _ensure_sentence_ending(str(item or "").strip(), "en")
            if item and item not in variants:
                variants.append(item)

    add(
        _build_score_context_line_en(
            scene_info,
            winner_name,
            score_text_en,
            side_out_flag=side_out_flag,
            style_id=style_key,
            minimal=True,
        )
    )

    if side_out_flag:
        if comeback_to_lead:
            if style_key == "style1":
                add(
                    f"{winner_name} ahead at {score_text_en}.",
                    f"{winner_name} back on serve at {score_text_en}.",
                    f"{winner_name} turns it around on the side out at {score_text_en}.",
                )
            elif style_key == "style3":
                add(
                    f"{winner_name} leads on the side out at {score_text_en}.",
                    f"{winner_name} resumes on serve at {score_text_en}.",
                    f"{winner_name} flips the scoreboard on the side out at {score_text_en}.",
                )
            else:
                add(
                    f"{winner_name} ahead at {score_text_en}.",
                    f"{winner_name} serves at {score_text_en}.",
                    f"{winner_name} takes the serve back and goes ahead at {score_text_en}.",
                )
        elif comeback_to_level or draws_level:
            if style_key == "style1":
                add(
                    f"{winner_name} level at {score_text_en}.",
                    f"{winner_name} back on serve at {score_text_en}.",
                    f"{winner_name} ties it on the side out at {score_text_en}.",
                )
            elif style_key == "style3":
                add(
                    f"{winner_name} level on the side out at {score_text_en}.",
                    f"{winner_name} resumes on serve at {score_text_en}.",
                    f"{winner_name} restores parity on the side out at {score_text_en}.",
                )
            else:
                add(
                    f"{winner_name} level at {score_text_en}.",
                    f"{winner_name} serves at {score_text_en}.",
                    f"{winner_name} takes the serve back and pulls even at {score_text_en}.",
                )
        elif moves_ahead:
            if style_key == "style1":
                add(
                    f"{winner_name} ahead at {score_text_en}.",
                    f"{winner_name} back on serve at {score_text_en}.",
                    f"{winner_name} edges ahead on the side out at {score_text_en}.",
                )
            elif style_key == "style3":
                add(
                    f"{winner_name} in front on the side out at {score_text_en}.",
                    f"{winner_name} resumes on serve at {score_text_en}.",
                    f"{winner_name} establishes the lead with the side out at {score_text_en}.",
                )
            else:
                add(
                    f"{winner_name} ahead at {score_text_en}.",
                    f"{winner_name} serves at {score_text_en}.",
                    f"{winner_name} takes the serve back and moves in front at {score_text_en}.",
                )
        elif extends_lead:
            if style_key == "style1":
                add(
                    f"{winner_name} up at {score_text_en}.",
                    f"{winner_name} back on serve at {score_text_en}.",
                    f"{winner_name} opens it up on the side out at {score_text_en}.",
                )
            elif style_key == "style3":
                add(
                    f"{winner_name} clear on the side out at {score_text_en}.",
                    f"{winner_name} resumes on serve at {score_text_en}.",
                    f"{winner_name} extends the cushion with the side out at {score_text_en}.",
                )
            else:
                add(
                    f"{winner_name} up at {score_text_en}.",
                    f"{winner_name} serves at {score_text_en}.",
                    f"{winner_name} takes the serve back and stretches the lead to {score_text_en}.",
                )
        elif cuts_deficit:
            if style_key == "style1":
                add(
                    f"{winner_name} serves at {score_text_en}.",
                    f"{winner_name} claws one back to {score_text_en}.",
                    f"{winner_name} back on serve at {score_text_en}.",
                )
            elif style_key == "style3":
                add(
                    f"{winner_name} resumes on serve at {score_text_en}.",
                    f"{winner_name} reduces the gap on the side out at {score_text_en}.",
                    f"{winner_name} takes over the serve at {score_text_en}.",
                )
            else:
                add(
                    f"{winner_name} serves at {score_text_en}.",
                    f"{winner_name} trims it to {score_text_en}.",
                    f"{winner_name} takes the serve back and pulls one back to {score_text_en}.",
                )
        else:
            if style_key == "style1":
                add(
                    f"{winner_name} serves at {score_text_en}.",
                    f"{winner_name} back on serve at {score_text_en}.",
                    f"{winner_name} takes the side out at {score_text_en}.",
                )
            elif style_key == "style3":
                add(
                    f"{winner_name} resumes on serve at {score_text_en}.",
                    f"{winner_name} takes over the serve at {score_text_en}.",
                    f"{winner_name} secures the side out at {score_text_en}.",
                )
            else:
                add(
                    f"{winner_name} serves at {score_text_en}.",
                    f"{winner_name} back on serve at {score_text_en}.",
                    f"{winner_name} takes the serve back and serves next at {score_text_en}.",
                )
        add(f"{winner_name} at {score_text_en}.")
        return variants

    if comeback_to_lead:
        if style_key == "style1":
            add(
                f"{winner_name} ahead at {score_text_en}.",
                f"{winner_name} turns it around to {score_text_en}.",
                f"{winner_name} storms back in front at {score_text_en}.",
            )
        elif style_key == "style3":
            add(
                f"{winner_name} leads at {score_text_en}.",
                f"{winner_name} completes the turnaround at {score_text_en}.",
                f"{winner_name} flips the scoreboard at {score_text_en}.",
            )
        else:
            add(
                f"{winner_name} ahead at {score_text_en}.",
                f"{winner_name} turns it around to {score_text_en}.",
                f"{winner_name} comes all the way back to lead at {score_text_en}.",
            )
    elif comeback_to_level or draws_level:
        if style_key == "style1":
            add(
                f"{winner_name} level at {score_text_en}.",
                f"{winner_name} ties it at {score_text_en}.",
                f"{winner_name} pulls even at {score_text_en}.",
            )
        elif style_key == "style3":
            add(
                f"{winner_name} level at {score_text_en}.",
                f"{winner_name} restores parity at {score_text_en}.",
                f"{winner_name} brings it level at {score_text_en}.",
            )
        else:
            add(
                f"{winner_name} level at {score_text_en}.",
                f"{winner_name} even at {score_text_en}.",
                f"{winner_name} pulls even at {score_text_en}.",
            )
    elif moves_ahead:
        if style_key == "style1":
            add(
                f"{winner_name} ahead at {score_text_en}.",
                f"{winner_name} jumps ahead at {score_text_en}.",
                f"{winner_name} edges in front at {score_text_en}.",
            )
        elif style_key == "style3":
            add(
                f"{winner_name} leads at {score_text_en}.",
                f"{winner_name} establishes the lead at {score_text_en}.",
                f"{winner_name} moves in front at {score_text_en}.",
            )
        else:
            add(
                f"{winner_name} ahead at {score_text_en}.",
                f"{winner_name} goes ahead at {score_text_en}.",
                f"{winner_name} moves in front at {score_text_en}.",
            )
    elif extends_lead:
        if style_key == "style1":
            add(
                f"{winner_name} up at {score_text_en}.",
                f"{winner_name} opens it up to {score_text_en}.",
                f"{winner_name} stretches it out to {score_text_en}.",
            )
        elif style_key == "style3":
            add(
                f"{winner_name} clear at {score_text_en}.",
                f"{winner_name} extends the advantage to {score_text_en}.",
                f"{winner_name} builds the margin to {score_text_en}.",
            )
        else:
            add(
                f"{winner_name} up at {score_text_en}.",
                f"{winner_name} makes it {score_text_en}.",
                f"{winner_name} stretches the lead to {score_text_en}.",
            )
    elif cuts_deficit:
        if style_key == "style1":
            add(
                f"{winner_name} at {score_text_en}.",
                f"{winner_name} claws one back to {score_text_en}.",
                f"{winner_name} trims it to {score_text_en}.",
            )
        elif style_key == "style3":
            add(
                f"{winner_name} at {score_text_en}.",
                f"{winner_name} reduces the deficit at {score_text_en}.",
                f"{winner_name} cuts into the gap at {score_text_en}.",
            )
        else:
            add(
                f"{winner_name} at {score_text_en}.",
                f"{winner_name} makes it {score_text_en}.",
                f"{winner_name} trims it to {score_text_en}.",
                f"{winner_name} pulls one back to {score_text_en}.",
            )
    else:
        if style_key == "style1":
            add(
                f"{winner_name} at {score_text_en}.",
                f"{winner_name} makes it {score_text_en}.",
                f"{winner_name} puts it at {score_text_en}.",
            )
        elif style_key == "style3":
            add(
                f"{winner_name} at {score_text_en}.",
                f"{winner_name} sets it at {score_text_en}.",
                f"{winner_name} moves the score to {score_text_en}.",
            )
        else:
            add(
                f"{winner_name} at {score_text_en}.",
                f"{winner_name} makes it {score_text_en}.",
                f"{winner_name} moves it to {score_text_en}.",
            )
    return variants
def _build_outcome_text(scene_info: dict, style_id: str, language: str, include_score: bool = True) -> str:
    """Final outcome builder: prefer score-aware, less repetitive closes in zh/en."""
    modules = scene_info.get("structured_fact") or {}
    winner_name = _display_name(str(modules.get("winner_player_name") or "").strip())
    next_server_name = _display_name(str(modules.get("next_server_name") or "").strip())
    score_after_text = str(modules.get("score_after_text") or "").strip()
    side_out_flag = bool(modules.get("side_out_flag"))
    is_game_point = bool(modules.get("is_game_point"))
    is_match_point = bool(modules.get("is_match_point"))
    is_game_won = bool(modules.get("is_game_won"))
    is_match_won = bool(modules.get("is_match_won"))
    seed = f"{scene_info.get('clip_path','')}-{style_id}-{language}-outcome-final"

    if language == "zh":
        score_text_zh = _format_score_text_zh(score_after_text) if include_score and score_after_text else ""
        score_tail_zh = f"，比分来到{score_text_zh}" if score_text_zh else ""
        if is_match_won and winner_name:
            variants = [
                f"太精彩了，{winner_name}直接把比赛收掉了{score_tail_zh}",
                f"{winner_name}就在这里把整场比赛带走了{score_tail_zh}",
            ]
            return _ensure_sentence_ending(_stable_pick(seed + "-match-won", variants), "zh")
        if is_game_won and winner_name:
            variants = [
                f"{winner_name}把这一局带走了{score_tail_zh}",
                f"这一局就在这里定下来，{winner_name}先收住了{score_tail_zh}",
            ]
            return _ensure_sentence_ending(_stable_pick(seed + "-game-won", variants), "zh")
        if is_match_point and winner_name:
            variants = [
                f"赛点这一拍顶住了，{winner_name}直接兑现{score_tail_zh}",
                f"{winner_name}扛住赛点压力，把比分带到{score_text_zh}" if score_text_zh else f"{winner_name}扛住赛点压力，把这一分打出来了",
            ]
            return _ensure_sentence_ending(_stable_pick(seed + "-match-point", variants), "zh")
        if is_game_point and winner_name:
            variants = [
                f"局点这一拍很硬，{winner_name}把它打出来了{score_tail_zh}",
                f"{winner_name}咬住局点，比分来到{score_text_zh}" if score_text_zh else f"{winner_name}咬住局点，把这一分收住了",
            ]
            return _ensure_sentence_ending(_stable_pick(seed + "-game-point", variants), "zh")
        if side_out_flag and winner_name and next_server_name == winner_name:
            if style_id == "style1":
                variants = [
                    f"{winner_name}把发球权换回来了{score_tail_zh}",
                    f"精彩，{winner_name}把发球权拿回自己手里{score_tail_zh}",
                    f"{winner_name}把这口气顶住，发球权也回来了{score_tail_zh}",
                ]
            elif style_id == "style3":
                variants = [
                    f"{winner_name}把收口处理完整了，发球权也换了过来{score_tail_zh}",
                    f"{winner_name}在最后一板上的处理更扎实，发球权顺势回来了{score_tail_zh}",
                ]
            else:
                variants = [
                    f"{winner_name}把发球权稳稳拿回来了{score_tail_zh}",
                    f"{winner_name}这一分处理到位，发球权换了过来{score_tail_zh}",
                ]
            return _ensure_sentence_ending(_stable_pick(seed + "-sideout", variants), "zh")
        if winner_name:
            if style_id == "style1":
                variants = [
                    f"{winner_name}就在这里打成了{score_tail_zh}",
                    f"{winner_name}把比分带到{score_text_zh}" if score_text_zh else f"{winner_name}把这一下收住了",
                    f"{winner_name}抓住这一拍，直接兑现{score_tail_zh}",
                ]
            elif style_id == "style3":
                variants = [
                    f"{winner_name}把最后一板处理得更完整{score_tail_zh}",
                    f"{winner_name}在收口这一下上的质量更高{score_tail_zh}",
                    f"{winner_name}把这一回合的终结做扎实了{score_tail_zh}",
                ]
            else:
                variants = [
                    f"{winner_name}把比分带到{score_text_zh}" if score_text_zh else f"{winner_name}把这一分稳稳收住了",
                    f"{winner_name}这一分处理更稳{score_tail_zh}",
                    f"{winner_name}把最后这一下处理到位了{score_tail_zh}",
                ]
            return _ensure_sentence_ending(_stable_pick(seed + "-normal", variants), "zh")
        if next_server_name and side_out_flag:
            return _ensure_sentence_ending(f"这一分过后，发球权回到{next_server_name}手里。", "zh")
        if score_text_zh:
            return _ensure_sentence_ending(f"这一分定下来，比分来到{score_text_zh}。", "zh")
        return _ensure_sentence_ending("这一分定下来了。", "zh")

    score_text_en = _normalize_score_text_en(score_after_text) if include_score and score_after_text else ""
    score_line_en = _build_score_context_line_en(
        scene_info,
        winner_name,
        score_text_en,
        side_out_flag=side_out_flag,
        style_id=style_id,
        minimal=False,
    ) if score_text_en else ""
    if is_match_won and winner_name:
        variants = [
            f"{winner_name} cashes in match point and shuts the match down at {score_text_en}." if score_text_en else f"{winner_name} cashes in match point and shuts the match down.",
            f"{winner_name} converts match point and closes the match out at {score_text_en}." if score_text_en else f"{winner_name} converts match point and closes the match out.",
            f"{winner_name} slams the door on the match at {score_text_en}." if score_text_en else f"{winner_name} slams the door on the match.",
        ]
        return _stable_pick(seed + "-match-won", variants)
    if is_game_won and winner_name:
        variants = [
            f"{winner_name} cashes in game point and seals the game at {score_text_en}." if score_text_en else f"{winner_name} cashes in game point and seals the game.",
            f"{winner_name} converts game point and closes the game out at {score_text_en}." if score_text_en else f"{winner_name} converts game point and closes the game out.",
            f"{winner_name} locks the game down at {score_text_en}." if score_text_en else f"{winner_name} locks the game down.",
        ]
        return _stable_pick(seed + "-game-won", variants)
    if is_match_point and winner_name:
        variants = [
            f"{winner_name} pushes it to match point at {score_text_en}." if score_text_en else f"{winner_name} pushes it to match point.",
            f"{winner_name} brings up match point at {score_text_en}." if score_text_en else f"{winner_name} brings up match point.",
            f"{winner_name} turns that swing into match point at {score_text_en}." if score_text_en else f"{winner_name} turns that swing into match point.",
        ]
        return _stable_pick(seed + "-match-point", variants)
    if is_game_point and winner_name:
        variants = [
            f"{winner_name} moves to game point at {score_text_en}." if score_text_en else f"{winner_name} moves to game point.",
            f"{winner_name} brings up game point at {score_text_en}." if score_text_en else f"{winner_name} brings up game point.",
            f"{winner_name} turns that big point into game point at {score_text_en}." if score_text_en else f"{winner_name} turns that big point into game point.",
        ]
        return _stable_pick(seed + "-game-point", variants)
    if side_out_flag and winner_name and next_server_name == winner_name:
        if score_line_en:
            return score_line_en
        if style_id == "style1":
            variants = [
                f"{winner_name} wins the serve back and will serve next.",
                f"{winner_name} jumps on that one and takes the serve back.",
                f"{winner_name} snatches the serve back and will open the next rally.",
            ]
        elif style_id == "style3":
            variants = [
                f"{winner_name} takes the serve back and will serve the next ball.",
                f"{winner_name} executes the finish cleanly and earns the next serve.",
                f"{winner_name} controls the close and takes over the serve.",
            ]
        else:
            variants = [
                f"{winner_name} wins the serve back and will serve next.",
                f"{winner_name} settles the exchange and takes the next serve.",
                f"{winner_name} takes the serve back for the next rally.",
            ]
        return _stable_pick(seed + "-sideout", variants)
    if winner_name:
        if score_line_en:
            return score_line_en
        if style_id == "style1":
            variants = [
                f"{winner_name} gets it done right there.",
                f"{winner_name} comes through on that one.",
                f"{winner_name} puts it away clean.",
            ]
        elif style_id == "style3":
            variants = [
                f"{winner_name} handles the final ball better.",
                f"{winner_name} executes the close of the rally better there.",
                f"{winner_name} is cleaner on the finish.",
            ]
        else:
            variants = [
                f"{winner_name} settles the point there.",
                f"{winner_name} closes that exchange out better.",
                f"{winner_name} is steadier on the finish.",
            ]
        return _stable_pick(seed + "-normal", variants)
    if next_server_name and side_out_flag:
        return f"{next_server_name} gets the next serve."
    if score_text_en:
        return f"The score stands at {score_text_en}."
    return "That is the point."


def _build_minimal_outcome_text(scene_info: dict, language: str, include_score: bool = False) -> str:
    """Shortest safe outcome line, still preferring score mention when available."""
    modules = scene_info.get("structured_fact") or {}
    winner_name = _display_name(str(modules.get("winner_player_name") or "").strip())
    next_server_name = _display_name(str(modules.get("next_server_name") or "").strip())
    score_after_text = str(modules.get("score_after_text") or "").strip()
    side_out_flag = bool(modules.get("side_out_flag"))
    if language == "zh":
        score_text_zh = _format_score_text_zh(score_after_text) if include_score and score_after_text else ""
        if side_out_flag and winner_name and next_server_name == winner_name:
            return _ensure_sentence_ending(
                f"{winner_name}把发球权拿回来了，比分来到{score_text_zh}。" if score_text_zh else f"{winner_name}把发球权拿回来了。",
                "zh",
            )
        if winner_name:
            return _ensure_sentence_ending(
                f"{winner_name}把比分带到{score_text_zh}。" if score_text_zh else f"{winner_name}把这一分收住了。",
                "zh",
            )
        if next_server_name and side_out_flag:
            return _ensure_sentence_ending(f"发球权回到{next_server_name}手里。", "zh")
        return _ensure_sentence_ending(f"比分来到{score_text_zh}。" if score_text_zh else "这一分定下来了。", "zh")
    score_text_en = _normalize_score_text_en(score_after_text) if include_score and score_after_text else ""
    if bool(modules.get("is_match_won")) and winner_name:
        variants = [
            f"{winner_name} cashes in match point and seals the match at {score_text_en}." if score_text_en else f"{winner_name} cashes in match point and seals the match.",
            f"{winner_name} converts match point and closes the match out at {score_text_en}." if score_text_en else f"{winner_name} converts match point and closes the match out.",
        ]
        return _stable_pick(f"{scene_info.get('clip_path','')}-min-match-won", variants)
    if bool(modules.get("is_game_won")) and winner_name:
        variants = [
            f"{winner_name} cashes in game point and seals the game at {score_text_en}." if score_text_en else f"{winner_name} cashes in game point and seals the game.",
            f"{winner_name} converts game point and closes the game out at {score_text_en}." if score_text_en else f"{winner_name} converts game point and closes the game out.",
        ]
        return _stable_pick(f"{scene_info.get('clip_path','')}-min-game-won", variants)
    if bool(modules.get("is_match_point")) and winner_name:
        variants = [
            f"{winner_name} brings up match point at {score_text_en}." if score_text_en else f"{winner_name} brings up match point.",
            f"{winner_name} sets match point at {score_text_en}." if score_text_en else f"{winner_name} sets match point.",
        ]
        return _stable_pick(f"{scene_info.get('clip_path','')}-min-match-point", variants)
    if bool(modules.get("is_game_point")) and winner_name:
        variants = [
            f"{winner_name} brings up game point at {score_text_en}." if score_text_en else f"{winner_name} brings up game point.",
            f"{winner_name} sets game point at {score_text_en}." if score_text_en else f"{winner_name} sets game point.",
        ]
        return _stable_pick(f"{scene_info.get('clip_path','')}-min-game-point", variants)
    if side_out_flag and winner_name and next_server_name == winner_name:
        score_line_en = _build_score_context_line_en(
            scene_info,
            winner_name,
            score_text_en,
            side_out_flag=True,
            minimal=True,
        ) if score_text_en else ""
        return score_line_en or f"{winner_name} wins the serve back and will serve next."
    if winner_name:
        score_line_en = _build_score_context_line_en(
            scene_info,
            winner_name,
            score_text_en,
            side_out_flag=False,
            minimal=True,
        ) if score_text_en else ""
        return score_line_en or f"{winner_name} comes through."
    if next_server_name and side_out_flag:
        return f"{next_server_name} gets the next serve."
    return f"The score moves to {score_text_en}." if score_text_en else "That is the point."


def _final_dedupe_style1_emotion_zh(action_text: str, outcome_clause: str) -> str:
    """Keep style1 to a single short emotional beat across action + outcome."""
    if not _final_has_emotion_token_zh(action_text):
        return outcome_clause
    cleaned = str(outcome_clause or "")
    cleaned = re.sub(r"^(漂亮|精彩)[，,、 ]*", "", cleaned)
    cleaned = re.sub(r"[，,、 ]*(漂亮|精彩)[。！!]?$", "", cleaned)
    cleaned = re.sub(r"\s+", "", cleaned)
    cleaned = cleaned.strip("，,、")
    return _ensure_sentence_ending(cleaned or outcome_clause, "zh")


def _final_dedupe_style1_emotion_en(action_text: str, outcome_clause: str) -> str:
    """Avoid stacking an English hype beat in both action and outcome."""
    if not _final_has_emotion_token_en(action_text):
        return outcome_clause
    cleaned = str(outcome_clause or "")
    cleaned = re.sub(r"^(what a finish|there it is|that is clean)[, ]*", "", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"[, ]*(beautifully|what a finish|that is clean)\.?$", ".", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"\s+", " ", cleaned).strip(" ,")
    return cleaned or outcome_clause


def _assemble_facts_first_commentary(
    action_text: str,
    scene_info: dict,
    style_id: str,
    language: str,
    clip_duration: float,
) -> tuple[str, dict[str, Any]]:
    """Final assembly: name-first, score-friendlier, zh/en kept in sync."""
    action_text = str(action_text or "").strip()
    if action_text:
        action_text = _extract_action_text(action_text, scene_info, language)
    if not action_text:
        action_text = _fallback_action_from_structured_analysis(scene_info, language)

    serve_clause = _build_facts_first_serve_clause(scene_info, style_id, language)
    include_score = _facts_first_should_include_score(scene_info, clip_duration)
    outcome_clause = _build_outcome_text(scene_info, style_id, language, include_score=include_score)
    target_lower = clip_duration * 0.8 if clip_duration > 0 else 0.0
    action_budget_seconds = None
    debug: dict[str, Any] = {
        "serve_clause": serve_clause,
        "action_clause": action_text,
        "outcome_clause": outcome_clause,
        "fillers_added": [],
        "target_lower_seconds": round(target_lower, 3),
        "include_score": include_score,
    }

    if language == "zh":
        if clip_duration < 3.2:
            final_text = _build_ultra_short_facts_first_commentary_zh(scene_info)
            debug["estimated_seconds_after"] = round(_estimate_speech_seconds(final_text, language), 3)
            debug["ultra_short_mode"] = True
            return final_text, debug
        action_text = _compact_facts_first_action_text_zh(action_text, scene_info, clip_duration, style_id=style_id)
        action_text = _normalize_generic_actor_terms_zh(action_text)
        outcome_clause = _normalize_generic_actor_terms_zh(outcome_clause)
        if style_id == "style1":
            outcome_clause = _final_dedupe_style1_emotion_zh(action_text, outcome_clause)
        debug["action_clause"] = action_text
        pre_outcome_parts = [part for part in (serve_clause, action_text) if part]
        current_text = "".join(pre_outcome_parts + [outcome_clause])
        current_seconds = _estimate_speech_seconds_styled(current_text, language, style_id)
        if current_seconds < target_lower:
            for candidate in _facts_first_fill_candidates(scene_info, style_id, language):
                candidate = _normalize_generic_actor_terms_zh(candidate)
                if candidate in pre_outcome_parts:
                    continue
                candidate_text = "".join(pre_outcome_parts + [candidate, outcome_clause])
                estimated = _estimate_speech_seconds_styled(candidate_text, language, style_id)
                if estimated > clip_duration + 0.02:
                    continue
                pre_outcome_parts.append(candidate)
                debug["fillers_added"].append(candidate)
                current_text = candidate_text
                current_seconds = estimated
                if current_seconds >= target_lower:
                    break
        final_text = "".join(pre_outcome_parts + [outcome_clause]).strip()
        debug["estimated_seconds_after"] = round(_estimate_speech_seconds_styled(final_text, language, style_id), 3)
        return final_text, debug

    assembly_window = max(min(float(clip_duration or 0.0) * 0.88, max(float(clip_duration or 0.0) - 0.1, 0.5)), 1.8)
    serve_est_seconds = _estimate_speech_seconds_styled(serve_clause, language, style_id)
    outcome_est_seconds = _estimate_speech_seconds_styled(outcome_clause, language, style_id)
    action_budget_seconds = max(assembly_window - serve_est_seconds - outcome_est_seconds - 0.3, 1.5)
    debug["serve_est_seconds"] = round(serve_est_seconds, 3)
    debug["outcome_est_seconds"] = round(outcome_est_seconds, 3)
    debug["action_budget_seconds"] = round(action_budget_seconds, 3)
    action_text = _compact_facts_first_action_text_en(
        action_text,
        scene_info,
        clip_duration,
        style_id=style_id,
        available_seconds=action_budget_seconds,
    )
    action_text = _normalize_generic_actor_terms_en(action_text, scene_info)
    outcome_clause = _repair_low_information_english(_normalize_generic_actor_terms_en(outcome_clause, scene_info))
    focus_name = _english_focus_player_name(scene_info, segment_type="single")
    if focus_name and not _sentence_mentions_focus_name_en(action_text, focus_name):
        action_text = _style_specific_action_fallback_en(scene_info, style_id)
    if style_id == "style1":
        outcome_clause = _final_dedupe_style1_emotion_en(action_text, outcome_clause)
    debug["action_stock_phrase_hits"] = _english_action_stock_hits(action_text)
    debug["action_skeleton"] = _english_action_skeleton(action_text)
    pre_outcome_parts = [part.strip() for part in (serve_clause, action_text) if part.strip()]
    current_text = " ".join(pre_outcome_parts + [outcome_clause]).strip()
    current_seconds = _estimate_speech_seconds_styled(current_text, language, style_id)
    if current_seconds < target_lower:
        for candidate in _facts_first_fill_candidates(scene_info, style_id, language):
            candidate = _normalize_generic_actor_terms_en(candidate, scene_info)
            if candidate in pre_outcome_parts:
                continue
            has_focus_anchor = any(_sentence_mentions_focus_name_en(part, focus_name) for part in pre_outcome_parts) if focus_name else False
            if focus_name and not _sentence_mentions_focus_name_en(candidate, focus_name) and not has_focus_anchor:
                continue
            candidate_text = " ".join(pre_outcome_parts + [candidate, outcome_clause]).strip()
            estimated = _estimate_speech_seconds_styled(candidate_text, language, style_id)
            if estimated > clip_duration + 0.02:
                continue
            pre_outcome_parts.append(candidate)
            debug["fillers_added"].append(candidate)
            current_text = candidate_text
            current_seconds = estimated
            if current_seconds >= target_lower:
                break
    final_text = " ".join(pre_outcome_parts + [outcome_clause]).strip()
    final_text = _repair_low_information_english(final_text)
    if focus_name and not _sentence_mentions_focus_name_en(final_text, focus_name):
        final_text = " ".join(
            part for part in (_style_specific_action_fallback_en(scene_info, style_id), outcome_clause) if part
        ).strip()
        final_text = _repair_low_information_english(final_text)
    debug["estimated_seconds_after"] = round(_estimate_speech_seconds_styled(final_text, language, style_id), 3)
    return final_text, debug


def _compose_commentary_segments_for_style(
    style_id: str,
    payload: dict,
    scene_info: dict,
    sub_events: list[dict[str, Any]],
    clip_duration: float,
) -> tuple[dict[str, list[dict[str, Any]]], dict[str, Any]]:
    """Final segment builder: preserve score-aware outcome tails when windows are tight."""
    output: dict[str, list[dict[str, Any]]] = {"zh": [], "en": []}
    debug: dict[str, Any] = {}
    if not sub_events:
        return output, debug
    facts_first_mode = bool(scene_info.get("facts_first_mode"))

    for language in ("zh", "en"):
        base_text = str(payload.get(language) or "").strip()
        segments: list[dict[str, Any]] = []
        if len(sub_events) == 1:
            single_text, single_debug = _maybe_extend_text_to_target_coverage(base_text, scene_info, clip_duration, language, style_id)
            segments = [
                {
                    "start_offset": 0.0,
                    "end_offset": round(clip_duration, 3),
                    "type": "single",
                    "text": single_text,
                }
            ]
            debug[language] = {"single_text_debug": single_debug}
        else:
            action_text = _extract_action_text(base_text, scene_info, language)
            if language == "zh":
                action_text = _compact_facts_first_action_text_zh(action_text, scene_info, clip_duration, style_id=style_id)
            elif facts_first_mode:
                action_text = _compact_facts_first_action_text_en(action_text, scene_info, clip_duration, style_id=style_id)
            else:
                action_text = _repair_low_information_english(_normalize_generic_actor_terms_en(action_text, scene_info))
            include_score_in_outcome = _facts_first_should_include_score(scene_info, clip_duration)
            per_segment_debug: list[dict[str, Any]] = []
            for sub_index, sub_event in enumerate(sub_events):
                phase = str(sub_event.get("phase") or "")
                window = max(float(sub_event.get("end_offset") or 0.0) - float(sub_event.get("start_offset") or 0.0), 0.2)
                window_budget = max(window - 0.05, 0.15)
                window_cap_seconds = _style_specific_target_seconds(style_id, language, window_budget)
                segment_text = ""
                segment_type = "follow"
                if phase == "live_rally":
                    segment_type = "action"
                    segment_text = action_text or base_text
                elif phase in {"point_end", "official_call"}:
                    segment_type = "outcome"
                    score_candidate = _build_minimal_outcome_text(scene_info, language, include_score=True)
                    score_candidate_seconds = _estimate_speech_seconds_styled(score_candidate, language, style_id)
                    if language == "en":
                        score_fits_window = include_score_in_outcome and score_candidate_seconds <= window_budget + 0.02
                    else:
                        score_fits_window = include_score_in_outcome and window >= 1.35 and score_candidate_seconds <= window_budget + 0.02
                    segment_text = _build_outcome_text(scene_info, style_id, language, include_score=score_fits_window)
                elif phase == "next_serve_setup":
                    segment_type = "setup"
                    segment_text = _stable_pick(
                        f"{scene_info.get('clip_path','')}-{style_id}-{language}-{sub_index}",
                        _build_bridge_text_candidates(scene_info, language, style_id, purpose="setup"),
                    )
                elif phase == "live_rally_2":
                    segment_type = "action"
                    segment_text = _stable_pick(
                        f"{scene_info.get('clip_path','')}-{style_id}-{language}-{sub_index}",
                        _build_bridge_text_candidates(scene_info, language, style_id, purpose="second_live"),
                    )

                extension_debug: dict[str, Any] = {}
                if segment_type in {"action", "setup", "follow"}:
                    segment_text, extension_debug = _maybe_extend_segment_text_to_target_window(
                        segment_text,
                        scene_info,
                        window,
                        language,
                        style_id,
                        segment_type,
                    )
                segment_text = _hard_cap_text_to_available_time(segment_text, window_cap_seconds, language)
                if language == "en" and segment_type in {"action", "follow"}:
                    segment_text = _repair_low_information_english(segment_text)
                    if _is_low_information_action_en(segment_text):
                        fallback_text = _hard_cap_text_to_available_time(
                            _style_specific_action_fallback_en(scene_info, style_id),
                            window_cap_seconds,
                            "en",
                        )
                        fallback_text = _repair_low_information_english(fallback_text)
                        if not fallback_text or _is_low_information_action_en(fallback_text):
                            fallback_text = _hard_cap_text_to_available_time(
                                _fallback_action_from_structured_analysis(scene_info, "en"),
                                window_cap_seconds,
                                "en",
                            )
                            fallback_text = _repair_low_information_english(fallback_text)
                        segment_text = fallback_text
                if language == "en" and segment_type == "setup":
                    segment_text = _repair_low_information_english(segment_text)
                    if _is_low_information_action_en(segment_text) or re.search(r"\b(?:already set|set at the baseline|ready to serve)\b", segment_text, flags=re.IGNORECASE):
                        segment_text = ""
                if segment_type == "outcome":
                    score_candidate = _build_minimal_outcome_text(scene_info, language, include_score=True)
                    score_candidate_seconds = _estimate_speech_seconds_styled(score_candidate, language, style_id)
                    if language == "en":
                        score_fits_window = include_score_in_outcome and score_candidate_seconds <= window_budget + 0.02
                    else:
                        score_fits_window = include_score_in_outcome and window >= 1.35 and score_candidate_seconds <= window_budget + 0.02
                    minimal_outcome_text = _build_minimal_outcome_text(scene_info, language, include_score=score_fits_window)
                    minimal_outcome = _hard_cap_text_to_available_time(
                        minimal_outcome_text,
                        window_cap_seconds,
                        language,
                    )
                    if language == "en":
                        minimal_outcome = _repair_low_information_english(minimal_outcome)
                    if language == "zh" and style_id == "style1":
                        minimal_outcome = _emotion_boost_zh(minimal_outcome, style_id)
                    winner_name = _display_name(str((scene_info.get("structured_fact") or {}).get("winner_player_name") or "").strip())
                    outcome_text = str(segment_text or "")
                    if language == "zh":
                        outcome_markers = ("???", "?????", "?????", "???", "???", "???", "???", "???", "??????", "?????")
                        score_present = _text_mentions_score(outcome_text, "zh")
                        if minimal_outcome and winner_name and (
                            winner_name not in outcome_text
                            or (not any(marker in outcome_text for marker in outcome_markers) and not score_present)
                        ):
                            segment_text = minimal_outcome
                    else:
                        score_present = _text_mentions_score(outcome_text, "en")
                        if score_fits_window and minimal_outcome:
                            segment_text = minimal_outcome
                        elif minimal_outcome and winner_name and (
                            winner_name not in outcome_text
                            or (not score_present and "point" not in outcome_text.lower() and "serve back" not in outcome_text.lower())
                        ):
                            segment_text = minimal_outcome
                        segment_text = _repair_low_information_english(segment_text)
                    if segment_text and _estimate_speech_seconds_styled(segment_text, language, style_id) > window_budget + 0.02:
                        if segment_type == "outcome" and window_budget < 0.75:
                            segment_text = ""

                if not segment_text:
                    continue

                segments.append(
                    {
                        "start_offset": round(float(sub_event.get("start_offset") or 0.0), 3),
                        "end_offset": round(float(sub_event.get("end_offset") or clip_duration), 3),
                        "type": segment_type,
                        "text": segment_text,
                    }
                )
                per_segment_debug.append(
                    {
                        "phase": phase,
                        "type": segment_type,
                        "window_seconds": round(window, 3),
                        "estimated_seconds": round(_estimate_speech_seconds_styled(segment_text, language, style_id), 3),
                        "bridge_added": str(extension_debug.get("bridge_added") or ""),
                    }
                )

            segments, tail_debug = _maybe_add_tail_bridge_segment(segments, scene_info, clip_duration, language, style_id)
            debug[language] = {
                "segments": per_segment_debug,
                "tail_bridge_debug": tail_debug,
            }

        output[language] = segments
    return output, debug


if __name__ == "__main__":
    main()

