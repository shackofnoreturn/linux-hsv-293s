"""Generate simple, freely usable bitmap icons for the M Box."""

from pathlib import Path
from PIL import Image, ImageDraw, ImageFont

OUTPUT = Path(__file__).resolve().parent.parent / "icons"
ICONS = {
    "play": ("PLAY", "#238276"), "pause": ("PAUSE", "#7d6430"),
    "next": ("NEXT", "#367386"), "previous": ("PREV", "#5c6e94"),
    "volume-up": ("VOL +", "#346b8a"), "volume-down": ("VOL -", "#346b8a"),
    "mute": ("MUTE", "#924d51"), "microphone": ("MIC", "#7d5d87"),
    "browser": ("WEB", "#297d70"), "camera": ("CAM", "#915f47"),
    "folder": ("FILES", "#8c7039"), "terminal": (" >_", "#556b5e"),
    "clock": ("TIME", "#3f777b"), "calendar": ("DATE", "#536d8f"),
    "meeting": ("MEET", "#805d6d"), "chat": ("CHAT", "#437d61"),
    "lock": ("LOCK", "#736b52"), "record": ("REC", "#9b444c"),
}


def main():
    OUTPUT.mkdir(exist_ok=True)
    try:
        font = ImageFont.truetype("arialbd.ttf", 23)
    except OSError:
        font = ImageFont.load_default()
    for name, (label, color) in ICONS.items():
        image = Image.new("RGB", (112, 112), "#202427")
        draw = ImageDraw.Draw(image)
        draw.rounded_rectangle((7, 7, 104, 104), radius=13, fill=color)
        white = "#ffffff"
        if name == "play":
            draw.polygon([(43, 30), (43, 82), (80, 56)], fill=white)
        elif name == "pause":
            draw.rectangle((38, 31, 48, 81), fill=white)
            draw.rectangle((64, 31, 74, 81), fill=white)
        elif name in {"next", "previous"}:
            direction = 1 if name == "next" else -1
            draw.polygon([(56 - 21 * direction, 32), (56 - 21 * direction, 80), (56 + 13 * direction, 56)], fill=white)
            draw.line((56 + 20 * direction, 32, 56 + 20 * direction, 80), fill=white, width=6)
        elif name in {"volume-up", "volume-down", "mute"}:
            draw.polygon([(27, 47), (39, 47), (56, 34), (56, 78), (39, 65), (27, 65)], fill=white)
            if name == "mute":
                draw.line((67, 45, 85, 67), fill=white, width=5)
                draw.line((85, 45, 67, 67), fill=white, width=5)
            else:
                draw.line((66, 56, 87, 56), fill=white, width=5)
                if name == "volume-up":
                    draw.line((76, 46, 76, 66), fill=white, width=5)
        elif name == "microphone":
            draw.rounded_rectangle((45, 28, 67, 64), radius=10, outline=white, width=5)
            draw.arc((36, 39, 76, 77), 0, 180, fill=white, width=5)
            draw.line((56, 77, 56, 85), fill=white, width=5)
            draw.line((43, 85, 69, 85), fill=white, width=5)
        elif name == "browser":
            draw.ellipse((29, 29, 83, 83), outline=white, width=4)
            draw.ellipse((43, 29, 69, 83), outline=white, width=3)
            draw.line((30, 56, 82, 56), fill=white, width=3)
        elif name == "camera":
            draw.rounded_rectangle((25, 39, 87, 79), radius=6, outline=white, width=5)
            draw.ellipse((46, 46, 67, 68), outline=white, width=4)
            draw.line((35, 38, 42, 30, 61, 30, 68, 38), fill=white, width=5)
        elif name == "folder":
            draw.line((25, 76, 25, 37, 46, 37, 52, 43, 86, 43, 86, 76, 25, 76), fill=white, width=5)
        else:
            draw.text((56, 56), label, font=font, fill=white, anchor="mm")
        image.save(OUTPUT / f"{name}.png")


if __name__ == "__main__":
    main()

