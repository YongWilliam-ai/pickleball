"""
匹克球解说 prompt 配置（兼容层）。

完整内容在 archive/prompts/pickleball.py，供 sport_loader / pipeline 按 `prompts.pickleball` 加载。
主入口 run_simple_commentary.py 使用脚本内联 prompt，不依赖本模块内容。
旧版 CLI 见 archive/scripts/run_pickleball_clips.py。
"""

from archive.prompts import pickleball as _impl

for _k, _v in _impl.__dict__.items():
    if not _k.startswith("_"):
        globals()[_k] = _v
