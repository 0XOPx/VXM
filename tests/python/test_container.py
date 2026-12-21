import tempfile
import unittest
from pathlib import Path
from vxm import VXMFile, Track, Segment, Chunk, write_vxm, read_vxm
from vxm.constants import TRACK_VIDEO, CODEC_AVC, CHUNK_VIDEO


class ContainerTests(unittest.TestCase):
    def test_round_trip(self):
        media = VXMFile(
            duration=1_000_000,
            metadata={"title": "VXM test"},
            tracks=[Track(1, TRACK_VIDEO, CODEC_AVC, width=320, height=240, language="en", name="Video", codec_config=b"cfg")],
            segments=[Segment(1, 0, 1_000_000, [Chunk(1, CHUNK_VIDEO, 0, 0, 1_000_000, b"packet", 1)])]
        )
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "test.vxm"
            write_vxm(path, media)
            result = read_vxm(path)
        self.assertEqual(result.duration, media.duration)
        self.assertEqual(result.metadata, media.metadata)
        self.assertEqual(result.tracks[0].name, "Video")
        self.assertEqual(result.tracks[0].codec_config, b"cfg")
        self.assertEqual(result.segments[0].chunks[0].payload, b"packet")

    def test_crc_detects_header_change(self):
        media = VXMFile(metadata={"title": "CRC"})
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "test.vxm"
            write_vxm(path, media)
            data = bytearray(path.read_bytes())
            data[12] ^= 1
            path.write_bytes(data)
            with self.assertRaises(Exception):
                read_vxm(path)


if __name__ == "__main__":
    unittest.main()
