"""Typeset a clearly labelled title card when no original can be saved."""

import io
import os
import re
from functools import lru_cache
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from . import media

DEFAULT = "/assets/news-default.webp"
LABEL = "资讯标题卡"
BUNDLED_FONT = media.ASSETS / "fonts/NotoSansSC-Bold.otf"


@lru_cache(maxsize=1)
def font_path():
    for name in (
        os.environ.get("SUPPLY_NEWS_FONT"),
        str(BUNDLED_FONT),
        "C:/Windows/Fonts/msyhbd.ttc",
        "/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc",
        "/usr/share/fonts/google-noto-cjk/NotoSansCJK-Bold.ttc",
        "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
        "/usr/share/fonts/wqy-zenhei/wqy-zenhei.ttc",
        "/System/Library/Fonts/PingFang.ttc",
    ):
        if name and Path(name).is_file():
            try:
                ImageFont.truetype(name, 32)
            except OSError:
                continue
            return name


def wrap(text, font, width, limit):
    lines = []
    line = ""
    # Keep dates, document numbers and short English names on one line.
    for token in re.findall(r"(?:[A-Za-z0-9]{1,12}|.)[，。！？：、）]?", " ".join(text.split())):
        if font.getlength(line + token) > width:
            if len(lines) == limit - 1:
                while line and font.getlength(line + "…") > width:
                    line = line[:-1]
                lines.append(line + "…")
                return lines
            lines.append(line)
            line = ""
        line += token if line else token.lstrip()
    return [*lines, line]


def render(title, source):
    """Keep text within the shared crop of the feature and thumbnail views."""
    font = font_path()
    if not font:
        raise OSError("news_font_unavailable")
    img = Image.new("RGB", (1200, 675), "#f0f7f6")
    draw = ImageDraw.Draw(img)
    accent = "#007c70"
    for r in range(360, 525, 22):
        draw.ellipse((1300 - r, 720 - r, 1300 + r, 720 + r), outline="#dfeeea", width=2)
    # Both wide headlines and narrow list thumbnails use a centered crop.
    # Keep the text inside their shared visible area.
    draw.rounded_rectangle((468, 110, 732, 174), radius=14, fill=accent)
    draw.text((600, 139), LABEL, font=ImageFont.truetype(font, 36), anchor="mm", fill="white")
    for left, right in [(236, 434), (766, 964)]:
        draw.line((left, 142, right, 142), fill="#c1dbd6", width=3)
    for size in (64, 56, 48, 42, 38):
        headline = ImageFont.truetype(font, size)
        lines = wrap(title, headline, 626, 5)
        if len(lines) * (size + 13) <= 288 and not lines[-1].endswith("…"):
            break
    step = headline.size + 13
    for i, line in enumerate(lines):
        draw.text(
            (600, 336 + (i - (len(lines) - 1) / 2) * step),
            line,
            font=headline,
            anchor="mm",
            fill="#102f3a",
        )
    small = ImageFont.truetype(font, 31)
    draw.line((562, 500, 638, 500), fill=accent, width=5)
    draw.text((600, 540), wrap(source, small, 548, 1)[0], font=small, anchor="mm", fill="#35665f")
    out = io.BytesIO()
    img.save(out, format="WEBP", quality=91, method=3)
    return out.getvalue()


def save(conn, title, source):
    try:
        data = render(title, source)
    except OSError:
        # A shared static resource is never copied into each article's media row.
        return DEFAULT
    return media.save_image(conn, data, "资讯标题卡.webp", "news-card")["url"]
