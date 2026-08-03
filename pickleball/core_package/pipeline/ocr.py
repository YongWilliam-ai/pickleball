"""
OCR 工具：识别视频帧中的比赛时钟，用于计算解说音频延迟偏移。

主要接口：
  detect_clock_region(frame_bgr)          → "M:SS" 字符串或 None
  find_game_time_in_clip(clip, game_time) → 事件帧时间戳（秒）或 None
  heuristic_audio_delay(clip_dur, lead_in) → 启发式延迟（方案二兜底）
  compute_audio_delay(clip_path, game_time, lead_in) → 最终延迟秒数
"""

from __future__ import annotations

import json
import re
import logging
import warnings
from collections import defaultdict
from pathlib import Path
from typing import Optional, Tuple, List, Dict, Any

# 忽略 torch DataLoader 关于 pin_memory 的无害提示
warnings.filterwarnings(
    "ignore",
    message=".*pin_memory.*",
    category=UserWarning,
    module="torch.utils.data.dataloader",
)

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Optional imports
# ---------------------------------------------------------------------------

try:
    import cv2 as _cv2
    _CV2_AVAILABLE = True
except ImportError:
    _cv2 = None  # type: ignore
    _CV2_AVAILABLE = False

try:
    import easyocr as _easyocr
    _EASYOCR_AVAILABLE = True
except ImportError:
    _easyocr = None  # type: ignore
    _EASYOCR_AVAILABLE = False

try:
    from PIL import Image as _PILImage
    import pytesseract as _pytesseract
    _TESSERACT_AVAILABLE = True
except ImportError:
    _PILImage = None  # type: ignore
    _pytesseract = None  # type: ignore
    _TESSERACT_AVAILABLE = False

# Lazy-initialised EasyOCR reader (English only, no GPU by default)
_easyocr_reader = None


def _get_easyocr_reader():
    global _easyocr_reader
    if _easyocr_reader is None:
        logger.debug("初始化 EasyOCR reader（首次加载较慢）…")
        _easyocr_reader = _easyocr.Reader(["en"], gpu=False, verbose=False)
    return _easyocr_reader


# ---------------------------------------------------------------------------
# Clock time helpers
# ---------------------------------------------------------------------------

_CLOCK_RE = re.compile(r"\b(\d{1,2}):(\d{2})\b")


def _parse_clock(text: str) -> Optional[int]:
    """将 'M:SS' 字符串解析为总秒数，找不到合法值返回 None。"""
    for m in _CLOCK_RE.finditer(text):
        mins, secs = int(m.group(1)), int(m.group(2))
        if 0 <= mins <= 12 and 0 <= secs <= 59:
            return mins * 60 + secs
    return None


def _clock_str_to_seconds(game_time: str) -> Optional[int]:
    """将来自 log 的 game_time 字符串（如 '9:40'）解析为秒数。"""
    return _parse_clock(game_time)


# ---------------------------------------------------------------------------
# Core OCR functions
# ---------------------------------------------------------------------------

# Default ROI (比例坐标): (x_start, y_start, x_end, y_end)
# 对应截图中左下角记分牌里的比赛时钟区域（包含 EASL logo 右侧的蓝色时间条）。
# 这里预留稍大一些的范围，覆盖大致 5-30% 宽、78-97% 高，以增加不同分辨率下的鲁棒性。
_DEFAULT_CLOCK_ROI = (0.05, 0.78, 0.30, 0.97)
_DEFAULT_SCORE_ROIS = (
    (0.00, 0.00, 0.38, 0.20),
    (0.62, 0.00, 1.00, 0.20),
    (0.00, 0.72, 0.38, 1.00),
    (0.62, 0.72, 1.00, 1.00),
)
_SCORE_RE = re.compile(r"\b(\d{1,2})\s*[:：-]\s*(\d{1,2})\b")


def _crop_clock_roi(frame_bgr, roi: Tuple[float, float, float, float]):
    """按比例坐标裁剪时钟区域，返回 BGR ndarray。"""
    h, w = frame_bgr.shape[:2]
    x1 = int(roi[0] * w)
    y1 = int(roi[1] * h)
    x2 = int(roi[2] * w)
    y2 = int(roi[3] * h)
    return frame_bgr[y1:y2, x1:x2]


def _preprocess_for_ocr(crop_bgr):
    """灰度 + 放大 + 二值化，提升 OCR 准确率。"""
    gray = _cv2.cvtColor(crop_bgr, _cv2.COLOR_BGR2GRAY)
    # 放大 3× 使数字更清晰
    scale = 3
    gray = _cv2.resize(gray, (gray.shape[1] * scale, gray.shape[0] * scale),
                       interpolation=_cv2.INTER_CUBIC)
    # 自适应阈值二值化
    binary = _cv2.adaptiveThreshold(
        gray, 255,
        _cv2.ADAPTIVE_THRESH_GAUSSIAN_C,
        _cv2.THRESH_BINARY_INV,
        blockSize=15, C=8,
    )
    return binary


def detect_clock_region(
    frame_bgr,
    clock_roi: Tuple[float, float, float, float] = _DEFAULT_CLOCK_ROI,
) -> Optional[str]:
    """
    对单帧 BGR 图像 crop 时钟区域，返回识别到的 'M:SS' 字符串，或 None。

    优先使用 easyocr；若未安装则降级到 pytesseract。
    """
    if not _CV2_AVAILABLE:
        logger.warning("opencv-python 未安装，无法做帧 OCR")
        return None

    crop = _crop_clock_roi(frame_bgr, clock_roi)
    if crop.size == 0:
        return None

    # --- EasyOCR ---
    if _EASYOCR_AVAILABLE:
        try:
            reader = _get_easyocr_reader()
            results = reader.readtext(crop, detail=0, paragraph=False)
            text = " ".join(results)
            val = _parse_clock(text)
            if val is not None:
                m, s = divmod(val, 60)
                return f"{m}:{s:02d}"
        except Exception as e:
            logger.debug(f"EasyOCR 识别出错: {e}")

    # --- Pytesseract fallback ---
    if _TESSERACT_AVAILABLE:
        try:
            binary = _preprocess_for_ocr(crop)
            pil_img = _PILImage.fromarray(binary)
            # --psm 7: 单行文字；whitelist 只保留数字和冒号
            cfg = "--psm 7 -c tessedit_char_whitelist=0123456789:"
            text = _pytesseract.image_to_string(pil_img, config=cfg)
            val = _parse_clock(text)
            if val is not None:
                m, s = divmod(val, 60)
                return f"{m}:{s:02d}"
        except Exception as e:
            logger.debug(f"pytesseract 识别出错: {e}")

    return None


def _extract_ocr_text_candidates(crop_bgr) -> List[str]:
    """Run available OCR engines on a crop and return raw text candidates."""
    results: List[str] = []
    if crop_bgr is None or getattr(crop_bgr, "size", 0) == 0:
        return results

    if _EASYOCR_AVAILABLE:
        try:
            reader = _get_easyocr_reader()
            detected = reader.readtext(crop_bgr, detail=0, paragraph=False)
            if detected:
                results.append(" ".join(str(x) for x in detected if str(x).strip()))
        except Exception as e:
            logger.debug(f"EasyOCR score text error: {e}")

    if _TESSERACT_AVAILABLE and _CV2_AVAILABLE:
        try:
            binary = _preprocess_for_ocr(crop_bgr)
            pil_img = _PILImage.fromarray(binary)
            cfg = "--psm 6 -c tessedit_char_whitelist=0123456789:-:"
            results.append(_pytesseract.image_to_string(pil_img, config=cfg))
        except Exception as e:
            logger.debug(f"Tesseract score text error: {e}")
    return [x.strip() for x in results if str(x).strip()]


def _normalize_score_text(text: str) -> Optional[str]:
    """Normalize OCR/API score text into a conservative `A:B` or `A:B, C:D` form."""
    text = str(text or "")
    text = text.replace("：", ":").replace("–", "-").replace("—", "-")
    text = re.sub(r"[|/]", " ", text)
    matches = _SCORE_RE.findall(text)
    if not matches:
        return None
    parts = []
    seen = set()
    for left, right in matches:
        try:
            a, b = int(left), int(right)
        except Exception:
            continue
        if not (0 <= a <= 99 and 0 <= b <= 99):
            continue
        token = f"{a}:{b}"
        if token not in seen:
            parts.append(token)
            seen.add(token)
    if not parts:
        return None
    return ", ".join(parts[:2])


def detect_score_text_regions(
    frame_bgr,
    score_rois: Tuple[Tuple[float, float, float, float], ...] = _DEFAULT_SCORE_ROIS,
) -> List[str]:
    """Read score-like text from several likely scoreboard regions."""
    if not _CV2_AVAILABLE or frame_bgr is None:
        return []
    detected: List[str] = []
    for roi in score_rois:
        crop = _crop_clock_roi(frame_bgr, roi)
        for raw_text in _extract_ocr_text_candidates(crop):
            normalized = _normalize_score_text(raw_text)
            if normalized:
                detected.append(normalized)
    return detected


def extract_visible_score_text_from_clip(
    clip_path: str,
    sample_offsets: Optional[List[float]] = None,
    score_rois: Tuple[Tuple[float, float, float, float], ...] = _DEFAULT_SCORE_ROIS,
) -> Dict[str, Any]:
    """
    Conservatively read visible scoreboard text from a clip.

    Returns:
      {
        "score_text_visible": "11:5" | "11:5, 10:5" | "unknown",
        "score_confidence": "high|medium|low",
        "score_evidence": "...",
        "debug_frames": [...]
      }
    """
    result: Dict[str, Any] = {
        "score_text_visible": "unknown",
        "score_confidence": "low",
        "score_evidence": "",
        "debug_frames": [],
    }
    if not _CV2_AVAILABLE:
        return result

    cap = _cv2.VideoCapture(str(clip_path))
    if not cap.isOpened():
        logger.warning(f"无法打开视频用于比分 OCR: {clip_path}")
        return result

    fps = cap.get(_cv2.CAP_PROP_FPS) or 25.0
    total_frames = int(cap.get(_cv2.CAP_PROP_FRAME_COUNT))
    duration = total_frames / fps if fps > 0 and total_frames > 0 else 0.0
    offsets = sample_offsets or [0.4, max(duration * 0.45, 0.6), max(duration - 0.5, 0.8)]

    votes: defaultdict[str, int] = defaultdict(int)
    evidence: defaultdict[str, List[str]] = defaultdict(list)
    debug_frames: List[Dict[str, Any]] = []

    try:
        for raw_offset in offsets:
            offset = max(0.0, min(float(raw_offset), max(duration - 0.1, 0.0)))
            frame_idx = int(offset * fps) if fps > 0 else 0
            cap.set(_cv2.CAP_PROP_POS_FRAMES, frame_idx)
            ret, frame = cap.read()
            if not ret or frame is None:
                continue

            candidates = detect_score_text_regions(frame, score_rois=score_rois)
            debug_frames.append({
                "offset": round(offset, 2),
                "candidates": candidates,
            })
            for token in candidates:
                votes[token] += 1
                evidence[token].append(f"{offset:.2f}s")
    finally:
        cap.release()

    result["debug_frames"] = debug_frames
    if not votes:
        return result

    best_text, best_count = max(votes.items(), key=lambda item: item[1])
    if best_count >= 2:
        result["score_text_visible"] = best_text
        result["score_confidence"] = "high"
        result["score_evidence"] = "OCR一致帧: " + ", ".join(evidence.get(best_text, [])[:4])
    else:
        result["score_text_visible"] = best_text
        result["score_confidence"] = "medium"
        result["score_evidence"] = "OCR单帧候选: " + ", ".join(evidence.get(best_text, [])[:2])
    return result


# ---------------------------------------------------------------------------
# Clip scanner
# ---------------------------------------------------------------------------


def find_game_time_in_clip(
    clip_path: str,
    game_time: str,
    sample_interval: float = 0.5,
    clock_roi: Optional[Tuple[float, float, float, float]] = None,
    search_window: Optional[Tuple[float, float]] = None,
) -> Optional[float]:
    """
    扫描 clip 视频，找到比赛时钟读数第一次 ≤ game_time 的帧时间戳（秒）。

    参数
    ----
    clip_path       : 视频文件路径
    game_time       : 目标时钟字符串，如 '9:40'
    sample_interval : 抽帧间隔（秒），默认 0.5s
    clock_roi       : (x1, y1, x2, y2) 比例坐标；None → 使用默认区域
    search_window   : (start_sec, end_sec) 只扫描视频的该时间范围；None → 全段

    返回
    ----
    浮点时间戳（秒），找不到则返回 None。
    """
    if not _CV2_AVAILABLE:
        logger.warning("opencv-python 未安装，跳过 OCR 时钟检测")
        return None

    target_secs = _clock_str_to_seconds(game_time)
    if target_secs is None:
        logger.warning(f"无法解析 game_time='{game_time}'")
        return None

    roi = clock_roi if clock_roi is not None else _DEFAULT_CLOCK_ROI

    cap = _cv2.VideoCapture(str(clip_path))
    if not cap.isOpened():
        logger.error(f"无法打开视频: {clip_path}")
        return None

    fps = cap.get(_cv2.CAP_PROP_FPS) or 25.0
    total_frames = int(cap.get(_cv2.CAP_PROP_FRAME_COUNT))
    clip_dur = total_frames / fps

    start_sec = search_window[0] if search_window else 0.0
    end_sec = search_window[1] if search_window else clip_dur

    step_frames = max(1, int(sample_interval * fps))

    result_ts: Optional[float] = None

    t = start_sec
    while t <= end_sec:
        frame_idx = int(t * fps)
        cap.set(_cv2.CAP_PROP_POS_FRAMES, frame_idx)
        ret, frame = cap.read()
        if not ret:
            break

        clock_str = detect_clock_region(frame, clock_roi=roi)
        if clock_str is not None:
            frame_secs = _parse_clock(clock_str)
            if frame_secs is not None and frame_secs <= target_secs:
                result_ts = t
                logger.debug(
                    f"  OCR 命中: t={t:.2f}s → clock='{clock_str}' "
                    f"({frame_secs}s ≤ target {target_secs}s)"
                )
                break

        t += sample_interval

    cap.release()

    if result_ts is None:
        logger.debug(
            f"find_game_time_in_clip: 未在 clip '{clip_path}' 中"
            f" 找到 clock ≤ '{game_time}'"
        )
    return result_ts


# ---------------------------------------------------------------------------
# Heuristic fallback (方案二)
# ---------------------------------------------------------------------------


def heuristic_audio_delay(clip_dur: float, lead_in: float = 5.0) -> float:
    """
    启发式延迟：假设关键时刻在片段 70% 处。

    例：10s 片段 → estimated_event_t=7s → delay=max(0, 7-5)=2s
    """
    estimated_event_t = clip_dur * 0.7
    return max(0.0, estimated_event_t - lead_in)


# ---------------------------------------------------------------------------
# High-level helper
# ---------------------------------------------------------------------------


def compute_audio_delay(
    clip_path: str,
    game_time: str,
    lead_in: float = 5.0,
    sample_interval: float = 0.5,
    clock_roi: Optional[Tuple[float, float, float, float]] = None,
    use_heuristic_fallback: bool = True,
) -> float:
    """
    计算解说音频应延迟多少秒后再开始播放。

    流程：
    1. 用 OCR 在 clip 中找到 clock == game_time 的帧时间戳 T_event
    2. audio_delay = max(0, T_event - lead_in)
    3. 若 OCR 失败且 use_heuristic_fallback=True，降级到启发式估算

    参数
    ----
    clip_path             : 视频路径
    game_time             : 目标时钟字符串（如 '9:40'）
    lead_in               : 希望解说在事件发生前多少秒开口（默认 5s）
    sample_interval       : OCR 抽帧间隔（秒）
    clock_roi             : 时钟 ROI 比例坐标
    use_heuristic_fallback: OCR 失败时是否用启发式兜底

    返回
    ----
    delay 秒数（≥ 0）
    """
    # 尝试 OCR
    t_event = find_game_time_in_clip(
        clip_path,
        game_time,
        sample_interval=sample_interval,
        clock_roi=clock_roi,
    )

    if t_event is not None:
        delay = max(0.0, t_event - lead_in)
        logger.info(
            f"OCR 延迟计算: T_event={t_event:.2f}s, lead_in={lead_in}s "
            f"→ audio_delay={delay:.2f}s"
        )
        return delay

    # OCR 失败
    if use_heuristic_fallback:
        clip_dur = _get_clip_duration(clip_path)
        delay = heuristic_audio_delay(clip_dur, lead_in=lead_in)
        logger.info(
            f"OCR 未命中，启发式兜底: clip_dur={clip_dur:.1f}s "
            f"→ audio_delay={delay:.2f}s"
        )
        return delay

    return 0.0


def _get_clip_duration(clip_path: str) -> float:
    """用 opencv 或 ffprobe 获取视频时长（秒）。"""
    if _CV2_AVAILABLE:
        cap = _cv2.VideoCapture(str(clip_path))
        if cap.isOpened():
            fps = cap.get(_cv2.CAP_PROP_FPS) or 25.0
            frames = cap.get(_cv2.CAP_PROP_FRAME_COUNT)
            cap.release()
            if fps > 0 and frames > 0:
                return frames / fps

    # Fallback: ffprobe
    import subprocess
    try:
        proc = subprocess.run(
            ["ffprobe", "-v", "error", "-select_streams", "v:0",
             "-show_entries", "stream=duration",
             "-of", "default=noprint_wrappers=1:nokey=1", str(clip_path)],
            capture_output=True, text=True, timeout=10,
        )
        if proc.returncode == 0 and proc.stdout.strip():
            return float(proc.stdout.strip())
    except Exception:
        pass
    return 0.0
#
# ---------------------------------------------------------------------------
# CLI helpers: 从 timeline log 自动推断 game_time
# ---------------------------------------------------------------------------


def _load_key_events_from_log(timeline_path: str) -> List[Dict[str, Any]]:
    """
    从 timeline log 文件中解析出 key_events 列表。

    日志格式大致为:
        TIMESTAMP | LEVEL | { ... "key_events": [ ... ] }
    这里做一个宽松解析：截取第一个 '{' 到最后一个 '}' 之间的内容作为 JSON。
    """
    text = Path(timeline_path).read_text(encoding="utf-8")
    start = text.find("{")
    end = text.rfind("}")
    if start == -1 or end == -1 or end <= start:
        raise ValueError(f"无法在日志中找到 JSON 内容: {timeline_path}")
    blob = text[start : end + 1]
    data = json.loads(blob)
    events = data.get("key_events") or []
    if not isinstance(events, list):
        raise ValueError(f"日志 JSON 中 key_events 不是列表: {timeline_path}")
    return events  # type: ignore[return-value]


def _parse_clip_timestamps_from_name(clip_path: str) -> Optional[Tuple[float, float]]:
    """
    从 clip 文件名中解析 start/end 时间戳：
      例如: clip_01_score_change_265.60-277.10.mp4
    """
    name = Path(clip_path).name
    # 找到最后一个 '_' 与 '.mp4' 之间的 'start-end'
    if "_" not in name or "-" not in name:
        return None
    base, _ext = name.rsplit(".", 1)
    tail = base.split("_")[-1]
    if "-" not in tail:
        return None
    s_str, e_str = tail.split("-", 1)
    try:
        return float(s_str), float(e_str)
    except ValueError:
        return None


def infer_game_time_from_timeline(
    clip_path: str,
    timeline_path: str,
    tolerance: float = 0.2,
) -> Optional[str]:
    """
    根据 clip 文件名中的 start/end 时间戳，在 timeline log 的 key_events 中
    找到对应事件并返回其 game_time。

    匹配条件：
      abs(start_timestamp - clip_start) <= tolerance 且
      abs(end_timestamp - clip_end)     <= tolerance
    """
    events = _load_key_events_from_log(timeline_path)

    clip_name = Path(clip_path).name

    # 优先通过 video_clip 字段精确匹配（新版本 timeline 推荐方式）
    for ev in events:
        vc = ev.get("video_clip")
        if isinstance(vc, str) and vc.strip() == clip_name:
            gt = (ev.get("game_time") or "").strip()
            if gt:
                return gt

    # 兼容旧版本：退回到 start/end 时间戳近似匹配
    se = _parse_clip_timestamps_from_name(clip_name)
    if se is not None:
        clip_start, clip_end = se

        # 先按照 event_type 给一个轻微优先级（score_change > 其他）
        best_gt: Optional[str] = None
        best_score: float = float("inf")

        for ev in events:
            try:
                s = float(ev.get("start_timestamp", -1))
                e = float(ev.get("end_timestamp", -1))
            except (TypeError, ValueError):
                continue

            diff_start = abs(s - clip_start)
            diff_end = abs(e - clip_end)
            score = diff_start + diff_end

            if diff_start <= tolerance or diff_end <= tolerance:
                gt = (ev.get("game_time") or "").strip()
                if not gt:
                    continue

                if ev.get("event_type") == "score_change":
                    score *= 0.5

                if score < best_score:
                    best_score = score
                    best_gt = gt

        if best_gt is not None:
            return best_gt

    # 若 JSON 解析路径未找到，再做一层基于纯文本的宽松匹配（向后兼容各种 log 结构）
    try:
        lines = Path(timeline_path).read_text(encoding="utf-8").splitlines()
    except Exception:
        logger.warning("无法以文本形式读取 timeline: %s", timeline_path)
        return None

    # 在文本中找到包含 clip 文件名的行，然后向上回溯若干行寻找 game_time
    for idx, line in enumerate(lines):
        if clip_name in line:
            # 回溯最多 20 行找 "game_time": "M:SS"
            for j in range(max(0, idx - 20), idx + 1):
                m = _CLOCK_RE.search(lines[j])
                if '"game_time"' in lines[j] and m:
                    gt = m.group(0)
                    logger.info(
                        "从 timeline 文本中回溯匹配到 game_time=%s (clip=%s)",
                        gt,
                        clip_name,
                    )
                    return gt

    logger.warning("未在 timeline 中为 clip 匹配到事件: %s", clip_path)
    return None


if __name__ == "__main__":
    """
    简单命令行测试：

    示例 1：手动指定 game_time
        python -m pipeline.ocr \\
            --clip "core_package/output/东京电击vs新北国王_full_highlight/clips/clip_01_score_change_265.60-277.10.mp4" \\
            --game-time "9:40"

    示例 2：从 timeline log 自动推断当前 clip 的 game_time
        python -m pipeline.ocr \\
            --clip "core_package/output/东京电击vs新北国王_full_highlight/clips/clip_06_score_change_456.00-467.00.mp4" \\
            --events "core_package/timeline/东京电击vs新北国王.log"

    只依赖当前环境已安装的 OCR 库（优先 easyocr，其次 pytesseract）。
    """
    import argparse

    parser = argparse.ArgumentParser(description="测试比赛时钟 OCR 对齐效果")
    parser.add_argument(
        "--clip",
        type=str,
        default=None,
        help="待测试的剪辑视频路径；若未提供则根据 --events 中的 key_events 自动匹配 clips 目录下的文件",
    )
    parser.add_argument(
        "--game-time",
        type=str,
        default=None,
        help="事件发生时的比赛时钟，例如 '8:45'（若不指定，可配合 --events 自动推断）",
    )
    parser.add_argument(
        "--events",
        type=str,
        default=None,
        help="timeline log 路径（用于从 key_events 中根据 clip 匹配 game_time）",
    )
    parser.add_argument(
        "--tolerance",
        type=float,
        default=0.2,
        help="根据 clip 文件名中的 start/end 时间戳匹配 key_events 时允许的误差（秒）",
    )
    parser.add_argument("--lead-in", type=float, default=5.0, help="解说希望提前开口的秒数")
    parser.add_argument("--interval", type=float, default=0.5, help="抽帧间隔（秒）")
    parser.add_argument(
        "--indices",
        type=int,
        nargs="+",
        default=None,
        help="要测试的事件索引（与 timeline 中 key_events 的索引一致）；不指定表示全部事件",
    )
    parser.add_argument(
        "--clips-dir",
        type=str,
        default=None,
        help="clips 所在目录，默认推断为 events 同级 debug/clips 或 output/.../clips",
    )
    args = parser.parse_args()

    # 若显式传入 clip + game_time，则只测一条
    clip_path = args.clip
    game_time = args.game_time

    # 需要从 timeline 自动推断 clips + game_time
    if args.events and (clip_path is None or game_time is None):
        # 解析 key_events
        events = _load_key_events_from_log(args.events)

        # 选出要跑的 indices
        if args.indices is None:
            target_indices = list(range(len(events)))
        else:
            target_indices = args.indices

        # 推断 clips 目录：
        # 1) 若显式指定 --clips-dir 则用它
        # 2) 否则从 key_events[0].video_clip 的相对路径猜测所在目录
        clips_dir = None
        if args.clips_dir:
            clips_dir = Path(args.clips_dir)
        else:
            # 根据当前项目结构，优先按「output/比赛名_full_highlight/clips」推断，
            # 若不存在则退回到「clips/比赛名」
            events_path = Path(args.events).resolve()
            root_dir = events_path.parent.parent  # core_package 目录
            match_stem = events_path.stem  # 如：东京电击vs新北国王

            candidate1 = root_dir / "output" / f"{match_stem}_full_highlight" / "clips"
            candidate2 = root_dir / "clips" / match_stem

            if candidate1.exists():
                clips_dir = candidate1
            elif candidate2.exists():
                clips_dir = candidate2
            else:
                clips_dir = root_dir / "clips"

        if not clips_dir.exists():
            raise SystemExit(f"无法推断 clips 目录，请通过 --clips-dir 显式指定（当前推断: {clips_dir}）")

        print(f"Using clips dir: {clips_dir}")

        for idx in target_indices:
            if idx < 0 or idx >= len(events):
                print(f"[跳过] index={idx} 超出 key_events 范围")
                continue
            ev = events[idx]
            vc = ev.get("video_clip")
            if not isinstance(vc, str) or not vc.strip():
                print(f"[跳过] index={idx} 无 video_clip 字段")
                continue

            clip_path = str((clips_dir / vc).resolve())
            game_time = (ev.get("game_time") or "").strip()
            if not game_time:
                print(f"[跳过] index={idx} 无 game_time 字段")
                continue

            print("-" * 60)
            print(f"Index      : {idx}")
            print(f"Clip       : {clip_path}")
            print(f"Game time  : {game_time}")

            t_event = find_game_time_in_clip(
                clip_path,
                game_time,
                sample_interval=args.interval,
            )

            if t_event is None:
                print("T_event    : 未在该片段中识别到有效比赛时钟（OCR 失败或不在 ROI 内）")
                delay = compute_audio_delay(
                    clip_path,
                    game_time,
                    lead_in=args.lead_in,
                    sample_interval=args.interval,
                    use_heuristic_fallback=True,
                )
                print(f"Delay (s)  : {delay:.3f} （启发式兜底）")
            else:
                delay = max(0.0, t_event - args.lead_in)
                print(f"T_event (s): {t_event:.3f}")
                print(f"Delay (s)  : {delay:.3f}")

        raise SystemExit(0)

    # 保留原先的单 clip 使用方式
    if clip_path is None or game_time is None:
        raise SystemExit("必须提供 --clip + --game-time，或提供 --events 让脚本自动根据 key_events 解析 clip 与 game_time")

    print(f"Clip       : {clip_path}")
    print(f"Game time  : {game_time}")

    t_event = find_game_time_in_clip(
        clip_path,
        game_time,
        sample_interval=args.interval,
    )

    if t_event is None:
        print("T_event    : 未在该片段中识别到有效比赛时钟（OCR 失败或不在 ROI 内）")
        # 仍然给出启发式兜底的延迟，方便肉眼对比
        delay = compute_audio_delay(
            clip_path,
            game_time,
            lead_in=args.lead_in,
            sample_interval=args.interval,
            use_heuristic_fallback=True,
        )
        print(f"Delay (s)  : {delay:.3f} （启发式兜底）")
    else:
        delay = max(0.0, t_event - args.lead_in)
        print(f"T_event (s): {t_event:.3f}")
        print(f"Delay (s)  : {delay:.3f}")
