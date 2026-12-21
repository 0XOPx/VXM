import argparse
import shutil
import subprocess
import tempfile
from pathlib import Path

from vxm.convert import convert_media


def _find_ffplay(explicit_path=None):
    if explicit_path:
        candidate = Path(explicit_path)
        if candidate.is_file():
            return str(candidate)
        located = shutil.which(explicit_path)
        if located:
            return located
        raise RuntimeError(f"FFplay executable was not found: {explicit_path}")
    located = shutil.which("ffplay")
    if not located:
        raise RuntimeError("FFplay was not found on PATH. Install FFmpeg with the ffplay component.")
    return located


def _playback_path(source):
    source = Path(source)
    if not source.is_file():
        raise RuntimeError(f"Input file does not exist: {source}")
    if source.suffix.lower() == ".mp4":
        return source, None
    if source.suffix.lower() != ".vxm":
        raise RuntimeError("Supported player inputs are .mp4 and .vxm")
    temporary = tempfile.TemporaryDirectory(prefix="vxm-player-")
    destination = Path(temporary.name) / "playback.mp4"
    try:
        convert_media(source, destination)
    except Exception:
        temporary.cleanup()
        raise
    return destination, temporary


def main():
    parser = argparse.ArgumentParser(prog="vxm-player")
    parser.add_argument("file")
    parser.add_argument("--ffplay")
    parser.add_argument("--start", type=float, default=0.0)
    parser.add_argument("--volume", type=int, default=100)
    parser.add_argument("--loop", action="store_true")
    parser.add_argument("--no-subtitles", action="store_true")
    args = parser.parse_args()

    if args.start < 0:
        parser.error("--start must be zero or greater")
    if not 0 <= args.volume <= 100:
        parser.error("--volume must be between 0 and 100")

    temporary = None
    try:
        ffplay = _find_ffplay(args.ffplay)
        playback_file, temporary = _playback_path(args.file)
        command = [
            ffplay,
            "-window_title",
            f"VXM Player - {Path(args.file).name}",
            "-autoexit",
            "-volume",
            str(args.volume),
        ]
        if args.start:
            command.extend(["-ss", str(args.start)])
        if args.loop:
            command.extend(["-loop", "0"])
        if args.no_subtitles:
            command.append("-sn")
        command.append(str(playback_file))
        result = subprocess.run(command, check=False)
        if result.returncode:
            raise RuntimeError(f"FFplay exited with code {result.returncode}")
    except (OSError, RuntimeError, Exception) as exc:
        parser.exit(2, f"vxm-player: error: {exc}\n")
    finally:
        if temporary is not None:
            temporary.cleanup()


if __name__ == "__main__":
    main()
