"""
体育视频配音生成器 - 核心模块

功能：
1. 视频元数据检测（时长、事件类型）
2. 视频时间轴分析（识别关键场景）
3. 自适应双语解说词生成（字数随时长缩放，运动类型可切换）
4. TTS 语音合成
5. 音频合并 + 视频 mux
"""

import os
import json
import time
import re
import asyncio
import ssl
import subprocess
import sys
from pathlib import Path
from datetime import timedelta
from typing import Optional

try:
    import dashscope
    from dashscope import MultiModalConversation
    _DASHSCOPE_AVAILABLE = True
except ImportError:
    dashscope = None
    MultiModalConversation = None
    _DASHSCOPE_AVAILABLE = False
try:
    import websockets
    _WEBSOCKETS_AVAILABLE = True
except ImportError:
    websockets = None
    _WEBSOCKETS_AVAILABLE = False
try:
    from openai import OpenAI as _OpenAI, AsyncOpenAI as _AsyncOpenAI
    _OPENAI_AVAILABLE = True
except ImportError:
    _OPENAI_AVAILABLE = False

from config import (
    DASHSCOPE_API_KEY, DASHSCOPE_MODEL,
    DASHSCOPE_COMPATIBLE_BASE_URL, DASHSCOPE_TEXT_MODEL,
    COMMENTARY_API_KEY, COMMENTARY_BASE_URL, COMMENTARY_MODEL,
    MINIMAX_API_KEY, MINIMAX_TTS_URL, MINIMAX_TTS_MODEL,
    VOICE_CONFIG, AUDIO_CONFIG, COMMENTARY_STYLES,
    get_duration_limits,
)
from pipeline.prompt_templates import (
    build_prompt,
    detect_event_type_from_filename,
)


FACTS_FIRST_SCORE_ACTION_EXAMPLES = {
    "style1": [
        {
            "zh": "接发压得很深，下一拍立刻跟上，节奏一下就提起来了。",
            "en": "Haworth drives the return deep, steps through the third ball, and forces the point up the court right away.",
        },
        {
            "zh": "先在过渡区扛住，再把线路打出来，网前压力马上就到了。",
            "en": "Johnson absorbs one ball in transition, then punches the next volley through the middle and lights up the kitchen pressure.",
        },
        {
            "zh": "中间这球坐起来了，机会一下出来，马上就往前抓。",
            "en": "McGuffin sees the reply sit up short, jumps forward on it, and snaps the next drive into open space.",
        },
        {
            "zh": "厨房线先磨两下，随后第一口提速直接把手速拉起来。",
            "en": "Waters keeps the dinks soft for a beat, then the first speed-up turns it into pure hand speed at the kitchen.",
        },
    ],
    "style2": [
        {
            "zh": "这一分从发球展开，接发和第三拍都很扎实，回合随后稳步往前推进。",
            "en": "Haworth keeps the return deep, leaves the third ball low, and lets the rally move forward without forcing it.",
        },
        {
            "zh": "先在过渡区多扛一拍，随后才把厨房线位置拿稳。",
            "en": "Johns absorbs one extra shot in transition before he can settle his feet and claim the kitchen line.",
        },
        {
            "zh": "中间这球稍微浮起来，也就是从这里开始被对手压住。",
            "en": "Ignatowich sees one reply float, has to give ground on the next contact, and the pressure shifts onto him there.",
        },
        {
            "zh": "对搓先这么磨着，直到第一口提速才真正把这一分的节奏拉开。",
            "en": "Parenteau keeps the kitchen exchange patient until the first speed-up makes the hands decide the point.",
        },
    ],
    "style3": [
        {
            "zh": "接发压深之后，第三拍顺势往前推进，回合很快转入过渡区处理。",
            "en": "Staksrud lands the return deep, earns a cleaner third-ball contact, and turns the rally into transition work immediately.",
        },
        {
            "zh": "还在过渡区时下一板就到了，也就是这里决定了这一分的形状。",
            "en": "Ben Johns is still in transition when the next volley arrives, and that delayed kitchen position shapes the entire exchange.",
        },
        {
            "zh": "有一板球明显坐高了，也就是从这一拍开始，主动权被对手拿住。",
            "en": "Haworth yields a step to the lifted reply, has to rebuild from deeper court, and that positional loss hands over control.",
        },
        {
            "zh": "厨房线先是重置和对搓，直到第一口提速把攻守关系定下来。",
            "en": "Johns keeps the reset solid at the kitchen until the first speed-up fixes the point as a hand-speed exchange.",
        },
    ],
}


def _commentary_voice_speed(style_id: str, language: str) -> float:
    """Read configured TTS speed so prompt length targets match playback more closely."""
    style_meta = COMMENTARY_STYLES.get(style_id or "", {}) or {}
    voice_cfg = style_meta.get(f"voice_{language}") or {}
    try:
        speed = float(voice_cfg.get("speed") or 1.0)
    except (TypeError, ValueError):
        speed = 1.0
    return speed if speed > 0 else 1.0


def _estimate_facts_first_action_target_words(scene_info: dict, style_id: str, duration: float) -> dict[str, float]:
    """Reserve serve/outcome room so the model aims for an action line that fits the clip."""
    structured_fact = dict((scene_info or {}).get("structured_fact") or {})
    clip_duration = max(float(duration or 0.0), 2.0)
    words_per_second = 2.6 * _commentary_voice_speed(style_id, "en")
    current_server_name = str(structured_fact.get("current_server_name") or "").strip()
    winner_name = str(structured_fact.get("winner_player_name") or "").strip()
    score_after_text = str(structured_fact.get("score_after_text") or "").strip()
    side_out_flag = bool(structured_fact.get("side_out_flag"))

    serve_reserve_words = 0.0
    if current_server_name:
        serve_reserve_words = max(
            4.0,
            float(len(re.findall(r"[A-Za-z0-9']+", f"{current_server_name} opens this one from the baseline."))),
        )

    outcome_reserve_words = 0.0
    if winner_name:
        if score_after_text:
            outcome_reserve_words = 12.0 if side_out_flag else 10.0
        else:
            outcome_reserve_words = 7.0 if side_out_flag else 5.0

    action_budget_seconds = max(
        min(clip_duration * 0.88, max(clip_duration - 0.1, 0.5))
        - (serve_reserve_words / words_per_second)
        - (outcome_reserve_words / words_per_second)
        - 0.3,
        1.5,
    )
    target_words = max(6, int(round(action_budget_seconds * words_per_second)))
    return {
        "budget_seconds": round(action_budget_seconds, 2),
        "target_words": target_words,
        "hard_limit_words": target_words + 3,
    }


def _console_safe_text(value) -> str:
    """Render log text safely under non-UTF-8 terminals."""
    text = str(value)
    encoding = getattr(sys.stdout, "encoding", None) or "utf-8"
    try:
        text.encode(encoding, errors="strict")
        return text
    except Exception:
        return text.encode(encoding, errors="backslashreplace").decode(encoding, errors="ignore")


def _exception_type_and_repr(exc: BaseException) -> str:
    """Format exceptions so logs remain informative even when str(exc) is empty."""
    try:
        return f"{type(exc).__name__}: {repr(exc)}"
    except Exception:
        return f"{type(exc).__name__}: <unprintable exception>"


# ===========================================
# 工具函数
# ===========================================


def _dashscope_content_to_text(content) -> str:
    """从 DashScope 返回的 message.content 安全提取文本（可能为空列表或字符串）。"""
    if content is None:
        return ""
    if isinstance(content, str):
        return content.strip() or ""
    if isinstance(content, list) and len(content) > 0:
        first = content[0]
        if isinstance(first, dict):
            return (first.get("text") or "").strip() or ""
        if isinstance(first, str):
            return first.strip() or ""
    return ""


def detect_clip_metadata(video_path: str) -> dict:
    """
    检测视频片段的元数据。

    - 使用 ffprobe 获取真实时长
    - 从文件名解析事件类型和原始时间戳

    文件名格式示例: 001559_001624_possible_goal_exact.mp4
    返回:
        {
            "duration": 25.0,           # 秒
            "event_type": "进球",        # 中文场景类型
            "event_type_raw": "possible_goal",  # 原始英文关键词
            "start_ts": "001559",
            "end_ts": "001624",
            "filename": "001559_001624_possible_goal_exact.mp4"
        }
    """
    filepath = Path(video_path)
    filename = filepath.stem  # 不含扩展名
    result = {
        "duration": 0.0,
        "event_type": "通用",
        "event_type_raw": "",
        "start_ts": "",
        "end_ts": "",
        "filename": filepath.name,
    }

    # 1. ffprobe 获取时长
    try:
        cmd = [
            'ffprobe', '-v', 'error',
            '-show_entries', 'format=duration',
            '-of', 'default=noprint_wrappers=1:nokey=1',
            str(video_path)
        ]
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=10)
        if proc.returncode == 0 and proc.stdout.strip():
            result["duration"] = float(proc.stdout.strip())
    except Exception as e:
        print(f"  [warn] ffprobe 获取时长失败: {e}")

    # 2. 解析文件名
    # 尝试匹配 HHMMSS_HHMMSS_event_type 格式
    ts_match = re.match(r'^(\d{6})_(\d{6})_(.+)$', filename)
    if ts_match:
        result["start_ts"] = ts_match.group(1)
        result["end_ts"] = ts_match.group(2)
        event_part = ts_match.group(3)
        # 移除尾部修饰词如 _exact, _highlight
        event_clean = re.sub(r'_(exact|highlight|clip|cut)$', '', event_part)
        result["event_type_raw"] = event_clean
    else:
        event_clean = filename

    # 3. 事件类型映射
    result["event_type"] = detect_event_type_from_filename(event_clean)

    return result


def read_lineup_file(lineup_path: str) -> str:
    """
    读取阵容文件（支持 xlsx / txt / json）。

    返回: 格式化的阵容文本，读取失败或无文件则返回空字符串。
    """
    if not lineup_path or not os.path.exists(lineup_path):
        return ""

    ext = Path(lineup_path).suffix.lower()

    try:
        if ext in ('.xlsx', '.xls'):
            import pandas as pd
            xls = pd.ExcelFile(lineup_path)
            parts = []
            for sheet in xls.sheet_names:
                df = pd.read_excel(lineup_path, sheet_name=sheet)
                parts.append(f"{sheet}:\n{df.to_string(index=False)}")
            return "\n\n".join(parts)
        elif ext == '.json':
            with open(lineup_path, 'r', encoding='utf-8') as f:
                data = json.load(f)
            return json.dumps(data, ensure_ascii=False, indent=2)
        else:
            # txt / md / csv 等纯文本
            with open(lineup_path, 'r', encoding='utf-8') as f:
                return f.read().strip()
    except Exception as e:
        print(f"  [warn] 读取阵容文件失败 ({lineup_path}): {e}")
        return ""


# ===========================================
# 核心生成器
# ===========================================

class VideoCommentaryGenerator:
    """视频解说词生成器"""

    def __init__(
        self,
        dashscope_key: str = None,
        minimax_key: str = None,
        # new_voice.py 专用：避免与主 pipeline 的 COMMENTARY_* 混用
        text_commentary_api_key: str = None,
        text_commentary_base_url: str = None,
        text_commentary_model: str = None,
        # True：解说 key/url/model 仅用上面三项（不回落到 COMMENTARY_*），与 config 里「new_api 或 DashScope」二选一一致
        use_isolated_commentary_config: bool = False,
    ):
        self.dashscope_key = dashscope_key or DASHSCOPE_API_KEY
        self.minimax_key = minimax_key or MINIMAX_API_KEY

        if self.dashscope_key and dashscope is not None:
            dashscope.api_key = self.dashscope_key

        # 解说文本生成：优先使用模型路由（OpenAI 兼容），未配置则用 DashScope 多模态
        self._commentary_client = None
        if use_isolated_commentary_config:
            commentary_api_key = text_commentary_api_key
            commentary_base_url = text_commentary_base_url
        else:
            commentary_api_key = text_commentary_api_key or COMMENTARY_API_KEY
            commentary_base_url = text_commentary_base_url or COMMENTARY_BASE_URL
        self._text_commentary_model = text_commentary_model or COMMENTARY_MODEL
        if (
            commentary_base_url
            and "dashscope.aliyuncs.com" in commentary_base_url.lower()
            and self._text_commentary_model
            and self._text_commentary_model.lower().startswith("gpt")
        ):
            self._text_commentary_model = DASHSCOPE_MODEL
        if _OPENAI_AVAILABLE and commentary_api_key:
            self._commentary_client = _OpenAI(
                api_key=commentary_api_key,
                base_url=commentary_base_url,
            )
            print(f"  [info] 解说模型: {self._text_commentary_model} @ {commentary_base_url}")
        self._recent_action_en_stems_by_style: dict[str, list[str]] = {}

    @staticmethod
    def _extract_first_json_block(raw: str):
        text = str(raw or "").strip()
        if not text:
            return None
        match = re.search(r"\{[\s\S]*\}", text)
        if not match:
            return None
        try:
            return json.loads(match.group())
        except Exception:
            return None

    @staticmethod
    def _clean_commentary_output_text(text: str, language: str) -> str:
        cleaned = str(text or "").strip().strip("`")
        if not cleaned:
            return ""
        cleaned = re.sub(r"^json\s*", "", cleaned, flags=re.IGNORECASE).strip()
        if language == "en":
            cleaned = re.sub(r"\s+", " ", cleaned)
            cleaned = re.sub(r"\s+([,.;:!?])", r"\1", cleaned)
        return cleaned.strip()

    @staticmethod
    def _normalize_observable_actions(actions) -> list[str]:
        normalized: list[str] = []
        for item in actions or []:
            text = str(item or "").strip()
            if not text or text in normalized:
                continue
            normalized.append(text[:80])
        return normalized[:4]

    @staticmethod
    def _action_diversity_stem_en(text: str) -> str:
        lowered = re.sub(r"\s+", " ", str(text or "").strip().lower())
        if not lowered:
            return ""
        family_markers = [
            ("baseline pattern", "baseline pattern"),
            ("higher ball", "higher ball"),
            ("extra height", "higher ball"),
            ("changes the rhythm", "changes the rhythm"),
            ("settles again", "settles again"),
            ("builds real pressure", "builds real pressure"),
            ("measured way", "measured buildup"),
            ("deep return", "deep return"),
            ("transition", "transition work"),
            ("kitchen exchange", "kitchen exchange"),
            ("hand battle", "hand battle"),
            ("speed-up", "speed-up"),
        ]
        families: list[str] = []
        for needle, label in family_markers:
            if needle in lowered and label not in families:
                families.append(label)
        if families:
            return " + ".join(families[:3])

        lowered = re.sub(r"^[a-z]+(?:\s+[a-z]+)?\s+", "", lowered)
        lowered = re.sub(r"[^a-z0-9\s-]", " ", lowered)
        stopwords = {
            "the", "a", "an", "and", "or", "but", "to", "of", "for", "with", "into", "onto", "on",
            "in", "at", "from", "through", "then", "that", "this", "it", "is", "are", "was", "were",
            "be", "been", "being", "as", "up", "down", "out", "back", "again", "both", "side", "sides",
        }
        tokens = [token for token in re.findall(r"[a-z0-9-]+", lowered) if token not in stopwords]
        return " ".join(tokens[:6])

    def _recent_action_diversity_block_en(self, style_id: str) -> str:
        stems = [stem for stem in self._recent_action_en_stems_by_style.get(style_id, []) if stem]
        if not stems:
            return ""
        lines = "\n".join(f"- {stem}" for stem in stems[-3:])
        return "[Avoid sounding too close to these recent accepted English action lines]\n" + lines

    def _remember_action_en(self, style_id: str, action_text: str) -> None:
        stem = self._action_diversity_stem_en(action_text)
        if not stem:
            return
        history = list(self._recent_action_en_stems_by_style.get(style_id, []))
        if stem in history:
            history = [item for item in history if item != stem]
        history.append(stem)
        self._recent_action_en_stems_by_style[style_id] = history[-3:]

    @staticmethod
    def _build_timing_hints(scene_info: dict) -> dict:
        timing = dict((scene_info or {}).get("ball_timing") or {})
        if not timing:
            return {}
        visible_start = float(timing.get("visible_start_sec") or 0.0)
        visible_end = float(
            timing.get("visible_end_sec")
            or timing.get("clip_duration")
            or max(float((scene_info or {}).get("end_time", 0) or 0) - float((scene_info or {}).get("start_time", 0) or 0), 0.0)
            or 0.0
        )
        semantic_lines: list[str] = []
        if bool(timing.get("is_dink_rally")):
            semantic_lines.append("The rally reaches the kitchen line and stays soft for a stretch.")
        elif int(timing.get("volley_count") or 0) >= 1:
            semantic_lines.append("The exchange moves forward and volleys show up near the kitchen.")
        elif int(timing.get("lob_shots") or 0) >= 1:
            semantic_lines.append("One ball carries extra height through the middle of the rally.")
        elif int(timing.get("groundstroke_count") or 0) >= 2:
            semantic_lines.append("The point sits in a baseline exchange for a few contacts.")
        return {
            "rally_pattern": str(timing.get("rally_pattern") or "unknown"),
            "is_dink_rally": bool(timing.get("is_dink_rally")),
            "volley_count": int(timing.get("volley_count") or 0),
            "groundstroke_count": int(timing.get("groundstroke_count") or 0),
            "fast_shots": int(timing.get("fast_shots") or 0),
            "lob_shots": int(timing.get("lob_shots") or 0),
            "dominant_direction": str(timing.get("dominant_direction") or "balanced"),
            "vis_ratio": round(float(timing.get("vis_ratio") or 0.0), 3),
            "tracking_reliable": bool(timing.get("tracking_reliable", False)),
            "semantic_lines": semantic_lines[:4],
            "timing_quality": str(timing.get("timing_quality") or "low"),
            "visible_window": (visible_start, visible_end),
            "hit_offsets": list(timing.get("hit_offsets_sec") or [])[:8],
            "bounce_offsets": list(timing.get("bounce_offsets_sec") or [])[:8],
            "crossing_offsets": list(timing.get("crossing_offsets_sec") or [])[:8],
            "last_bounce_zone": str(timing.get("last_bounce_zone") or "unknown"),
            "last_bounce_distance_to_net_px": timing.get("last_bounce_distance_to_net_px", "unknown"),
        }

    # ===========================================
    # 解说词生成
    # ===========================================
    def _call_dashscope_openai_compatible_text(self, prompt: str) -> str:
        """DashScope 纯文本：走 compatible-mode /chat/completions，避免纯文本误调 multimodal-generation。"""
        base = (DASHSCOPE_COMPATIBLE_BASE_URL or "").strip().rstrip("/")
        if not base or not self.dashscope_key or not _OPENAI_AVAILABLE:
            return ""
        client = _OpenAI(api_key=self.dashscope_key, base_url=base)
        resp = client.chat.completions.create(
            model=DASHSCOPE_TEXT_MODEL,
            messages=[{"role": "user", "content": prompt}],
            temperature=0.7,
        )
        return (resp.choices[0].message.content or "").strip()

    def _call_text_llm(self, prompt: str) -> str:
        """纯文本 LLM 调用（无画面，简单模式或降级用）。"""
        if self._commentary_client is not None:
            try:
                resp = self._commentary_client.chat.completions.create(
                    model=self._text_commentary_model,
                    messages=[{"role": "user", "content": prompt}],
                    temperature=0.7,
                )
                return resp.choices[0].message.content or ""
            except Exception as exc:
                if self.dashscope_key:
                    print(f"    [warn] 主文本模型不可用，回退 DashScope: {exc}")
                else:
                    raise
        if self.dashscope_key:
            if _OPENAI_AVAILABLE:
                try:
                    out = self._call_dashscope_openai_compatible_text(prompt)
                    if out:
                        return out
                except Exception as exc:
                    print(f"    [warn] DashScope 兼容文本接口失败，尝试多模态 API: {exc}")
            if _DASHSCOPE_AVAILABLE and MultiModalConversation is not None:
                response = MultiModalConversation.call(
                    model=DASHSCOPE_MODEL,
                    messages=[{"role": "user", "content": [{"text": prompt}]}],
                )
                if response.status_code == 200:
                    return _dashscope_content_to_text(response.output.choices[0].message.content)
                raise RuntimeError(f"解说 LLM 调用失败: {response.code} - {response.message}")
            raise RuntimeError(
                "DashScope 文本降级失败：请安装 openai 包以使用 compatible-mode，或检查 dashscope SDK。"
            )
        raise RuntimeError(
            "未配置解说模型：请设置 COMMENTARY_API_KEY 与 COMMENTARY_BASE_URL、COMMENTARY_MODEL，或设置 DASHSCOPE_API_KEY 使用千问。"
        )

    def _call_commentary_with_video(self, prompt: str, video_path: str, duration: float) -> str:
        """
        带画面的解说 LLM 调用：模型能看到视频内容，结合 scene_info 生成解说。
        - 模型路由：抽帧 + OpenAI 兼容 vision API
        - DashScope：直接传视频 URL
        """
        if self._commentary_client is not None:
            # 视觉解说已不再使用时间轴抽帧流程，直接退回纯文本解说
            return self._call_text_llm(prompt)
        if self.dashscope_key and _DASHSCOPE_AVAILABLE:
            video_url = f"file://{os.path.abspath(video_path)}"
            messages = [
                {"role": "user", "content": [{"video": video_url}, {"text": prompt}]}
            ]
            response = MultiModalConversation.call(
                model=DASHSCOPE_MODEL,
                messages=messages,
            )
            if response.status_code == 200:
                return _dashscope_content_to_text(response.output.choices[0].message.content)
            print(f"      [warn] 视觉解说模型调用失败，降级为纯文本: {response.code} - {response.message}")
        # 无可用视觉解说模型或调用失败时，统一降级为纯文本解说
        return self._call_text_llm(prompt)

    def generate_commentary(
        self,
        video_path: str,
        scene_info: dict,
        lineup_info: str = "",
        duration: float = 0,
        use_clip_prompt: bool = True,
        commentator_role: str = None,
    ) -> dict:
        """
        为单个场景生成解说词。模型会观看视频画面，并结合 scene_info 与场景专用 prompt 生成解说。
        返回: {"zh": "中文解说", "en": "English commentary"}
        use_clip_prompt:   若 True，使用 CLIP_SCENE_COMMENTARY_PROMPT（切片/事件 pipeline）
        commentator_role:  覆盖解说员角色描述（多风格生成时传入）
        """
        scene_type = scene_info.get('scene_type', '通用')
        has_lineup = bool(lineup_info.strip())
        scene_duration = scene_info.get('end_time', 0) - scene_info.get('start_time', 0)
        if scene_duration <= 0:
            scene_duration = duration

        prompt = build_prompt(
            duration=scene_duration,
            event_type=scene_type,
            has_lineup=has_lineup,
            lineup_info=lineup_info,
            scene_info=scene_info,
            use_clip_prompt=use_clip_prompt,
            commentator_role=commentator_role,
        )

        model_name = COMMENTARY_MODEL if self._commentary_client else DASHSCOPE_MODEL
        print(f"    [gen] 生成 {scene_type} 解说 ({model_name})，基于画面...")

        result = self._call_commentary_with_video(prompt, video_path, scene_duration)
        if not result:
            return {"zh": "", "en": ""}
        try:
            json_match = re.search(r'\{[\s\S]*?"zh"[\s\S]*?"en"[\s\S]*?\}', result)
            if json_match:
                return json.loads(json_match.group())
        except Exception:
            pass
        return {"zh": result, "en": result}

    def generate_commentary_all_styles(
        self,
        video_path: str,
        scene_info: dict,
        lineup_info: str = "",
        duration: float = 0,
        use_clip_prompt: bool = True,
        sport: str = None,
        style_ids: list[str] | None = None,
    ) -> dict[str, dict]:
        """
        对同一片段生成指定（或全部）解说风格的解说词。

        style_ids: 若指定，只生成这些 style id 的解说；否则生成该运动下全部风格。
        返回示例:
            {
                "style1": {"label": "资深专业", "zh": "...", "en": "..."},
                "style2": {"label": "激情四射", "zh": "...", "en": "..."},
            }
        """
        from pipeline.prompt_templates import get_sport_config
        cfg = get_sport_config(sport)
        styles_to_run = cfg.commentator_styles
        if style_ids is not None:
            requested = set(style_ids)
            styles_to_run = [s for s in styles_to_run if s["id"] in requested]
        results = {}
        for style in styles_to_run:
            style_id = style["id"]
            label = style.get("label", style_id)
            role = style["role"]
            print(f"    [gen] [{label}] 解说风格生成中...")
            commentary = self.generate_commentary(
                video_path=video_path,
                scene_info=scene_info,
                lineup_info=lineup_info,
                duration=duration,
                use_clip_prompt=use_clip_prompt,
                commentator_role=role,
            )
            results[style_id] = {"label": label, **commentary}
        return results

    def _build_facts_first_action_prompt(
        self,
        scene_info: dict,
        commentator_role: str,
        style_id: str,
        duration: float,
        language: str = "zh",
    ) -> str:
        structured_analysis = dict((scene_info or {}).get("structured_analysis") or {})
        structured_fact = dict((scene_info or {}).get("structured_fact") or {})
        timing_hints = self._build_timing_hints(scene_info)
        examples = FACTS_FIRST_SCORE_ACTION_EXAMPLES.get(style_id) or FACTS_FIRST_SCORE_ACTION_EXAMPLES["style1"]
        lang = str(language or "zh").lower()
        is_en = lang.startswith("en")

        observable_actions = self._normalize_observable_actions(structured_analysis.get("observable_actions"))
        observable_block = "\n".join(f"- {item}" for item in observable_actions) if observable_actions else "- 当前可见动作信息有限，只围绕最清楚的一两个处理来讲。"
        forbidden_claims = structured_analysis.get("forbidden_claims") or []
        forbidden_block = "\n".join(f"- {str(item).strip()}" for item in forbidden_claims if str(item or "").strip())
        if not forbidden_block:
            forbidden_block = "- 不要提前说谁得分，不要报比分，不要说下一分谁发球。"

        current_server_name = str(structured_fact.get("current_server_name") or "").strip()
        winner_name = str(structured_fact.get("winner_player_name") or "").strip()
        score_after_text = str(structured_fact.get("score_after_text") or "").strip()
        side_out_flag = bool(structured_fact.get("side_out_flag"))

        if is_en:
            length_target_en = _estimate_facts_first_action_target_words(scene_info, style_id, duration)
            example_block_en = []
            for idx, example in enumerate(examples[:4], start=1):
                example_block_en.append(f"Example {idx}:")
                example_block_en.append(f'{{"action_en": "{example["en"]}"}}')
            examples_text_en = "\n".join(example_block_en)
            recent_diversity_block_en = self._recent_action_diversity_block_en(style_id)
            if style_id == "style1":
                style_action_block_en = "\n".join([
                    "- Style target: high-energy live commentary.",
                    "- Build the action, lift the pace, and land one sharp emotional beat inside the sentence when it is earned.",
                    "- Favor punchy live verbs like jumps on it, steps through it, gets forward, or snaps the exchange open.",
                    "- Stay concrete even when the energy rises: call the ball that sits up, the lane that opens, the transition step, or the first speed-up.",
                ])
            elif style_id == "style2":
                style_action_block_en = "\n".join([
                    "- Style target: measured play-by-play.",
                    "- Every sentence must carry useful information: return depth, third-ball quality, transition position, kitchen pressure, reset quality, or pace change.",
                    "- Prefer calm, exact verbs like absorbs, works forward, stays low, blocks back, or redirects crosscourt.",
                    "- Do not use empty filler like 'the action builds' or 'the rally continues' unless you also say how it builds.",
                ])
            else:
                style_action_block_en = "\n".join([
                    "- Style target: professional live analysis.",
                    "- Identify the tactical hinge of the rally in plain broadcast language: third-ball quality, transition work, kitchen control, reset quality, speed-up timing, or put-away contact.",
                    "- Use pickleball terms only when the picture clearly supports them, and keep them inside the live call rather than explaining them.",
                    "- Make the sentence sound like a top analyst on a live call: compact, specific, and anchored to the contact or position that changes the point.",
                ])
            timing_lines_en = []
            if timing_hints:
                timing_lines_en.extend([
                    "[Ball timing hints]",
                    *[f"- {item}" for item in timing_hints.get("semantic_lines") or []],
                    f"- rally pattern: {timing_hints.get('rally_pattern', 'unknown')}",
                    f"- volley count: {timing_hints.get('volley_count', 0)}, groundstroke count: {timing_hints.get('groundstroke_count', 0)}",
                    f"- fast shots: {timing_hints.get('fast_shots', 0)}, lob shots: {timing_hints.get('lob_shots', 0)}",
                    f"- dominant direction: {timing_hints.get('dominant_direction', 'balanced')}",
                    f"- visible window: {timing_hints['visible_window'][0]:.2f}s - {timing_hints['visible_window'][1]:.2f}s",
                ])
            timing_block_en = "\n".join(timing_lines_en) if timing_lines_en else "[Ball timing hints]\n- none"
            return f"""
{commentator_role}

[Task]
Write one English action sentence for the clip. Do not write the result sentence. The result line is assembled by code from confirmed facts.

[Confirmed result facts for constraint only, do not reveal in the action line]
- Current server: {current_server_name or "unknown"}
- Point winner: {winner_name or "unknown"}
- Score after the point: {score_after_text or "unknown"}
- Side-out: {"yes" if side_out_flag else "no"}

[Structured visual analysis]
- phase: {structured_analysis.get("phase") or "unknown"}
- key_action: {structured_analysis.get("key_action") or "unknown"}
- visible_outcome: {structured_analysis.get("visible_outcome") or "unknown"}
- point_end_reason: {structured_analysis.get("point_end_reason") or "unknown"}
- point_end_reason_confidence: {structured_analysis.get("point_end_reason_confidence") or "low"}
{observable_block}

{timing_block_en}

{recent_diversity_block_en}

[Forbidden from the action sentence]
{forbidden_block}

[Action sentence rules]
- Only describe visible action, positions, and tempo changes.
- Sound like live broadcast commentary, not a recap.
- Do not reveal who wins the point, the score, or who serves next.
- Do not re-open with a serve line. The serve clause is handled separately.
- Target length: about {length_target_en["target_words"]} words, with a hard cap of {length_target_en["hard_limit_words"]} words.
- This action line should fit roughly {length_target_en["budget_seconds"]:.1f} seconds of speech for this style.
- If the picture is thin, stay compact and do not force extra filler.
- Mention the confirmed real surname once when one is available. Starting with it is preferred, but not required.
- Include at least one concrete visible hinge: shot type, contact height, ball depth, transition position, kitchen arrival, pop-up, floating reply, or first speed-up.
- Avoid stock abstractions like 'baseline pattern', 'higher ball', 'changes the rhythm', 'pattern settles again', 'builds real pressure', or 'develops in a measured way' unless the picture truly gives nothing more specific.
- If two clips have similar timing hints, vary the surface form anyway. Do not echo the same phrase family across clips.
- Prefer the ball that changes the point over vague summary wording about pattern or rhythm.
{style_action_block_en}

{examples_text_en}

Output strict JSON only:
{{"action_en": "<live action only, no result>"}}
""".strip()

        example_block = []
        for idx, example in enumerate(examples[:4], start=1):
            example_block.append(f"示例{idx}:")
            example_block.append(f"{{\"action_zh\": \"{example['zh']}\", \"action_en\": \"{example['en']}\"}}")
        examples_text = "\n".join(example_block)
        return f"""
{commentator_role}

你现在只负责生成“动作句”，不能生成结果句。结果句会由代码层根据已确认事实模板生成。

【已确认结果事实，仅用于约束，不能写进动作句】
- 当前发球方：{current_server_name or "unknown"}
- 本分得分方：{winner_name or "unknown"}
- 本分过后比分：{score_after_text or "unknown"}
- 是否 side-out：{"yes" if side_out_flag else "no"}

【结构化可见动作】
{observable_block}

【禁止内容】
{forbidden_block}

【动作句要求】
- 只写当前画面里可见的动作、位置和节奏变化。
- 不要提前说谁得分，不要报比分，不要说下一分谁发球。
- 如果画面信息不多，就围绕最明显的一两个处理来写，不要硬凑。

{examples_text}

严格输出 JSON：
{{"action_zh": "<只讲动作过程，不讲结果>", "action_en": "<only the live action, no result>"}}
""".strip()

    def generate_structured_analysis(
        self,
        video_path: str,
        scene_info: dict,
        duration: float = 0,
    ) -> dict:
        clip_duration = float(duration or 0) or max(
            float((scene_info or {}).get("end_time", 0) or 0) - float((scene_info or {}).get("start_time", 0) or 0),
            0.0,
        )
        if clip_duration <= 0:
            clip_duration = 8.0
        timing_hints = self._build_timing_hints(scene_info)
        timing_block = ""
        if timing_hints:
            timing_block = "\n".join(
                [f"- {item}" for item in timing_hints.get("semantic_lines") or []] + [
                    f"- rally pattern: {timing_hints.get('rally_pattern', 'unknown')}",
                    f"- volley count: {timing_hints.get('volley_count', 0)}, groundstroke count: {timing_hints.get('groundstroke_count', 0)}",
                    f"- fast shots: {timing_hints.get('fast_shots', 0)}, lob shots: {timing_hints.get('lob_shots', 0)}",
                ]
            )
        prompt = f"""
You are analyzing a pickleball video clip. Output only strict JSON.

Use only what is clearly visible. Do not infer the winner from celebration, score labels, or body language.

[Timing hints]
{timing_block or "- none"}

Return strict JSON only:
{{
  "phase": "live_rally|point_end|dead_ball|official_call|celebration|unknown",
  "key_action": "serve|return|dink_exchange|kitchen_volley|big_action|baseline_rally|official_call|unknown",
  "observable_actions": ["short visible actions in time order"],
  "point_ended": true,
  "point_end_reason": "ball_out|ball_in_net|volley_winner|official_call_only|unknown",
  "point_end_reason_confidence": "high|medium|low",
  "visible_outcome": "ball_out|ball_in_net|ball_landed|official_call|celebration_only|unknown",
  "winner_side": "near|far|white|lavender|unknown",
  "winner_confidence": "high|medium|low",
  "score_visible": "X:X|unknown",
  "score_confidence": "high|medium|low",
  "forbidden_claims": ["things you cannot safely claim"]
}}
""".strip()
        raw = self._call_commentary_with_video(prompt, video_path, clip_duration)
        fact = self._extract_first_json_block(raw)
        if not isinstance(fact, dict):
            return {}
        fact["observable_actions"] = self._normalize_observable_actions(fact.get("observable_actions"))
        return fact

    def generate_facts_first_action_all_styles(
        self,
        scene_info: dict,
        duration: float = 0,
        sport: str = None,
        style_ids: list[str] | None = None,
        language: str = "zh",
    ) -> dict[str, dict]:
        from pipeline.prompt_templates import get_sport_config

        cfg = get_sport_config(sport)
        styles_to_run = cfg.commentator_styles
        if style_ids is not None:
            requested = set(style_ids)
            styles_to_run = [s for s in styles_to_run if s["id"] in requested]

        results: dict[str, dict] = {}
        for style in styles_to_run:
            style_id = style["id"]
            label = style.get("label", style_id)
            role = style.get("role_en") if str(language or "zh").lower().startswith("en") else style["role"]
            prompt = self._build_facts_first_action_prompt(scene_info, role, style_id, float(duration or 0), language=language)
            print(f"    [gen] [{label}] 动作句生成中（纯文本）...")
            raw = self._call_text_llm(prompt)
            payload = self._extract_first_json_block(raw)
            if not isinstance(payload, dict):
                payload = {}
            if str(language or "zh").lower().startswith("en"):
                action_zh = ""
                action_en = self._clean_commentary_output_text(str(payload.get("action_en") or "").strip(), "en")
                self._remember_action_en(style_id, action_en)
            else:
                action_zh = self._clean_commentary_output_text(str(payload.get("action_zh") or "").strip(), "zh")
                action_en = self._clean_commentary_output_text(str(payload.get("action_en") or "").strip(), "en")
            results[style_id] = {
                "label": label,
                "action_zh": action_zh,
                "action_en": action_en,
            }
        return results

    def generate_timeline_notes(
        self,
        video_path: str,
        scene_info: dict,
        duration: float = 0,
    ) -> str:
        # Timeline notes are optional; callers already handle an empty fallback.
        return ""

    def generate_full_commentary(
        self,
        video_path: str,
        lineup_info: str = "",
        duration: float = 0,
        event_type: str = "通用",
    ) -> dict:
        """
        一次性生成整段视频的解说词（不分段）。模型会观看视频画面。
        返回: {"zh": "中文解说", "en": "English commentary"}
        """
        has_lineup = bool(lineup_info.strip())
        prompt = build_prompt(
            duration=duration,
            event_type=event_type,
            has_lineup=has_lineup,
            lineup_info=lineup_info,
            scene_info=None,
        )
        model_name = COMMENTARY_MODEL if self._commentary_client else DASHSCOPE_MODEL
        print(f"  [video] 生成视频解说: {os.path.basename(video_path)} ({model_name})，基于画面")
        result = self._call_commentary_with_video(prompt, video_path, duration)
        if not result:
            return {"zh": "", "en": ""}
        try:
            start = result.find('{')
            end = result.rfind('}')
            if start != -1 and end != -1:
                return json.loads(result[start:end + 1])
        except Exception:
            pass
        return {"zh": result, "en": result}

    # ===========================================
    # 3. TTS 语音合成
    # ===========================================

    async def _tts_websocket(
        self,
        text: str,
        output_path: str,
        language: str = 'zh',
        voice_config: dict = None,
    ) -> tuple[bool, Optional[str]]:
        """WebSocket TTS 合成"""
        if not self.minimax_key:
            return False, "未配置 MiniMax API Key"

        headers = {"Authorization": f"Bearer {self.minimax_key}"}

        ssl_context = ssl.create_default_context()
        ssl_context.check_hostname = False
        ssl_context.verify_mode = ssl.CERT_NONE

        if voice_config is None:
            voice_config = VOICE_CONFIG.get(language, VOICE_CONFIG['zh'])
        audio_data = b""

        try:
            async with websockets.connect(
                MINIMAX_TTS_URL,
                additional_headers=headers,
                ssl=ssl_context,
            ) as ws:
                connected = json.loads(await ws.recv())
                if connected.get("event") != "connected_success":
                    return False, "连接失败"

                start_msg = {
                    "event": "task_start",
                    "model": MINIMAX_TTS_MODEL,
                    "voice_setting": voice_config,
                    "audio_setting": AUDIO_CONFIG
                }
                await ws.send(json.dumps(start_msg))
                resp = json.loads(await ws.recv())

                if resp.get("event") != "task_started":
                    return False, "任务启动失败"

                await ws.send(json.dumps({
                    "event": "task_continue",
                    "text": text
                }))

                while True:
                    resp = json.loads(await ws.recv())
                    if "data" in resp and "audio" in resp["data"]:
                        audio = resp["data"]["audio"]
                        if audio:
                            audio_data += bytes.fromhex(audio)
                    if resp.get("is_final"):
                        break

                await ws.send(json.dumps({"event": "task_finish"}))

                with open(output_path, "wb") as f:
                    f.write(audio_data)

                return True, None

        except Exception as e:
            return False, _exception_type_and_repr(e)

    async def _tts_openai(
        self,
        text: str,
        output_path: str,
        voice_config: dict,
    ) -> tuple[bool, Optional[str]]:
        """OpenAI TTS 合成（gpt-4o-mini-tts 等），输出 mp3 文件"""
        if not _OPENAI_AVAILABLE:
            return False, "未安装 openai 库，请 pip install openai"

        api_key = voice_config.get("api_key")
        if not api_key:
            return False, "未配置 OpenAI TTS API Key（OPENAI_TTS_API_KEY 或 COMMENTARY_API_KEY）"

        try:
            client = _AsyncOpenAI(
                api_key=api_key,
                base_url=voice_config.get("base_url", "https://api.openai.com/v1"),
            )
            model = voice_config.get("model", "gpt-4o-mini-tts-2025-03-20")
            kwargs = dict(
                model=model,
                voice=voice_config.get("voice", "ballad"),
                input=text,
                response_format="mp3",
                speed=voice_config.get("speed", 1.25),
            )
            # instructions 仅 gpt-4o-mini-tts / gpt-4o-tts 支持，其余模型跳过
            instructions = voice_config.get("instructions")
            if instructions and "gpt-4o" in model:
                kwargs["instructions"] = instructions

            async with client.audio.speech.with_streaming_response.create(**kwargs) as response:
                with open(output_path, "wb") as f:
                    async for chunk in response.iter_bytes(chunk_size=4096):
                        f.write(chunk)
            return True, None
        except Exception as e:
            return False, _exception_type_and_repr(e)

    def can_generate_audio(
        self,
        language: str = "zh",
        voice_config: dict = None,
    ) -> tuple[bool, str]:
        """Validate TTS prerequisites without starting synthesis."""
        cfg = voice_config or VOICE_CONFIG.get(language, VOICE_CONFIG["zh"]) or {}
        provider = str(cfg.get("tts_provider", "minimax") or "minimax").strip().lower()

        if provider == "openai":
            if not _OPENAI_AVAILABLE:
                return False, "openai library is not installed"
            if not str(cfg.get("api_key") or "").strip():
                return False, "OpenAI TTS API key is missing"
            return True, ""

        if provider == "minimax":
            if not _WEBSOCKETS_AVAILABLE:
                return False, "websockets library is not installed"
            if not self.minimax_key:
                return False, "MiniMax API key is missing"
            if not str(cfg.get("voice_id") or "").strip():
                return False, "MiniMax voice_id is missing"
            return True, ""

        return False, f"unsupported tts_provider: {provider}"

    def generate_audio(
        self,
        text: str,
        output_path: str,
        language: str = 'zh',
        voice_config: dict = None,
    ) -> tuple[bool, float]:
        """
        生成 TTS 音频。根据 voice_config["tts_provider"] 自动路由到 OpenAI 或 MiniMax。

        参数:
            voice_config: 覆盖默认音色配置（多风格模式时传入 COMMENTARY_STYLES[style_id]["voice_zh/en"]）
        返回: (是否成功, 耗时秒数)
        """
        if not text or len(text.strip()) < 5:
            print(f"    [warn] 文本内容太短，跳过 TTS")
            return False, 0

        start_time = time.time()
        lang_label = '中文' if language == 'zh' else '英文'
        print(f"    [tts] 生成{lang_label}语音...")

        cfg = voice_config or VOICE_CONFIG.get(language, VOICE_CONFIG['zh'])
        can_audio, reason = self.can_generate_audio(language, cfg)
        if not can_audio:
            print(f"      [error] {_console_safe_text(reason)}")
            return False, 0
        provider = (cfg or {}).get("tts_provider", "minimax")

        if provider == "openai":
            success, error = asyncio.run(self._tts_openai(text, output_path, cfg))
        else:
            success, error = asyncio.run(
                self._tts_websocket(text, output_path, language, voice_config=cfg)
            )

        elapsed = time.time() - start_time

        if success:
            file_size = os.path.getsize(output_path) / 1024
            print(f"      [ok] 完成 ({file_size:.1f} KB, {elapsed:.2f}秒)")
            return True, elapsed
        else:
            print(f"      [error] {_console_safe_text(error)}")
            return False, elapsed

    # ===========================================
    # 4. 视频 mux（将音频合入视频）
    # ===========================================

    @staticmethod
    def _get_media_duration(path: str) -> float:
        """获取音/视频时长（秒）"""
        try:
            proc = subprocess.run(
                ['ffprobe', '-v', 'error', '-show_entries', 'format=duration',
                 '-of', 'default=noprint_wrappers=1:nokey=1', str(path)],
                capture_output=True, text=True, timeout=10)
            if proc.returncode == 0 and proc.stdout.strip():
                return float(proc.stdout.strip())
        except Exception:
            pass
        return 0.0

    @staticmethod
    def mux_audio_to_video(
        video_path: str,
        audio_path: str,
        output_path: str,
    ) -> bool:
        """
        使用 FFmpeg 将音频合并到视频。
        始终保留完整视频时长：若解说短于视频，用静音填充至与视频同长，不裁切画面。
        """
        print(f"  [mux] 合并音频到视频...")
        print(f"     视频: {Path(video_path).name}")
        print(f"     音频: {Path(audio_path).name}")

        video_dur = VideoCommentaryGenerator._get_media_duration(video_path)
        audio_dur = VideoCommentaryGenerator._get_media_duration(audio_path)

        if video_dur > 0 and audio_dur < video_dur - 0.5:
            pad_dur = video_dur - audio_dur
            print(f"     保留完整视频 {video_dur:.1f}s，解说 {audio_dur:.1f}s，尾段 {pad_dur:.1f}s 静音")
            filter_complex = f"[1:a]apad=whole_dur={video_dur}[a]"
            cmd = [
                'ffmpeg', '-i', str(video_path), '-i', str(audio_path),
                '-filter_complex', filter_complex,
                '-map', '0:v:0', '-map', '[a]',
                '-c:v', 'copy', '-c:a', 'aac', '-b:a', '192k',
                '-t', str(video_dur),
                '-y', str(output_path),
            ]
        else:
            cmd = [
                'ffmpeg', '-i', str(video_path), '-i', str(audio_path),
                '-c:v', 'copy', '-c:a', 'aac', '-b:a', '192k',
                '-map', '0:v:0', '-map', '1:a:0',
                '-t', str(video_dur) if video_dur > 0 else None,
                '-y', str(output_path),
            ]
            cmd = [x for x in cmd if x is not None]

        try:
            result = subprocess.run(
                cmd, capture_output=True, text=True, timeout=120
            )

            if result.returncode == 0 and Path(output_path).exists():
                size = Path(output_path).stat().st_size / (1024 * 1024)
                print(f"     [ok] 输出视频: {Path(output_path).name} ({size:.1f} MB)")
                return True
            else:
                print("     [error] FFmpeg failed")
                if result.stderr:
                    print(f"       {_console_safe_text(result.stderr[-200:])}")
                return False

        except subprocess.TimeoutExpired:
            print("     [error] FFmpeg timed out")
            return False
        except FileNotFoundError:
            print("     [error] FFmpeg not found. Install ffmpeg and ensure it is on PATH.")
            return False
        except Exception as e:
            print(f"     [error] mux failed: {_console_safe_text(e)}")
            return False

    # ===========================================
    # 5. 完整处理流程
    # ===========================================

    def process_video(
        self,
        video_path: str,
        lineup_info: str = "",
        output_dir: str = "output",
        languages: list = None,
        mux: bool = True,
    ) -> dict:
        """
        完整处理单个视频（自动选择模式）。

        参数:
            video_path: 视频路径
            lineup_info: 阵容文本（可为空）
            output_dir: 输出目录
            languages: 要生成的语言列表，默认 ["zh", "en"]
            mux: 是否将音频合入视频生成最终文件

        返回: 处理结果 dict
        """
        if languages is None:
            languages = ["zh", "en"]

        output_path = Path(output_dir)
        output_path.mkdir(parents=True, exist_ok=True)

        # -- 检测元数据 --
        meta = detect_clip_metadata(video_path)
        duration = meta["duration"]
        event_type = meta["event_type"]
        video_name = Path(video_path).stem
        has_lineup = bool(lineup_info.strip())

        limits = get_duration_limits(duration)

        print(f"\n{'=' * 60}")
        print(f"[video] 处理视频: {meta['filename']}")
        print(f"   时长: {duration:.1f}秒 | 事件: {event_type} | 阵容: {'有' if has_lineup else '无'}")
        print(f"   字数规则: 中文≤{limits['zh_max']}字, 英文≤{limits['en_max']}词 ({limits['label']})")
        print(f"{'=' * 60}")

        result = {
            'video': video_path,
            'metadata': meta,
            'scenes': [],
            'audio_files': [],
            'srt_files': [],
            'final_videos': [],
        }

        # 时间轴分析模式已废弃，统一走简单模式
        result = self._process_simple_mode(
            video_path, video_name, lineup_info, has_lineup,
            duration, event_type, output_path, languages, result
        )

        # -- Mux 最终视频 --
        if mux and self.minimax_key:
            self._mux_final_videos(
                video_path, video_name, output_path, languages, result
            )

        print(f"\n[done] 处理完成: {_console_safe_text(meta['filename'])}")
        return result

    def _process_simple_mode(
        self, video_path, video_name, lineup_info, has_lineup,
        duration, event_type, output_path, languages, result
    ) -> dict:
        """简单模式（短视频或时间轴回退）"""
        print(f"\n  [模式] 简单模式（一次性生成解说词）")

        commentary = self.generate_full_commentary(
            video_path, lineup_info, duration, event_type
        )
        result['scenes'] = [{'commentary': commentary, 'start_time': 0, 'end_time': duration}]

        # 保存文本
        txt_file = output_path / f"{video_name}_commentary.txt"
        with open(txt_file, 'w', encoding='utf-8') as f:
            f.write(f"中文解说：\n{commentary.get('zh', '')}\n\n")
            f.write(f"English Commentary:\n{commentary.get('en', '')}\n")
        print(f"  [ok] 解说词已保存: {txt_file.name}")

        # 也保存 JSON 格式（方便合并音频使用）
        json_file = output_path / f"{video_name}_commentary.json"
        with open(json_file, 'w', encoding='utf-8') as f:
            json.dump(result['scenes'], f, ensure_ascii=False, indent=2)

        # 生成音频
        if self.minimax_key:
            for lang in languages:
                text = commentary.get(lang, '')
                if text:
                    audio_path = output_path / f"{video_name}_{lang}_merged.mp3"
                    success, _ = self.generate_audio(text, str(audio_path), lang)
                    if success:
                        result['audio_files'].append(str(audio_path))

        # 生成 SRT
        for lang in languages:
            srt_file = output_path / f"{video_name}_{lang}.srt"
            self._generate_srt(result['scenes'], srt_file, lang)
            result['srt_files'].append(str(srt_file))

        return result

    def _mux_final_videos(
        self, video_path, video_name, output_path, languages, result
    ):
        """将合并后的音频 mux 到原视频"""
        print(f"\n  [video] 生成最终配音视频...")

        final_dir = output_path / "final"
        final_dir.mkdir(exist_ok=True)

        for lang in languages:
            merged_audio = output_path / f"{video_name}_{lang}_merged.mp3"
            if merged_audio.exists():
                final_video = final_dir / f"{video_name}_{lang}.mp4"
                success = self.mux_audio_to_video(
                    video_path, str(merged_audio), str(final_video)
                )
                if success:
                    result['final_videos'].append(str(final_video))

    def _generate_srt(self, scenes: list, output_path: Path, language: str = 'zh'):
        """生成 SRT 字幕文件"""
        def format_time(seconds):
            td = timedelta(seconds=seconds)
            hours = int(td.total_seconds() // 3600)
            minutes = int((td.total_seconds() % 3600) // 60)
            secs = int(td.total_seconds() % 60)
            millis = int((td.total_seconds() % 1) * 1000)
            return f"{hours:02d}:{minutes:02d}:{secs:02d},{millis:03d}"

        with open(output_path, 'w', encoding='utf-8') as f:
            for i, scene in enumerate(scenes, 1):
                start_time = format_time(scene.get('start_time', 0))
                end_time = format_time(scene.get('end_time', 0))
                commentary = scene.get('commentary', {}).get(language, '')

                f.write(f"{i}\n")
                f.write(f"{start_time} --> {end_time}\n")
                f.write(f"{commentary}\n\n")

        print(f"  [ok] SRT 字幕: {output_path.name}")


# ===========================================
# 便捷函数
# ===========================================

def process_video(
    video_path: str,
    lineup_info: str = "",
    output_dir: str = "output",
    languages: list = None,
    mux: bool = True,
) -> dict:
    """处理单个视频的便捷函数"""
    generator = VideoCommentaryGenerator()
    return generator.process_video(
        video_path, lineup_info, output_dir, languages, mux
    )


def generate_commentary(video_path: str, lineup_info: str = "") -> dict:
    """仅生成解说词的便捷函数"""
    generator = VideoCommentaryGenerator()
    meta = detect_clip_metadata(video_path)
    return generator.generate_full_commentary(
        video_path, lineup_info, meta["duration"], meta["event_type"]
    )


# ===========================================
# 主程序
# ===========================================

if __name__ == "__main__":
    import sys

    if not DASHSCOPE_API_KEY:
        print("[error] 请设置 DASHSCOPE_API_KEY 环境变量")
        print("   export DASHSCOPE_API_KEY='your-key'")
        sys.exit(1)

    if len(sys.argv) > 1:
        video_path = sys.argv[1]
        lineup_path = sys.argv[2] if len(sys.argv) > 2 else None
        lineup_info = read_lineup_file(lineup_path) if lineup_path else ""
        result = process_video(video_path, lineup_info)
        print(f"\n处理结果: {json.dumps(result, ensure_ascii=False, indent=2)}")
    else:
        print("用法: python core_generator.py <video_path> [lineup_file]")
        print("\n示例:")
        print("  python core_generator.py test.mp4")
        print("  python core_generator.py test.mp4 lineup.xlsx")
