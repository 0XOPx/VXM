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
py -m pip install -e ".[player]"
```

FFmpeg and FFprobe must be installed separately and available on `PATH`.

## Status

The repository is being built in interoperable stages. A feature is considered supported only when its implementation and shared tests are present. MP4 conversion must report unsupported streams or metadata rather than silently dropping them.
