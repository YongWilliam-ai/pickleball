#!/usr/bin/env python3

import os
import sys
import json
import logging
import subprocess
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))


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
    env_file = Path(__file__).parent / ".env"
    if env_file.exists():
        load_dotenv(env_file)
    else:
        load_dotenv()
except ImportError:
    pass

from pipeline.clip import (
    load_key_events,
    filter_events,
    clip_segments,
    event_to_scene_info,
)
from pipeline.core_generator import VideoCommentaryGenerator
from pipeline.prompt_templates import set_sport, get_sport_config
from config import COMMENTARY_STYLES


def _setup_logging(output_dir: Path) -> logging.Logger:
    output_dir.mkdir(parents=True, exist_ok=True)
    logger = logging.getLogger("events_pipeline")
    logger.setLevel(logging.INFO)

    # Prevent duplicate handlers when re-running in same interpreter
    if logger.handlers:
        return logger

    log_file = output_dir / "events_pipeline.log"

    fmt = logging.Formatter("%(asctime)s | %(levelname)s | %(message)s")
    fh = logging.FileHandler(log_file, encoding="utf-8")
    fh.setLevel(logging.INFO)
    fh.setFormatter(fmt)

    sh = logging.StreamHandler(sys.stdout)
    sh.setLevel(logging.INFO)
    sh.setFormatter(fmt)

    logger.addHandler(fh)
    logger.addHandler(sh)
    return logger


def _atomic_write_json(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    tmp.replace(path)


def _append_jsonl(path: Path, obj) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "a", encoding="utf-8") as f:
        f.write(json.dumps(obj, ensure_ascii=False) + "\n")
        f.flush()
        try:
            os.fsync(f.fileno())
        except OSError:
            pass


def main():
    import argparse
    parser = argparse.ArgumentParser(description="事件驱动：切片 → 解说 → 拼接")
    parser.add_argument("--video", required=True, help="全场视频路径")
    parser.add_argument("--events", required=True, help="事件数据 log 路径")
    parser.add_argument("--indices", type=int, nargs="+", help="指定事件索引，如 0 4 7")
    parser.add_argument(
        "--event-type",
        type=str,
        default=None,
        help="只处理指定 event_type 的事件；按 events 日志中的原始 event_type 精确匹配",
    )
    parser.add_argument("--prompt", type=str, help="通用文本筛选；会在 event_type / raw_desc / game_time 中做包含匹配")
    parser.add_argument("--sport", default="pickleball", help="运动类型（匹克球工程默认 pickleball）")
    parser.add_argument("--lang", default="zh", choices=["zh", "en", "both"])
    parser.add_argument("--output", default="output/events_pipeline", help="输出目录")
    parser.add_argument("--no-mux", action="store_true", help="不生成最终配音视频")
    parser.add_argument(
        "--styles",
        nargs="+",
        default=None,
        help="指定解说风格（commentator style id），如: --styles style1 style3；默认该运动下所有风格",
    )
    args = parser.parse_args()

    video_path = Path(args.video).resolve()
    if not video_path.exists():
        print(f"❌ 视频不存在: {video_path}")
        sys.exit(1)

    output_dir = Path(args.output)
    output_dir.mkdir(parents=True, exist_ok=True)
    clip_dir = output_dir / "clips"
    clip_dir.mkdir(exist_ok=True)
    logger = _setup_logging(output_dir)

    prefix = Path(args.video).stem
    partial_json = output_dir / f"{prefix}_commentary.partial.json"
    jsonl_file = output_dir / f"{prefix}_commentary.jsonl"

    # 语言
    languages = ["zh", "en"] if args.lang == "both" else [args.lang]

    print("=" * 60)
    print("  事件驱动 Pipeline：切片 → 解说 → 拼接")
    print("=" * 60)

    # 1. 加载并筛选事件
    print("\n📂 1. 加载事件数据...")
    events = load_key_events(args.events)
    print(f"    共 {len(events)} 个事件")

    if args.event_type:
        # 按 event_type 精确筛选，保留 event_index 便于切片命名
        selected = []
        for i, ev in enumerate(events):
            if ev.get("event_type") == args.event_type:
                ev_copy = dict(ev)
                ev_copy["event_index"] = i
                selected.append(ev_copy)
        print(f"    按 event_type={args.event_type} 筛选后: {len(selected)} 个事件")
    else:
        selected = filter_events(events, indices=args.indices, prompt=args.prompt)
    if not selected:
        print("❌ 筛选后无事件")
        sys.exit(1)

    print(f"    选中 {len(selected)} 个事件:")
    for i, ev in enumerate(selected):
        print(f"      {i+1}. [{ev.get('game_time')}] {ev.get('raw_desc')}")

    # 2. 切片
    print("\n✂️  2. 视频切片...")
    clip_paths = clip_segments(str(video_path), selected, str(clip_dir), prefix=prefix)
    if not clip_paths:
        print("❌ 切片失败")
        sys.exit(1)

    # 3. 生成解说（按解说风格）
    set_sport(args.sport)
    gen = VideoCommentaryGenerator()
    sport_cfg = get_sport_config(args.sport)
    style_ids = [s["id"] for s in sport_cfg.commentator_styles]
    if args.styles:
        requested = set(args.styles)
        style_ids = [sid for sid in style_ids if sid in requested]
        if not style_ids:
            print(f"❌ 指定的 --styles 无有效风格: {requested}，请检查 sport 的 COMMENTATOR_STYLES 配置")
            sys.exit(1)

    # 预先准备 TTS / segment 目录
    segment_videos: list[tuple[str, str, str]] = []  # (style_id, lang, mp4_path)
    audio_dir = None
    segment_root = None
    tts_ready: dict[tuple[str, str], bool] = {}
    tts_block_reasons: list[str] = []
    has_any_tts_target = False
    if not args.no_mux:
        for style_id in style_ids:
            style_meta = COMMENTARY_STYLES.get(style_id, {})
            for lang in languages:
                voice_cfg = style_meta.get(f"voice_{lang}")
                ok, reason = gen.can_generate_audio(lang, voice_cfg)
                tts_ready[(style_id, lang)] = ok
                if ok:
                    has_any_tts_target = True
                elif reason:
                    tts_block_reasons.append(f"[{style_id}/{lang}] {reason}")

    if not args.no_mux and has_any_tts_target:
        print("\n🎵 4. 生成语音并合入各片段（按事件逐个处理）...")
        audio_dir = output_dir / "audio"
        audio_dir.mkdir(exist_ok=True)
        segment_root = output_dir / "segments"
        segment_root.mkdir(exist_ok=True)

    scenes = []
    try:
        for i, (clip_path, ev) in enumerate(zip(clip_paths, selected)):
            try:
                clip_dur = float(ev.get("end_timestamp", 0)) - float(ev.get("start_timestamp", 0))
                scene_info = event_to_scene_info(ev, clip_dur, sport=args.sport)
                scene_info["start_time"] = float(ev.get("start_timestamp", 0))
                scene_info["end_time"] = float(ev.get("end_timestamp", 0))
                scene_info["clip_path"] = clip_path
                scene_info["video_clip"] = Path(clip_path).name
                scene_info["language"] = str(args.lang or "zh").lower()

                logger.info(
                    "start scene %d/%d | game_time=%s | event_type=%s | clip=%s",
                    i + 1,
                    len(clip_paths),
                    ev.get("game_time"),
                    ev.get("event_type"),
                    Path(clip_path).name,
                )

                print(
                    f"\n  片段 {i+1}/{len(clip_paths)}: {scene_info['scene_type']} ({Path(clip_path).name})"
                )
                all_commentaries = gen.generate_commentary_all_styles(
                    clip_path,
                    scene_info,
                    lineup_info="",
                    duration=clip_dur,
                    use_clip_prompt=True,
                    sport=args.sport,
                    style_ids=style_ids,
                    language=str(args.lang or "zh").lower(),
                )
                scene_info["commentaries"] = all_commentaries
                # 向后兼容：把 style1 的结果也写入 "commentary" 字段
                if "style1" in all_commentaries:
                    scene_info["commentary"] = {
                        k: v
                        for k, v in all_commentaries["style1"].items()
                        if k in ("zh", "en")
                    }
                scenes.append(scene_info)

                # 断点落盘：每个片段完成后立即写 partial + jsonl
                _atomic_write_json(partial_json, scenes)
                _append_jsonl(jsonl_file, scene_info)
                logger.info(
                    "saved checkpoint | partial=%s | jsonl=%s",
                    partial_json.name,
                    jsonl_file.name,
                )

                for sid, c in all_commentaries.items():
                    label = c.get("label", sid)
                    print(f"    [{label}] zh: {c.get('zh', '')[:50]}...")
            except Exception as e:
                logger.exception(
                    "scene failed | index=%d | clip=%s | error=%s", i, clip_path, e
                )
                try:
                    _atomic_write_json(partial_json, scenes)
                except Exception:
                    pass
                continue

            # 若开启 TTS+mux，则在当前事件完成解说后立刻生成对应的配音视频片段
            if audio_dir is not None and segment_root is not None:
                clip_path_p = Path(scene_info["clip_path"])
                clip_stem = clip_path_p.stem  # clip_XX_...

                for style_id in style_ids:
                    style_meta = COMMENTARY_STYLES.get(style_id, {})
                    style_label = style_meta.get("label", style_id)

                    style_audio_dir = audio_dir / style_id
                    style_audio_dir.mkdir(exist_ok=True)
                    style_segment_dir = segment_root / style_id
                    style_segment_dir.mkdir(exist_ok=True)

                    for lang in languages:
                        if not tts_ready.get((style_id, lang), False):
                            continue
                        voice_key = f"voice_{lang}"
                        voice_cfg = style_meta.get(voice_key)
                        lang_audio_dir = style_audio_dir / lang
                        lang_audio_dir.mkdir(exist_ok=True)

                        text = all_commentaries.get(style_id, {}).get(lang, "")
                        if not text or len(text.strip()) < 5:
                            continue

                        audio_path = lang_audio_dir / f"{clip_stem}_{lang}.mp3"
                        ok, _ = gen.generate_audio(
                            text, str(audio_path), lang, voice_config=voice_cfg
                        )
                        if not ok:
                            continue

                        seg_out = style_segment_dir / f"{clip_stem}_{lang}_commentary.mp4"
                        ok2 = gen.mux_audio_to_video(
                            str(clip_path_p), str(audio_path), str(seg_out)
                        )
                        if ok2:
                            segment_videos.append((style_id, lang, str(seg_out)))
                            print(f"    ✓ [{style_label}][{lang}] {clip_stem}")
    except KeyboardInterrupt:
        logger.warning("用户中断 (Ctrl+C)，保存当前 checkpoint 后退出")
        try:
            _atomic_write_json(partial_json, scenes)
        except Exception:
            pass
        raise SystemExit(130)

    # 保存解说 JSON
    json_file = output_dir / f"{prefix}_commentary.json"
    _atomic_write_json(json_file, scenes)
    print(f"\n  ✓ 解说词已保存: {json_file.name}")
    logger.info("final json saved | %s", json_file)

    # 5. 拼接（按风格 × 语言各产出一个集锦）
    if not args.no_mux:
        if segment_videos:
            print("\n🔗 5. 拼接最终视频（按风格）...")
            final_dir = output_dir / "final"
            final_dir.mkdir(exist_ok=True)

            for style_id in style_ids:
                style_meta = COMMENTARY_STYLES.get(style_id, {})
                style_label = style_meta.get("label", style_id)
                for lang in languages:
                    segs = [p for s, l, p in segment_videos if s == style_id and l == lang]
                    if not segs:
                        continue
                    concat_file = output_dir / f"concat_{style_id}_{lang}.txt"
                    with open(concat_file, "w", encoding="utf-8") as f:
                        for p in segs:
                            f.write(f"file '{Path(p).absolute()}'\n")
                    final_path = final_dir / f"{prefix}_{style_id}_{lang}_highlight.mp4"
                    cmd = [
                        "ffmpeg", "-y", "-f", "concat", "-safe", "0",
                        "-i", str(concat_file),
                        "-c", "copy",
                        str(final_path),
                    ]
                    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
                    if proc.returncode == 0 and final_path.exists():
                        print(f"  ✓ [{style_label}][{lang}]: {final_path.name}")
                    concat_file.unlink(missing_ok=True)
        elif not has_any_tts_target:
            uniq_reasons = "；".join(dict.fromkeys(tts_block_reasons)) or "没有可用的 TTS provider"
            print(f"\n  ⚠️  未找到可用的 TTS 配置：{uniq_reasons}")
        else:
            print("\n  ⚠️  未生成任何带解说的片段，跳过拼接")
    else:
        print("\n  ℹ️  已指定 --no-mux，跳过语音与拼接")

    print("\n" + "=" * 60)
    print("✅ Pipeline 完成")
    print(f"  输出目录: {output_dir}")
    print("=" * 60)


if __name__ == "__main__":
    main()
