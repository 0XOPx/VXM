import argparse
import json
import shutil
import subprocess
import threading
import queue
import time
from pathlib import Path
import pygame
from vxm import read_vxm


class Player:
    def __init__(self, path):
        self.path = Path(path)
        self.ffmpeg = shutil.which("ffmpeg")
        self.ffprobe = shutil.which("ffprobe")
        if not self.ffmpeg or not self.ffprobe:
            raise RuntimeError("FFmpeg and FFprobe must be available on PATH")
        if self.path.suffix.lower() == ".vxm":
            read_vxm(self.path)
            raise RuntimeError("VXM packet decoding is not implemented yet. MP4 playback is available in this initial player.")
        self.info = self._probe()
        self.video = next((s for s in self.info.get("streams", []) if s.get("codec_type") == "video"), None)
        if not self.video:
            raise RuntimeError("The input contains no video stream")
        self.width = int(self.video["width"])
        self.height = int(self.video["height"])
        self.duration = float(self.info.get("format", {}).get("duration", 0) or 0)
        self.frames = queue.Queue(maxsize=6)
        self.running = True
        self.paused = False
        self.position = 0.0
        self.seek_base = 0.0
        pygame.init()
        pygame.display.set_caption("VXM Player")
        self.screen = pygame.display.set_mode((1000, 650), pygame.RESIZABLE)
        self.font = pygame.font.SysFont("Segoe UI", 18)
        self.small = pygame.font.SysFont("Segoe UI", 14)
        self._start_decoder(0)

    def _probe(self):
        p = subprocess.run([self.ffprobe, "-v", "error", "-show_streams", "-show_format", "-of", "json", str(self.path)], capture_output=True, text=True)
        if p.returncode:
            raise RuntimeError(p.stderr.strip())
        return json.loads(p.stdout)

    def _start_decoder(self, start):
        self._stop_decoder()
        self.frames = queue.Queue(maxsize=6)
        self.seek_base = start
        self.position = start
        self.decoder = subprocess.Popen([self.ffmpeg, "-v", "error", "-ss", str(start), "-i", str(self.path), "-map", "0:v:0", "-an", "-sn", "-f", "rawvideo", "-pix_fmt", "rgb24", "-vsync", "0", "pipe:1"], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        self.decode_thread = threading.Thread(target=self._read_frames, daemon=True)
        self.decode_thread.start()
        self.started_at = time.monotonic()
        self.last_frame = None

    def _stop_decoder(self):
        process = getattr(self, "decoder", None)
        if process and process.poll() is None:
            process.terminate()
            try:
                process.wait(timeout=1)
            except subprocess.TimeoutExpired:
                process.kill()

    def _read_frames(self):
        size = self.width * self.height * 3
        while self.running and self.decoder and self.decoder.poll() is None:
            frame = self.decoder.stdout.read(size)
            if len(frame) != size:
                break
            while self.running:
                try:
                    self.frames.put(frame, timeout=0.1)
                    break
                except queue.Full:
                    continue

    def _draw(self):
        self.screen.fill((18, 19, 23))
        width, height = self.screen.get_size()
        area = pygame.Rect(20, 20, width - 40, height - 130)
        if self.last_frame is not None:
            frame = pygame.image.frombuffer(self.last_frame, (self.width, self.height), "RGB")
            frame = pygame.transform.smoothscale(frame, area.size)
            self.screen.blit(frame, area)
        ratio = min(1.0, self.position / self.duration) if self.duration > 0 else 0
        bar = pygame.Rect(20, height - 82, width - 40, 10)
        pygame.draw.rect(self.screen, (60, 63, 70), bar, border_radius=5)
        pygame.draw.rect(self.screen, (80, 155, 245), (bar.x, bar.y, int(bar.width * ratio), bar.height), border_radius=5)
        state = "Paused" if self.paused else "Playing"
        self.screen.blit(self.font.render(f"{state}  {self.position:.1f}s / {self.duration:.1f}s", True, (235, 235, 240)), (20, height - 58))
        self.screen.blit(self.small.render("Space: pause   Left/Right: seek 5 seconds   Click timeline: seek   Esc: quit", True, (165, 170, 180)), (20, height - 28))
        pygame.display.flip()

    def run(self):
        clock = pygame.time.Clock()
        while self.running:
            for event in pygame.event.get():
                if event.type == pygame.QUIT:
                    self.running = False
                elif event.type == pygame.KEYDOWN:
                    if event.key == pygame.K_ESCAPE:
                        self.running = False
                    elif event.key == pygame.K_SPACE:
                        self.paused = not self.paused
                    elif event.key == pygame.K_LEFT:
                        self._start_decoder(max(0, self.position - 5))
                    elif event.key == pygame.K_RIGHT:
                        self._start_decoder(min(self.duration, self.position + 5))
                elif event.type == pygame.MOUSEBUTTONDOWN and event.button == 1:
                    if event.pos[1] >= self.screen.get_height() - 92:
                        fraction = max(0, min(1, (event.pos[0] - 20) / max(1, self.screen.get_width() - 40)))
                        self._start_decoder(fraction * self.duration)
            if not self.paused:
                try:
                    self.last_frame = self.frames.get_nowait()
                    self.position = min(self.duration, self.seek_base + time.monotonic() - self.started_at)
                except queue.Empty:
                    pass
            self._draw()
            clock.tick(30)
        self.running = False
        self._stop_decoder()
        pygame.quit()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("file")
    args = parser.parse_args()
    Player(args.file).run()


if __name__ == "__main__":
    main()
