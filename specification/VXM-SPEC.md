# VXM Container Specification

## Status

This is the initial versioned format baseline. Implementations must not claim support for a feature until its parser, writer, and tests are implemented.

## General

VXM (Video eXtended Media) is a native little-endian binary media container. The extension is `.vxm`. It is not ZIP-based. All offsets are absolute from the beginning of the file. Integer timestamps are unsigned microseconds. Text is UTF-8.

## Fixed header

The header is exactly 76 bytes.

| Offset | Bytes | Type | Field |
|---:|---:|---|---|
| 0x00 | 4 | bytes | `VXM\0` signature |
| 0x04 | 2 | u16 | Major version, 1 |
| 0x06 | 2 | u16 | Minor version, 0 |
| 0x08 | 4 | u32 | Header size, 76 |
| 0x0C | 4 | u32 | Flags |
| 0x10 | 8 | u64 | File size |
| 0x18 | 8 | u64 | Duration in microseconds |
| 0x20 | 4 | u32 | Total track count |
| 0x24 | 4 | u32 | Video track count |
| 0x28 | 4 | u32 | Audio track count |
| 0x2C | 4 | u32 | Subtitle track count |
| 0x30 | 8 | u64 | Metadata offset |
| 0x38 | 8 | u64 | Track table offset |
| 0x40 | 8 | u64 | Segment index offset |
| 0x48 | 4 | u32 | Header CRC-32 |

CRC is CRC-32/ISO-HDLC: reflected polynomial `0xEDB88320`, initial value `0xFFFFFFFF`, final XOR `0xFFFFFFFF`. Calculate over all 76 header bytes after setting bytes 72–75 to zero.

Header flag bits: 0 cover, 1 subtitles, 2 chapters, 3 attachments, 4 streamable, 5 extended metadata. Other bits are reserved in version 1.0.

## Metadata

`VXMD`, u64 JSON byte length, then UTF-8 JSON object bytes.

## Track table

`VXTT`, u32 track count, u32 entry size, u32 flags. Version 1.0 entry size is 80 bytes. Track types: 1 video, 2 audio, 3 subtitle. Codec IDs: `0x0001` AVC, `0x0002` HEVC, `0x0003` VVC, `0x0101` AAC, `0x0102` Opus, `0x0201` WebVTT. Language tags use BCP 47.

Track entry byte layout:

| Offset | Bytes | Field |
|---:|---:|---|
| 0x00 | 4 | Track ID |
| 0x04 | 2 | Track type |
| 0x06 | 2 | Codec ID |
| 0x08 | 4 | Flags |
| 0x0C | 4 | Bitrate |
| 0x10 | 8 | Codec config offset |
| 0x18 | 4 | Codec config record size |
| 0x1C | 4 | First segment ID |
| 0x20 | 4 | Last segment ID |
| 0x24 | 2 | Width |
| 0x26 | 2 | Height |
| 0x28 | 4 | Sample rate |
| 0x2C | 2 | Channel count |
| 0x2E | 2 | Reserved |
| 0x30 | 8 | Language offset |
| 0x38 | 4 | Language byte length |
| 0x3C | 8 | Track-name offset |
| 0x44 | 4 | Track-name byte length |
| 0x48 | 8 | Reserved |

Track flag bits: 0 default, 1 forced subtitle, 2 commentary, 3 hearing-impaired, 4 visually-impaired, 5 disabled by default.

## Codec configuration

`VXCF`, u32 track ID, u32 configuration byte count, then codec-specific configuration bytes.

## Cover

`VXCV`, u32 format ID (1 = WebP), u32 width, u32 height, u64 image byte count, then image bytes. Metadata references the cover using absolute offset and total record size.

## Segment index

`VXSI`, u32 segment count, u32 entry size (40), u32 flags. Each entry is u32 segment ID, u32 flags, u64 file offset, u64 segment size, u64 start timestamp, u32 duration, u32 chunk count.

## Segment and chunk records

Segment header is 32 bytes: `VXSG`, u32 segment ID, u64 start timestamp, u64 duration, u32 chunk count, u32 flags, u32 reserved.

Chunk header is 36 bytes: `VXCH`, u32 track ID, u16 chunk type, u16 flags, u64 PTS, u64 DTS, u32 duration, u32 payload size, u32 reserved. Chunk types: 1 video, 2 audio, 3 subtitle. Chunk flag bits: 0 keyframe, 1 discontinuity, 2 end-of-track.

One chunk contains one codec packet or one WebVTT cue. AVC/HEVC/VVC video packets use four-byte big-endian length-prefixed NAL units. AAC chunks contain one raw AAC access unit without ADTS. Opus chunks contain one complete Opus packet. WebVTT chunks contain UTF-8 cue text.

Chunks are ordered by DTS, with stable track ordering for ties. PTS controls presentation.

## Footer

Optional 24-byte footer: `VXMF`, u32 footer size (24), u64 total file size, u32 file CRC-32, u32 reserved. File CRC covers all bytes before the footer.

## Safety and validation

Readers must bounds-check offsets and lengths before reading or allocating. Duplicate track IDs, inconsistent counts, invalid checksums, malformed signatures, overlapping invalid sections, invalid segment ranges, and unsupported mandatory features must be rejected. Unknown optional metadata keys may be ignored.

## MP4 compatibility

MP4 is an import/export target, not a byte-identical representation. Stream copy is preferred only when codec, packet framing, timestamps, track layout, and muxer support are compatible. Features that cannot be represented must be reported rather than silently discarded.
