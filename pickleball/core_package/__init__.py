"""
体育视频配音生成器

支持多运动类型，通过 prompts/ 目录扩展。本目录默认可用匹克球（pickleball）。

使用方法:

    # 推荐：简化解说入口（见 run_simple_commentary.py）
    python run_simple_commentary.py --events-file ... --clips-dir ... --output output

    # 事件驱动 pipeline 示例（见 run_events_pipeline.py）
    python run_events_pipeline.py --video ... --events ... --sport pickleball

    # 作为包导入（将本仓库上级目录加入 PYTHONPATH，或 pip install -e .）
    from core_package import VideoCommentaryGenerator, set_sport

    set_sport("pickleball")
    generator = VideoCommentaryGenerator()
    result = generator.process_video("video.mp4")
"""

import os
import sys

# 子模块仍使用顶层 `from config import …`；导入本包时需保证 core_package 根在 path 上
_pkg_root = os.path.dirname(os.path.abspath(__file__))
if _pkg_root not in sys.path:
    sys.path.insert(0, _pkg_root)

from .pipeline.core_generator import (
    VideoCommentaryGenerator,
    process_video,
    generate_commentary,
    detect_clip_metadata,
    read_lineup_file,
)
from .pipeline.audio_merger import (
    merge_audio_simple,
    merge_audio_with_timeline,
    process_output_directory,
    get_video_duration,
)
from .pipeline.prompt_templates import (
    build_prompt,
    detect_event_type_from_filename,
    get_scene_prompt,
    set_sport,
)
from .pipeline.sport_loader import (
    load_sport,
    list_sports,
    SportConfig,
)
from .config import (
    DASHSCOPE_API_KEY,
    DASHSCOPE_MODEL,
    MINIMAX_API_KEY,
    VOICE_CONFIG,
    AUDIO_CONFIG,
    DURATION_RULES,
    DEFAULT_SPORT,
    SKIP_TIMELINE_THRESHOLD,
    get_duration_limits,
)

__version__ = "2.1.0"

__all__ = [
    "VideoCommentaryGenerator",
    "process_video",
    "generate_commentary",
    "detect_clip_metadata",
    "read_lineup_file",
    "merge_audio_simple",
    "merge_audio_with_timeline",
    "process_output_directory",
    "get_video_duration",
    "build_prompt",
    "detect_event_type_from_filename",
    "get_scene_prompt",
    "set_sport",
    "load_sport",
    "list_sports",
    "SportConfig",
    "DASHSCOPE_API_KEY",
    "DASHSCOPE_MODEL",
    "MINIMAX_API_KEY",
    "VOICE_CONFIG",
    "AUDIO_CONFIG",
    "DURATION_RULES",
    "DEFAULT_SPORT",
    "SKIP_TIMELINE_THRESHOLD",
    "get_duration_limits",
]
