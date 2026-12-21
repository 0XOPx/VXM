from dataclasses import dataclass, field


@dataclass
class Track:
    track_id: int
    track_type: int
    codec_id: int
    flags: int = 0
    bitrate: int = 0
    first_segment_id: int = 0
    last_segment_id: int = 0
    width: int = 0
    height: int = 0
    sample_rate: int = 0
    channels: int = 0
    language: str = "und"
    name: str = ""
    codec_config: bytes = b""


@dataclass
class Chunk:
    track_id: int
    chunk_type: int
    pts: int
    dts: int
    duration: int
    payload: bytes
    flags: int = 0


@dataclass
class Segment:
    segment_id: int
    start_timestamp: int
    duration: int
    chunks: list[Chunk] = field(default_factory=list)
    flags: int = 0


@dataclass
class VXMFile:
    duration: int = 0
    metadata: dict = field(default_factory=dict)
    tracks: list[Track] = field(default_factory=list)
    segments: list[Segment] = field(default_factory=list)
