import math
import struct
from collections import defaultdict
from pathlib import Path

from .constants import (
    CODEC_AAC,
    CODEC_AVC,
    CODEC_HEVC,
    CODEC_OPUS,
    CODEC_VVC,
    CODEC_WEBVTT,
    CHUNK_FLAG_KEYFRAME,
    TRACK_AUDIO,
    TRACK_SUBTITLE,
    TRACK_VIDEO,
)
from .errors import VXMError

TIMECODE_SCALE_NS = 10_000
TIMECODE_US = 10
CLUSTER_WINDOW_US = 200_000

CODEC_IDS = {
    CODEC_AVC: "V_MPEG4/ISO/AVC",
    CODEC_HEVC: "V_MPEGH/ISO/HEVC",
    CODEC_VVC: "V_MPEGI/ISO/VVC",
    CODEC_AAC: "A_AAC",
    CODEC_OPUS: "A_OPUS",
    CODEC_WEBVTT: "S_TEXT/WEBVTT",
}


def _size(value):
    for length in range(1, 9):
        if value < (1 << (7 * length)) - 1:
            return (value | (1 << (7 * length))).to_bytes(length, "big")
    raise VXMError("Matroska element exceeds the EBML size limit")


def _element(identifier, payload):
    return identifier + _size(len(payload)) + payload


def _uint(value):
    if value < 0:
        raise VXMError("Matroska unsigned integers cannot be negative")
    length = max(1, (value.bit_length() + 7) // 8)
    return value.to_bytes(length, "big")


def _sint(value):
    for length in range(1, 9):
        try:
            encoded = value.to_bytes(length, "big", signed=True)
            if int.from_bytes(encoded, "big", signed=True) == value:
                return encoded
        except OverflowError:
            pass
    raise VXMError("Matroska signed integer exceeds the EBML integer limit")


def _uint_element(identifier, value):
    return _element(identifier, _uint(value))


def _string_element(identifier, value):
    return _element(identifier, str(value).encode("utf-8"))


def _float_element(identifier, value):
    return _element(identifier, struct.pack(">d", float(value)))


def _track_number_vint(value):
    if value < 1:
        raise VXMError("Matroska track numbers must be positive")
    for length in range(1, 9):
        if value < (1 << (7 * length)) - 1:
            return (value | (1 << (7 * length))).to_bytes(length, "big")
    raise VXMError("Matroska track number exceeds the EBML limit")


def _ebml_header():
    payload = b"".join((
        _uint_element(b"\x42\x86", 1),
        _uint_element(b"\x42\xF7", 1),
        _uint_element(b"\x42\xF2", 4),
        _uint_element(b"\x42\xF3", 8),
        _string_element(b"\x42\x82", "matroska"),
        _uint_element(b"\x42\x87", 4),
        _uint_element(b"\x42\x85", 2),
    ))
    return _element(b"\x1A\x45\xDF\xA3", payload)


def _track_entry(track, number):
    codec_id = CODEC_IDS.get(track.codec_id)
    if codec_id is None:
        raise VXMError(f"Unsupported Matroska codec ID 0x{track.codec_id:04X} on track {track.track_id}")
    track_type = {
        TRACK_VIDEO: 1,
        TRACK_AUDIO: 2,
        TRACK_SUBTITLE: 17,
    }.get(track.track_type)
    if track_type is None:
        raise VXMError(f"Unsupported track type {track.track_type} on VXM track {track.track_id}")
    fields = [
        _uint_element(b"\xD7", number),
        _uint_element(b"\x73\xC5", track.track_id),
        _uint_element(b"\x83", track_type),
        _uint_element(b"\x9C", 0),
        _string_element(b"\x86", codec_id),
    ]
    if track.codec_config:
        fields.append(_element(b"\x63\xA2", track.codec_config))
    elif track.track_type != TRACK_SUBTITLE:
        raise VXMError(f"VXM track {track.track_id} has no codec configuration")
    if track.language:
        fields.append(_string_element(b"\x22\xB5\x9C", track.language))
    if track.name:
        fields.append(_string_element(b"\x53\x6E", track.name))
    if track.track_type == TRACK_VIDEO:
        video = b"".join((
            _uint_element(b"\xB0", track.width),
            _uint_element(b"\xBA", track.height),
        ))
        fields.append(_element(b"\xE0", video))
    elif track.track_type == TRACK_AUDIO:
        audio = b"".join((
            _float_element(b"\xB5", track.sample_rate or 48000),
            _uint_element(b"\x9F", track.channels or 2),
        ))
        fields.append(_element(b"\xE1", audio))
        if track.codec_id == CODEC_OPUS:
            fields.append(_uint_element(b"\x56\xAA", 6_500_000))
            fields.append(_uint_element(b"\x56\xBB", 80_000_000))
    return _element(b"\xAE", b"".join(fields))


def _block_group(track, track_number, chunk, cluster_timecode, previous_pts):
    pts = round(chunk.pts / TIMECODE_US)
    relative = pts - cluster_timecode
    if not -32768 <= relative <= 32767:
        raise VXMError("A Matroska cluster contains a packet outside the supported timestamp range")
    block = (
        _track_number_vint(track_number)
        + struct.pack(">hB", relative, 0)
        + chunk.payload
    )
    fields = [_element(b"\xA1", block)]
    duration = max(1, round(chunk.duration / TIMECODE_US))
    fields.append(_uint_element(b"\x9B", duration))
    if track.track_type == TRACK_VIDEO and not chunk.flags & CHUNK_FLAG_KEYFRAME and previous_pts is not None:
        reference = round(previous_pts / TIMECODE_US) - pts
        if reference == 0:
            reference = -1
        fields.append(_element(b"\xFB", _sint(reference)))
    return _element(b"\xA0", b"".join(fields))


def write_matroska(path, media):
    tracks = list(media.tracks)
    if not tracks:
        raise VXMError("The VXM file contains no tracks")
    track_numbers = {track.track_id: index for index, track in enumerate(tracks, 1)}
    info = _element(b"\x15\x49\xA9\x66", b"".join((
        _uint_element(b"\x2A\xD7\xB1", TIMECODE_SCALE_NS),
        _string_element(b"\x4D\x80", "VXM FFmpeg Bridge"),
        _string_element(b"\x57\x41", "VXM"),
        _float_element(b"\x44\x89", media.duration / TIMECODE_US),
    )))
    track_payload = b"".join(_track_entry(track, track_numbers[track.track_id]) for track in tracks)
    track_element = _element(b"\x16\x54\xAE\x6B", track_payload)
    grouped = defaultdict(list)
    for segment in media.segments:
        for chunk in segment.chunks:
            if chunk.track_id not in track_numbers:
                raise VXMError(f"VXM chunk references unknown track {chunk.track_id}")
            grouped[chunk.dts // CLUSTER_WINDOW_US].append(chunk)
    destination = Path(path)
    with destination.open("wb") as output:
        output.write(_ebml_header())
        output.write(b"\x18\x53\x80\x67\x01\xFF\xFF\xFF\xFF\xFF\xFF\xFF")
        output.write(info)
        output.write(track_element)
        previous_pts = {}
        for bucket in sorted(grouped):
            chunks = sorted(grouped[bucket], key=lambda item: (item.dts, item.track_id))
            cluster_base_us = bucket * CLUSTER_WINDOW_US
            cluster_timecode = round(cluster_base_us / TIMECODE_US)
            cluster_payload = [_uint_element(b"\xE7", cluster_timecode)]
            for chunk in chunks:
                track_number = track_numbers[chunk.track_id]
                cluster_payload.append(
                    _block_group(
                        next(track for track in tracks if track.track_id == chunk.track_id),
                        track_number,
                        chunk,
                        cluster_timecode,
                        previous_pts.get(chunk.track_id),
                    )
                )
                previous_pts[chunk.track_id] = chunk.pts
            output.write(_element(b"\x1F\x43\xB6\x75", b"".join(cluster_payload)))
    return destination
