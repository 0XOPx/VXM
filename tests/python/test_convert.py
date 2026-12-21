import unittest

from vxm.constants import CHUNK_VIDEO, CODEC_AVC, TRACK_VIDEO
from vxm.convert import (
    _nal_length_size,
    _normalize_nal_packet,
    _denormalize_nal_packet,
    _rewrite_nal_lengths,
    _segment_media,
)
from vxm.errors import VXMError
from vxm.model import Chunk


class ConversionTests(unittest.TestCase):
    def test_rewrite_nal_length_prefix(self):
        payload = b"\x03abc\x02de"
        converted = _rewrite_nal_lengths(payload, 1, 4)
        self.assertEqual(converted, b"\x00\x00\x00\x03abc\x00\x00\x00\x02de")
        self.assertEqual(_rewrite_nal_lengths(converted, 4, 1), payload)

    def test_avc_length_size_from_configuration(self):
        configuration = b"\x01\x64\x00\x1f\xfc"
        self.assertEqual(_nal_length_size(CODEC_AVC, configuration), 1)
        payload = b"\x03abc"
        normalized = _normalize_nal_packet(payload, CODEC_AVC, configuration)
        self.assertEqual(normalized, b"\x00\x00\x00\x03abc")
        self.assertEqual(_denormalize_nal_packet(normalized, CODEC_AVC, configuration), payload)

    def test_invalid_nal_packet_is_rejected(self):
        with self.assertRaises(VXMError):
            _rewrite_nal_lengths(b"\x05abc", 1, 4)

    def test_microsecond_timestamps_are_rescaled_to_stream_time_base(self):
        from fractions import Fraction
        from vxm.convert import _from_microseconds

        self.assertEqual(_from_microseconds(66_667, Fraction(1, 15)), 1)
        self.assertEqual(_from_microseconds(133_333, Fraction(1, 15)), 2)

    def test_segments_are_split_at_ten_seconds(self):
        chunks = [
            Chunk(1, CHUNK_VIDEO, 0, 0, 1000, b"a"),
            Chunk(1, CHUNK_VIDEO, 10_000_000, 10_000_000, 1000, b"b"),
            Chunk(1, CHUNK_VIDEO, 20_000_000, 20_000_000, 1000, b"c"),
        ]
        segments = _segment_media(chunks)
        self.assertEqual(len(segments), 3)
        self.assertEqual([segment.segment_id for segment in segments], [1, 2, 3])
        self.assertEqual([segment.start_timestamp for segment in segments], [0, 10_000_000, 20_000_000])


    def test_ffmpeg_roundtrip_preserves_packets_and_codec_configuration(self):
        import json
        import shutil
        import subprocess
        import tempfile
        from pathlib import Path

        from vxm.convert import convert_media

        ffmpeg = shutil.which("ffmpeg")
        ffprobe = shutil.which("ffprobe")
        if not ffmpeg or not ffprobe:
            self.skipTest("FFmpeg and FFprobe are required for the round-trip test")

        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "source.mp4"
            container = Path(directory) / "source.vxm"
            output = Path(directory) / "roundtrip.mp4"
            generated = subprocess.run(
                [
                    ffmpeg,
                    "-hide_banner",
                    "-loglevel",
                    "error",
                    "-y",
                    "-f",
                    "lavfi",
                    "-i",
                    "testsrc2=size=160x90:rate=15",
                    "-f",
                    "lavfi",
                    "-i",
                    "sine=frequency=1000:sample_rate=48000",
                    "-t",
                    "1",
                    "-c:v",
                    "libx264",
                    "-pix_fmt",
                    "yuv420p",
                    "-preset",
                    "ultrafast",
                    "-g",
                    "15",
                    "-c:a",
                    "libopus",
                    "-b:a",
                    "64k",
                    str(source),
                ],
                capture_output=True,
                text=True,
            )
            if generated.returncode:
                self.skipTest(generated.stderr.strip() or "FFmpeg lacks the codecs required by the round-trip test")

            convert_media(source, container)
            convert_media(container, output)

            def probe(path):
                result = subprocess.run(
                    [
                        ffprobe,
                        "-v",
                        "error",
                        "-count_packets",
                        "-show_entries",
                        "stream=codec_name,extradata_size,nb_read_packets",
                        "-of",
                        "json",
                        str(path),
                    ],
                    capture_output=True,
                    text=True,
                )
                self.assertEqual(result.returncode, 0, result.stderr)
                return json.loads(result.stdout)["streams"]

            original_streams = probe(source)
            output_streams = probe(output)
            self.assertEqual(len(original_streams), len(output_streams))
            for original, restored in zip(original_streams, output_streams):
                self.assertEqual(original["codec_name"], restored["codec_name"])
                self.assertEqual(original.get("extradata_size"), restored.get("extradata_size"))
                self.assertEqual(original["nb_read_packets"], restored["nb_read_packets"])


if __name__ == "__main__":
    unittest.main()
