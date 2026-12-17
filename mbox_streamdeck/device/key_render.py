"""Pillow rendering for deck keys and side displays. Image work only: no device or desktop access."""

from __future__ import annotations

from collections.abc import Mapping
from io import BytesIO
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw, ImageFont, ImageOps

from mbox_streamdeck.actions import action_for_key, icon_path

KEY_SIZE = 112
SIDE_SIZE = 80
ICON_SIZE = 64
BACKGROUND = "#16232b"
LABEL_BAND = "#101619"
ACCENT = "#a8d8d1"
FONT_SIZES = ("Small", "Medium", "Big")
_LABEL_SIZES = {"Small": 12, "Medium": 17, "Big": 22}
_SIDE_SIZES = {"Small": 16, "Medium": 24, "Big": 32}
_PANEL_VALUE_SIZES = {"Small": 23, "Medium": 32, "Big": 42}
_PANEL_CAPTION_SIZES = {"Small": 13, "Medium": 17, "Big": 21}


def fitted_font(draw: ImageDraw.ImageDraw, text: str, size: int, width: int, height: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    font: ImageFont.FreeTypeFont | ImageFont.ImageFont | None = None
    for candidate in range(size, 7, -1):
        try:
            font = ImageFont.truetype("DejaVuSans-Bold.ttf", candidate)
        except OSError:
            try:
                font = ImageFont.load_default(size=candidate)
            except TypeError:
                return ImageFont.load_default()
        bounds = draw.textbbox((0, 0), text, font=font)
        if bounds[2] - bounds[0] <= width and bounds[3] - bounds[1] <= height:
            return font
    return font if font is not None else ImageFont.load_default()


def render_key(
    source: str | Path | None,
    label: str = "",
    font_size: str = "Medium",
    *,
    color: str | None = None,
    icon: str | Path | None = None,
) -> Image.Image:
    """Upright key image: a fitted picture, or a solid color with an optional icon and label band."""
    text = " ".join(label.split())
    if source is not None:
        with Image.open(source) as picture:
            image = ImageOps.fit(picture.convert("RGB"), (KEY_SIZE, KEY_SIZE), method=Image.Resampling.LANCZOS)
    else:
        image = Image.new("RGB", (KEY_SIZE, KEY_SIZE), color or BACKGROUND)
        if icon is not None:
            _paste_icon(image, icon, 40 if text else 56)
    if text:
        draw = ImageDraw.Draw(image)
        font = fitted_font(draw, text, _LABEL_SIZES[font_size], KEY_SIZE - 8, 24)
        while text and draw.textbbox((0, 0), text, font=font)[2] > KEY_SIZE - 8:
            text = text[:-1]
        draw.rectangle((0, 84, KEY_SIZE, KEY_SIZE), fill=LABEL_BAND)
        draw.text((56, 98), text, font=font, fill="white", anchor="mm")
    return image


def render_panel(caption: str, value: str, footer: str = "", font_size: str = "Medium", *, background: str = BACKGROUND) -> Image.Image:
    """Upright text key: a caption, one large value and an optional footer line."""
    image = Image.new("RGB", (KEY_SIZE, KEY_SIZE), background)
    draw = ImageDraw.Draw(image)
    caption_font = fitted_font(draw, caption, _PANEL_CAPTION_SIZES[font_size], 106, 22)
    value_font = fitted_font(draw, value.upper(), _PANEL_VALUE_SIZES[font_size], 106, 46)
    draw.text((56, 24), caption, font=caption_font, fill=ACCENT, anchor="mm")
    draw.text((56, 60), value.upper(), font=value_font, fill="white", anchor="mm")
    if footer:
        footer_font = fitted_font(draw, footer, _PANEL_CAPTION_SIZES[font_size] - 2, 106, 18)
        draw.text((56, 94), footer, font=footer_font, fill=ACCENT, anchor="mm")
    return image


def render_side(value: str, font_size: str = "Medium") -> Image.Image:
    """Upright side-display image with one centred value."""
    image = Image.new("RGB", (SIDE_SIZE, SIDE_SIZE), BACKGROUND)
    draw = ImageDraw.Draw(image)
    font = fitted_font(draw, value, _SIDE_SIZES[font_size], 74, 64)
    draw.text((40, 40), value, font=font, fill="white", anchor="mm")
    return image


def render_entry(entry: Mapping[str, Any], font_size: str = "Medium", frame: Any = None) -> Image.Image:
    """What one key shows: a runtime frame when there is one, otherwise its picture, icon and label."""
    if frame is not None:
        return render_panel(frame.caption, frame.value, frame.footer, font_size, background=frame.color or BACKGROUND)
    spec = action_for_key(entry)
    icon = icon_path(spec.icon) if spec else None
    label = str(entry.get("label") or "")
    try:
        return render_key(entry.get("image") or None, label, font_size, icon=icon)
    except OSError:
        return render_key(None, label, font_size, icon=icon)


def _paste_icon(image: Image.Image, icon: str | Path, center_y: int) -> None:
    try:
        with Image.open(icon) as picture:
            glyph = picture.convert("RGBA")
    except OSError:
        return
    glyph.thumbnail((ICON_SIZE, ICON_SIZE), Image.Resampling.LANCZOS)
    image.paste(glyph, ((KEY_SIZE - glyph.width) // 2, center_y - glyph.height // 2), glyph)


def to_device_jpeg(image: Image.Image) -> bytes:
    """Rotate an upright image into the panel's orientation and encode it as JPEG."""
    output = BytesIO()
    image.transpose(Image.Transpose.ROTATE_90).save(output, format="JPEG", quality=90, optimize=True)
    encoded = output.getvalue()
    if not encoded:
        raise ValueError("Image conversion produced an empty JPEG")
    return encoded


def encode_key_image(image_path: str | Path | None, label: str = "", font_size: str = "Medium") -> bytes:
    return to_device_jpeg(render_key(image_path, label, font_size))
