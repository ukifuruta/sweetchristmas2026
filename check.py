#!/usr/bin/env python3
"""HARBS クリスマスケーキ(お持ち帰り)の関東地区の予約可否をチェックし、
予約可能な店舗があれば ntfy でスマホに通知する。読み取り専用(予約操作はしない)。"""
import json
import os
import re
import sys
import urllib.request

URL = "https://harbs-xmas.take-eats.jp/select-shop/takeout"
REGION = "関東地区"
UA = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36"


def fetch_html() -> str:
    req = urllib.request.Request(URL, headers={"User-Agent": UA, "Accept-Language": "ja"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return r.read().decode("utf-8")


def parse_shops(html: str) -> list:
    m = re.search(r'id="initial-data"[^>]*>(.*?)</script>', html, re.S)
    if not m:
        raise ValueError("initial-data が見つかりません(ページ構造が変わった可能性)")
    return json.loads(m.group(1))["shops"]


def available_in_region(shops: list):
    region = [s for s in shops if s.get("name", "").startswith(REGION)]
    # 予約不可の店舗は badge があり href が無い。予約可能なら badge 無し・href 有り。
    ok = [s for s in region if not s.get("badge") and s.get("href")]
    return region, ok


def notify(title: str, message: str, click: str = URL, priority: str = "urgent") -> None:
    topic = os.environ.get("NTFY_TOPIC")
    if not topic:
        print("NTFY_TOPIC が未設定のため通知をスキップ")
        return
    server = os.environ.get("NTFY_SERVER", "https://ntfy.sh").rstrip("/")
    # 日本語がヘッダで文字化けしないよう、JSON 形式で発行する
    payload = json.dumps(
        {"topic": topic, "title": title, "message": message, "click": click,
         "priority": 5 if priority == "urgent" else 3, "tags": ["birthday"]}
    ).encode("utf-8")
    req = urllib.request.Request(
        server + "/", data=payload, headers={"Content-Type": "application/json"}, method="POST"
    )
    urllib.request.urlopen(req, timeout=30).read()


def main() -> int:
    if os.environ.get("TEST_NOTIFY") == "1":
        notify("HARBS監視 テスト通知", "このメッセージが届けば通知設定はOKです。", priority="default")
        print("テスト通知を送信しました")
        return 0

    shops = parse_shops(fetch_html())
    region, ok = available_in_region(shops)
    print(f"{REGION}: {len(region)}店舗中 {len(ok)}店舗が予約可能")
    if not region:
        # 0件は異常。失敗扱いにして GitHub からの失敗メールで気づけるようにする
        print("関東地区の店舗が0件です。ページ構造の変更を確認してください", file=sys.stderr)
        return 1
    if ok:
        names = "\n".join(f"・{s['name']}\n  {s['href']}" for s in ok)
        notify("HARBS関東で予約可能!", f"{len(ok)}店舗が予約可能に戻りました\n{names}", click=ok[0]["href"])
        print("通知しました:", [s["name"] for s in ok])
    return 0


if __name__ == "__main__":
    sys.exit(main())
