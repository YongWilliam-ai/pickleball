"""Project-local ffprobe compatibility fallback for duration queries only."""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

import imageio_ffmpeg


def main() -> int:
    media_paths = [Path(argument) for argument in sys.argv[1:] if Path(argument).is_file()]
    if not media_paths:
        print("ffprobe fallback requires an existing media-file argument.", file=sys.stderr)
        return 2

    result = subprocess.run(
        [imageio_ffmpeg.get_ffmpeg_exe(), "-hide_banner", "-i", str(media_paths[-1])],
        capture_output=True,
        text=True,
        check=False,
    )
    match = re.search(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)", result.stderr)
    if not match:
        print("Unable to determine media duration.", file=sys.stderr)
        return 1

    hours, minutes, seconds = match.groups()
    print(int(hours) * 3600 + int(minutes) * 60 + float(seconds))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
