"""
运动配置加载器

根据运动名称加载 prompts/ 目录下对应的配置文件。
"""

import importlib
from pathlib import Path

# prompts/ 目录中每个运动配置文件必须导出的字段
_REQUIRED_FIELDS = [
    "SPORT_NAME",
    "SPORT_NAME_EN",
    "COMMENTATOR_ROLE",
    "SIMPLE_PROMPT",
    "SCENE_PROMPTS",
]


class SportConfig:
    """运动配置对象，从 prompts/*.py 文件加载"""

    def __init__(self, module):
        self.sport_name: str = module.SPORT_NAME
        self.sport_name_en: str = module.SPORT_NAME_EN
        self.commentator_role: str = module.COMMENTATOR_ROLE
        self.commentator_role_en: str = getattr(module, "COMMENTATOR_ROLE_EN", self.commentator_role)
        # 多风格支持：list[{"id": str, "label": str, "role": str}]
        # 若运动配置未定义 COMMENTATOR_STYLES，则退化为单风格列表
        raw_styles: list[dict] = getattr(
            module,
            "COMMENTATOR_STYLES",
            [{"id": "style1", "label": "默认", "role": module.COMMENTATOR_ROLE}],
        )
        style_roles_en: dict = getattr(module, "COMMENTATOR_STYLE_ROLES_EN", {})
        self.commentator_styles: list[dict] = []
        for style in raw_styles:
            copied = dict(style)
            copied.setdefault("role_en", style_roles_en.get(copied.get("id"), self.commentator_role_en))
            self.commentator_styles.append(copied)
        # 可选：文件名关键词 -> 场景（无则 detect_event_type 恒为「通用」）
        self.event_type_map: dict = getattr(module, "EVENT_TYPE_MAP", {})
        self.scene_type_aliases: dict = getattr(module, "SCENE_TYPE_ALIASES", {})
        self.scene_commentary_prompt: str = getattr(module, "SCENE_COMMENTARY_PROMPT", "")
        self.scene_commentary_prompt_en: str = getattr(module, "SCENE_COMMENTARY_PROMPT_EN", "")
        self.clip_scene_commentary_prompt: str | None = getattr(
            module, "CLIP_SCENE_COMMENTARY_PROMPT", None
        )
        self.clip_scene_commentary_prompt_en: str | None = getattr(
            module, "CLIP_SCENE_COMMENTARY_PROMPT_EN", None
        )
        self.select_clip_style_examples = getattr(module, "select_clip_style_examples", None)
        self.select_clip_rule_guidance = getattr(module, "select_clip_rule_guidance", None)
        self.build_clip_language_guidance = getattr(module, "build_clip_language_guidance", None)
        self.simple_prompt: str = module.SIMPLE_PROMPT
        self.simple_prompt_en: str = getattr(module, "SIMPLE_PROMPT_EN", "")
        self.scene_prompts: dict = module.SCENE_PROMPTS
        self.scene_prompts_en: dict = getattr(module, "SCENE_PROMPTS_EN", {})

    def get_scene_prompt(
        self,
        scene_type: str,
        zh_max: int = 45,
        en_max: int = 35,
        language: str = "zh",
    ) -> str:
        """获取场景专属 prompt，填充字数限制"""
        mapped = self.scene_type_aliases.get(scene_type, "通用")
        lang = str(language or "zh").lower()
        prompt_bank = self.scene_prompts_en if lang.startswith("en") and self.scene_prompts_en else self.scene_prompts
        template = prompt_bank.get(mapped, prompt_bank.get("通用", ""))
        return template.format(zh_max=zh_max, en_max=en_max)

    def detect_event_type(self, filename: str) -> str:
        """从文件名检测事件类型"""
        name_lower = filename.lower()
        for keyword in sorted(self.event_type_map.keys(), key=len, reverse=True):
            if keyword in name_lower:
                return self.event_type_map[keyword]
        return "通用"


# =============================================================================
# 缓存已加载的配置
# =============================================================================
_cache: dict[str, SportConfig] = {}


def load_sport(sport_name: str) -> SportConfig:
    """
    加载运动配置。

    参数:
        sport_name: 运动名称，对应 prompts/ 下的文件名（不含 .py）
                    例如 "football", "basketball"

    返回: SportConfig 对象

    抛出: ValueError 如果找不到配置或配置不完整
    """
    sport_key = sport_name.lower().strip()

    if sport_key in _cache:
        return _cache[sport_key]

    # 尝试导入
    try:
        module = importlib.import_module(f"prompts.{sport_key}")
    except ModuleNotFoundError:
        available = list_sports()
        raise ValueError(
            f"未找到运动配置: '{sport_key}'\n"
            f"可用的运动: {', '.join(available)}\n"
            f"请在 prompts/ 目录下创建 {sport_key}.py 文件\n"
            f"可以复制 prompts/_template.py 作为起点"
        )

    # 验证必要字段
    missing = [f for f in _REQUIRED_FIELDS if not hasattr(module, f)]
    if missing:
        raise ValueError(
            f"运动配置 '{sport_key}' 缺少必要字段: {', '.join(missing)}\n"
            f"请参考 prompts/pickleball.py 或 prompts/_template.py 补全配置"
        )

    config = SportConfig(module)
    _cache[sport_key] = config
    return config


def list_sports() -> list[str]:
    """列出所有可用的运动配置"""
    prompts_dir = Path(__file__).resolve().parent.parent / "prompts"
    sports = []
    for f in prompts_dir.glob("*.py"):
        name = f.stem
        if name.startswith("_") or name == "__init__":
            continue
        sports.append(name)
    return sorted(sports)
