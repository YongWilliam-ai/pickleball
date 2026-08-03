"""
音频合并工具
将分段音频按照时间轴合并成完整的音频文件，确保音画同步
"""

import os
import subprocess
import tempfile
from pathlib import Path


def get_audio_duration(audio_path: str) -> float:
    """获取音频时长"""
    try:
        cmd = [
            'ffprobe', '-v', 'error',
            '-show_entries', 'format=duration',
            '-of', 'default=noprint_wrappers=1:nokey=1',
            str(audio_path)
        ]
        result = subprocess.run(cmd, capture_output=True, text=True)
        if result.returncode == 0:
            return float(result.stdout.strip())
    except Exception:
        pass
    return 0


def get_video_duration(video_path: str) -> float:
    """获取视频时长"""
    return get_audio_duration(video_path)


def merge_audio_simple(audio_files: list, output_path: str) -> bool:
    """
    简单顺序合并音频文件
    
    参数:
        audio_files: 音频文件路径列表
        output_path: 输出文件路径
    
    返回: 是否成功
    """
    if not audio_files:
        print("❌ 没有音频文件")
        return False
    
    # 创建 concat 文件
    with tempfile.NamedTemporaryFile(mode='w', suffix='.txt', delete=False) as f:
        for audio_file in audio_files:
            f.write(f"file '{Path(audio_file).absolute()}'\n")
        concat_file = f.name
    
    try:
        cmd = [
            'ffmpeg', '-f', 'concat', '-safe', '0',
            '-i', concat_file,
            '-c', 'copy', '-y',
            str(output_path)
        ]
        
        result = subprocess.run(cmd, capture_output=True, text=True)
        
        if result.returncode == 0 and Path(output_path).exists():
            size = Path(output_path).stat().st_size / 1024
            print(f"✓ 合并成功: {output_path} ({size:.1f} KB)")
            return True
        else:
            print(f"❌ 合并失败: {result.stderr}")
            return False
            
    finally:
        os.unlink(concat_file)


def merge_audio_with_timeline(*args, **kwargs) -> bool:
    """旧的时间轴合并接口，已废弃。保留以兼容历史代码，内部直接返回 False。"""
    print("⚠️ merge_audio_with_timeline 已废弃，请改用按片段 mux 的新流程。")
    return False


def process_output_directory(output_dir: str):
    """
    处理整个输出目录，合并所有音频
    """
    output_path = Path(output_dir)
    
    if not output_path.exists():
        print(f"❌ 目录不存在: {output_dir}")
        return
    
    print("=" * 60)
    print("🎵 音频合并工具")
    print("=" * 60)
    
    # 查找所有音频目录
    audio_dirs = list(output_path.glob('*_audio_*'))
    
    if not audio_dirs:
        print("❌ 未找到音频目录")
        return
    
    print(f"找到 {len(audio_dirs)} 个音频目录\n")
    
    for audio_dir in audio_dirs:
        # 提取视频名和语言
        dir_name = audio_dir.name
        if '_audio_zh' in dir_name:
            video_name = dir_name.replace('_audio_zh', '')
            lang = 'zh'
        elif '_audio_en' in dir_name:
            video_name = dir_name.replace('_audio_en', '')
            lang = 'en'
        else:
            continue
        
        print(f"{'=' * 60}")
        print(f"处理: {video_name} ({'中文' if lang == 'zh' else '英文'})")
        print(f"{'=' * 60}")

        # 收集该目录下所有 mp3 片段，按文件名排序后顺序合并
        segment_files = sorted(
            str(p.absolute()) for p in audio_dir.glob("*.mp3")
            if p.is_file()
        )
        if not segment_files:
            print(f"  ⚠️  跳过 {dir_name}: 未找到任何 mp3 片段")
            continue

        output_file = output_path / f"{video_name}_{lang}_merged.mp3"
        print(f"  ➜ 简单顺序合并 {len(segment_files)} 段 -> {output_file.name}")
        merge_audio_simple(segment_files, output_file)
    
    print("\n" + "=" * 60)
    print("✅ 全部完成！")
    print("=" * 60)


if __name__ == "__main__":
    import sys
    
    if len(sys.argv) > 1:
        output_dir = sys.argv[1]
    else:
        output_dir = "output"
    
    process_output_directory(output_dir)


