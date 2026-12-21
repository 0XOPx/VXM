import argparse
import json
from collections import defaultdict
from fractions import Fraction
from pathlib import Path

from .constants import (
    CHUNK_AUDIO,
    CHUNK_SUBTITLE,
    CHUNK_VIDEO,
    CODEC_AAC,
    CODEC_AVC,
    CODEC_HEVC,
    CODEC_OPUS,
    CODEC_VVC,
    CODEC_WEBVTT,
    TRACK_AUDIO,
    TRACK_SUBTITLE,
    TRACK_VIDEO,
    TRACK_FLAG_COMMENTARY,
    TRACK_FLAG_DEFAULT,
    TRACK_FLAG_FORCED,
    TRACK_FLAG_HEARING_IMPAIRED,
    TRACK_FLAG_VISUALLY_IMPAIRED,
)
from .container import read_vxm, write_vxm
from .errors import VXMError
from .model import Chunk, Segment, Track, VXMFile

CODEC_TO_VXM = {
    "h264": (CODEC_AVC, TRACK_VIDEO, CHUNK_VIDEO),
    "hevc": (CODEC_HEVC, TRACK_VIDEO, CHUNK_VIDEO),
    "vvc": (CODEC_VVC, TRACK_VIDEO, CHUNK_VIDEO),
    "aac": (CODEC_AAC, TRACK_AUDIO, CHUNK_AUDIO),
    "opus": (CODEC_OPUS, TRACK_AUDIO, CHUNK_AUDIO),
    "webvtt": (CODEC_WEBVTT, TRACK_SUBTITLE, CHUNK_SUBTITLE),
}

VXM_TO_CODEC = {
    CODEC_AVC: ("h264", TRACK_VIDEO, CHUNK_VIDEO),
    CODEC_HEVC: ("hevc", TRACK_VIDEO, CHUNK_VIDEO),
    CODEC_VVC: ("vvc", TRACK_VIDEO, CHUNK_VIDEO),
    CODEC_AAC: ("aac", TRACK_AUDIO, CHUNK_AUDIO),
    CODEC_OPUS: ("opus", TRACK_AUDIO, CHUNK_AUDIO),
    CODEC_WEBVTT: ("webvtt", TRACK_SUBTITLE, CHUNK_SUBTITLE),
}

SEGMENT_DURATION_US = 10_000_000
MAX_U32 = 0xFFFFFFFF


def _load_av():
    try:
        import av
    except ImportError as exc:
        raise VXMError('PyAV is required for conversion. Install it with: py -m pip install -e ".[conversion]"') from exc
    return av


def _to_microseconds(value, time_base):
    if value is None:
        return None
    return round(Fraction(value) * Fraction(time_base) * 1_000_000)


def _track_flags(disposition):
    value = int(disposition)
    flags = 0
    try:
        import av
        mapping = (
            ("default", TRACK_FLAG_DEFAULT),
            ("forced", TRACK_FLAG_FORCED),
            ("comment", TRACK_FLAG_COMMENTARY),
            ("hearing_impaired", TRACK_FLAG_HEARING_IMPAIRED),
            ("visual_impaired", TRACK_FLAG_VISUALLY_IMPAIRED),
        )
        for name, flag in mapping:
            bit = getattr(av.stream.Disposition, name, None)
            if bit is not None and value & int(bit):
                flags |= flag
    except (AttributeError, TypeError, ValueError):
        pass
    return flags


def _segment_media(media):
    grouped = defaultdict(list)
    for chunk in media:
        segment_number = chunk.dts // SEGMENT_DURATION_US
        grouped[segment_number].append(chunk)
    segments = []
    for segment_number in sorted(grouped):
        start = segment_number * SEGMENT_DURATION_US
        chunks = sorted(grouped[segment_number], key=lambda item: (item.dts, item.track_id))
        end = max((item.dts + item.duration for item in chunks), default=start)
        duration = min(max(end - start, 1), MAX_U32)
        segments.append(Segment(len(segments) + 1, start, duration, chunks))
    return segments


def mp4_to_vxm(source, destination):
    av = _load_av()
    source = Path(source)
    destination = Path(destination)
    if not source.is_file():
        raise VXMError(f"Input file does not exist: {source}")
    packets = []
    tracks = []
    stream_to_track = {}
    source_tags = {}
    maximum_timestamp = 0
    minimum_timestamp = 0

    try:
        with av.open(str(source), mode="r") as container:
            source_tags = dict(container.metadata or {})
            streams = list(container.streams)
            if not streams:
                raise VXMError("The MP4 contains no media streams")

            for stream in streams:
                if stream.type not in ("video", "audio", "subtitle"):
                    raise VXMError(f"Unsupported MP4 stream type: {stream.type}")
                codec_name = stream.codec_context.name
                if codec_name not in CODEC_TO_VXM:
                    raise VXMError(f"Unsupported codec on stream {stream.index}: {codec_name}")
                codec_id, track_type, chunk_type = CODEC_TO_VXM[codec_name]
                if getattr(stream, "attached_pic", False):
                    raise VXMError("Attached cover-art streams are not supported by this VXM converter")
                track_id = len(tracks) + 1
                codec_context = stream.codec_context
                metadata = dict(stream.metadata or {})
                language = metadata.get("language", "und")
                name = metadata.get("title", "")
                bitrate = int(codec_context.bit_rate or 0)
                bitrate = min(max(bitrate, 0), MAX_U32)
                track = Track(
                    track_id=track_id,
                    track_type=track_type,
                    codec_id=codec_id,
                    flags=_track_flags(stream.disposition),
                    bitrate=bitrate,
                    width=int(getattr(codec_context, "width", 0) or 0),
                    height=int(getattr(codec_context, "height", 0) or 0),
                    sample_rate=int(getattr(codec_context, "sample_rate", 0) or 0),
                    channels=int(getattr(codec_context, "channels", 0) or 0),
                    language=language,
                    name=name,
                    codec_config=bytes(codec_context.extradata or b""),
                )
                tracks.append(track)
                stream_to_track[stream.index] = (track_id, chunk_type)

            for packet in container.demux():
                if packet.stream.index not in stream_to_track or packet.size == 0:
                    continue
                if packet.pts is None and packet.dts is None:
                    raise VXMError(f"Packet on stream {packet.stream.index} has no timestamp")
                time_base = packet.time_base or packet.stream.time_base
                pts = _to_microseconds(packet.pts if packet.pts is not None else packet.dts, time_base)
                dts = _to_microseconds(packet.dts if packet.dts is not None else packet.pts, time_base)
                duration = _to_microseconds(packet.duration, time_base) or 0
                if duration < 0 or duration > MAX_U32:
                    raise VXMError("A packet duration exceeds the VXM 32-bit duration field")
                minimum_timestamp = min(minimum_timestamp, pts, dts)
                maximum_timestamp = max(maximum_timestamp, pts + duration, dts + duration)
                track_id, chunk_type = stream_to_track[packet.stream.index]
                flags = 1 if packet.is_keyframe else 0
                packets.append((track_id, chunk_type, pts, dts, duration, bytes(packet), flags))
            input_duration = container.duration
    except VXMError:
        raise
    except Exception as exc:
        raise VXMError(f"MP4 demux failed: {exc}") from exc

    if not packets:
        raise VXMError("The MP4 contains no packets from supported streams")

    timestamp_offset = -minimum_timestamp if minimum_timestamp < 0 else 0
    chunks = [
        Chunk(track_id, chunk_type, pts + timestamp_offset, dts + timestamp_offset, duration, payload, flags)
        for track_id, chunk_type, pts, dts, duration, payload, flags in packets
    ]
    segments = _segment_media(chunks)
    for track in tracks:
        track_segments = [segment.segment_id for segment in segments if any(chunk.track_id == track.track_id for chunk in segment.chunks)]
        if track_segments:
            track.first_segment_id = min(track_segments)
            track.last_segment_id = max(track_segments)

    duration = int(input_duration or max(maximum_timestamp - min(minimum_timestamp, 0), 0))
    metadata = {
        "title": source.stem,
        "source_format": "mp4",
        "format_tags": source_tags,
        "timestamp_offset_us": timestamp_offset,
        "conversion": {"mode": "stream-copy", "backend": "PyAV"},
    }
    temporary = destination.with_name(destination.stem + ".partial" + destination.suffix)
    try:
        write_vxm(temporary, VXMFile(duration, metadata, tracks, segments))
        temporary.replace(destination)
    except Exception:
        temporary.unlink(missing_ok=True)
        raise
    return destination


def vxm_to_mp4(source, destination):
    av = _load_av()
    source = Path(source)
    destination = Path(destination)
    if not source.is_file():
        raise VXMError(f"Input file does not exist: {source}")
    media = read_vxm(source)
    if media.metadata.get("attachments"):
        raise VXMError("VXM attachments cannot be represented by this MP4 converter")
    if media.metadata.get("chapters"):
        raise VXMError("VXM chapters are not currently exported by this MP4 converter")

    temporary = destination.with_name(destination.stem + ".partial" + destination.suffix)
    timestamp_offset = int(media.metadata.get("timestamp_offset_us", 0))
    try:
        with av.open(str(temporary), mode="w", format="mp4") as output:
            output.metadata.update({str(key): str(value) for key, value in media.metadata.get("format_tags", {}).items()})
            track_streams = {}
            tracks_by_id = {track.track_id: track for track in media.tracks}
            for track in media.tracks:
                if track.codec_id not in VXM_TO_CODEC:
                    raise VXMError(f"Unsupported VXM codec ID: 0x{track.codec_id:04X}")
                codec_name, expected_type, chunk_type = VXM_TO_CODEC[track.codec_id]
                if track.track_type != expected_type:
                    raise VXMError(f"Track {track.track_id} codec and track type do not match")
                options = {}
                if track.track_type == TRACK_VIDEO:
                    stream = output.add_stream(codec_name, rate=Fraction(25, 1))
                    stream.width = track.width
                    stream.height = track.height
                elif track.track_type == TRACK_AUDIO:
                    stream = output.add_stream(codec_name)
                    if track.sample_rate:
                        stream.sample_rate = track.sample_rate
                else:
                    stream = output.add_stream(codec_name)
                if track.codec_config:
                    stream.codec_context.extradata = track.codec_config
                if track.bitrate:
                    stream.bit_rate = track.bitrate
                stream.metadata["language"] = track.language or "und"
                if track.name:
                    stream.metadata["title"] = track.name
                stream.time_base = Fraction(1, 1_000_000)
                track_streams[track.track_id] = (stream, chunk_type)

            for segment in media.segments:
                for chunk in segment.chunks:
                    if chunk.track_id not in track_streams:
                        raise VXMError(f"Chunk references missing track {chunk.track_id}")
                    stream, expected_chunk_type = track_streams[chunk.track_id]
                    if chunk.chunk_type != expected_chunk_type:
                        raise VXMError(f"Chunk type does not match track {chunk.track_id}")
                    packet = av.Packet(chunk.payload)
                    packet.stream = stream
                    packet.pts = chunk.pts - timestamp_offset
                    packet.dts = chunk.dts - timestamp_offset
                    packet.duration = chunk.duration
                    packet.time_base = Fraction(1, 1_000_000)
                    packet.is_keyframe = bool(chunk.flags & 1)
                    output.mux(packet)
        temporary.replace(destination)
    except VXMError:
        temporary.unlink(missing_ok=True)
        raise
    except Exception as exc:
        temporary.unlink(missing_ok=True)
        raise VXMError(f"MP4 mux failed: {exc}") from exc
    return destination


def convert_media(source, destination, transcode=False):
    if transcode:
        raise VXMError("Transcoding is not implemented; conversion currently uses stream copy only.")
    source = Path(source)
    destination = Path(destination)
    source_extension = source.suffix.lower()
    destination_extension = destination.suffix.lower()
    if source_extension == ".mp4" and destination_extension == ".vxm":
        return mp4_to_vxm(source, destination)
    if source_extension == ".vxm" and destination_extension == ".mp4":
        return vxm_to_mp4(source, destination)
    raise VXMError("Supported conversion directions are .mp4 to .vxm and .vxm to .mp4")


def _run(direction=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("input")
    parser.add_argument("output")
    args = parser.parse_args()
    source = Path(args.input)
    destination = Path(args.output)
    if direction == "mp42vxm" and (source.suffix.lower(), destination.suffix.lower()) != (".mp4", ".vxm"):
        parser.error("mp42vxm requires an .mp4 input and .vxm output")
    if direction == "vxm2mp4" and (source.suffix.lower(), destination.suffix.lower()) != (".vxm", ".mp4"):
        parser.error("vxm2mp4 requires a .vxm input and .mp4 output")
    try:
        result = convert_media(source, destination)
    except VXMError as exc:
        parser.exit(1, f"vxm-convert: {exc}\n")
    print(f"Created: {result}")


def main():
    _run()


def mp42vxm_main():
    _run("mp42vxm")


def vxm2mp4_main():
    _run("vxm2mp4")
