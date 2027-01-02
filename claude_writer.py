#!/usr/bin/env python3
"""
記事生成用のClaude Code CLI(ヘッドレス実行)呼び出しユーティリティ。

Gemini API(無料枠)ではなく、ユーザーのClaudeサブスクリプションを使う。
`claude setup-token` で発行した長期OAuthトークン(CLAUDE_CODE_OAUTH_TOKEN)で認証する
(2026-09-10、Geminiの無料枠が不安定なため「サブスクで課金しているこのClaude自身を使う」
方針にユーザーの指示で切り替えた)。

Gemini版(ai_writer.py)と違い、WebSearchツールを許可しているため実際にWeb検索してから
執筆できる。ユーザーから「ちゃんとリサーチしてから書く」ことを繰り返し求められているため、
情報系記事は必ずWebSearchを使わせる設計にしている。
"""

import json
import os
import re
import subprocess
from datetime import date
from pathlib import Path
from typing import Optional

from dotenv import load_dotenv

load_dotenv()

BASE_DIR = Path(__file__).parent
CLAUDE_CLI_PATH = os.environ.get(
    "CLAUDE_CLI_PATH",
    r"C:\Users\naoya\tools\node\node-v24.21.0-win-x64\node_modules\@anthropic-ai\claude-code\bin\claude.exe",
)
CLAUDE_MODEL = os.environ.get("CLAUDE_WRITER_MODEL", "sonnet")
TIMEOUT_SECONDS = 300

ARTICLE_TONE_GUIDE = """\
文体・構成のルール:
- 丁寧で読みやすい「です・ます」調。断定しすぎず、根拠を示しながら説明する。
- 命令形(〜しろ、〜せよ)や乱暴なスラングは使わない。
- タイトルは検索されそうな具体的なキーワードを含み、30字程度にする。
- 見出し(H2)を3〜5個に分け、それぞれ200〜400字程度で説明する。
- 誇張・断定的な効能表現(「必ず」「絶対」など)は避ける。
- 【参考情報】に書かれている事実だけを根拠にし、書かれていない効果・スペック・
  数値は絶対に作り出さない。検索で調べた内容以外の事実(具体的な統計値等)を
  でっち上げない。
- 電気代・節約額などの計算は、前提(消費電力・単価・時間)を書き、1時間・1日・1か月の金額が
  掛け算で合うか必ず確かめる。条件の違う出典の金額を1つの計算のように並べない。
  本体に表示された最大の消費電力(W)と、温度調節しながら使ったときの消費電力量(Wh)を混ぜて計算しない。
- 洗剤の分類を取り違えない。塩素系=カビ取り剤・漂白剤、酸性=クエン酸・お酢・酸性のトイレ用洗剤、アルカリ性=重曹・セスキ。カビ取り剤を「酸性」の例に挙げない
- 洗濯表示は消費者庁の説明のとおりに書く。おけに手の絵=手洗いができる(洗濯機の印ではない)、おけの下の線1本=洗濯機で弱く・2本=非常に弱く、
  おけの中の数字=液温の上限、おけに×=家庭では洗えない。水温を書くときは、表示の上限を超えないことも添える。
- 洗剤・薬剤を使う手順を書くときは、混ぜると危険な組み合わせ(塩素系と酸性など)や
  使えない素材の注意を必ず添える。
- 水抜き・解凍・掃除などの手順は、メーカーの公式ページを1つ開いて、その順番・時間・温度のとおりに書き、どのメーカーの例かを本文に書く。
  複数のサイトの手順を混ぜない。水や空気がどちらへ動くかなど、確かめていない理由は書かない。
- 家電・充電・電池の不調を扱うときは、メーカーの公式の案内を検索で確かめて書く。本体の分解・内部の清掃や修理は
  すすめない。焦げたにおい・煙・異常な熱・膨らみ・水ぬれがあるときは、使うのをやめて電源プラグを抜き
  (充電機器は充電をやめ)、メーカーか販売店に相談する、と必ず書く。
- ストーブ・ヒーター・こたつ・電気毛布などの電熱器具を、スマートプラグにつなぐ・外から遠隔操作する・無人で自動的に電源を入れる使い方は
  紹介しない(電気用品安全法とメーカーの注意に反する)。「火を使わないから火災の心配が少ない」とも書かず、
  燃えやすい物を近づけない・外出時と就寝時は切る、を添える。
- カビの生えた食品(お餅・味噌・パンなど)を「カビを取れば食べられる」と書かない。見える部分を取っても残っていることがあり、カビ毒は
  加熱しても十分に減らないため、食べずに捨てると書く(農林水産省・食品安全委員会の案内)。食品の保存日数は公的機関かメーカーの
  ページで確かめ、「においや味に変化がなければ食べられる」とも書かない。
- リコール・自主回収・申請などの「確認のしかた」を書くときは、公式ページで、何を入力するか(型番かシリアルナンバーか)と、
  製品ごとに確認方法や対象の時期が違わないかを確かめて書く。確かめられない入力方法は書かず、公式ページのとおりに確認するよう案内する。
"""

ARTICLE_JSON_FORMAT = (
    '{"title": "記事タイトル", "meta_description": "120字程度の要約",'
    ' "intro": "導入文(150字程度)",'
    ' "sections": [{"heading": "見出し", "body": "本文"}, ...],'
    ' "conclusion": "まとめ(100字程度)",'
    # 2026-11-24 ジャンル固定の検索語だと、イヤホンの記事にカメラの写真など無関係な写真になるため記事ごとに決める
    ' "photo_query": "記事の主役の物・場所が写った写真を探す英語2〜4語(例: wireless earbuds charging case / condensation window)。こたつのように海外の写真素材に無い物は、記事に出てくる別の物(例: electric plug wall outlet)にする"}'
)

PRODUCT_ARTICLE_JSON_FORMAT = (
    '{"title": "記事タイトル", "meta_description": "120字程度の要約",'
    ' "intro": "導入文(150字程度)",'
    ' "sections": [{"heading": "自然な短い見出し(商品名そのままではなく内容が伝わる見出し)",'
    ' "body": "本文", "product_index": 1}, ...],'
    ' "conclusion": "まとめ(100字程度)"}'
)


def _run_claude(prompt: str, allowed_tools: str = "") -> str:
    """claude CLIをヘッドレス実行(-p)し、テキスト応答を返す"""
    if not os.environ.get("CLAUDE_CODE_OAUTH_TOKEN"):
        raise RuntimeError("CLAUDE_CODE_OAUTH_TOKEN が設定されていません(claude setup-tokenで発行)")
    if not Path(CLAUDE_CLI_PATH).exists():
        raise RuntimeError(f"claude CLIが見つかりません: {CLAUDE_CLI_PATH}")

    cmd = [CLAUDE_CLI_PATH, "-p", prompt, "--model", CLAUDE_MODEL, "--output-format", "json"]
    if allowed_tools:
        cmd += ["--allowedTools", allowed_tools]

    result = subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=TIMEOUT_SECONDS,
    )
    if result.returncode != 0:
        raise RuntimeError(f"claude CLIの実行に失敗しました(code={result.returncode}): {result.stderr[:500]}")

    try:
        envelope = json.loads(result.stdout)
    except json.JSONDecodeError as e:
        raise RuntimeError(f"claude CLIの出力をJSONとして解釈できませんでした: {e}\n{result.stdout[:500]}")

    if envelope.get("is_error"):
        raise RuntimeError(f"claude CLIがエラーを返しました: {envelope.get('result')}")

    return (envelope.get("result") or "").strip()


def _parse_json(text: str) -> dict:
    """```json ... ``` のコードフェンスを剥がしてJSONとして解釈する"""
    text = text.strip()
    if text.startswith("```"):
        text = re.sub(r"^```[a-zA-Z]*\n?", "", text)
        text = re.sub(r"\n?```$", "", text)
    # 2027-01-02: 前置きの一文や本文中の生の改行だけで記事を丸ごと捨てていたため、JSONの部分だけを取り出して読む
    candidates = [text]
    start, end = text.find("{"), text.rfind("}")
    if 0 <= start < end:
        candidates.append(text[start:end + 1])
    error = ""
    for candidate in candidates:
        try:
            data = json.loads(candidate, strict=False)
        except ValueError as e:
            error = str(e)
            continue
        if isinstance(data, dict):
            return data
    print(f"  [警告] AIの返事を記事として読めませんでした({error}) 長さ{len(text)}字 冒頭: {text[:120]!r}")
    return {}


REQUIRED_KEYS = {"title", "meta_description", "intro", "sections", "conclusion"}


def _is_valid(article: dict) -> bool:
    if not REQUIRED_KEYS.issubset(article.keys()):
        return False
    if not article["title"] or not article["sections"]:
        return False
    return True


def _normalize_ws(text: str) -> str:
    return re.sub(r"\s+", "", text)


def _missing_names(article: dict, required_names: list[str]) -> list[str]:
    dumped = _normalize_ws(json.dumps(article, ensure_ascii=False))
    return [n for n in required_names if _normalize_ws(n) not in dumped]


def generate_info_article(genre_label: str, topic_hint: str, avoid_titles: list[str],
                           max_attempts: int = 2) -> Optional[dict]:
    """WebSearchで実際にリサーチしてから、情報系記事を1回のClaude呼び出しで生成する"""
    avoid = "\n".join(f"- {t}" for t in avoid_titles[-60:]) or "(なし)"
    prompt = (
        f"あなたはブログ編集者です。「{genre_label}」ジャンルで、「{topic_hint}」をテーマにした"
        "ブログ記事を書いてください。\n\n"
        "まず必ずWeb検索を使って、テーマに関する具体的な事実・最新情報を調べてから執筆してください"
        "(検索せずに一般知識だけで書くことは禁止です)。\n\n"
        f"今日は{date.today():%Y年%m月%d日}です。検索で見つけた記事が古い場合があるため、制度・法律・発売などの"
        "日付は今日と比べ、すでに過ぎた予定を「見込みです」「予定です」と書かないこと。"
        "施行済み・発売済みかどうかは検索で確かめ、確かめられなければ書かないこと。\n\n"
        f"【文体・構成のルール】\n{ARTICLE_TONE_GUIDE}\n"
        "- 商品名やアフィリエイトリンクは含めない(情報系の記事のため)\n\n"
        f"【これまでに書いた記事タイトル(重複を避ける)】\n{avoid}\n\n"
        f"執筆が終わったら、次のJSON形式だけを出力してください"
        f"(前後に説明文やコードフェンスを付けず、JSONだけを出力すること):\n{ARTICLE_JSON_FORMAT}"
    )
    article = {}
    for attempt in range(max_attempts):
        feedback = "" if attempt == 0 else (
            "\n\n前回の出力はJSON形式として不正でした。前置き・コードフェンスなしで、"
            "JSONオブジェクトだけを出力し直してください。"
            "文章の中では半角の二重引用符を使わず「」を使ってください。"
        )
        text = _run_claude(prompt + feedback, allowed_tools="WebSearch")
        article = _parse_json(text)
        if _is_valid(article):
            return article
    return None


def generate_product_article(genre_label: str, topic_hint: str, items: list[dict],
                              avoid_titles: list[str], max_attempts: int = 2,
                              search_keyword: str = "") -> Optional[dict]:
    """楽天APIの実データのみを根拠に商品紹介・比較記事を生成する(Web検索は使わない)"""
    keyword_rules = ""
    if search_keyword:
        keyword_rules = (
            f"- これは「{search_keyword}」を探している人に向けた、同じ種類の商品の比較記事にすること\n"
            f"- title は「{search_keyword}」をそのままの表記で先頭近くに入れ、『おすすめ』か『比較』も入れること\n"
            "- intro で、この種類を選ぶときに見るポイントを商品データから分かる範囲で2〜3個示し、"
            "各 section の body では同じポイントで違いを比べること\n"
            "- conclusion は『○○を重視するなら□□』の形で、どんな人にどれが合うかをまとめること。"
            "□□には商品の特徴が分かる短い呼び名を入れ、『商品1』のような番号は本文のどこにも書かないこと\n"
            "- 使ったような体験談は書かないこと(「使ってみた」「買ってよかった」等は禁止)\n"
        )
    facts_blocks = []
    for i, item in enumerate(items, 1):
        facts = [f"商品{i}: {item['name']}", f"価格: {item['price']:,}円(税込)"]
        if item.get("review_count"):
            facts.append(f"レビュー: 平均{item['review_average']} / {item['review_count']:,}件")
        description = (item.get("description") or "").strip()
        if description:
            if len(description) > 300:
                description = description[:300] + "…"
            facts.append(f"商品説明文: {description}")
        facts_blocks.append("\n".join(facts))
    facts_text = "\n\n".join(facts_blocks)

    avoid = "\n".join(f"- {t}" for t in avoid_titles[-60:]) or "(なし)"
    names = "、".join(f"『{item['name']}』" for item in items)
    required_names = [item["name"] for item in items]

    prompt = (
        f"あなたはブログ編集者です。「{genre_label}」ジャンルで、「{topic_hint}」をテーマにした"
        f"商品紹介・比較記事を書いてください。紹介する商品は次の{len(items)}点です: {names}\n\n"
        f"【商品データ(実データ。これだけを根拠にする。Web検索はしないこと)】\n{facts_text}\n\n"
        f"【文体・構成のルール】\n{ARTICLE_TONE_GUIDE}\n"
        "- sections は商品ごとに1つずつ作ること。何番目の商品データに対応するかを"
        "product_index(1始まりの数値)に必ず入れること\n"
        "- heading は商品名をそのまま使わず、内容が伝わる自然で短い見出しにすること\n"
        "- body の中で、商品名(【商品データ】の表記のまま)に一度だけ触れること\n"
        "- 価格・購入リンクは本文に含めない(別途システム側で追加するため)\n"
        "- 商品説明文の中の店の連絡事項(「本ページは○○に変更」「ご注文前に」「色味が変わる場合」など)はそのまま写さない。"
        "読者が選ぶ役に立つ特徴だけを、自分の言葉で書くこと\n"
        f"{keyword_rules}\n"
        f"【これまでに書いた記事タイトル(重複を避ける)】\n{avoid}\n\n"
        f"執筆が終わったら、次のJSON形式だけを出力してください"
        f"(前後に説明文やコードフェンスを付けず、JSONだけを出力すること):\n{PRODUCT_ARTICLE_JSON_FORMAT}"
    )
    article = {}
    for attempt in range(max_attempts):
        feedback = ""
        if attempt > 0:
            missing = _missing_names(article, required_names) if article else required_names
            feedback = (
                f"\n\n前回の出力は不正でした。商品名 {missing} がどこにも含まれていないか、"
                "JSON形式が不正でした。前置き・コードフェンスなしでJSONだけを出力し直してください。"
            )
        text = _run_claude(prompt + feedback, allowed_tools="")
        article = _parse_json(text)
        if _is_valid(article) and not _missing_names(article, required_names):
            return article
    return None
