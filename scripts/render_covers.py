# -*- coding: utf-8 -*-
"""
e8-book-studio 通用无水印竖版（3:4, 1080x1440）与横版（4:3, 1440x1080）封面生成器
用法：
  python scripts/render_covers.py --project <project_dir>/project.json
"""
import argparse
import json
import os
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageEnhance, ImageFilter, ImageFont

SKILL_DIR = Path(__file__).resolve().parents[1]

CN_FONTS = [
    r"C:\Windows\Fonts\NotoSerifSC-VF.ttf",
    r"C:\Windows\Fonts\STSONG.TTF",
    r"C:\Windows\Fonts\simsun.ttc",
    r"C:\Windows\Fonts\msyh.ttc",
    "/System/Library/Fonts/Songti.ttc",
    "/System/Library/Fonts/Supplemental/Songti.ttc",
    "/System/Library/Fonts/PingFang.ttc",
    "/usr/share/fonts/opentype/noto/NotoSerifCJK-Bold.ttc",
    "/usr/share/fonts/opentype/noto/NotoSerifCJK-SemiBold.ttc",
    "/usr/share/fonts/truetype/noto/NotoSerifCJK-Regular.ttc",
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
    "/usr/share/fonts/truetype/wqy/wqy-microhei.ttc",
]
EN_FONTS = [
    r"C:\Windows\Fonts\georgia.ttf",
    r"C:\Windows\Fonts\times.ttf",
    "/System/Library/Fonts/Supplemental/Georgia.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSerif.ttf",
]


def load_cn(size: int, weight: int = 700):
    custom = sorted(
        str(x) for ext in ("*.ttf", "*.otf", "*.ttc")
        for x in (SKILL_DIR / "assets" / "fonts").glob(ext)
    ) if (SKILL_DIR / "assets" / "fonts").is_dir() else []
    for p in custom + CN_FONTS:
        if os.path.exists(p):
            f = ImageFont.truetype(p, size)
            try:
                f.set_variation_by_axes([weight])
            except Exception:
                pass
            return f
    return ImageFont.load_default()


def load_en(size: int):
    for p in EN_FONTS:
        if os.path.exists(p):
            return ImageFont.truetype(p, size)
    return ImageFont.load_default()


def fit_anchor(img: Image.Image, tw: int, th: int, anchor_y: float = 0.5) -> Image.Image:
    iw, ih = img.size
    s = max(tw / iw, th / ih)
    nw, nh = int(round(iw * s)), int(round(ih * s))
    im = img.resize((nw, nh), Image.Resampling.LANCZOS)
    x0 = (nw - tw) // 2
    y0 = max(0, min(nh - th, int(round((nh - th) * anchor_y))))
    return im.crop((x0, y0, x0 + tw, y0 + th))


def grade(im: Image.Image) -> Image.Image:
    im = ImageEnhance.Color(ImageEnhance.Contrast(im).enhance(1.06)).enhance(1.05)
    w, h = im.size
    arr = np.zeros((h, w, 4), dtype=np.uint8)
    y = np.linspace(0.0, 1.0, h)[:, None]
    alpha = np.clip(
        np.clip((0.38 - y) / 0.38, 0, 1) ** 1.5 * 115 +
        np.clip((y - 0.78) / 0.22, 0, 1) ** 1.6 * 105,
        0, 160
    ).astype(np.uint8)
    arr[:, :, 3] = np.broadcast_to(alpha, (h, w))
    rgba = im.convert("RGBA")
    rgba.alpha_composite(Image.fromarray(arr))
    return rgba


def draw_spaced(layer: Image.Image, text: str, font, cx: int, cy: int, fill,
                spacing: int = 0, shadow_alpha: int = 210, blur: int = 8):
    widths = [font.getlength(c) for c in text]
    tw = sum(widths) + spacing * max(0, len(text) - 1)
    bbox = font.getbbox(text)
    th = bbox[3] - bbox[1]
    cur_x = cx - tw / 2
    y = int(round(cy - th / 2 - bbox[1]))

    sh = Image.new("RGBA", layer.size, (0, 0, 0, 0))
    sd = ImageDraw.Draw(sh)
    tx = cur_x
    for ch, cw in zip(text, widths):
        sd.text((tx, y + 3), ch, font=font, fill=(0, 0, 0, shadow_alpha))
        tx += cw + spacing
    layer.alpha_composite(sh.filter(ImageFilter.GaussianBlur(radius=blur)))

    d = ImageDraw.Draw(layer)
    tx = cur_x
    for ch, cw in zip(text, widths):
        d.text((tx, y), ch, font=font, fill=fill)
        tx += cw + spacing


def make_cover(src: Image.Image, w: int, h: int, title: str, en_sub: str, author: str,
               anchor_y: float, ty_ratio: float, out_path: Path):
    rgba = grade(fit_anchor(src, w, h, anchor_y))
    cx, ty = w // 2, int(round(h * ty_ratio))
    ts = (110 if len(title) <= 4 else 94) if w <= h else (106 if len(title) <= 4 else 94)
    sp = 24 if len(title) <= 4 else 14

    draw_spaced(rgba, title, load_cn(ts, 700), cx, ty, (250, 247, 240, 255), sp, 215, 10)
    if en_sub:
        draw_spaced(rgba, f"—  {en_sub.upper()}  —", load_en(23), cx, ty + int(ts * 0.86), (238, 206, 134, 240), 3, 200, 6)
    draw_spaced(rgba, author, load_cn(25, 400), cx, ty + int(ts * 1.30), (218, 214, 206, 225), 4, 185, 5)
    rgba.convert("RGB").save(out_path, quality=95, subsampling=0)
    print(f"[OK] Cover saved: {out_path} ({w}x{h})")


def main():
    ap = argparse.ArgumentParser(description="e8-book-studio 竖/横无水印封面生成器")
    ap.add_argument("--project", type=Path, required=True, help="project.json 路径")
    args = ap.parse_args()
    pjson = args.project.resolve()
    proj_dir = pjson.parent
    cfg = json.loads(pjson.read_text(encoding="utf-8"))

    backdrop_rel = cfg.get("cover_backdrop", cfg["assets"]["shot5_scene4"])
    src_path = Path(backdrop_rel)
    if not src_path.is_absolute():
        src_path = (proj_dir / src_path).resolve()

    pub_dir = proj_dir / "发布"
    pub_dir.mkdir(parents=True, exist_ok=True)
    if src_path.suffix.lower() in {".mp4", ".mov", ".m4v", ".webm", ".mkv"}:  # 视频底图：取中间帧
        import subprocess
        frame = proj_dir / "制作" / "_cover_backdrop.jpg"
        frame.parent.mkdir(parents=True, exist_ok=True)
        subprocess.run(["ffmpeg", "-y", "-v", "error", "-ss", "1.0", "-i", str(src_path),
                        "-frames:v", "1", "-q:v", "2", str(frame)], check=True)
        src_path = frame
    src = Image.open(src_path).convert("RGB")

    title = cfg["book_title"]
    en_sub = cfg.get("book_title_en", "")
    author = cfg.get("cover_author_line", cfg["author_line"].replace("/", "·"))

    make_cover(src, 1080, 1440, title, en_sub, author, 0.50, 0.20, pub_dir / f"{title}-竖封3比4.jpg")
    make_cover(src, 1440, 1080, title, en_sub, author, 0.54, 0.19, pub_dir / f"{title}-横封4比3.jpg")


if __name__ == "__main__":
    main()
