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
    "shuffle": ("SHUF", "#74469b"), "palette": ("COLOR", "#9b469b"),
    "keyboard": ("KEYS", "#586e49"), "timer": ("TIMER", "#465b9b"),
    "stopwatch": ("WATCH", "#5b7133"), "globe": ("WORLD", "#373a6c"),
    "dice": ("DICE", "#9b4674"), "coin": ("COIN", "#67433c"),
    "star": ("STAR", "#46469b"), "bookmark": ("MARK", "#6c3757"),
    "quote": ("QUOTE", "#643371"), "network": ("NET", "#415862"),
    "sound": ("SOUND", "#33713c"), "check": ("CHECK", "#3f8d3f"),
    "grid": ("GRID", "#4b465d"),
}


def main():
    OUTPUT.mkdir(exist_ok=True)
    try:
        font = ImageFont.truetype("arialbd.ttf", 23)
        big_font = ImageFont.truetype("arialbd.ttf", 40)
    except OSError:
        font = big_font = ImageFont.load_default()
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
        elif name == "shuffle":
            draw.line((29, 77, 72, 43), fill=white, width=5)
            draw.line((29, 35, 72, 69), fill=white, width=5)
            draw.polygon([(82, 35), (77, 50), (66, 36)], fill=white)
            draw.polygon([(82, 77), (66, 76), (77, 62)], fill=white)
        elif name == "palette":
            draw.ellipse((27, 30, 85, 84), fill=white)
            draw.ellipse((34, 64, 46, 76), fill=color)
            for x, y in ((44, 42), (57, 36), (70, 44), (72, 60)):
                draw.ellipse((x - 5, y - 5, x + 5, y + 5), fill=color)
        elif name == "keyboard":
            draw.rounded_rectangle((25, 37, 87, 75), radius=6, outline=white, width=4)
            for y in (45, 54):
                for x in (33, 43, 53, 63, 73):
                    draw.rectangle((x, y, x + 6, y + 5), fill=white)
            draw.rectangle((39, 63, 73, 68), fill=white)
        elif name == "timer":
            draw.rectangle((36, 27, 76, 33), fill=white)
            draw.rectangle((36, 79, 76, 85), fill=white)
            draw.polygon([(42, 33), (70, 33), (56, 54)], fill=white)
            draw.polygon([(56, 58), (70, 79), (42, 79)], fill=white)
        elif name == "stopwatch":
            draw.ellipse((30, 35, 82, 87), outline=white, width=5)
            draw.rectangle((50, 25, 62, 38), fill=white)
            draw.line((71, 40, 77, 34), fill=white, width=5)
            draw.line((56, 61, 68, 54), fill=white, width=5)
            draw.ellipse((52, 57, 60, 65), fill=white)
        elif name == "globe":
            draw.ellipse((29, 29, 83, 83), fill=white)
            draw.polygon([(36, 40), (46, 35), (52, 41), (48, 48), (52, 55), (46, 62), (40, 55), (37, 47)], fill=color)
            draw.polygon([(60, 50), (72, 45), (78, 54), (72, 64), (66, 72), (62, 62)], fill=color)
        elif name == "dice":
            draw.rounded_rectangle((29, 29, 83, 83), radius=10, fill=white)
            for x, y in ((42, 42), (70, 42), (56, 56), (42, 70), (70, 70)):
                draw.ellipse((x - 5, y - 5, x + 5, y + 5), fill=color)
        elif name == "coin":
            draw.ellipse((28, 28, 84, 84), outline=white, width=5)
            draw.text((57, 58), "$", font=big_font, fill=white, anchor="mm")
        elif name == "star":
            draw.polygon([(56, 28), (63, 48), (84, 49), (67, 62), (74, 82),
                          (56, 70), (38, 82), (45, 62), (28, 49), (49, 48)], fill=white)
        elif name == "bookmark":
            draw.polygon([(38, 26), (74, 26), (74, 86), (56, 71), (38, 86)], fill=white)
        elif name == "quote":
            for x in (42, 70):
                draw.ellipse((x - 9, 39, x + 9, 57), fill=white)
                draw.polygon([(x - 8, 50), (x + 2, 50), (x - 6, 70)], fill=white)
        elif name == "network":
            draw.line((56, 58, 56, 30), fill=white, width=4)
            draw.line((56, 58, 30, 80), fill=white, width=4)
            draw.line((56, 58, 82, 80), fill=white, width=4)
            draw.ellipse((49, 51, 63, 65), fill=white)
            for x, y in ((56, 30), (30, 80), (82, 80)):
                draw.ellipse((x - 8, y - 8, x + 8, y + 8), fill=white)
        elif name == "sound":
            draw.ellipse((29, 65, 47, 83), fill=white)
            draw.ellipse((61, 57, 79, 75), fill=white)
            draw.line((45, 74, 45, 32), fill=white, width=5)
            draw.line((77, 66, 77, 24), fill=white, width=5)
            draw.polygon([(45, 32), (77, 24), (77, 34), (45, 42)], fill=white)
        elif name == "check":
            draw.line((30, 58, 48, 76, 82, 38), fill=white, width=9, joint="curve")
        elif name == "grid":
            for x in (30, 49, 68):
                for y in (30, 49, 68):
                    draw.rounded_rectangle((x, y, x + 13, y + 13), radius=3, fill=white)
        else:
            draw.text((56, 56), label, font=font, fill=white, anchor="mm")
        image.save(OUTPUT / f"{name}.png")


if __name__ == "__main__":
    main()

