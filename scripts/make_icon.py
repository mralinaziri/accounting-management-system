"""ساخت آیکون برنامه (assets/hesabdar.ico) بدون وابستگی خارجی."""

from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "assets" / "hesabdar.ico"
SIZE = 512


def _font(size: int) -> ImageFont.FreeTypeFont:
    for name in ("tahomabd.ttf", "tahoma.ttf", "segoeuib.ttf"):
        path = Path("C:/Windows/Fonts") / name
        if path.exists():
            return ImageFont.truetype(str(path), size)
    return ImageFont.load_default()


def main() -> None:
    OUT.parent.mkdir(parents=True, exist_ok=True)
    image = Image.new("RGBA", (SIZE, SIZE), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    draw.rounded_rectangle((10, 10, SIZE - 10, SIZE - 10), radius=118, fill=(14, 90, 85, 255))
    draw.rounded_rectangle(
        (10, SIZE - 168, SIZE - 10, SIZE - 10), radius=118, fill=(18, 59, 58, 255)
    )
    draw.rounded_rectangle((54, 54, SIZE - 54, SIZE - 54), radius=92, outline=(214, 155, 97, 255), width=12)

    font = _font(300)
    letter = "ح"
    box = draw.textbbox((0, 0), letter, font=font, anchor="mm")
    draw.text(
        (SIZE / 2 - (box[0] + box[2]) / 2 + SIZE / 2, SIZE / 2 - 12),
        letter,
        font=font,
        fill=(246, 242, 233, 255),
        anchor="mm",
    )
    draw.ellipse((SIZE - 150, 118, SIZE - 92, 176), fill=(198, 107, 50, 255))

    image.save(
        OUT,
        format="ICO",
        sizes=[(256, 256), (128, 128), (64, 64), (48, 48), (32, 32), (16, 16)],
    )
    print("icon written:", OUT.name)


if __name__ == "__main__":
    main()
