"""公開済みの商品記事の商品が、楽天でまだ買えるかを少しずつ確かめる(2026-12-20)

- 元の商品ページだけを見る(アフィリエイトのリンクは開かない)。1回 CHECK_PER_RUN 件、前に見た日が古い順
- 売り切れ・ページ消滅と分かった商品は、記事のボタンを「売り切れ」の案内に替える。買えるようになれば自動で戻る
- 結果は stock_state.json。読み込み失敗や、判断できないときは今の表示のまま変えない

使い方: python stock_check.py [件数] [--no-publish]
"""
import json
import re
import sys
import time
import urllib.parse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path

import requests

BASE_DIR = Path(__file__).parent
STATE_FILE = BASE_DIR / "stock_state.json"
CHECK_PER_RUN = 30
MAX_PAGE_SECONDS = 60


def item_page(url: str) -> str:
    """アフィリエイトリンクから元の商品ページのURLを取り出す"""
    page = urllib.parse.parse_qs(urllib.parse.urlparse(url).query).get("pc", [""])[0]
    return page if page.startswith("https://item.rakuten.co.jp/") else ""


def load_state() -> dict:
    try:
        return json.loads(STATE_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def is_sold_out(url: str, state: dict) -> bool:
    return bool(state.get(item_page(url), {}).get("sold_out"))


def check(page: str) -> str:
    """ok / sold_out / gone / blocked / unknown"""
    started = time.time()
    try:
        with requests.get(page, timeout=(10, 20), headers={"User-Agent": "Mozilla/5.0"}, stream=True) as r:
            if r.status_code in (404, 410):
                return "gone"
            if r.status_code in (403, 429, 503):
                return "blocked"
            if r.status_code != 200:
                return "unknown"
            body = b""
            for chunk in r.iter_content(65536):
                body += chunk
                if time.time() - started > MAX_PAGE_SECONDS:
                    return "unknown"
    except requests.RequestException:
        return "unknown"
    found = re.search(rb'"purchaseCondition":"([\w-]+)"', body)
    if found:
        return "sold_out" if found.group(1) == b"sold-out" else "ok"
    # 商品が消えると、同じURLで店の分類ページが出ることがある(商品の在庫欄がどこにも無い)
    if b"</html>" in body.lower() and b"availability" not in body and b"itemprop" not in body:
        return "gone"
    return "unknown"


def run(limit: int = CHECK_PER_RUN, publish: bool = True) -> dict:
    import content_pipeline
    import generate_and_publish
    import site_builder

    log = generate_and_publish.log
    posted = content_pipeline.load_posted()
    state = load_state()
    pages = {}
    for article in posted:
        for section in article.get("sections", []):
            page = item_page((section.get("item") or {}).get("url", ""))
            if page:
                pages.setdefault(page, []).append(article)
    targets = sorted(pages, key=lambda p: state.get(p, {}).get("checked", ""))[:limit]
    stop = []

    def one(page):
        if len(stop) >= 3:  # 断られ始めたら、それ以上は見にいかない
            return page, "skipped"
        result = check(page)
        if result == "blocked":
            stop.append(page)
        time.sleep(1)
        return page, result

    with ThreadPoolExecutor(3) as pool:
        results = dict(pool.map(one, targets))
    off = [p for p, r in results.items() if r in ("sold_out", "gone")]
    counts = {r: list(results.values()).count(r) for r in set(results.values())}
    if len(results) >= 10 and len(off) > len(results) * 0.4:
        log(f"[在庫確認] 売り切れが多すぎるため反映しません(楽天のページの作りが変わった可能性): {counts}")
        return results
    now = datetime.now().strftime("%Y-%m-%d %H:%M")
    changed = {}
    for page, result in results.items():
        if result == "skipped":
            continue
        old = state.get(page, {})
        sold = old.get("sold_out", False) if result in ("unknown", "blocked") else result != "ok"
        if sold != old.get("sold_out", False):
            changed.update({a["slug"]: a for a in pages[page]})
        state[page] = {"checked": now, "result": result, "sold_out": sold}
    STATE_FILE.write_text(json.dumps(state, ensure_ascii=False, indent=1), encoding="utf-8")
    for article in changed.values():
        site_builder.render_article(article, posted)
    log(f"[在庫確認] {len(results)}件を確認 {counts} 表示を変えた記事: {len(changed)}本")
    if changed and publish:
        generate_and_publish.git_publish("商品の売り切れ表示を更新")
    return results


if __name__ == "__main__":
    numbers = [int(a) for a in sys.argv[1:] if a.isdigit()]
    for p, r in run(numbers[0] if numbers else CHECK_PER_RUN, "--no-publish" not in sys.argv).items():
        if r != "ok":
            print(r, p)
