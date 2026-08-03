"""
配置文件 - 体育视频配音生成器
"""
import os

# ===========================================
# API 配置
# ===========================================

# ===========================================
# 阿里云 DashScope (通义千问)
# ===========================================
DASHSCOPE_API_KEY = os.getenv('DASHSCOPE_API_KEY')
DASHSCOPE_MODEL = os.getenv('DASHSCOPE_MODEL')
# 纯文本调用请走 compatible-mode（与 DASHSCOPE_BASE_URL 常相同）；勿与多模态专用路径混用
DASHSCOPE_COMPATIBLE_BASE_URL = (
    os.getenv('DASHSCOPE_COMPATIBLE_BASE_URL')
    or os.getenv('DASHSCOPE_BASE_URL')
    or 'https://dashscope.aliyuncs.com/compatible-mode/v1'
)
# 主路由失败时，用该模型走 DashScope OpenAI 兼容 /chat/completions（避免纯文本误走 multimodal-generation）
_dm_lower = (DASHSCOPE_MODEL or '').lower()
if os.getenv('DASHSCOPE_TEXT_MODEL'):
    DASHSCOPE_TEXT_MODEL = os.getenv('DASHSCOPE_TEXT_MODEL').strip()
elif 'vl' in _dm_lower or 'vision' in _dm_lower or 'omni' in _dm_lower:
    DASHSCOPE_TEXT_MODEL = 'qwen-plus'
else:
    DASHSCOPE_TEXT_MODEL = (DASHSCOPE_MODEL or 'qwen-plus').strip() or 'qwen-plus'

# ===========================================
# 解说文本生成 LLM（独立于视频分析，支持模型路由）
# ===========================================
COMMENTARY_API_KEY  = os.getenv('COMMENTARY_API_KEY')
COMMENTARY_BASE_URL = os.getenv('COMMENTARY_BASE_URL', 'https://api.openai.com/v1')
COMMENTARY_MODEL    = os.getenv('COMMENTARY_MODEL', 'gpt-4o')

# ===========================================
# new_voice 文本解说（仅 new_voice.py）
# ===========================================
# 逻辑：
#   1) 若配置了 NEW_API_COMMENTARY_KEY（或兼容的旧变量）→ 走「你配的 OpenAI 兼容路由」
#      Base / Model 依次为 NEW_API_* → NEW_VOICE_* → COMMENTARY_*（与主线路由一致，例如已配 knqtech/OpenAI）
#   2) 否则 → 只走 DashScope 兼容接口 + DASHSCOPE_API_KEY（不再误用 COMMENTARY_API_KEY）
#
# 环境变量（推荐）：
#   NEW_API_COMMENTARY_KEY          模型路由 / OpenAI / 第三方兼容 API 的 key（不配则 new_voice 用 DashScope）
#   NEW_API_COMMENTARY_BASE_URL     可选；不配则用 COMMENTARY_BASE_URL（默认含 https://api.openai.com/v1）
#   NEW_API_COMMENTARY_MODEL        可选；不配则用 COMMENTARY_MODEL
# 兼容旧名：NEW_VOICE_COMMENTARY_API、NEW_VOICE_COMMENTARY_API_KEY
_NEW_API_COMMENTARY_KEY = (
    os.getenv('NEW_API_COMMENTARY_KEY')
    or os.getenv('NEW_VOICE_COMMENTARY_API')
    or os.getenv('NEW_VOICE_COMMENTARY_API_KEY')
)

if _NEW_API_COMMENTARY_KEY:
    NEW_VOICE_COMMENTARY_API_KEY = _NEW_API_COMMENTARY_KEY.strip()
    NEW_VOICE_COMMENTARY_BASE_URL = (
        os.getenv('NEW_API_COMMENTARY_BASE_URL')
        or os.getenv('NEW_VOICE_COMMENTARY_BASE_URL')
        or COMMENTARY_BASE_URL
    )
    NEW_VOICE_COMMENTARY_MODEL = (
        os.getenv('NEW_API_COMMENTARY_MODEL')
        or os.getenv('NEW_VOICE_COMMENTARY_MODEL')
        or COMMENTARY_MODEL
    )
else:
    NEW_VOICE_COMMENTARY_API_KEY = DASHSCOPE_API_KEY
    NEW_VOICE_COMMENTARY_BASE_URL = (
        os.getenv('NEW_VOICE_COMMENTARY_BASE_URL')
        or os.getenv('DASHSCOPE_COMPATIBLE_BASE_URL')
        or 'https://dashscope.aliyuncs.com/compatible-mode/v1'
    )
    NEW_VOICE_COMMENTARY_MODEL = (
        os.getenv('NEW_VOICE_COMMENTARY_MODEL')
        or DASHSCOPE_MODEL
    )

# ===========================================
# MiniMax TTS
# ===========================================
MINIMAX_API_KEY = os.getenv('MINIMAX_API_KEY', os.getenv('minimax_key'))
MINIMAX_TTS_URL = os.getenv('MINIMAX_TTS_URL', "wss://api.minimax.io/ws/v1/t2a_v2")
MINIMAX_TTS_MODEL = os.getenv('MINIMAX_TTS_MODEL', "speech-01-turbo")

# ===========================================
# 解说风格 + 音色配置
# 每种解说风格对应一套中文/英文音色（MiniMax voice_id）
# voice_id 可在 .env 中通过环境变量覆盖
# ===========================================

COMMENTARY_STYLES: dict[str, dict] = {
    "style1": {
        "label": "激情四射",
        "音色": "Knowledge Pill",
        "voice_zh": {
            "voice_id": os.getenv("VOICE_STYLE1_ZH", "moss_audio_737a299c-734a-11f0-918f-4e0486034804"),
            "speed": 1.15,
        },
        "voice_en": {
            "voice_id": os.getenv("VOICE_STYLE1_EN", "moss_audio_737a299c-734a-11f0-918f-4e0486034804"),
            "speed": 1.05,
        },
    },
    "style2": {
        "label": "沉稳冷静",
        "音色": "Knowledge Pill",
        "voice_zh": {
            "voice_id": os.getenv("VOICE_STYLE2_ZH", "Chinese (Mandarin)_News_Anchor"),
            "speed": 0.90,
            "volume": 1.6
        },
        "voice_en": {
            "voice_id": os.getenv("VOICE_STYLE2_EN", "English_Trustworth_Man"),
            "speed": 1.05,
            "volume": 1.6
        },
    },
    "style3": {
        "label": "资深专业",
        "音色": "MiniMax / News Anchor + Trustworthy Man",
        # style3 改为 MiniMax TTS，可通过 VOICE_STYLE3_ZH / VOICE_STYLE3_EN 覆盖默认音色
        "voice_zh": {
            "voice_id": os.getenv("VOICE_STYLE3_ZH", "Chinese (Mandarin)_News_Anchor"),
            "speed": 1.00,
        },
        "voice_en": {
            "tts_provider": "openai",
            "api_key": os.getenv("OPENAI_TTS_API_KEY", os.getenv("COMMENTARY_API_KEY")),
            "base_url": os.getenv("OPENAI_TTS_BASE_URL", "https://api.openai.com/v1"),
            "model": os.getenv("OPENAI_TTS_MODEL", "gpt-4o-mini-tts-2025-03-20"),
            "voice": os.getenv("OPENAI_TTS_VOICE_STYLE3_EN", os.getenv("OPENAI_TTS_VOICE", "alloy")),
            "speed": 1.05,
        },
    },
}

# 向后兼容：旧代码 VOICE_CONFIG[language] 仍可用，默认取 style1
VOICE_CONFIG = {
    "zh": COMMENTARY_STYLES["style1"]["voice_zh"],
    "en": COMMENTARY_STYLES["style1"]["voice_en"],
}

# ===========================================
# 音频设置
# ===========================================

AUDIO_CONFIG = {
    'sample_rate': 32000,
    'bitrate': 128000,
    'format': 'mp3',
    'channel': 1
}

# ===========================================
# 时长自适应规则
# ===========================================
# 根据视频片段时长自动调整解说词字数限制
# key: (min_seconds, max_seconds)  -- 左闭右开
# value: {"zh_max": 中文最大字数, "en_max": 英文最大单词数}

DURATION_RULES = [
    ((0, 8),    {"zh_max": 25,  "en_max": 18,  "label": "极短"}),
    ((8, 15),   {"zh_max": 45,  "en_max": 35,  "label": "短"}),
    ((15, 25),  {"zh_max": 60,  "en_max": 45,  "label": "中等"}),
    ((25, 45),  {"zh_max": 90,  "en_max": 65,  "label": "长"}),
    ((45, 9999),{"zh_max": 120, "en_max": 85,  "label": "超长"}),
]

TARGET_SPEECH_FILL_RATIO = 0.88
ZH_CHARS_PER_SECOND = 6.0
EN_WORDS_PER_SECOND = 3.3

# 短于此秒数的视频跳过时间轴分析，直接生成一段解说
SKIP_TIMELINE_THRESHOLD = 10


def get_duration_limits(duration_seconds: float) -> dict:
    """根据视频时长返回对应的字数限制"""
    duration_seconds = max(float(duration_seconds or 0), 0.0)
    matched = DURATION_RULES[-1][1]
    for (lo, hi), limits in DURATION_RULES:
        if lo <= duration_seconds < hi:
            matched = limits
            break

    target_speech_seconds = max(duration_seconds * TARGET_SPEECH_FILL_RATIO, 1.0)
    zh_target = max(1, round(target_speech_seconds * ZH_CHARS_PER_SECOND))
    en_target = max(1, round(target_speech_seconds * EN_WORDS_PER_SECOND))
    zh_min = max(1, round(zh_target * 0.8))
    en_min = max(1, round(en_target * 0.8))

    result = dict(matched)
    result["zh_target"] = zh_target
    result["en_target"] = en_target
    result["zh_min"] = zh_min
    result["en_min"] = en_min
    result["target_speech_seconds"] = round(target_speech_seconds, 1)
    global_zh_ceiling = max(rule["zh_max"] for _, rule in DURATION_RULES)
    global_en_ceiling = max(rule["en_max"] for _, rule in DURATION_RULES)
    result["zh_max"] = min(max(zh_target, matched["zh_max"]), global_zh_ceiling)
    result["en_max"] = min(max(en_target, 1), global_en_ceiling)
    return result


# ===========================================
# 默认运动
# ===========================================
# 对应 prompts/ 目录下的文件名（不含 .py）
# 默认匹克球工程使用 pickleball；亦可改为其他 prompts/*.py 文件名（不含 .py）
DEFAULT_SPORT = "pickleball"
