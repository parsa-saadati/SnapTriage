"""Render the eight synthetic mobile screenshots. Supply a Persian-capable TTF."""
import argparse
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont, features

OUT = Path(__file__).resolve().parents[1] / "fixtures" / "images"
INK = "#203337"
MUTED = "#486264"
TEAL = "#116966"


def render(case, font_file):
    canvas = Image.new("RGB", (420, 620), "#edf3f2")
    draw = ImageDraw.Draw(canvas)

    def box(coords, fill, radius=14, outline=None):
        draw.rounded_rectangle(coords, radius=radius, fill=fill, outline=outline)

    def label(y, value, size=20, x=363, color=INK):
        font = ImageFont.truetype(font_file, size)
        draw.text((x, y), value, font=font, fill=color, anchor="rm", direction="rtl")

    box((0, 0, 419, 75), TEAL, 0)
    label(43, "هواشناسی" if case == "10" else "حساب من", 25, 388, "white")
    box((20, 104, 400, 560), "white")
    if case == "10":
        label(155, "آب‌وهوای امروز", 28)
        draw.ellipse((57, 219, 127, 289), fill="#f5c14a")
        label(251, "تهران   ۲۲°", 33)
        label(328, "آفتابی تا عصر", 22)
        label(400, "فردا    ۲۴°", 21, color=MUTED)
    elif case == "03":
        label(150, "تأیید سفارش", 28)
        label(237, "اشتراک ماهانه")
        label(295, "مبلغ    ۲۴۰٬۰۰۰ ریال")
        box((48, 447, 370, 512), TEAL)
        label(480, "پرداخت", 22, 345, "white")
        box((32, 378, 344, 535), "#f5f4e8", 12, "#c9cbb7")
        label(414, "رضایت استفاده از کوکی‌ها", 20, 321)
        label(455, "برای ادامه تنظیمات را تأیید کنید.", 16, 321)
        box((66, 476, 164, 519), "#344c47")
        label(499, "پذیرش", 16, 146, "white")
    elif case in ("13", "20"):
        label(158, "اشتراک من", 28)
        label(237, "طرح ماهانه")
        if case == "13":
            label(304, "شناسه     sub-37")
            label(363, "تمدید بعدی    ۱۴۰۵/۰۳/۲۱")
        else:
            label(312, "جزئیات حساب")
            label(390, "مشاهدهٔ اشتراک")
    elif case == "16":
        label(157, "صورتحساب‌های من", 28)
        label(239, "دورهٔ صورتحساب")
        label(293, "April", 26)
        box((49, 417, 371, 480), TEAL)
        label(449, "دریافت فایل", 21, 269, "white")
        label(524, "دانلود فایل انجام شد", 18, color=MUTED)
    else:
        label(165, "رسید پرداخت", 29)
        if case == "04":
            draw.ellipse((296, 145, 337, 184), outline="#178b69", width=4)
            draw.line([(303, 165), (313, 176), (331, 154)], fill="#178b69", width=4)
        label(236, "پرداخت موفق", color=TEAL)
        label(310, "مبلغ پرداختی")
        label(361, "۱۲۵۰۰۰۰ ریال" if case == "08" else "۱٬۲۵۰٬۰۰۰ ریال", 26)
        box((49, 440, 371, 509), TEAL)
        label(474, "ادامه", 23, 235, "white")
    if case in ("06", "20"):
        canvas = canvas.resize((70, 104)).resize(canvas.size, Image.Resampling.BILINEAR)
        canvas = canvas.filter(ImageFilter.GaussianBlur(7))
    canvas.save(OUT / f"{case}.png")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--font", required=True)
    args = parser.parse_args()
    if not features.check("raqm"):
        parser.error("Persian text rendering requires Pillow with libraqm.")
    OUT.mkdir(exist_ok=True)
    for case_id in ("03", "04", "06", "08", "10", "13", "16", "20"):
        render(case_id, args.font)
