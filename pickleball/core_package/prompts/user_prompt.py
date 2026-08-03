# ─────────────────────────────────────────────────────────────────────────────
# - 完全由 user_requirements 驱动文本风格与音色选择
# ─────────────────────────────────────────────────────────────────────────────

import os
import logging

# MiniMax 音色池：按类别 + 语言分组，便于按风格选音色
MINIMAX_VOICE_POOL = {
    "沉稳冷静型": {
        "zh": {
            "News Anchor Female": "Chinese (Mandarin)_News_Anchor",
        },
        "en": {
            "Trustworthy Man": "English_Trustworth_Man",
        },
    },
    "新闻播报型": {
        "zh": {
            "News Anchor Female": "Chinese (Mandarin)_News_Anchor",
        },
        "en": {
            "Trustworthy Man": "English_Trustworth_Man",
        },
    },
    "激情解说型": {
        "zh": {
            "KnowledgePill": "moss_audio_737a299c-734a-11f0-918f-4e0486034804",
        },
        "en": {
            "KnowledgePill": "moss_audio_737a299c-734a-11f0-918f-4e0486034804"
        },
    },
    "亲和闲聊型": {
        "zh": {
            "Gentle Youth": "Chinese (Mandarin)_Gentle_Youth",
        },
        "en": {
            "Casual Narrator": "English_causual_narrator_vv1",
        },
    },
    "年轻活力型": {
        "zh": {
            "Crisp Girl": "Chinese (Mandarin)_Crisp_Girl",
        },
        "en": {
            "Sweet Girl": "English_Sweet_Female_4",

        },
    },
    "搞笑娱乐型": {
        "zh": {
            "Humorous Elder": "Chinese (Mandarin)_Humorous_Elder",
        },
        "en": {
            "Casual Narrator": "English_causual_narrator_vv1",
        },
    },
    "资深专业型":{
        "zh": {
            "News Anchor Female": "Chinese (Mandarin)_News_Anchor",
        },
        "en": {
            "Trustworthy Man": "English_Trustworth_Man",
        },
    },
}


# OpenAI TTS 可选音色（仅在用户手动指定 OpenAI voice 名称时使用）
OPENAI_VOICE_POOL: dict[str, str] = {
    "ballad": "ballad",
    "echo": "echo",
    "fable": "fable",
    "nova": "nova",
    "onyx": "onyx",
}

BASE_EDITOR_AUDIO_ENGINEER_PROMPT = """\
你是一个「文本加工编辑员 + 音频师」。
现在要根据用户给出的风格要求，把参考解说（commentary）加工成更符合风格、更自然、更贴合画面的解说文本；
同时你要为这段文本挑选最合适的解说音色（从候选音色中选一个）。

## 先选类别（必须从以下类别中选择其一）
- 沉稳冷静型
- 新闻播报型
- 激情解说型
- 亲和闲聊型
- 年轻活力型 
- 搞笑娱乐型
- 资深专业型

## 再在该类别里选音色（voice_name 必须严格从下列名称中选择其一）
{voice_choices}

## 输入信息 1：场景画面描述（scene_description，按时间顺序）
{scene_descriptions}

## 输入信息 2：参考解说（reference_commentary，仅用于理解事件，不要照抄）
{reference_commentary}

## 用户风格要求（user_requirements）
{user_requirements}

## 约束
- 生成的解说以 `reference_commentary` 为事实来源，进行“句式/语气/节奏”的加工和优化，不要偏离原文本中出现的实体信息。
- 先从 `reference_commentary` 中抽取关键实体：球员/选手姓名（含中英文名/外号）、双方/队伍线索、与运动相关的得分或制胜描述（如匹克球中的发球、截击、放小、制胜分等）、关键动作关键词、以及出现的数字（若原文有）。
- **强制复用球员姓名**：如果 `reference_commentary` 中出现了任何球员姓名/外号，那么你的输出必须包含这些姓名（不得用“该球员/持球队员/对方/他们/这边/那边”等泛称替代）。仅当 `reference_commentary` 完全没有球员姓名/外号时，才允许使用“该球员/持球队员”。
- **强制复用得分方式/数字**：如果 `reference_commentary` 提到了得分方式或关键数字，那么输出必须同样包含对应信息；不得用泛化词替换（除非 `reference_commentary` 本身也没有这些信息）。
- 要保留原先解说文本的大体描述，不要偏离原先文本的描述；比如原文提到了得分方式/关键动作细节，你生成的解说也要提到。
- 只允许改变表达风格（更自然、更贴合画面），不允许改变事实（人名/球队/动作/得分方式/关键数字）。
- 只输出解说内容本身，不要解释你的思考过程
- 不要编造画面中没有的信息；如果画面描述不完整，就写得更泛化一点（但不改变已在 `reference_commentary` 中出现的实体）。
- 注意不要提比分
- 长度：中文 2-3 句不超过 50 字；英文不超过 30 words

## 输出格式（严格 JSON，不要多余文字）
{{
  "zh_text": "中文解说（若 user_requirements 要求只输出英文，则可留空）",
  "en_text": "English commentary（若 user_requirements 要求只输出中文，则可留空）",
  "voice_category": "你选择的类别（必须是上面列表之一）",
  "voice_name_zh": "给中文用的音色名（只填名称本体，如：搞笑大爷；不要填 'MiniMax/幽默娱乐型/zh: 搞笑大爷' 这种整行）",
  "voice_name_en": "给英文用的音色名（只填名称本体，如：Bubbly Kid；不要填 'MiniMax/幽默娱乐型/en: Bubbly Kid' 这种整行）"
}}
"""

# 默认兜底音色（当 LLM 未给出可识别 voice_name 时使用）
DEFAULT_VOICE_CONFIG = {
    "voice_id": "moss_audio_737a299c-734a-11f0-918f-4e0486034804",
    "speed": 1.15,
}

logger = logging.getLogger("new_voice")
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(message)s",
)
