#!/usr/bin/env python3
"""HARBS クリスマスケーキ(お持ち帰り)の関東地区の予約可否をチェックし、
予約可能な店舗があれば ntfy でスマホに通知する。読み取り専用(予約操作はしない)。

LOOP_MINUTES を指定すると、その時間の間 INTERVAL_SECONDS ごとに繰り返しチェックする。
"""
import json
import os
import re
import sys
import time
import urllib.request
from datetime import datetime, time as dtime
from zoneinfo import ZoneInfo

URL = os.environ.get("TARGET_URL", "https://harbs-xmas.take-eats.jp/select-shop/takeout")
REGION = "関東地区"
UA = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36"
RENOTIFY_SECONDS = 30 * 60  # 予約可能な状態が続く間、再通知する間隔
MAX_CONSECUTIVE_ERRORS = 5
TZ = ZoneInfo(os.environ.get("WINDOW_TZ", "Asia/Tokyo"))


def in_window() -> bool:
    """WINDOW_START〜WINDOW_END(例 09:45〜17:15、日本時間)の間だけ True。未設定なら常に True。"""
    start, end = os.environ.get("WINDOW_START"), os.environ.get("WINDOW_END")
    if not start or not end:
        return True
    hm = lambda t: dtime(*map(int, t.split(":")))
    now, s, e = datetime.now(TZ).time(), hm(start), hm(end)
    return s <= now < e if s <= e else (now >= s or now < e)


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


def check_once(state: dict) -> None:
    """1回チェックする。ページ構造の異常は例外で知らせる。"""
    shops = parse_shops(fetch_html())
    region, ok = available_in_region(shops)
    stamp = time.strftime("%H:%M:%S")
    print(f"[{stamp}] {REGION}: {len(region)}店舗中 {len(ok)}店舗が予約可能", flush=True)
    if not region:
        raise ValueError("関東地区の店舗が0件です(ページ構造の変更の可能性)")
    if not ok:
        state["notified"] = {}
        return
    now = time.time()
    names = {s["name"] for s in ok}
    last = state.get("notified", {})
    new_names = names - set(last)
    stale = any(now - last[n] >= RENOTIFY_SECONDS for n in names if n in last)
    if new_names or stale:
        text = "\n".join(f"・{s['name']}\n  {s['href']}" for s in ok)
        notify("HARBS関東で予約可能!", f"{len(ok)}店舗が予約可能に戻りました\n{text}", click=ok[0]["href"])
        state["notified"] = {n: now for n in names}
        print("通知しました:", sorted(names), flush=True)


def main() -> int:
    if os.environ.get("TEST_NOTIFY") == "1":
        notify("HARBS監視 テスト通知", "このメッセージが届けば通知設定はOKです。", priority="default")
        print("テスト通知を送信しました")
        return 0

    loop_minutes = float(os.environ.get("LOOP_MINUTES") or 0)
    interval = float(os.environ.get("INTERVAL_SECONDS") or 180)
    state: dict = {}
    if loop_minutes <= 0:
        if in_window():
            check_once(state)
        else:
            print("監視時間外のためスキップ")
        return 0

    deadline = time.time() + loop_minutes * 60
    errors = 0
    was_in_window = None
    while True:
        wait = interval
        if in_window():
            was_in_window = True
            try:
                check_once(state)
                errors = 0
            except Exception as e:  # 一時的な通信エラーは続行、続くようなら失敗扱い
                errors += 1
                print(f"エラー({errors}/{MAX_CONSECUTIVE_ERRORS}): {e}", file=sys.stderr, flush=True)
                if errors >= MAX_CONSECUTIVE_ERRORS:
                    return 1
        else:
            if was_in_window is not False:
                print("監視時間外のため待機中", flush=True)
            was_in_window = False
            wait = min(interval, 60)  # 開始時刻に遅れないよう、時間外は短い間隔で時刻だけ見る
        if time.time() + wait >= deadline:
            return 0
        time.sleep(wait)


if __name__ == "__main__":
    sys.exit(main())
