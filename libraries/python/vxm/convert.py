import argparse
import io
import json
import os
import shutil
import subprocess
import tempfile
from collections import defaultdict
from fractions import Fraction
from pathlib import Path

from .constants import (
    CODEC_AAC,
    CODEC_AVC,
    CODEC_HEVC,
    CODEC_OPUS,
    CODEC_VVC,
    CODEC_WEBVTT,
    CHUNK_AUDIO,
    CHUNK_FLAG_KEYFRAME,
    CHUNK_SUBTITLE,
    CHUNK_VIDEO,
    TRACK_AUDIO,
    TRACK_SUBTITLE,
    TRACK_VIDEO,
)
from .container import read_vxm, write_vxm
from .errors import VXMError
from .model import Chunk, Segment, Track, VXMFile

SEGMENT_DURATION_US = 10_000_000
MICROSECONDS = 1_000_000
MAX_U32 = 0xFFFFFFFF

CODEC_TO_ID = {
    "h264": CODEC_AVC,
    "hevc": CODEC_HEVC,
    "vvc": CODEC_VVC,
    "aac": CODEC_AAC,
    "opus": CODEC_OPUS,
    "webvtt": CODEC_WEBVTT,
}

ID_TO_CODEC = {
    CODEC_AVC: "h264",
    CODEC_HEVC: "hevc",
    CODEC_VVC: "vvc",
    CODEC_AAC: "aac",
    CODEC_OPUS: "opus",
    CODEC_WEBVTT: "webvtt",
}

TYPE_TO_CHUNK = {
    TRACK_VIDEO: CHUNK_VIDEO,
    TRACK_AUDIO: CHUNK_AUDIO,
    TRACK_SUBTITLE: CHUNK_SUBTITLE,
}

def _nal_length_size(codec_id, configuration):
    if codec_id == CODEC_AVC:
        offset = 4
    elif codec_id == CODEC_HEVC:
        offset = 21
    elif codec_id == CODEC_VVC:
        raise VXMError("VVC NAL length-size parsing is not supported yet")
    else:
        raise VXMError(f"Codec ID 0x{codec_id:04X} does not use length-prefixed NAL units")
    if len(configuration) <= offset:
        raise VXMError("The video codec configuration is too short to contain its NAL length size")
    return (configuration[offset] & 3) + 1


def _rewrite_nal_lengths(payload, source_length_size, destination_length_size):
    if source_length_size not in (1, 2, 3, 4) or destination_length_size not in (1, 2, 3, 4):
        raise VXMError("NAL length fields must be between 1 and 4 bytes")
    output = bytearray()
    position = 0
    while position < len(payload):
        if len(payload) - position < source_length_size:
            raise VXMError("Truncated NAL length field")
        nal_size = int.from_bytes(payload[position:position + source_length_size], "big")
        position += source_length_size
        if nal_size == 0 or nal_size > len(payload) - position:
            raise VXMError("Invalid or truncated NAL unit")
        if nal_size >= 1 << (destination_length_size * 8):
            raise VXMError("NAL unit is too large for the requested length field")
        output.extend(nal_size.to_bytes(destination_length_size, "big"))
        output.extend(payload[position:position + nal_size])
        position += nal_size
    return bytes(output)


def _normalize_nal_packet(payload, codec_id, configuration):
    return _rewrite_nal_lengths(payload, _nal_length_size(codec_id, configuration), 4)


def _denormalize_nal_packet(payload, codec_id, configuration):
    return _rewrite_nal_lengths(payload, 4, _nal_length_size(codec_id, configuration))


def _avc_parameter_sets(configuration):
    if len(configuration) < 7 or configuration[0] != 1:
        raise VXMError("Invalid AVCDecoderConfigurationRecord")
    position = 6
    parameter_sets = []
    sps_count = configuration[5] & 0x1F
    for _ in range(sps_count):
        if position + 2 > len(configuration):
            raise VXMError("Truncated AVC sequence parameter set length")
        size = int.from_bytes(configuration[position:position + 2], "big")
        position += 2
        if not size or position + size > len(configuration):
            raise VXMError("Invalid AVC sequence parameter set")
        parameter_sets.append(configuration[position:position + size])
        position += size
    if position >= len(configuration):
        raise VXMError("AVC configuration has no picture parameter set count")
    pps_count = configuration[position]
    position += 1
    for _ in range(pps_count):
        if position + 2 > len(configuration):
            raise VXMError("Truncated AVC picture parameter set length")
        size = int.from_bytes(configuration[position:position + 2], "big")
        position += 2
        if not size or position + size > len(configuration):
            raise VXMError("Invalid AVC picture parameter set")
        parameter_sets.append(configuration[position:position + size])
        position += size
    if not parameter_sets:
        raise VXMError("AVC configuration contains no sequence or picture parameter sets")
    return parameter_sets


def _length_prefixed_to_annexb(payload):
    output = bytearray()
    position = 0
    while position < len(payload):
        if len(payload) - position < 4:
            raise VXMError("Truncated normalized NAL length field")
        nal_size = int.from_bytes(payload[position:position + 4], "big")
        position += 4
        if nal_size == 0 or nal_size > len(payload) - position:
            raise VXMError("Invalid or truncated normalized NAL unit")
        output.extend(b"\\x00\\x00\\x00\\x01")
        output.extend(payload[position:position + nal_size])
        position += nal_size
    return bytes(output)


def _segment_media(chunks):
    grouped = defaultdict(list)
    for chunk in chunks:
        grouped[chunk.dts // SEGMENT_DURATION_US].append(chunk)
    segments = []
    for segment_id, bucket in enumerate(sorted(grouped), 1):
        segment_chunks = sorted(grouped[bucket], key=lambda chunk: (chunk.dts, chunk.track_id))
        start = min(chunk.dts for chunk in segment_chunks)
        end = max(max(chunk.pts, chunk.dts) + chunk.duration for chunk in segment_chunks)
        duration = max(0, end - start)
        if duration > MAX_U32:
            raise VXMError("A generated segment exceeds the VXM 1.0 segment-index duration limit")
        segments.append(Segment(segment_id, start, duration, segment_chunks))
    return segments


def _load_av():
    try:
        import av
    except ImportError as exc:
        raise VXMError("PyAV is required for conversion. Install it with: python -m pip install 'vxm-media[conversion]'") from exc
    return av


def _tool(name):
    value = shutil.which(name)
    if not value:
        raise VXMError(f"{name} was not found on PATH")
    return value


def probe_media(path):
    result = subprocess.run(
        [_tool("ffprobe"), "-v", "error", "-show_streams", "-show_format", "-of", "json", str(path)],
        capture_output=True,
        text=True,
    )
    if result.returncode:
        raise VXMError(result.stderr.strip() or "FFprobe failed")
    try:
        return json.loads(result.stdout)
    except json.JSONDecodeError as exc:
        raise VXMError("FFprobe returned invalid JSON") from exc


def _to_microseconds(value, time_base):
    if value is None:
        return None
    if time_base is None:
        raise VXMError("A media packet has timestamps but no time base")
    return round(Fraction(value) * Fraction(time_base) * MICROSECONDS)


def _from_microseconds(value, time_base):
    if not time_base:
        raise VXMError("An output stream has no time base")
    return round(Fraction(value, MICROSECONDS) / Fraction(time_base))


def _metadata_text(values):
    return {str(key): str(value) for key, value in dict(values or {}).items()}


def _stream_description(stream):
    context = stream.codec_context
    codec_name = context.name
    if codec_name not in CODEC_TO_ID:
        raise VXMError(f"Unsupported codec '{codec_name}' on input stream {stream.index}")
    if stream.type == "video":
        track_type = TRACK_VIDEO
    elif stream.type == "audio":
        track_type = TRACK_AUDIO
    elif stream.type == "subtitle":
        track_type = TRACK_SUBTITLE
    else:
        raise VXMError(f"Unsupported input stream type '{stream.type}' on stream {stream.index}")
    if (track_type == TRACK_VIDEO and codec_name not in ("h264", "hevc", "vvc")):
        raise VXMError(f"Unsupported video codec '{codec_name}' on stream {stream.index}")
    if (track_type == TRACK_AUDIO and codec_name not in ("aac", "opus")):
        raise VXMError(f"Unsupported audio codec '{codec_name}' on stream {stream.index}")
    if (track_type == TRACK_SUBTITLE and codec_name != "webvtt"):
        raise VXMError(f"Only WebVTT subtitle packets can be copied; stream {stream.index} uses '{codec_name}'")
    extradata = context.extradata or b""
    if track_type in (TRACK_VIDEO, TRACK_AUDIO) and not extradata:
        raise VXMError(f"Stream {stream.index} has no codec configuration; safe stream-copy conversion is not possible")
    channels = getattr(context, "channels", 0) or getattr(getattr(context, "layout", None), "nb_channels", 0) or 0
    width = int(getattr(context, "width", 0) or 0) if track_type == TRACK_VIDEO else 0
    height = int(getattr(context, "height", 0) or 0) if track_type == TRACK_VIDEO else 0
    sample_rate = int(getattr(context, "sample_rate", 0) or 0) if track_type == TRACK_AUDIO else 0
    return Track(
        track_id=stream.index + 1,
        track_type=track_type,
        codec_id=CODEC_TO_ID[codec_name],
        bitrate=int(context.bit_rate or 0),
        width=width,
        height=height,
        sample_rate=sample_rate,
        channels=int(channels),
        language=str(stream.metadata.get("language", "und")),
        name=str(stream.metadata.get("title", "")),
        codec_config=bytes(extradata),
    )


def _atomic_destination(destination):
    destination = Path(destination)
    destination.parent.mkdir(parents=True, exist_ok=True)
    handle = tempfile.NamedTemporaryFile(
        prefix=f".{destination.stem}.",
        suffix=destination.suffix,
        dir=destination.parent,
        delete=False,
    )
    handle.close()
    return destination, Path(handle.name)


def _convert_mp4_to_vxm(source, destination):
    av = _load_av()
    source = Path(source)
    destination, temporary = _atomic_destination(destination)
    try:
        with av.open(str(source), mode="r") as input_container:
            input_streams = list(input_container.streams)
            if not input_streams:
                raise VXMError("The input file contains no media streams")
            tracks = [_stream_description(stream) for stream in input_streams]
            stream_by_id = {track.track_id: stream for track, stream in zip(tracks, input_streams)}
            track_time_bases = {}
            track_frame_rates = {}
            track_tags = {}
            for track in tracks:
                stream = stream_by_id[track.track_id]
                time_base = stream.time_base
                if time_base is None:
                    raise VXMError(f"Input stream {stream.index} has no time base")
                track_time_bases[str(track.track_id)] = [time_base.numerator, time_base.denominator]
                frame_rate = getattr(stream, "average_rate", None) if track.track_type == TRACK_VIDEO else None
                if frame_rate:
                    track_frame_rates[str(track.track_id)] = [frame_rate.numerator, frame_rate.denominator]
                track_tags[str(track.track_id)] = _metadata_text(stream.metadata)
            records = []
            minimum_timestamp = None
            maximum_timestamp = 0
            selected_streams = input_streams
            for packet in input_container.demux(*selected_streams):
                if packet.size <= 0:
                    continue
                if packet.is_corrupt:
                    raise VXMError(f"Input stream {packet.stream.index} contains a corrupt packet")
                track_id = packet.stream.index + 1
                time_base = packet.time_base or packet.stream.time_base
                pts = _to_microseconds(packet.pts, time_base)
                dts = _to_microseconds(packet.dts, time_base)
                duration = _to_microseconds(packet.duration, time_base) or 0
                if pts is None and dts is None:
                    raise VXMError(f"Input stream {packet.stream.index} contains a packet without PTS and DTS")
                if pts is None:
                    pts = dts
                if dts is None:
                    dts = pts
                if duration < 0 or duration > MAX_U32:
                    raise VXMError(f"Packet duration on stream {packet.stream.index} is outside the VXM 1.0 range")
                minimum_timestamp = min(pts, dts) if minimum_timestamp is None else min(minimum_timestamp, pts, dts)
                maximum_timestamp = max(maximum_timestamp, pts + duration, dts + duration)
                track = tracks[track_id - 1]
                payload = bytes(packet)
                if track.track_type == TRACK_VIDEO:
                    payload = _normalize_nal_packet(payload, track.codec_id, track.codec_config)
                flags = CHUNK_FLAG_KEYFRAME if track.track_type == TRACK_VIDEO and packet.is_keyframe else 0
                records.append((track_id, track.track_type, pts, dts, duration, payload, flags))
            if not records:
                raise VXMError("The input file contains no media packets")
            offset = -minimum_timestamp if minimum_timestamp is not None and minimum_timestamp < 0 else 0
            chunks = []
            for track_id, track_type, pts, dts, duration, payload, flags in records:
                pts += offset
                dts += offset
                if len(payload) > MAX_U32:
                    raise VXMError("A media packet exceeds the VXM 1.0 maximum packet size")
                chunks.append(Chunk(
                    track_id,
                    TYPE_TO_CHUNK[track_type],
                    pts,
                    dts,
                    duration,
                    payload,
                    flags,
                ))
            segments = _segment_media(chunks)
            segment_by_track = defaultdict(list)
            for segment in segments:
                for track_id in {chunk.track_id for chunk in segment.chunks}:
                    segment_by_track[track_id].append(segment.segment_id)
            for track in tracks:
                ids = segment_by_track.get(track.track_id, [])
                if ids:
                    track.first_segment_id = min(ids)
                    track.last_segment_id = max(ids)
            format_metadata = _metadata_text(input_container.metadata)
            metadata = {
                "format": format_metadata,
                "track_time_bases": track_time_bases,
                "track_frame_rates": track_frame_rates,
                "track_metadata": track_tags,
                "conversion": {
                    "source_format": "mp4",
                    "method": "packet-copy",
                    "timestamp_offset_us": offset,
                },
            }
            duration = max(0, maximum_timestamp + offset)
            media = VXMFile(duration, metadata, tracks, segments)
        write_vxm(temporary, media)
        os.replace(temporary, destination)
    except Exception as exc:
        temporary.unlink(missing_ok=True)
        if isinstance(exc, VXMError):
            raise
        raise VXMError(f"MP4 to VXM conversion failed: {exc}") from exc
    return destination


def _convert_vxm_to_mp4(source, destination):
    av = _load_av()
    source = Path(source)
    media = read_vxm(source)
    track_frame_rates = media.metadata.get("track_frame_rates", {})
    track_metadata = media.metadata.get("track_metadata", {})
    if media.metadata.get("chapters") or media.metadata.get("attachments") or media.metadata.get("cover"):
        raise VXMError("This VXM file contains chapters, attachments, or cover data that the current MP4 exporter cannot represent without loss")
    destination, temporary = _atomic_destination(destination)
    try:
        template_buffer = io.BytesIO()
        with av.open(template_buffer, mode="w", format="mp4") as template_container:
            template_streams_by_track = {}
            for track in media.tracks:
                codec_name = ID_TO_CODEC.get(track.codec_id)
                if codec_name is None:
                    raise VXMError(f"Unsupported VXM codec ID 0x{track.codec_id:04X} on track {track.track_id}")
                expected_type = {
                    "h264": TRACK_VIDEO,
                    "hevc": TRACK_VIDEO,
                    "vvc": TRACK_VIDEO,
                    "aac": TRACK_AUDIO,
                    "opus": TRACK_AUDIO,
                    "webvtt": TRACK_SUBTITLE,
                }[codec_name]
                if track.track_type != expected_type:
                    raise VXMError(f"Codec and track type do not match on VXM track {track.track_id}")
                if track.track_type == TRACK_AUDIO:
                    rate = track.sample_rate or 48000
                else:
                    saved_rate = track_frame_rates.get(str(track.track_id), [25, 1])
                    rate = Fraction(int(saved_rate[0]), int(saved_rate[1]))
                try:
                    if track.codec_id == CODEC_AVC:
                        template_stream = template_container.add_mux_stream(
                            codec_name,
                            rate=rate,
                            width=track.width,
                            height=track.height,
                            time_base=Fraction(1, MICROSECONDS),
                        )
                    else:
                        template_stream = template_container.add_stream(codec_name, rate=rate)
                except Exception as exc:
                    raise VXMError(f"The installed FFmpeg build cannot create an MP4 template for codec '{codec_name}': {exc}") from exc
                if track.codec_id != CODEC_AVC:
                    context = template_stream.codec_context
                    if track.width:
                        context.width = track.width
                    if track.height:
                        context.height = track.height
                    if track.sample_rate:
                        context.sample_rate = track.sample_rate
                    if track.track_type == TRACK_AUDIO and track.channels:
                        layouts = {1: "mono", 2: "stereo", 3: "2.1", 4: "4.0", 5: "5.0", 6: "5.1", 7: "6.1", 8: "7.1"}
                        if track.channels in layouts:
                            context.layout = layouts[track.channels]
                    if track.bitrate:
                        context.bit_rate = track.bitrate
                    if track.codec_config:
                        context.extradata = track.codec_config
                    elif track.track_type != TRACK_SUBTITLE:
                        raise VXMError(f"VXM track {track.track_id} has no codec configuration")
                template_stream.time_base = Fraction(1, MICROSECONDS)
                template_streams_by_track[track.track_id] = template_stream
            template_seed_chunks = {}
            for segment in media.segments:
                for chunk in segment.chunks:
                    if chunk.track_id not in template_seed_chunks:
                        template_seed_chunks[chunk.track_id] = chunk
            if len(template_seed_chunks) != len(media.tracks):
                raise VXMError("Every VXM track must contain at least one packet to create an MP4 stream template")
            for track in media.tracks:
                chunk = template_seed_chunks[track.track_id]
                payload = chunk.payload
                if track.track_type == TRACK_VIDEO:
                    if track.codec_id == CODEC_AVC:
                        parameter_sets = _avc_parameter_sets(track.codec_config)
                        payload = b"".join(b"\x00\x00\x00\x01" + item for item in parameter_sets) + _length_prefixed_to_annexb(payload)
                    else:
                        payload = _denormalize_nal_packet(payload, track.codec_id, track.codec_config)
                template_stream = template_streams_by_track[track.track_id]
                template_time_base = template_stream.time_base
                packet = av.Packet(payload)
                packet.pts = _from_microseconds(chunk.pts, template_time_base)
                packet.dts = _from_microseconds(chunk.dts, template_time_base)
                packet.duration = _from_microseconds(chunk.duration, template_time_base)
                packet.is_keyframe = bool(chunk.flags & CHUNK_FLAG_KEYFRAME)
                packet.time_base = template_time_base
                packet.stream = template_stream
                template_container.mux(packet)
        template_buffer.seek(0)
        with av.open(template_buffer, mode="r") as template_input:
            with av.open(str(temporary), mode="w", format="mp4") as output_container:
                output_container.metadata.update(_metadata_text(media.metadata.get("format", {})))
                output_streams = {}
                template_streams = list(template_input.streams)
                if len(template_streams) != len(media.tracks):
                    raise VXMError("The generated MP4 stream templates do not match the VXM track count")
                for track, template_stream in zip(media.tracks, template_streams):
                    codec_name = ID_TO_CODEC[track.codec_id]
                    if template_stream.codec_context.name != codec_name:
                        raise VXMError(f"MP4 template codec mismatch on VXM track {track.track_id}")
                    if track.track_type != TRACK_SUBTITLE and not template_stream.codec_context.extradata:
                        raise VXMError(f"MP4 template lost codec configuration for VXM track {track.track_id}")
                    if track.codec_id == CODEC_AVC and bytes(template_stream.codec_context.extradata) != track.codec_config:
                        raise VXMError(
                            f"MP4 template changed the AVC codec configuration on VXM track {track.track_id}: "
                            f"expected {len(track.codec_config)} bytes, got {len(template_stream.codec_context.extradata)}"
                        )
                    try:
                        output_stream = output_container.add_stream_from_template(template_stream)
                    except Exception as exc:
                        raise VXMError(f"Could not clone the MP4 stream template for VXM track {track.track_id}: {exc}") from exc
                    tags = track_metadata.get(str(track.track_id), {})
                    output_stream.metadata.update(_metadata_text(tags))
                    if track.language and track.language != "und":
                        output_stream.metadata["language"] = track.language
                    if track.name:
                        output_stream.metadata["title"] = track.name
                    output_stream.time_base = Fraction(1, MICROSECONDS)
                    output_streams[track.track_id] = output_stream

                output_container.start_encoding()
                output_stream_indices = {
                    track_id: stream.index
                    for track_id, stream in output_streams.items()
                }
                packets = []
                for segment in media.segments:
                    for chunk in segment.chunks:
                        if chunk.track_id not in output_streams:
                            raise VXMError(f"VXM chunk references unknown track {chunk.track_id}")
                        track = next(item for item in media.tracks if item.track_id == chunk.track_id)
                        if chunk.chunk_type != TYPE_TO_CHUNK[track.track_type]:
                            raise VXMError(f"VXM chunk type does not match track {chunk.track_id}")
                        packets.append((chunk.dts, chunk.track_id, chunk))
                packets.sort(key=lambda item: (item[0], item[1]))
                for _, track_id, chunk in packets:
                    track = next(item for item in media.tracks if item.track_id == track_id)
                    payload = chunk.payload
                    if track.track_type == TRACK_VIDEO:
                        payload = _denormalize_nal_packet(payload, track.codec_id, track.codec_config)
                    output_stream = output_streams[track_id]
                    output_time_base = output_stream.time_base
                    packet = av.Packet(payload)
                    packet.pts = _from_microseconds(chunk.pts, output_time_base)
                    packet.dts = _from_microseconds(chunk.dts, output_time_base)
                    packet.duration = _from_microseconds(chunk.duration, output_time_base)
                    packet.is_keyframe = bool(chunk.flags & CHUNK_FLAG_KEYFRAME)
                    packet.time_base = output_time_base
                    packet.stream = output_stream
                    output_container.mux(packet)
        expected_packet_counts = defaultdict(int)
        for track in media.tracks:
            expected_packet_counts[track.track_id] = sum(
                1
                for segment in media.segments
                for chunk in segment.chunks
                if chunk.track_id == track.track_id
            )
        with av.open(str(temporary), mode="r") as verification_container:
            actual_packet_counts = defaultdict(int)
            output_track_ids = {
                stream_index: track_id
                for track_id, stream_index in output_stream_indices.items()
            }
            for packet in verification_container.demux(*verification_container.streams):
                if packet.size > 0 and packet.stream.index in output_track_ids:
                    actual_packet_counts[output_track_ids[packet.stream.index]] += 1
        for track_id, expected_count in expected_packet_counts.items():
            actual_count = actual_packet_counts[track_id]
            if actual_count != expected_count:
                raise VXMError(
                    f"MP4 mux verification failed for track {track_id}: "
                    f"expected {expected_count} packets, found {actual_count}"
                )
        os.replace(temporary, destination)
    except Exception as exc:
        temporary.unlink(missing_ok=True)
        if isinstance(exc, VXMError):
            raise
        raise VXMError(f"VXM to MP4 conversion failed: {exc}") from exc
    return destination


def convert_media(source, destination, transcode=False):
    source = Path(source)
    destination = Path(destination)
    source_extension = source.suffix.lower()
    destination_extension = destination.suffix.lower()
    if source_extension == ".mp4" and destination_extension == ".vxm":
        if transcode:
            raise VXMError("Transcoding is not available; VXM conversion currently uses packet copy")
        return _convert_mp4_to_vxm(source, destination)
    if source_extension == ".vxm" and destination_extension == ".mp4":
        if transcode:
            raise VXMError("Transcoding is not available; VXM conversion currently uses packet copy")
        return _convert_vxm_to_mp4(source, destination)
    raise VXMError("Supported conversions are .mp4 to .vxm and .vxm to .mp4")


def _run_cli(default_direction=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("input")
    parser.add_argument("output")
    parser.add_argument("--transcode", action="store_true")
    args = parser.parse_args()
    try:
        result = convert_media(args.input, args.output, args.transcode)
    except VXMError as exc:
        parser.exit(2, f"vxm-convert: error: {exc}\n")
    print(result)


def main():
    _run_cli()


def mp42vxm_main():
    parser = argparse.ArgumentParser(prog="mp42vxm")
    parser.add_argument("input")
    parser.add_argument("output")
    args = parser.parse_args()
    try:
        result = _convert_mp4_to_vxm(args.input, args.output)
    except VXMError as exc:
        parser.exit(2, f"mp42vxm: error: {exc}\n")
    print(result)


def vxm2mp4_main():
    parser = argparse.ArgumentParser(prog="vxm2mp4")
    parser.add_argument("input")
    parser.add_argument("output")
    args = parser.parse_args()
    try:
        result = _convert_vxm_to_mp4(args.input, args.output)
    except VXMError as exc:
        parser.exit(2, f"vxm2mp4: error: {exc}\n")
    print(result)
