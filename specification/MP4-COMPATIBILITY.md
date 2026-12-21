# MP4 compatibility

The Python converter uses PyAV as its FFmpeg-backed demuxing and muxing layer. Conversion is encoded-packet stream copy; it does not decode and re-encode media.

## Supported stream mappings

| MP4 codec | VXM track | VXM codec ID |
|---|---|---:|
| H.264 / AVC | Video | 0x0001 |
| H.265 / HEVC | Video | 0x0002 |
| H.266 / VVC | Video | 0x0003 |
| AAC | Audio | 0x0101 |
| Opus | Audio | 0x0102 |
| WebVTT | Subtitle | 0x0201 |

The actual codec availability depends on the installed PyAV/FFmpeg build. Unsupported codecs and stream types cause conversion to fail with a diagnostic.

## Commands

```powershell
mp42vxm input.mp4 output.vxm
vxm2mp4 input.vxm output.mp4
```

The general `vxm-convert` command infers direction from the file extensions.

## Timestamp and packet handling

Packet PTS, DTS, duration, keyframe state, codec extradata, stream language, stream title, bitrate, dimensions, sample rate, and container tags are carried where the VXM model provides a field. Packet timestamps are stored in microseconds. If an input contains negative timestamps, the converter shifts packet timestamps to nonnegative values and records the offset in VXM metadata; MP4 export reverses that shift.

Packets are grouped into ten-second VXM segments. Conversion does not re-encode packet payloads.

## Limitations

- Transcoding is not implemented; the `--transcode` option is rejected.
- Attached cover-art streams and arbitrary data streams are not supported.
- VXM attachments and chapters are rejected during MP4 export rather than silently discarded.
- MP4 subtitle support depends on FFmpeg's WebVTT demuxer and MP4 muxer support.
- Metadata fields without a VXM representation are not guaranteed to survive conversion.
- MP4 export requires the target FFmpeg build to support the selected codecs and MP4 muxer.
