# VXM — Video eXtended Media

VXM is a native binary media container with hybrid time-based segment interleaving. It is not a ZIP archive.

## Project components

- C# library targeting .NET 8
- C++20 library
- C17 library
- Python library
- Pygame desktop player using FFmpeg and FFprobe
- MP4 import and export tools
- Shared binary-format specification and interoperability tests

## Current format baseline

- File extension: `.vxm`
- Signature: `VXM\0`
- Byte order: little-endian for container integers
- Timestamp unit: microseconds
- Header checksum: CRC-32/ISO-HDLC
- Metadata: UTF-8 JSON
- Segment layout: hybrid time-based interleaving

See `specification/VXM-SPEC.md` for the format definition and implementation status.

## Python setup

Install the library and player dependencies with:

```powershell
py -m pip install -e ".[player,conversion]"
```

PyAV supplies the FFmpeg-backed demuxing and muxing layer. Its available codecs depend on the installed PyAV build.

## MP4 conversion

Both conversion directions use encoded packet stream copy. They do not re-encode media.

```powershell
mp42vxm input.mp4 output.vxm
vxm2mp4 input.vxm output.mp4
```

The general command is also available:

```powershell
vxm-convert input.mp4 output.vxm
vxm-convert input.vxm output.mp4
```

The initial converter supports AVC/H.264, HEVC/H.265, AAC, Opus, and WebVTT where the installed FFmpeg build supports the required demuxer and muxer. VVC/H.266, other codecs, unsupported stream types, attachments, and metadata that cannot be represented are rejected rather than silently discarded. MP4 subtitle support depends on the selected muxer's WebVTT support.

## Status

The repository is being built in interoperable stages. A feature is considered supported only when its implementation and shared tests are present.
