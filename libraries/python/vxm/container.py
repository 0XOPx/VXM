import json
import struct
from pathlib import Path
from .constants import *
from .crc import crc32
from .errors import VXMFormatError
from .model import VXMFile, Track, Chunk, Segment

HEADER = struct.Struct("<4sHHIIQQIIIIQQQI")
TRACK_HEADER = struct.Struct("<4sIII")
TRACK_ENTRY_SIZE = 80
SEGMENT_INDEX_HEADER = struct.Struct("<4sIII")
SEGMENT_INDEX_ENTRY = struct.Struct("<IIQQQII")
SEGMENT_HEADER = struct.Struct("<4sIQQIII")
CHUNK_HEADER = struct.Struct("<4sIHHQQIIII")


def _counts(tracks):
    return (
        len(tracks),
        sum(t.track_type == TRACK_VIDEO for t in tracks),
        sum(t.track_type == TRACK_AUDIO for t in tracks),
        sum(t.track_type == TRACK_SUBTITLE for t in tracks),
    )


def _check_range(data, offset, size):
    if offset < 0 or size < 0 or offset > len(data) or size > len(data) - offset:
        raise VXMFormatError("Section points outside the file")


def write_vxm(path, media):
    if len(media.tracks) > 256:
        raise VXMFormatError("Maximum supported track count is 256")
    ids = [t.track_id for t in media.tracks]
    if len(ids) != len(set(ids)) or any(i <= 0 or i > 0xFFFFFFFF for i in ids):
        raise VXMFormatError("Track IDs must be unique nonzero uint32 values")
    output = bytearray(HEADER_SIZE)
    metadata_offset = len(output)
    metadata = dict(media.metadata)
    metadata_bytes = json.dumps(metadata, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    output += struct.pack("<4sQ", METADATA_MAGIC, len(metadata_bytes)) + metadata_bytes
    track_offset = len(output)
    output += TRACK_HEADER.pack(TRACK_TABLE_MAGIC, len(media.tracks), TRACK_ENTRY_SIZE, 0)
    entries = []
    for track in media.tracks:
        pos = len(output)
        entry = bytearray(TRACK_ENTRY_SIZE)
        struct.pack_into("<IHHIIQII IIHHI", entry, 0,
            track.track_id, track.track_type, track.codec_id, track.flags,
            track.bitrate, 0, 0, track.first_segment_id, track.last_segment_id,
            track.width, track.height, track.sample_rate, track.channels)
        entries.append((pos, track))
        output += entry
    for pos, track in entries:
        config_offset = 0
        config_size = 0
        if track.codec_config:
            config_offset = len(output)
            output += struct.pack("<4sII", b"VXCF", track.track_id, len(track.codec_config)) + track.codec_config
            config_size = 12 + len(track.codec_config)
        language = track.language.encode("utf-8")
        name = track.name.encode("utf-8")
        language_offset = len(output) if language else 0
        output += language
        name_offset = len(output) if name else 0
        output += name
        struct.pack_into("<QI", output, pos + 0x10, config_offset, config_size)
        struct.pack_into("<QI", output, pos + 0x30, language_offset, len(language))
        struct.pack_into("<QI", output, pos + 0x3C, name_offset, len(name))
    index_offset = len(output)
    output += SEGMENT_INDEX_HEADER.pack(SEGMENT_INDEX_MAGIC, len(media.segments), SEGMENT_INDEX_ENTRY.size, 0)
    index_entries_offset = len(output)
    output += bytes(len(media.segments) * SEGMENT_INDEX_ENTRY.size)
    index_entries = []
    for segment in media.segments:
        segment_offset = len(output)
        output += SEGMENT_HEADER.pack(SEGMENT_MAGIC, segment.segment_id, segment.start_timestamp, segment.duration, len(segment.chunks), segment.flags, 0)
        chunks = sorted(segment.chunks, key=lambda c: (c.dts, c.track_id))
        for chunk in chunks:
            if chunk.track_id not in ids:
                raise VXMFormatError("Chunk references an unknown track")
            output += CHUNK_HEADER.pack(CHUNK_MAGIC, chunk.track_id, chunk.chunk_type, chunk.flags, chunk.pts, chunk.dts, chunk.duration, len(chunk.payload), 0, 0)
            output += chunk.payload
        index_entries.append((segment.segment_id, segment.flags, segment_offset, len(output) - segment_offset, segment.start_timestamp, segment.duration, len(chunks)))
    for i, entry in enumerate(index_entries):
        SEGMENT_INDEX_ENTRY.pack_into(output, index_entries_offset + i * SEGMENT_INDEX_ENTRY.size, *entry)
    total, videos, audios, subtitles = _counts(media.tracks)
    flags = (2 if subtitles else 0) | (4 if metadata.get("chapters") else 0) | (8 if metadata.get("attachments") else 0)
    HEADER.pack_into(output, 0, MAGIC, MAJOR_VERSION, MINOR_VERSION, HEADER_SIZE, flags, len(output), media.duration, total, videos, audios, subtitles, metadata_offset, track_offset, index_offset, 0)
    checksum = crc32(output[:HEADER_SIZE])
    struct.pack_into("<I", output, 72, checksum)
    Path(path).write_bytes(output)


def read_vxm(path):
    data = Path(path).read_bytes()
    if len(data) < HEADER_SIZE:
        raise VXMFormatError("File is shorter than the VXM header")
    fields = HEADER.unpack_from(data)
    magic, major, minor, header_size, flags, file_size, duration, total, videos, audios, subtitles, metadata_offset, track_offset, index_offset, checksum = fields
    if magic != MAGIC or major != MAJOR_VERSION or minor > MINOR_VERSION or header_size != HEADER_SIZE:
        raise VXMFormatError("Invalid or unsupported VXM header")
    if file_size != len(data):
        raise VXMFormatError("File size does not match header")
    header = bytearray(data[:HEADER_SIZE])
    struct.pack_into("<I", header, 72, 0)
    if crc32(header) != checksum:
        raise VXMFormatError("Header CRC-32 mismatch")
    _check_range(data, metadata_offset, 12)
    mmagic, metadata_size = struct.unpack_from("<4sQ", data, metadata_offset)
    if mmagic != METADATA_MAGIC:
        raise VXMFormatError("Invalid metadata signature")
    _check_range(data, metadata_offset + 12, metadata_size)
    metadata = json.loads(data[metadata_offset + 12:metadata_offset + 12 + metadata_size].decode("utf-8"))
    if not isinstance(metadata, dict):
        raise VXMFormatError("Metadata JSON must be an object")
    _check_range(data, track_offset, 16)
    tmagic, track_count, entry_size, tflags = TRACK_HEADER.unpack_from(data, track_offset)
    if tmagic != TRACK_TABLE_MAGIC or track_count != total or entry_size != TRACK_ENTRY_SIZE:
        raise VXMFormatError("Invalid track table")
    _check_range(data, track_offset + 16, track_count * entry_size)
    tracks = []
    track_ids = set()
    for i in range(track_count):
        pos = track_offset + 16 + i * entry_size
        tid, typ, codec, tflags, bitrate = struct.unpack_from("<IHHII", data, pos)
        config_offset, config_size = struct.unpack_from("<QI", data, pos + 0x10)
        first_seg, last_seg = struct.unpack_from("<II", data, pos + 0x1C)
        width, height, sample_rate, channels = struct.unpack_from("<HHIH", data, pos + 0x24)
        language_offset, language_size = struct.unpack_from("<QI", data, pos + 0x30)
        name_offset, name_size = struct.unpack_from("<QI", data, pos + 0x3C)
        if tid == 0 or tid in track_ids or typ not in (TRACK_VIDEO, TRACK_AUDIO, TRACK_SUBTITLE):
            raise VXMFormatError("Invalid or duplicate track")
        track_ids.add(tid)
        config = b""
        if config_size:
            _check_range(data, config_offset, config_size)
            cmagic, config_track, config_len = struct.unpack_from("<4sII", data, config_offset)
            if cmagic != b"VXCF" or config_track != tid or config_len + 12 != config_size:
                raise VXMFormatError("Invalid codec configuration")
            config = data[config_offset + 12:config_offset + config_size]
        if language_size:
            _check_range(data, language_offset, language_size)
            language = data[language_offset:language_offset + language_size].decode("utf-8")
        else:
            language = "und"
        if name_size:
            _check_range(data, name_offset, name_size)
            name = data[name_offset:name_offset + name_size].decode("utf-8")
        else:
            name = ""
        tracks.append(Track(tid, typ, codec, tflags, bitrate, first_seg, last_seg, width, height, sample_rate, channels, language, name, config))
    if _counts(tracks) != (total, videos, audios, subtitles):
        raise VXMFormatError("Track counts do not match header")
    _check_range(data, index_offset, 16)
    imagic, segment_count, index_entry_size, iflags = SEGMENT_INDEX_HEADER.unpack_from(data, index_offset)
    if imagic != SEGMENT_INDEX_MAGIC or index_entry_size != SEGMENT_INDEX_ENTRY.size:
        raise VXMFormatError("Invalid segment index")
    _check_range(data, index_offset + 16, segment_count * index_entry_size)
    segments = []
    for i in range(segment_count):
        sid, sflags, soff, ssize, start, segdur, chunk_count = SEGMENT_INDEX_ENTRY.unpack_from(data, index_offset + 16 + i * index_entry_size)
        _check_range(data, soff, ssize)
        smagic, actual_sid, actual_start, actual_duration, actual_count, actual_flags, reserved = SEGMENT_HEADER.unpack_from(data, soff)
        if smagic != SEGMENT_MAGIC or sid != actual_sid or chunk_count != actual_count or start != actual_start or segdur != actual_duration:
            raise VXMFormatError("Segment index/header mismatch")
        cursor = soff + SEGMENT_HEADER.size
        end = soff + ssize
        chunks = []
        for _ in range(chunk_count):
            _check_range(data, cursor, CHUNK_HEADER.size)
            cmagic, tid, ctype, cflags, pts, dts, cdur, payload_size, reserved1, reserved2 = CHUNK_HEADER.unpack_from(data, cursor)
            if cmagic != CHUNK_MAGIC or tid not in track_ids:
                raise VXMFormatError("Invalid chunk or unknown track ID")
            cursor += CHUNK_HEADER.size
            _check_range(data, cursor, payload_size)
            if cursor + payload_size > end:
                raise VXMFormatError("Chunk exceeds segment boundary")
            chunks.append(Chunk(tid, ctype, pts, dts, cdur, data[cursor:cursor + payload_size], cflags))
            cursor += payload_size
        if cursor != end:
            raise VXMFormatError("Segment size mismatch")
        segments.append(Segment(sid, start, segdur, chunks, sflags))
    return VXMFile(duration, metadata, tracks, segments)
