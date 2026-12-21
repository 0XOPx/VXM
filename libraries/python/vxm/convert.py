import argparse
import json
import shutil
import subprocess
from pathlib import Path
from .errors import VXMError
from .container import read_vxm


def _tool(name):
    value = shutil.which(name)
    if not value:
        raise VXMError(f"{name} was not found on PATH")
    return value


def probe_media(path):
    result = subprocess.run([_tool("ffprobe"), "-v", "error", "-show_streams", "-show_format", "-of", "json", str(path)], capture_output=True, text=True)
    if result.returncode:
        raise VXMError(result.stderr.strip() or "FFprobe failed")
    return json.loads(result.stdout)


def convert_media(source, destination, transcode=False):
    source = Path(source)
    destination = Path(destination)
    if source.suffix.lower() == ".mp4" and destination.suffix.lower() == ".vxm":
        probe_media(source)
        raise VXMError("MP4 packet extraction and VXM muxing are not implemented yet; no output was written.")
    if source.suffix.lower() == ".vxm" and destination.suffix.lower() == ".mp4":
        read_vxm(source)
        raise VXMError("VXM packet reconstruction and MP4 muxing are not implemented yet; no output was written.")
    raise VXMError("Supported extensions are .mp4 and .vxm")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("input")
    parser.add_argument("output")
    parser.add_argument("--transcode", action="store_true")
    args = parser.parse_args()
    convert_media(args.input, args.output, args.transcode)
