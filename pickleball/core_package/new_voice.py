"""
根据用户 prompt 为已有 clip 重新生成一套解说语音。

输入：
  - timeline log  (analysis.samples 提供 scene_description)
  - commentary JSON (已生成的解说，提供 commentary 字段作为参考)
  - 用户风格（本文件内置：半预制“编辑员+音频师”模板）

流程：
  1. 从 commentary JSON 按 video_clip 字段匹配目标 clip → 取 commentary 字段
  2. 从 timeline log 的 analysis.samples 按时间戳范围筛选 scene_description
  3. 将 (scene_descriptions + reference_commentary + user_style_prompt) 送 LLM 生成新解说文本
  4. LLM 同时从 user_style.voice_pool 里挑一个最匹配的音色
  5. TTS → mux audio into clip（音频在 <output>/audio/，成片在 <output>/video/）

解说 LLM（见 config.py）：
  - 配了 NEW_API_COMMENTARY_KEY（或 NEW_VOICE_COMMENTARY_API / NEW_VOICE_COMMENTARY_API_KEY）
    → 走 OpenAI 兼容路由；BASE/MODEL 依次为 NEW_API_*、NEW_VOICE_*、COMMENTARY_*（已配 OpenAI/knqtech 时可与 COMMENTARY_* 共用）。
  - 不配 NEW_API_COMMENTARY_KEY → 只用 DASHSCOPE_API_KEY + DashScope 兼容接口（通义）。

用法：
  python new_voice.py \
  --timeline "timeline/your_match.log" \
  --commentary "output/your_job/your_match_commentary.json" \
  --clips "output/your_job/clips" \
  --video-clips "clip_01_....mp4" "clip_02_....mp4" \
  --user-requirements "我要一种搞笑风格的解说" \
  --output "output/user_voice_demo" \
  --save-json

  python new_voice.py \
  --timeline "timeline/your_match.log" \
  --commentary "output/your_job/your_match_commentary.json" \
  --clips "output/your_job/clips" \
  --video-clips "clip_03_....mp4" \
  --user-requirements "我要一种搞笑风格的解说" \
  --output "output/user_voice_demo" \
"""

from __future__ import annotations

import os
import sys
import json
import logging
from pathlib import Path
from typing import Optional

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

try:
    from dotenv import load_dotenv
    env_file = Path(__file__).parent / ".env"
    load_dotenv(env_file if env_file.exists() else None)
except ImportError:
    pass

from pipeline.core_generator import VideoCommentaryGenerator
from config import (
    NEW_VOICE_COMMENTARY_API_KEY, 
    NEW_VOICE_COMMENTARY_BASE_URL, 
    NEW_VOICE_COMMENTARY_MODEL
)
from prompts.user_prompt import (
    MINIMAX_VOICE_POOL,
    OPENAI_VOICE_POOL,
    DEFAULT_VOICE_CONFIG,
    BASE_EDITOR_AUDIO_ENGINEER_PROMPT,
)

logger = logging.getLogger("new_voice")
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(message)s",
)

MINIMAX_VOICE_SPEEDS: dict[str, float] = {
    "Chinese (Mandarin)_News_Anchor": 1.00,
    "English_Trustworth_Man": 1.05,
}

# ─────────────────────────────────────────────────────────────────────────────
# 1.  数据提取工具
# ─────────────────────────────────────────────────────────────────────────────

def _load_json(path: str | Path) -> object:
    path_obj = Path(path)
    if not path_obj.exists():
        raise FileNotFoundError(f"文件不存在: {path_obj}")

    text = path_obj.read_text(encoding="utf-8")
    # JSON Array
    stripped = text.strip()
    if stripped.startswith("[") or stripped.startswith("{"):
        return json.loads(stripped)
    # timeline log: "TIMESTAMP | LEVEL | {...}"
    start = text.find("{")
    end = text.rfind("}")
    if start == -1 or end == -1:
        raise ValueError(f"无法从文件中解析 JSON: {path}")
    return json.loads(text[start:end + 1])


def _parse_timestamps_from_clip_name(name: str) -> tuple[float, float] | None:
    """从 clip 文件名解析 start-end 时间戳。例: clip_01_score_change_265.60-277.10.mp4"""
    base = Path(name).stem
    tail = base.rsplit("_", 1)[-1]
    if "-" not in tail:
        return None
    try:
        s, e = tail.split("-", 1)
        return float(s), float(e)
    except ValueError:
        return None


def extract_scene_descriptions(
    timeline_data: dict,
    clip_start: float,
    clip_end: float,
) -> list[str]:
    """
    从 timeline log 的 analysis.samples 里提取落在 [clip_start, clip_end] 内的
    scene_description，返回去重后的文本列表（按时间顺序）。
    """
    samples = (timeline_data.get("analysis") or {}).get("samples") or []
    descs = []
    seen: set[str] = set()
    for s in samples:
        ts = float(s.get("video_timestamp", -1))
        if clip_start <= ts <= clip_end:
            desc = (s.get("scene_description") or "").strip()
            if desc and desc not in seen:
                descs.append(desc)
                seen.add(desc)
    return descs


def find_commentary_entry(
    commentary_data: list,
    clip_name: str,
) -> dict | None:
    """
    从 commentary JSON（list of scene_info）里通过 video_clip 字段找到对应条目。
    """
    target = Path(clip_name).name
    for entry in commentary_data:
        if Path(entry.get("video_clip", "")).name == target:
            return entry
    return None


# ─────────────────────────────────────────────────────────────────────────────
# 2.  LLM 调用：生成新解说（单次输出 text + voice_name）
# ─────────────────────────────────────────────────────────────────────────────

def _call_llm(prompt: str, gen: VideoCommentaryGenerator) -> str:
    """调用纯文本 LLM，返回原始字符串。"""
    return gen._call_text_llm(prompt)


def generate_new_commentary(
    scene_descriptions: list[str],
    reference_commentary: str,
    gen: VideoCommentaryGenerator,
    user_requirements: str = "",
    output_lang: str = "both",
) -> dict:
    """
    根据 scene_descriptions + reference_commentary + style.prompt
    调用 LLM 生成新的解说文本。返回解说字符串。
    """
    desc_block = "\n".join(f"- {d}" for d in scene_descriptions) if scene_descriptions \
        else "（无详细画面描述）"

    effective_user_requirements = (user_requirements or "（无）").strip()
    if output_lang == "zh":
        effective_user_requirements += "\n\n【输出语言约束】只生成中文解说：必须填写 `zh_text` 和 `voice_name_zh`；`en_text`/`voice_name_en` 置为空字符串。"
    elif output_lang == "en":
        effective_user_requirements += "\n\n【输出语言约束】只生成英文解说：必须填写 `en_text` 和 `voice_name_en`；`zh_text`/`voice_name_zh` 置为空字符串。"

    # 让模型先选 voice_category，再在该类里选 voice_name
    voice_choices = _format_voice_choices_for_prompt(output_lang)

    prompt = BASE_EDITOR_AUDIO_ENGINEER_PROMPT.format(
        voice_choices=voice_choices,
        scene_descriptions=desc_block,
        reference_commentary=reference_commentary or "（无参考解说）",
        user_requirements=effective_user_requirements,
    )

    raw = _call_llm(prompt, gen)

    # 尝试解析 JSON
    raw = raw.strip()
    start = raw.find("{")
    end = raw.rfind("}")
    if start != -1 and end != -1:
        try:
            obj = json.loads(raw[start:end + 1])
            if isinstance(obj, dict):
                obj_out = {
                    "zh_text": (obj.get("zh_text") or "").strip(),
                    "en_text": (obj.get("en_text") or "").strip(),
                    "voice_category": (obj.get("voice_category") or "").strip(),
                    "voice_name_zh": (obj.get("voice_name_zh") or "").strip(),
                    "voice_name_en": (obj.get("voice_name_en") or "").strip(),
                    "raw": raw,
                }
                return obj_out
        except json.JSONDecodeError:
            pass

    # 兜底：直接把 LLM 的输出当文本
    logger.warning("LLM 未返回标准 JSON，将原始输出作为解说文本使用")
    return {"zh_text": "", "en_text": raw, "voice_name_zh": "", "voice_name_en": "", "raw": raw}


def _flatten_minimax_voice_pool(lang: str) -> dict[str, str]:
    """把 MINIMAX_VOICE_POOL 展平为 name -> voice_id（按 lang=zh/en）。"""
    out: dict[str, str] = {}
    for _cat, by_lang in MINIMAX_VOICE_POOL.items():
        if not isinstance(by_lang, dict):
            continue
        pool = by_lang.get(lang) or {}
        if isinstance(pool, dict):
            out.update(pool)
    return out


def _format_voice_choices_for_prompt(output_lang: str = "both") -> str:
    """生成给 LLM 的可选音色清单（包含类别/语言）。"""
    lines: list[str] = []
    langs: tuple[str, ...] = ("zh", "en")
    if output_lang in ("zh", "en"):
        langs = (output_lang,)
    for cat, by_lang in MINIMAX_VOICE_POOL.items():
        if not isinstance(by_lang, dict):
            continue
        for lang in langs:
            pool = by_lang.get(lang) or {}
            if not isinstance(pool, dict) or not pool:
                continue
            for name in pool.keys():
                lines.append(f"- MiniMax/{cat}/{lang}: {name}")
    for name in OPENAI_VOICE_POOL.keys():
        lines.append(f"- OpenAI: {name}")
    return "\n".join(lines)


def _pick_default_voice_name(cat: str, lang: str) -> str | None:
    """当 LLM 没给 voice_name 时，从类别里取一个默认音色名。"""
    by_lang = MINIMAX_VOICE_POOL.get(cat) or {}
    if not isinstance(by_lang, dict):
        return None
    pool = by_lang.get(lang) or {}
    if not isinstance(pool, dict) or not pool:
        return None
    return next(iter(pool.keys()))


def pick_voice_config(
    voice_name: str | None,
    lang: str,
    category: str | None = None,
) -> dict:
    """
    让 LLM 从 style.voice_pool 里挑一个最匹配的音色，
    返回可传给 generate_audio 的 voice_config dict。
    """
    # 半预制：LLM 直接给 voice_name（从候选池里选）
    if voice_name:
        vn = voice_name.strip()

        # 允许模型返回整行候选，如：
        # - "MiniMax/幽默娱乐型/zh: 搞笑大爷"
        # - "OpenAI: nova"
        # 这里做归一化：提取真正的 name，并尽量提取 category/lang（用于更严格映射）
        if ":" in vn:
            left, right = vn.split(":", 1)
            right = right.strip()
            if right:
                vn = right
            # 从 left 尝试提取 category/lang
            if left.startswith("MiniMax/"):
                parts = left.split("/")
                if len(parts) >= 3:
                    maybe_cat = parts[1].strip()
                    maybe_lang = parts[2].strip()
                    if maybe_cat:
                        category = maybe_cat
                    if maybe_lang in ("zh", "en"):
                        lang = maybe_lang
            elif left.strip().lower().startswith("openai"):
                # OpenAI: <voice>
                pass
        # 另一种格式：直接包含 MiniMax/.../.../name
        if vn.startswith("MiniMax/") and ":" not in vn:
            # 兜底解析
            tail = vn.split("/")[-1].strip()
            if tail:
                vn = tail

        # OpenAI voice（ballad/echo/onyx/fable/nova）
        if vn in OPENAI_VOICE_POOL:
            voice = OPENAI_VOICE_POOL[vn]
            cfg = {
                "tts_provider": "openai",
                "api_key": os.getenv("OPENAI_TTS_API_KEY", os.getenv("COMMENTARY_API_KEY")),
                "base_url": os.getenv("OPENAI_TTS_BASE_URL", "https://api.openai.com/v1"),
                "model": os.getenv("OPENAI_TTS_MODEL", "gpt-4o-mini-tts-2025-03-20"),
                "voice": voice,
                "speed": float(os.getenv("OPENAI_TTS_SPEED", "1.25")),
            }
            logger.info("LLM 选择音色: OpenAI %s", vn)
            return cfg

        # MiniMax voice：优先在指定 category 的 lang 池里找；否则退回全量展平池
        flat: dict[str, str]
        if category and category in MINIMAX_VOICE_POOL and isinstance(MINIMAX_VOICE_POOL.get(category), dict):
            by_lang = MINIMAX_VOICE_POOL.get(category) or {}
            pool = (by_lang.get(lang) or {}) if isinstance(by_lang, dict) else {}
            flat = dict(pool) if isinstance(pool, dict) else {}
        else:
            flat = _flatten_minimax_voice_pool(lang)
        if vn in flat:
            vid = flat[vn]
            speed = MINIMAX_VOICE_SPEEDS.get(vid) or DEFAULT_VOICE_CONFIG.get("speed", 1.05)
            logger.info("LLM 选择音色: MiniMax %s (%s)", vn, vid)
            return {"voice_id": vid, "speed": speed}

        logger.warning("LLM 返回未知 voice_name=%s，使用兜底音色", vn)

    # 若未返回 voice_name 或无法识别，直接兜底
    return DEFAULT_VOICE_CONFIG.copy()


# ─────────────────────────────────────────────────────────────────────────────
# 3.  主处理流程
# ─────────────────────────────────────────────────────────────────────────────

def process_clip(
    clip_name: str,
    clips_dir: Path,
    timeline_data: dict,
    commentary_data: list,
    gen: VideoCommentaryGenerator,
    output_dir: Path,
    dry_run: bool = False,
    user_requirements: str = "",
    output_lang: str = "both",
) -> dict:
    """
    处理单个 clip，返回结果字典。
    """
    result = {
        "clip": clip_name,
        "zh_text": "",
        "en_text": "",
        "voice_name_zh": "",
        "voice_name_en": "",
        "outputs": [],
        "success": False,
    }

    # 解析时间戳
    se = _parse_timestamps_from_clip_name(clip_name)
    if se is None:
        logger.error("无法从 clip 名解析时间戳: %s", clip_name)
        return result
    clip_start, clip_end = se

    # 从 timeline 提取场景描述
    scene_descs = extract_scene_descriptions(timeline_data, clip_start, clip_end)
    logger.info("clip=%s | %d 条 scene_description", clip_name, len(scene_descs))

    # 从 commentary JSON 找参考解说
    entry = find_commentary_entry(commentary_data, clip_name)
    if entry is None:
        logger.warning("commentary JSON 中未找到 clip=%s，将只用 scene_description 生成", clip_name)
    commentary_obj = (entry or {}).get("commentary") or {}
    # 给 LLM 双语上下文（如果两种都有）
    ref_zh = (commentary_obj.get("zh") or "").strip()
    ref_en = (commentary_obj.get("en") or "").strip()
    if output_lang == "both":
        if ref_zh and ref_en:
            ref_text = f"[ZH]\n{ref_zh}\n\n[EN]\n{ref_en}"
        else:
            ref_text = ref_en or ref_zh or ""
    elif output_lang == "zh":
        ref_text = ref_zh or ref_en or ""
    else:  # output_lang == "en"
        ref_text = ref_en or ref_zh or ""

    # 生成新解说文本（默认要求中英文都给；用户可在 user_requirements 里说“只用中文/只用英文”）
    print(f"\n  🖊 [{user_requirements}] 生成解说 → {clip_name}")
    out = generate_new_commentary(
        scene_descs,
        ref_text,
        gen,
        user_requirements=user_requirements,
        output_lang=output_lang,
    )
    zh_text = (out.get("zh_text") or "").strip()
    en_text = (out.get("en_text") or "").strip()
    vn_zh = (out.get("voice_name_zh") or "").strip()
    vn_en = (out.get("voice_name_en") or "").strip()
    voice_cat = (out.get("voice_category") or "").strip()
    # 若类别不合法/缺失：不强行回退到某个类别，直接走默认音色兜底
    if voice_cat not in MINIMAX_VOICE_POOL:
        voice_cat = ""
    result["voice_category"] = voice_cat

    result["zh_text"] = zh_text
    result["en_text"] = en_text
    result["voice_name_zh"] = vn_zh
    result["voice_name_en"] = vn_en

    if zh_text:
        print(f"  📝 ZH: {zh_text}")
    if en_text:
        print(f"  📝 EN: {en_text}")

    if dry_run:
        result["success"] = True
        return result

    output_dir.mkdir(parents=True, exist_ok=True)
    audio_dir = output_dir / "audio"
    video_dir = output_dir / "video"
    audio_dir.mkdir(parents=True, exist_ok=True)
    video_dir.mkdir(parents=True, exist_ok=True)
    stem = Path(clip_name).stem

    clip_path = clips_dir / clip_name
    if not clip_path.exists():
        logger.error("clip 文件不存在: %s", clip_path)
        return result

    produced = []
    if output_lang in ("zh", "both") and zh_text:
        if voice_cat and not vn_zh:
            vn_zh = _pick_default_voice_name(voice_cat, "zh") or ""
        voice_cfg_zh = pick_voice_config(vn_zh, "zh", category=voice_cat or None)
        audio_path_zh = output_dir / f"{stem}_zh_user.mp3"
        ok_zh, _ = gen.generate_audio(zh_text, str(audio_path_zh), language="zh", voice_config=voice_cfg_zh)
        if ok_zh:
            video_out_zh = output_dir / f"{stem}_zh_user.mp4"
            okv = VideoCommentaryGenerator.mux_audio_to_video(str(clip_path), str(audio_path_zh), str(video_out_zh))
            if okv:
                produced.append({"lang": "zh", "video_path": str(video_out_zh), "audio_path": str(audio_path_zh), "voice_config": voice_cfg_zh})

    if output_lang in ("en", "both") and en_text:
        if voice_cat and not vn_en:
            vn_en = _pick_default_voice_name(voice_cat, "en") or ""
        voice_cfg_en = pick_voice_config(vn_en, "en", category=voice_cat or None)
        audio_path_en = output_dir / f"{stem}_en_user.mp3"
        ok_en, _ = gen.generate_audio(en_text, str(audio_path_en), language="en", voice_config=voice_cfg_en)
        if ok_en:
            video_out_en = video_dir / f"{stem}_en_user.mp4"
            okv = VideoCommentaryGenerator.mux_audio_to_video(str(clip_path), str(audio_path_en), str(video_out_en))
            if okv:
                produced.append({"lang": "en", "video_path": str(video_out_en), "audio_path": str(audio_path_en), "voice_config": voice_cfg_en})

    if produced:
        result["outputs"] = produced
        result["success"] = True
        for o in produced:
            print(f"  ✓ 输出视频[{o['lang']}]: {Path(o['video_path']).name}")
    else:
        logger.error("TTS/mux 全部失败或无可用文本: clip=%s", clip_name)

    return result


# ─────────────────────────────────────────────────────────────────────────────
# 4.  CLI
# ─────────────────────────────────────────────────────────────────────────────

def main():
    import argparse
    parser = argparse.ArgumentParser(description="按用户自定义风格重新生成 clip 解说语音")

    parser.add_argument("--timeline", required=True, help="timeline log 路径")
    parser.add_argument(
        "--commentary",
        required=True,
        help="已生成的 commentary JSON 路径（*_commentary.json 或 *.partial.json）",
    )
    parser.add_argument("--clips", required=True, help="clip 视频所在目录")
    parser.add_argument(
        "--video-clips",
        nargs="+",
        default=None,
        help="要处理的 clip 文件名列表，如 clip_01_score_change_265.60-277.10.mp4；"
             "不指定则处理 commentary JSON 中所有有 video_clip 字段的条目",
    )
    parser.add_argument(
        "--output",
        default=None,
        help="输出根目录（默认：clips 目录同级的 user_voice/）。TTS 音频写入 <output>/audio/，合轨视频写入 <output>/video/；--save-json 时结果在 <output>/new_voice_results.json",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="只生成解说文本，不做 TTS 和 mux",
    )
    parser.add_argument(
        "--lang",
        choices=["zh", "en", "both"],
        default="both",
        help="限制最终输出视频语言（不影响解说生成：LLM 仍同时生成中英文）。默认 both",
    )
    parser.add_argument(
        "--save-json",
        action="store_true",
        help="将所有 clip 的结果保存为 JSON 文件",
    )
    parser.add_argument(
        "--user-requirements",
        type=str,
        default="",
        help="用户给出的风格要求（用于 semi_preset 这类半预制模板；其它 style 也会作为参考）",
    )
    args = parser.parse_args()

    # 加载数据
    try:
        print("  加载 timeline...")
        timeline_data = _load_json(args.timeline)
        print("  加载 commentary JSON...")
        commentary_raw = _load_json(args.commentary)
    except FileNotFoundError as e:
        print(f"❌ {e}")
        sys.exit(1)
    except ValueError as e:
        print(f"❌ 解析输入文件失败: {e}")
        sys.exit(1)

    commentary_data: list = commentary_raw if isinstance(commentary_raw, list) else []

    # 确定要处理的 clips
    clips_dir = Path(args.clips)
    if args.video_clips:
        clip_names = [Path(c).name for c in args.video_clips]
    else:
        # 从 commentary JSON 中读取所有 video_clip
        clip_names = [
            e["video_clip"] for e in commentary_data
            if isinstance(e.get("video_clip"), str) and e["video_clip"].strip()
        ]
        if not clip_names:
            print("❌ commentary JSON 中无 video_clip 字段，请用 --video-clips 手动指定")
            sys.exit(1)
        print(f"  从 commentary JSON 读取到 {len(clip_names)} 个 clip")

    # 输出目录
    output_dir = Path(args.output) if args.output \
        else clips_dir.parent / "user_voice"
    output_dir.mkdir(parents=True, exist_ok=True)

    # 初始化 generator（new_voice.py 文本解说单独路由到 NEW_VOICE_COMMENTARY_*）
    gen = VideoCommentaryGenerator(
        text_commentary_api_key=NEW_VOICE_COMMENTARY_API_KEY,
        text_commentary_base_url=NEW_VOICE_COMMENTARY_BASE_URL,
        text_commentary_model=NEW_VOICE_COMMENTARY_MODEL,
        use_isolated_commentary_config=True,
    )

    print(f"\n{'='*60}")
    print("  New Voice Pipeline")
    print(f"  clips: {len(clip_names)}  output: {output_dir} (audio/ video/)")
    print(f"{'='*60}")

    results = []
    for idx, clip_name in enumerate(clip_names):
        print(f"\n[{idx+1}/{len(clip_names)}] {clip_name}")
        res = process_clip(
            clip_name=clip_name,
            clips_dir=clips_dir,
            timeline_data=timeline_data,
            commentary_data=commentary_data,
            gen=gen,
            output_dir=output_dir,
            dry_run=args.dry_run,
            user_requirements=args.user_requirements,
            output_lang=args.lang,
        )
        results.append(res)

    # 汇总
    ok_count = sum(1 for r in results if r["success"])
    print(f"\n{'='*60}")
    print(f"  完成 {ok_count}/{len(results)} 个 clip")
    print(f"  输出目录: {output_dir}")
    print(f"{'='*60}")

    # 保存 JSON
    if args.save_json:
        out_json = output_dir / "new_voice_results.json"
        with open(out_json, "w", encoding="utf-8") as f:
            json.dump(results, f, ensure_ascii=False, indent=2)
        print(f"  结果 JSON: {out_json.name}")


if __name__ == "__main__":
    main()
