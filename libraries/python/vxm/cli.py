import argparse
import json
from .container import read_vxm


def info_main():
    parser = argparse.ArgumentParser()
    parser.add_argument("file")
    args = parser.parse_args()
    media = read_vxm(args.file)
    print(json.dumps({"duration_us": media.duration, "metadata": media.metadata, "tracks": [{k: v for k, v in t.__dict__.items() if k != "codec_config"} | {"codec_config_size": len(t.codec_config)} for t in media.tracks], "segments": len(media.segments)}, indent=2))


def validate_main():
    parser = argparse.ArgumentParser()
    parser.add_argument("file")
    args = parser.parse_args()
    media = read_vxm(args.file)
    print(f"Valid VXM 1.0 file: {len(media.tracks)} tracks, {len(media.segments)} segments")
