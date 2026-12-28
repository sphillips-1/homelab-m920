"""Local Whisplay DNS dashboard. No credentials or query history are collected."""
import argparse
import io
import math
import os
import re
import secrets
import signal
import socket
import struct
import subprocess
import threading
import time
import wave
from pathlib import Path


def dns_probe(address):
    ident = secrets.randbelow(65536)
    query = struct.pack('!6H', ident, 0x100, 1, 0, 0, 0)
    query += b'\x07example\x03com\x00' + struct.pack('!2H', 1, 1)
    start = time.monotonic()
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            sock.settimeout(2)
            sock.connect((address, 53))
            sock.send(query)
            reply = sock.recv(4096)
        rid, flags, questions, answers, _, _ = struct.unpack('!6H', reply[:12])
        if rid != ident or not flags & 0x8000 or flags & 0x0200 or flags & 15 or questions != 1 or not answers:
            return None
        return round((time.monotonic() - start) * 1000)
    except (OSError, struct.error):
        return None


def read_temperature():
    try:
        return f'{int(Path("/sys/class/thermal/thermal_zone0/temp").read_text()) / 1000:.1f} C'
    except (OSError, ValueError):
        return 'Unavailable'


def read_uptime():
    try:
        seconds = int(float(Path('/proc/uptime').read_text().split()[0]))
        return f'{seconds // 86400}d {(seconds // 3600) % 24}h {(seconds // 60) % 60}m'
    except (OSError, ValueError, IndexError):
        return 'Unavailable'


def test_tone():
    rate, duration = 48000, 0.35
    count = int(rate * duration)
    frames = bytearray()
    for i in range(count):
        envelope = min(1, i / 1200, (count - 1 - i) / 1200)
        sample = int(32767 * 0.3 * envelope * math.sin(2 * math.pi * 660 * i / rate))
        frames.extend(struct.pack('<hh', sample, sample))
    output = io.BytesIO()
    with wave.open(output, 'wb') as wav:
        wav.setnchannels(2)
        wav.setsampwidth(2)
        wav.setframerate(rate)
        wav.writeframes(frames)
    return output.getvalue()


def play_test_tone():
    """Set only the Whisplay speaker control and play a short quiet tone."""
    try:
        mixer = subprocess.run(['amixer', '-c', 'whisplaysound', 'cset', 'name=speaker', '20'],
                               capture_output=True, text=True, timeout=5, check=True)
        match = re.search(r': values=(\d+)', mixer.stdout)
        if not match or int(match.group(1)) > 20:
            return 'Speaker level unverified'
        subprocess.run(['aplay', '-q', '-D', 'plughw:whisplaysound,0', '-t', 'wav'],
                       input=test_tone(), stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
                       timeout=8, check=True)
        return f'Tone played: {match.group(1)}%'
    except (OSError, subprocess.SubprocessError):
        return 'Audio unavailable'


def render(page, results, audio_status='Press to test audio'):
    from PIL import Image, ImageDraw, ImageFont

    image = Image.new('RGB', (240, 280), '#101820')
    draw = ImageDraw.Draw(image)
    font_dir = '/usr/share/fonts/truetype/dejavu/'

    def font(size, bold=False):
        name = 'DejaVuSans-Bold.ttf' if bold else 'DejaVuSans.ttf'
        try:
            return ImageFont.truetype(font_dir + name, size)
        except OSError:
            return ImageFont.load_default()

    draw.rectangle((0, 0, 239, 42), fill='#1b3042')
    draw.text((12, 9), 'Pi-hole 1', font=font(22, True), fill='#ffffff')
    if page == 0:
        draw.text((12, 49), 'DNS STATUS', font=font(13, True), fill='#91b8cf')
        for index, (label, latency) in enumerate(results):
            y = 75 + index * 75
            color = '#40d49a' if latency is not None else '#ff6666'
            draw.rounded_rectangle((10, y, 230, y + 64), radius=9, fill='#1b3042')
            draw.ellipse((20, y + 12, 32, y + 24), fill=color)
            draw.text((40, y + 6), label, font=font(15, True), fill='#ffffff')
            status = 'No answer' if latency is None else f'OK  {latency} ms'
            draw.text((40, y + 31), status, font=font(17), fill=color)
    else:
        draw.text((12, 55), 'SYSTEM', font=font(13, True), fill='#91b8cf')
        for y, title, value in [(83, 'Temperature', read_temperature()), (148, 'Uptime', read_uptime())]:
            draw.text((12, y), title, font=font(14), fill='#91b8cf')
            draw.text((12, y + 20), value, font=font(18, True), fill='#ffffff')
    draw.line((12, 240, 228, 240), fill='#304659')
    draw.text((12, 242), 'Press: view + tone', font=font(13), fill='#91b8cf')
    draw.text((12, 260), audio_status, font=font(12), fill='#91b8cf')
    return image


def rgb565(image):
    from PIL import ImageChops
    r, g, b = image.convert('RGB').split()
    high = ImageChops.add(r.point(lambda v: v & 0xf8), g.point(lambda v: v >> 5))
    low = ImageChops.add(g.point(lambda v: (v & 0x1c) << 3), b.point(lambda v: v >> 3))
    from PIL import Image
    return Image.merge('LA', (high, low)).tobytes()


def notify_ready():
    address = os.getenv('NOTIFY_SOCKET')
    if not address:
        return
    if address.startswith('@'):
        address = '\0' + address[1:]
    with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as sock:
        sock.connect(address)
        sock.sendall(b'READY=1\nSTATUS=First Whisplay frame drawn')


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--preview', metavar='PNG', help='Render a sample without accessing GPIO')
    args = parser.parse_args()
    if args.preview:
        render(0, [('Local', 2), ('Pi-hole 2', None)]).save(args.preview)
        return

    from whisplay import WhisplayBoard
    stopped = threading.Event()
    changed = threading.Event()
    tone_requested = threading.Event()
    refresh = threading.Event()
    audio_status = ['Press to test audio']
    signal.signal(signal.SIGTERM, lambda *_: stopped.set())
    signal.signal(signal.SIGINT, lambda *_: stopped.set())
    board = WhisplayBoard()
    try:
        board.set_backlight(60)
        last_press = [float('-inf')]

        def on_press():
            now = time.monotonic()
            if now - last_press[0] >= 0.3:
                last_press[0] = now
                changed.set()
                tone_requested.set()

        def audio_worker():
            while not stopped.is_set():
                if tone_requested.wait(0.2):
                    tone_requested.clear()
                    audio_status[0] = play_test_tone()
                    refresh.set()

        board.on_button_press(on_press)
        threading.Thread(target=audio_worker, daemon=True).start()
        page = 0
        results = [('Local', None), ('Pi-hole 2', None)]
        next_probe = 0.0
        redraw = True
        ready = False
        while not stopped.is_set():
            now = time.monotonic()
            if changed.is_set():
                changed.clear()
                page = 1 - page
                redraw = True
            if refresh.is_set():
                refresh.clear()
                redraw = True
            if now >= next_probe:
                results = [('Local', dns_probe('127.0.0.1')),
                           ('Pi-hole 2', dns_probe(os.getenv('SECONDARY_DNS', '192.168.4.44')))]
                next_probe = time.monotonic() + 15
                redraw = True
            if redraw:
                board.draw_image(0, 0, 240, 280, rgb565(render(page, results, audio_status[0])))
                if not ready:
                    notify_ready()
                    ready = True
                redraw = False
            stopped.wait(0.1)
    finally:
        stopped.set()
        board.cleanup()


if __name__ == '__main__':
    main()
