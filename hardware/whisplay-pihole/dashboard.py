"""Local Whisplay DNS dashboard. No credentials or query history are collected."""
import argparse
import os
import secrets
import signal
import socket
import struct
import threading
import time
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


def render(page, results):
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
    draw.text((12, 248), 'Press to switch view', font=font(14), fill='#91b8cf')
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

        board.on_button_press(on_press)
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
            if now >= next_probe:
                results = [('Local', dns_probe('127.0.0.1')),
                           ('Pi-hole 2', dns_probe(os.getenv('SECONDARY_DNS', '192.168.4.44')))]
                next_probe = time.monotonic() + 15
                redraw = True
            if redraw:
                board.draw_image(0, 0, 240, 280, rgb565(render(page, results)))
                if not ready:
                    notify_ready()
                    ready = True
                redraw = False
            stopped.wait(0.1)
    finally:
        board.cleanup()


if __name__ == '__main__':
    main()
