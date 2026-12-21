# MP4 compatibility

The intended conversion backend is FFmpeg/FFprobe. The converter must inspect streams before conversion and preserve supported timestamps and stream metadata. Stream copy is preferred. Transcoding is an explicit opt-in.

Initial codec targets are AVC/H.264, HEVC/H.265, VVC/H.266 where supported by the installed FFmpeg build, AAC, and Opus where the selected MP4 muxer supports it. Subtitle conversion is limited to formats with a defined mapping. Arbitrary attachments and unsupported metadata must be reported.
