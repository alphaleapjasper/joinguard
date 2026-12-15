"""Render docs/demo.gif from real joinguard output on the example shop database.

Run from the repository root after `python examples/shop/build_shop.py`:
    python docs/make_demo.py
"""
import os
import subprocess
import sys
import textwrap

from PIL import Image, ImageDraw, ImageFont

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SHOP = os.path.join(ROOT, "examples", "shop")
JG = [sys.executable, os.path.join(ROOT, "skills", "joinguard", "scripts", "jg")]
FONT = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf", 15)
BOLD = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSansMono-Bold.ttf", 15)
W, H, PAD, LH, COLS = 1100, 680, 22, 21, 112
BG, FG, DIM = (24, 26, 33), (220, 223, 228), (128, 134, 148)
GREEN, YELLOW, RED, BLUE = (126, 201, 120), (229, 192, 102), (232, 112, 104), (110, 170, 240)


def run(args):
    out = subprocess.run(JG + args, cwd=SHOP, capture_output=True, text=True)
    return out.stdout.rstrip("\n").splitlines()


def color(line):
    if line.startswith("$"):
        return BLUE
    if line.startswith("#"):
        return DIM
    if line.startswith("WARN"):
        return YELLOW
    if line.startswith("ERROR"):
        return RED
    if "passed" in line:
        return GREEN
    return FG


def wrap(lines):
    out = []
    for line in lines:
        if len(line) <= COLS:
            out.append(line)
            continue
        indent = " " * (len(line) - len(line.lstrip()) or 6)
        parts = textwrap.wrap(line, COLS, subsequent_indent=indent)
        out.extend(parts)
    return out


def frame(lines, cursor=False):
    img = Image.new("RGB", (W, H), BG)
    d = ImageDraw.Draw(img)
    for i, c in enumerate([(237, 106, 94), (245, 191, 79), (98, 197, 84)]):
        d.ellipse((PAD + i * 20, 12, PAD + i * 20 + 12, 24), fill=c)
    d.text((W // 2 - 60, 9), "joinguard demo", font=FONT, fill=DIM)
    visible = lines[-((H - 60) // LH):]
    y = 44
    for line in visible:
        col = color(line)
        d.text((PAD, y), line, font=BOLD if line.startswith("$") else FONT, fill=col)
        y += LH
    if cursor:
        last = visible[-1] if visible else ""
        x = PAD + int(d.textlength(last, font=BOLD if last.startswith("$") else FONT)) + 2
        d.rectangle((x, y - LH + 3, x + 8, y - 3), fill=FG)
    return img


def main():
    frames, durations = [], []
    screen = []

    def show(ms, cursor=False):
        frames.append(frame(screen, cursor))
        durations.append(ms)

    def type_cmd(cmd):
        screen.append("$ ")
        for i in range(0, len(cmd), 3):
            screen[-1] = "$ " + cmd[: i + 3]
            show(40, cursor=True)
        show(500, cursor=True)

    def say(lines, ms=120, pause=1500):
        for line in wrap(lines):
            screen.append(line)
            show(ms)
        show(pause)

    say(["# The agent was asked: November revenue and units sold.", "# Its first query:"], 300, 600)
    type_cmd("cat naive.sql")
    say(open(os.path.join(SHOP, "naive.sql")).read().rstrip().splitlines(), 60, 2200)
    type_cmd("jg check --file naive.sql")
    say(run(["check", "--file", "naive.sql"]), 140, 5500)
    screen.clear()
    say(["# The agent rewrites it from the findings, then runs it read-only:"], 300, 600)
    type_cmd("jg run --file fixed.sql")
    say(run(["run", "--file", "fixed.sql"]), 140, 2500)
    say(["", "# The first query returns nothing: no order has status 'Paid'.",
         "# Fix only that typo and it says 343,885.0, 4.2x too high:",
         "# order totals counted once per line item, plus test accounts."], 300, 6000)

    out = os.path.join(ROOT, "docs", "demo.gif")
    frames[0].save(out, save_all=True, append_images=frames[1:], duration=durations,
                   loop=0, optimize=True)
    print(out, len(frames), "frames")


if __name__ == "__main__":
    main()
