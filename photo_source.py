#!/usr/bin/env python3
"""
記事のヒーロー画像として使う実写真をPexels API(無料)から取得する。
youtube_jidoで発行済みのPEXELS_API_KEYを共有利用する。

取得できない場合(キー未設定・該当写真なし・通信エラー)はNoneを返し、
呼び出し側(content_pipeline.py)がPillow生成のサムネイルにフォールバックする。
"""

import json
import os
import random
import re
from pathlib import Path

import requests
from dotenv import load_dotenv

load_dotenv()

PEXELS_API_KEY = os.environ.get("PEXELS_API_KEY")
PEXELS_SEARCH_URL = "https://api.pexels.com/v1/search"
USED_PHOTOS_FILE = Path(__file__).parent / "used_photos.json"


def _load_used_ids() -> set:
    if not USED_PHOTOS_FILE.exists():
        return set()
    try:
        return set(json.loads(USED_PHOTOS_FILE.read_text(encoding="utf-8")))
    except Exception:
        return set()


def _save_used_id(photo_id) -> None:
    used = _load_used_ids()
    used.add(photo_id)
    USED_PHOTOS_FILE.write_text(json.dumps(sorted(used, key=str), ensure_ascii=False, indent=2), encoding="utf-8")


# 季節・場所・雰囲気だけの語。これだけの一致では主役が合っているか分からない
# (2026-12-23、こたつの記事に「winter」だけ一致した焚き火の写真が付いた)
GENERIC_WORDS = {
    "winter", "summer", "spring", "autumn", "home", "house", "room", "indoor", "cozy", "warm",
    "modern", "table", "japanese", "japan", "close", "white", "black", "person", "people", "hand", "hands",
    # 色と水だけの一致も数えない(2026-12-26、デニムの記事に「water」だけ一致したこぶしの写真が付いた)
    "water", "blue", "red", "green", "yellow", "gray", "grey", "brown", "color", "colour",
}


# 文字の書かれたカードや看板が主役の写真(2027-01-02、セーターの記事に「It's sweater weather」のカードの写真が付いた)
TEXT_PHOTO = re.compile(r"\b(reading|saying|quote|lettering|inscription|typography|message|slogan)\b", re.I)


def _match_count(query: str, alt) -> int:
    """検索語(英語)のうち何語が、写真の説明文に単語として出てくるか"""
    words = set(re.findall(r"[a-z]{3,}", str(query).lower()))
    words = (words - GENERIC_WORDS) or words
    alt_words = set(re.findall(r"[a-z]{3,}", str(alt or "").lower()))
    return sum(any(w == a or w + "s" == a or a + "s" == w for a in alt_words) for w in words)


def fetch_photo(query: str, dest_path: Path) -> bool:
    """queryに合う写真を候補から探し、他の記事でまだ使っていない1枚をdest_pathに保存する。
    同じジャンルのphoto_queryが固定のため、常に上位1件だけを取ると記事間で写真が重複する。
    そのため候補を複数取得し、used_photos.jsonで使用済みIDを避けてランダムに選ぶ。
    成功したらTrue。"""
    if not PEXELS_API_KEY:
        return False
    try:
        resp = requests.get(
            PEXELS_SEARCH_URL,
            headers={"Authorization": PEXELS_API_KEY},
            params={"query": query, "per_page": 30, "orientation": "landscape"},
            timeout=15,
        )
        resp.raise_for_status()
        photos = resp.json().get("photos", [])
        if not photos:
            return False

        used = _load_used_ids()
        candidates = [p for p in photos if p["id"] not in used] or photos
        candidates = [p for p in candidates if not TEXT_PHOTO.search(p.get("alt") or "")] or candidates
        # 検索語が写真の説明文に1語も出てこない写真は別の物のことがある(2026-12-20、
        # 洗濯機の記事に食器洗い機の写真が付いた)。1語でも合う写真があれば、合わない物は外す
        # 1枚も合わなければ無関係な写真は使わず、ジャンルの写真か題名入りの画像に切り替える(2026-12-23)
        # 合う語がいちばん多い写真だけを残す(2027-01-01、お餅の記事に「mochi」だけ一致した大福、
        # 保存容器の検索に「containers」だけ一致した港のコンテナが候補に入っていた)
        best = max(_match_count(query, p.get("alt")) for p in candidates)
        if best == 0:
            return False
        candidates = [p for p in candidates if _match_count(query, p.get("alt")) == best]
        # 後ろの候補ほど内容から外れるので、まだ使っていない上位6枚から選ぶ(2026-11-24)
        chosen = random.choice(candidates[:6])

        image_url = chosen["src"]["large"]
        img_resp = requests.get(image_url, timeout=20)
        img_resp.raise_for_status()
        dest_path.parent.mkdir(parents=True, exist_ok=True)
        dest_path.write_bytes(img_resp.content)
        _save_used_id(chosen["id"])
        return True
    except Exception:
        return False
