"""
台灣 OSINT 歷史新聞反向回溯小工具（v2.0 — Google News 年份切片 + GDELT 重試退避 + Wayback CDX + 多領域題組）
用途：針對軍方、里長、宮廟、政黨社團、媒體認知等領域，透過 3 軌來源大量回溯歷史新聞：
  1) Google News RSS 年份切片檢索（after:YYYY-01-01 before:YYYY-12-31，適用 2008–2026，避開 GDELT 429 封鎖）
  2) GDELT DOC 2.0 API（含 429 指數退避重試，適用 2015 年後新聞檢索）
  3) Internet Archive Wayback Machine CDX API（適用已知舊網址存檔查詢，可回溯至 2008）
產出候選清單（data/backfill_candidates.csv），並可批次寫入 data/seed_urls.txt 供 osint_daily_pipeline.py 處理。

依賴套件（全數非中國維護）：requests
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import re
import time
import xml.etree.ElementTree as ET
from email.utils import parsedate_to_datetime
from pathlib import Path
from typing import Any
from urllib.parse import quote

import requests

GDELT_DOC_API = "https://api.gdeltproject.org/api/v2/doc/doc"
WAYBACK_CDX_API = "https://web.archive.org/cdx/search/cdx"
GOOGLE_NEWS_RSS_URL = "https://news.google.com/rss/search?q={q}&hl=zh-TW&gl=TW&ceid=TW:zh-Hant"

DATA_DIR = Path("data")
DATA_DIR.mkdir(parents=True, exist_ok=True)
OUT_CSV = DATA_DIR / "backfill_candidates.csv"
QUEUE_FILE = DATA_DIR / "seed_urls.txt"

PRESET_QUERIES: dict[str, list[str]] = {
    "military": [
        "共諜 國安法 軍官 判刑",
        "退役 現役 士官 洩密 國安法",
        "軍情局 飛彈 共諜 定讞",
        "臥龍會 國軍 滲透 投降影片",
        "海巡 憲兵 資通電軍 共諜",
        "國家情報工作法 洩密 判刑",
        "妨害軍機治罪條例 刑法外患罪 共諜",
        "調查局 國安局 中科院 洩密 共諜",
        "共諜 追繳 退休金 停領月退俸",
        "小額放款 地下錢莊 國軍 共諜",
    ],
    "village_chief": [
        "里長 招待 旅遊 反滲透法",
        "村里長 台辦 介選 起訴",
        "落地招待 里長 選罷法 判決",
        "里長 赴中 旅遊 無罪 刑事補償",
        "選舉罷免法 反滲透法 定讞",
    ],
    "temple": [
        "宮廟 統戰 滲透 國安",
        "宮廟 主委 共諜 軍人",
        "媽祖 交流 統促黨 宮廟",
        "宮廟 免費 旅遊 中國 宗教交流",
    ],
    "organization": [
        "統促黨 國安法 反滲透法",
        "台灣人民共產黨 林德旺 反滲透法",
        "中華婦女聯合會 何建華 國安法",
        "台商 發展組織 國安法 判刑",
        "退伍軍人協會 介選 反滲透法",
        "復康聯盟黨 和平統一黨 介選",
        "國會助理 立委助理 共諜 國安法",
        "新住民 同鄉會 反滲透法 起訴 判刑",
        "虛擬貨幣 泰達幣 標會 地下匯兌 國安法",
    ],
    "media_cognitive": [
        "假民調 反滲透法 媒體 判刑",
        "主播 記者 共諜 國安法",
        "廣播 電台 中資 反滲透法 介選",
        "網紅 直播主 自媒體 統戰 資金 介選",
    ],
    "tech_supply_chain": [
        "國家核心關鍵技術 國安法 起訴 判刑",
        "營業秘密法 域外使用 中資 挖角 起訴",
        "兩岸人民關係條例 陸資 違法設點 IC設計 挖角",
        "半導體 竊密 國安法 台積電 聯發科",
    ],
    "critical_infra": [
        "權宜輪 海底電纜 斷纜 起訴 判刑",
        "中資 貨輪 海纜 電信管理法 國安",
        "無人機 軍事要塞 拍攝 中國 起訴",
        "境外勢力 駭客 健保 政府 國安法",
    ],
}


def sha256_12(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:12]


def _request_with_backoff(
    session: requests.Session,
    url: str,
    params: dict[str, Any] | None = None,
    timeout: int = 15,
    max_retries: int = 2,
) -> requests.Response | None:
    for attempt in range(max_retries):
        try:
            resp = session.get(url, params=params, timeout=timeout)
            if resp.status_code == 429:
                wait = min(10.0, 2.5 * (2**attempt))
                print(f"[WARN] HTTP 429，等待 {wait:.1f}s 後重試（{attempt + 1}/{max_retries}）", flush=True)
                time.sleep(wait)
                continue
            return resp
        except Exception as exc:
            wait = 1.5 * (attempt + 1)
            print(f"[WARN] 連線失敗（{exc}），等待 {wait:.1f}s 後重試", flush=True)
            time.sleep(wait)
    return None


def search_google_news_history(
    session: requests.Session,
    query: str,
    start_year: int,
    end_year: int,
    window_years: int = 5,
    max_per_window: int = 15,
) -> list[dict[str, Any]]:
    """透過 Google News RSS 日期區間語法（after:/before:）回溯歷史新聞。"""
    rows: list[dict[str, Any]] = []
    seen_local: set[str] = set()

    y = start_year
    while y <= end_year:
        y_end = min(end_year, y + window_years - 1)
        window_q = f"{query} after:{y}-01-01 before:{y_end}-12-31"
        rss_url = GOOGLE_NEWS_RSS_URL.format(q=quote(window_q))
        resp = _request_with_backoff(session, rss_url, timeout=15, max_retries=2)
        if resp is None or resp.status_code != 200:
            code = resp.status_code if resp is not None else "ERR"
            print(f"[WARN] Google News RSS HTTP {code} for {window_q}", flush=True)
            y = y_end + 1
            time.sleep(1.0)
            continue

        try:
            root = ET.fromstring(resp.content)
        except ET.ParseError as exc:
            print(f"[WARN] RSS XML 解析失敗（{window_q}）：{exc}", flush=True)
            y = y_end + 1
            continue

        count = 0
        for item in root.findall("./channel/item"):
            if count >= max_per_window:
                break
            title = (item.findtext("title") or "").strip()
            link = (item.findtext("link") or "").strip()
            pub_raw = (item.findtext("pubDate") or "").strip()
            source_name = (item.findtext("source") or "Google News").strip()
            if not link:
                continue

            pub_date = ""
            if pub_raw:
                try:
                    pub_date = parsedate_to_datetime(pub_raw).strftime("%Y-%m-%d")
                except Exception:
                    pub_date = pub_raw[:16]

            h = sha256_12(title or link)
            if h in seen_local:
                continue
            seen_local.add(h)

            rows.append(
                {
                    "keyword": query,
                    "source_api": f"GNEWS_RSS_{y}_{y_end}",
                    "published_date": pub_date,
                    "original_url": link,
                    "archive_url": "",
                    "title": re.sub(r"\s+", " ", title),
                    "domain": source_name,
                    "url_hash": sha256_12(link),
                }
            )
            count += 1

        y = y_end + 1
        time.sleep(0.6)
    return rows


def search_gdelt(
    session: requests.Session,
    query: str,
    start_year: int,
    end_year: int,
    max_records: int = 25,
) -> list[dict[str, Any]]:
    """查詢 GDELT DOC 2.0 歷史新聞連結（含 429 退避；註：2015/02 前繁中覆蓋極低）。"""
    effective_start = max(start_year, 2015)
    params = {
        "query": query,
        "mode": "ArtList",
        "format": "json",
        "maxrecords": str(max_records),
        "startdatetime": f"{effective_start}0101000000",
        "enddatetime": f"{end_year}1231235959",
        "sort": "DateAsc",
    }
    rows: list[dict[str, Any]] = []
    resp = _request_with_backoff(session, GDELT_DOC_API, params=params, timeout=25, max_retries=2)
    if resp is None or resp.status_code != 200:
        code = resp.status_code if resp is not None else "ERR"
        print(f"[WARN] GDELT HTTP {code} for query={query}（已自動以 Google News RSS 補位）")
        return rows
    try:
        articles = resp.json().get("articles", []) or []
        for art in articles:
            url = art.get("url", "").strip()
            if not url:
                continue
            raw_date = str(art.get("seendate", ""))[:8]
            fmt_date = f"{raw_date[:4]}-{raw_date[4:6]}-{raw_date[6:8]}" if len(raw_date) == 8 else raw_date
            rows.append(
                {
                    "keyword": query,
                    "source_api": "GDELT_DOC_2.0",
                    "published_date": fmt_date,
                    "original_url": url,
                    "archive_url": "",
                    "title": art.get("title", "").strip(),
                    "domain": art.get("domain", "").strip(),
                    "url_hash": sha256_12(url),
                }
            )
    except Exception as exc:
        print(f"[WARN] GDELT 解析失敗（{query}）：{exc}")
    return rows


def check_wayback_cdx(
    session: requests.Session,
    target_url: str,
    start_year: int,
    end_year: int,
    limit: int = 10,
) -> list[dict[str, Any]]:
    """透過 Wayback Machine CDX API 查詢特定舊網址或子路徑的歷史快照。"""
    params = {
        "url": target_url,
        "output": "json",
        "fl": "timestamp,original,statuscode,mimetype",
        "filter": ["statuscode:200", "mimetype:text/html"],
        "from": f"{start_year}0101",
        "to": f"{end_year}1231",
        "collapse": "digest",
        "limit": str(limit),
    }
    rows: list[dict[str, Any]] = []
    resp = _request_with_backoff(session, WAYBACK_CDX_API, params=params, timeout=25, max_retries=2)
    if resp is None or resp.status_code != 200:
        return rows
    try:
        data = resp.json()
        if not data or len(data) <= 1:
            return rows
        for item in data[1:]:
            ts, orig = item[0], item[1]
            snap_url = f"https://web.archive.org/web/{ts}/{quote(orig, safe=':/?&=%')}"
            fmt_date = f"{ts[:4]}-{ts[4:6]}-{ts[6:8]}" if len(ts) >= 8 else ts[:8]
            rows.append(
                {
                    "keyword": target_url,
                    "source_api": "WAYBACK_CDX",
                    "published_date": fmt_date,
                    "original_url": orig,
                    "archive_url": snap_url,
                    "title": "",
                    "domain": "",
                    "url_hash": sha256_12(snap_url),
                }
            )
    except Exception as exc:
        print(f"[WARN] Wayback CDX 解析失敗（{target_url}）：{exc}")
    return rows


def load_existing_hashes() -> set[str]:
    hashes: set[str] = set()
    if OUT_CSV.exists():
        with open(OUT_CSV, encoding="utf-8-sig") as f:
            for row in csv.DictReader(f):
                if row.get("url_hash"):
                    hashes.add(row["url_hash"])
    return hashes


def append_to_queue(urls: list[str], limit: int = 120) -> int:
    existing = set()
    if QUEUE_FILE.exists():
        existing = {line.strip() for line in QUEUE_FILE.read_text(encoding="utf-8").splitlines() if line.strip()}
    new_urls = [u for u in urls if u and u not in existing][:limit]
    if new_urls:
        with open(QUEUE_FILE, "a", encoding="utf-8") as f:
            for u in new_urls:
                f.write(u + "\n")
    return len(new_urls)


def interleave_by_keyword(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """依關鍵字輪流交錯排序，確保寫入 seed_urls.txt 時均衡涵蓋軍方/里長/宮廟/政黨社團/媒體各領域。"""
    buckets: dict[str, list[dict[str, Any]]] = {}
    for r in rows:
        buckets.setdefault(r.get("keyword", ""), []).append(r)
    ordered: list[dict[str, Any]] = []
    keys = list(buckets.keys())
    idx = 0
    while True:
        added_round = False
        for k in keys:
            if idx < len(buckets[k]):
                ordered.append(buckets[k][idx])
                added_round = True
        if not added_round:
            break
        idx += 1
    return ordered


def main() -> None:
    parser = argparse.ArgumentParser(description="台灣 OSINT 歷史新聞反向回溯與 Wayback 快照工具 v2.1")
    parser.add_argument(
        "--preset",
        choices=["none", "all", *PRESET_QUERIES.keys()],
        default="none",
        help="內建主題回溯題組（all / military / village_chief / temple / organization / media_cognitive / tech_supply_chain / critical_infra）",
    )
    parser.add_argument("--query", action="append", default=[], help="自訂回溯關鍵字（可多次指定，或用逗號分隔）")
    parser.add_argument("--url", action="append", default=[], help="要查 Wayback 快照的舊網址（可多次指定）")
    parser.add_argument("--from-year", type=int, default=2000)
    parser.add_argument("--to-year", type=int, default=2026)
    parser.add_argument("--window-years", type=int, default=5, help="Google News RSS 每次年份切片跨度（預設 5 年）")
    parser.add_argument("--max-per-window", type=int, default=15, help="每個年份切片最多收錄筆數")
    parser.add_argument("--skip-gdelt", action="store_true", help="略過 GDELT（僅用 Google News RSS 與 Wayback）")
    parser.add_argument("--push-queue", action="store_true", help="將結果同步加入 data/seed_urls.txt")
    parser.add_argument("--queue-limit", type=int, default=100, help="每次寫入 seed_urls.txt 的最大筆數")
    args = parser.parse_args()

    queries: list[str] = []
    if args.preset == "all":
        for group in PRESET_QUERIES.values():
            queries.extend(group)
    elif args.preset != "none":
        queries.extend(PRESET_QUERIES[args.preset])

    for raw_q in args.query:
        for part in re.split(r"[,，;；\n]+", raw_q):
            part = part.strip()
            if part and part not in queries:
                queries.append(part)

    session = requests.Session()
    session.headers.update({"User-Agent": "TW-OSINT-Backfill/2.1 (personal academic use)"})

    collected: list[dict[str, Any]] = []
    seen_hashes = load_existing_hashes()

    for q in queries:
        print(f"[INFO] Google News 歷史回溯：{q} ({args.from_year}-{args.to_year})", flush=True)
        q_count = 0
        for row in search_google_news_history(
            session,
            q,
            args.from_year,
            args.to_year,
            window_years=args.window_years,
            max_per_window=args.max_per_window,
        ):
            if row["url_hash"] not in seen_hashes:
                seen_hashes.add(row["url_hash"])
                collected.append(row)
                q_count += 1
        print(f"       ↳ 取得 {q_count} 筆新候選", flush=True)

        if not args.skip_gdelt:
            print(f"[INFO] GDELT DOC 2.0 查詢：{q} ({args.from_year}-{args.to_year})", flush=True)
            for row in search_gdelt(session, q, args.from_year, args.to_year):
                if row["url_hash"] not in seen_hashes:
                    seen_hashes.add(row["url_hash"])
                    collected.append(row)
        time.sleep(0.5)

    for u in args.url:
        print(f"[INFO] 查詢 Wayback CDX：{u} ({args.from_year}-{args.to_year})", flush=True)
        for row in check_wayback_cdx(session, u, args.from_year, args.to_year):
            if row["url_hash"] not in seen_hashes:
                seen_hashes.add(row["url_hash"])
                collected.append(row)
        time.sleep(0.5)

    if not collected:
        print("[DONE] 本次未發現尚未收錄的新歷史紀錄。", flush=True)
        return

    fieldnames = [
        "keyword",
        "source_api",
        "published_date",
        "original_url",
        "archive_url",
        "title",
        "domain",
        "url_hash",
    ]
    write_header = not OUT_CSV.exists()
    with open(OUT_CSV, "a", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fieldnames)
        if write_header:
            w.writeheader()
        w.writerows(collected)

    print(f"[DONE] 已新增寫入 {len(collected)} 筆歷史候選紀錄 → {OUT_CSV}", flush=True)

    if args.push_queue:
        balanced = interleave_by_keyword(collected)
        target_urls = [r["archive_url"] or r["original_url"] for r in balanced]
        added = append_to_queue(target_urls, limit=args.queue_limit)
        print(f"[DONE] 已均衡新增 {added} 筆 URL 至 {QUEUE_FILE}，可直接交給 osint_daily_pipeline.py 處理。", flush=True)


if __name__ == "__main__":
    main()
