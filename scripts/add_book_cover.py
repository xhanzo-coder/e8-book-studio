# -*- coding: utf-8 -*-
"""
真实出版社高清书封入库工具（一次抓取，永久沉淀至 assets/book_covers/ 素材库）
用法：
  python scripts/add_book_cover.py --title "活着" [--author "余华"] [--slug "to-live"]
如果该书已在 config/book_covers.json 中且文件存在，直接返回已有路径，绝不重复下载。
"""
import argparse
import hashlib
import io
import json
import re
import sys
import urllib.parse
import urllib.request
from pathlib import Path

from PIL import Image

SKILL_DIR = Path(__file__).resolve().parents[1]
COVERS_DIR = SKILL_DIR / "assets" / "book_covers"
COVERS_JSON = SKILL_DIR / "config" / "book_covers.json"

if hasattr(sys.stdout, "reconfigure"):
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass


def load_index() -> dict:
    if COVERS_JSON.is_file():
        return json.loads(COVERS_JSON.read_text(encoding="utf-8"))
    return {"covers": {}}


def save_index(data: dict):
    COVERS_JSON.parent.mkdir(parents=True, exist_ok=True)
    COVERS_JSON.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def normalize_title(t: str) -> str:
    return re.sub(r"[《》\s·・:：（）()]", "", t).strip().lower()


def find_existing(index: dict, title: str):
    nt = normalize_title(title)
    for slug, info in index.get("covers", {}).items():
        aliases = [info.get("title", "")] + info.get("aliases", [])
        if any(normalize_title(a) == nt for a in aliases if a):
            fp = SKILL_DIR / info["file"]
            if fp.is_file():
                return slug, info
    return None, None


def upgrade_weread_cover_urls(cover_url: str):
    # WeRead CDN supports t9_ / t8_ / t7_ high-res variants in place of s_
    urls = []
    if "/s_" in cover_url:
        for prefix in ("/t9_", "/t8_", "/t7_", "/t6_", "/s_"):
            urls.append(cover_url.replace("/s_", prefix, 1))
    else:
        urls.append(cover_url)
    return urls


def fetch_from_weread(title: str, author_hint: str = ""):
    q = f"{title} {author_hint}".strip()
    url = "https://weread.qq.com/web/search/global?keyword=" + urllib.parse.quote(q)
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"})
    raw = json.loads(urllib.request.urlopen(req, timeout=15).read().decode("utf-8"))
    books = raw.get("books", [])
    if not books:
        raise RuntimeError(f"未在微信读书公开书库搜到《{title}》")

    nt = normalize_title(title)
    # Score candidates: exact title match + author match + high readingCount
    scored = []
    for item in books:
        bi = item.get("bookInfo", {})
        btitle = bi.get("title", "")
        bauthor = bi.get("author", "")
        cover = bi.get("cover", "")
        if not cover:
            continue
        score = 0
        if normalize_title(btitle) == nt:
            score += 100
        elif nt in normalize_title(btitle):
            score += 40
        if author_hint and author_hint in bauthor:
            score += 50
        # Prefer classic/literary publishers
        pub = bi.get("publisher", "")
        if any(p in pub for p in ("人民文学", "上海译文", "译林", "南海", "作家", "北京十月", "广西师范", "企鹅", "三联", "中信")):
            score += 25
        score += min(30, int(item.get("readingCount", 0)) // 5000)
        scored.append((score, bi))

    scored.sort(key=lambda x: x[0], reverse=True)
    for _, bi in scored[:4]:
        for u in upgrade_weread_cover_urls(bi["cover"]):
            try:
                r = urllib.request.Request(u, headers={"User-Agent": "Mozilla/5.0"})
                img_bytes = urllib.request.urlopen(r, timeout=12).read()
                im = Image.open(io.BytesIO(img_bytes)).convert("RGB")
                if im.width >= 300 and im.height >= 400:
                    return im, bi
            except Exception:
                continue
    raise RuntimeError(f"找到《{title}》条目但未能下载到清晰封面")


def ensure_cover(title: str, author: str = "", slug: str = "", force: bool = False):
    index = load_index()
    if not force:
        ex_slug, ex_info = find_existing(index, title)
        if ex_slug:
            print(f"[HIT] 书封已在本地素材库中（免重复抓取）: {ex_slug} -> {ex_info['file']}")
            return ex_slug, ex_info

    COVERS_DIR.mkdir(parents=True, exist_ok=True)
    im, bi = fetch_from_weread(title, author)
    if not slug:
        h = hashlib.md5(title.encode("utf-8")).hexdigest()[:8]
        slug = f"book-{h}"
    rel_file = f"assets/book_covers/{slug}.jpg"
    out_path = SKILL_DIR / rel_file
    im.save(out_path, quality=94, subsampling=0)

    entry = {
        "title": title,
        "author": bi.get("author", author),
        "publisher": bi.get("publisher", ""),
        "file": rel_file,
        "width": im.width,
        "height": im.height,
        "source": "publisher_cover",
    }
    index.setdefault("covers", {})[slug] = entry
    save_index(index)
    print(f"[ADDED] 已抓取并沉淀至书封库: 《{title}》 ({im.width}x{im.height}) -> {rel_file}")
    return slug, entry


def main():
    ap = argparse.ArgumentParser(description="查询或抓取真实高清书封并沉淀至本地书封素材库")
    ap.add_argument("--title", required=True, help="书名，如 活着")
    ap.add_argument("--author", default="", help="作者名（可选，辅助精准匹配版本）")
    ap.add_argument("--slug", default="", help="自定义文件英文短名（可选）")
    ap.add_argument("--force", action="store_true", help="强制重新抓取覆盖")
    args = ap.parse_args()
    ensure_cover(args.title, args.author, args.slug, args.force)


if __name__ == "__main__":
    main()
