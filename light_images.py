#!/usr/bin/env python3
"""
ページに表示する軽い写真(WebP)を作る(2026-12-26)。
docs/images/<slug>.png は元の写真として残し(SNS用の画像もこちら)、画面には docs/images/w/ の軽い方を出す。
元の写真を差し替えたら、次の記事公開のとき(build_site)か `python site_builder.py` で自動で作り直される。
"""

from pathlib import Path

from PIL import Image

IMAGES_DIR = Path(__file__).parent / "docs" / "images"
SIZES = {"card": 720, "hero": 1280}  # 一覧のカード用 / 記事の一番上の写真用(横幅の上限)


def light_image(slug: str, kind: str = "card") -> str:
    """docs/images/ から見た画像の場所を返す。軽い方が作れないときは元の写真を使う"""
    src = IMAGES_DIR / f"{slug}.png"
    dest = IMAGES_DIR / "w" / f"{slug}-{kind}.webp"
    try:
        if not dest.exists() or dest.stat().st_mtime < src.stat().st_mtime:
            dest.parent.mkdir(parents=True, exist_ok=True)
            with Image.open(src) as im:
                im = im.convert("RGB")
                if im.width > SIZES[kind]:
                    im = im.resize((SIZES[kind], round(im.height * SIZES[kind] / im.width)), Image.LANCZOS)
                tmp = dest.with_suffix(".tmp")
                im.save(tmp, "WEBP", quality=80, method=6)
            tmp.replace(dest)
        if dest.stat().st_size < src.stat().st_size:
            return f"w/{dest.name}"
    except Exception as e:
        print(f"  [警告] 軽い写真を作れませんでした({slug}): {type(e).__name__}")
    return f"{slug}.png"


def refresh_all(slugs: list[str]):
    """元の写真が差し替わっていたら、軽い方も作り直す"""
    for slug in slugs:
        for kind in SIZES:
            light_image(slug, kind)
