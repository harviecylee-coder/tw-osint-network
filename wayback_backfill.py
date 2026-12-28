"""
台灣 OSINT 歷史新聞反向回溯小工具（v1.0）
用途：針對已建檔之案件人名、組織或特定舊網址，透過：
  1) GDELT DOC 2.0 API（適用 2015 年後新聞檢索）
  2) Internet Archive Wayback Machine CDX API（適用已知網域／舊新聞存檔查詢，可回溯至 2008）
產出候選 URL 清單，供 osint_daily_pipeline.py 接手清洗與防幻覺驗證。

依賴套件（全數非中國維護）：requests
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import time
from pathlib import Path
from typing import Any
from urllib.parse import quote

import requests

GDELT_DOC_API = "https://api.gdeltproject.org/api/v2/doc/doc"
WAYBACK_CDX_API = "https://web.archive.org/cdx/search/cdx"

DATA_DIR = Path("data")
DATA_DIR.mkdir(parents=True, exist_ok=True)
OUT_CSV = DATA_DIR / "backfill_candidates.csv"
QUEUE_FILE = DATA_DIR / "seed_urls.txt"


def sha256_12(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:12]


def search_gdelt(
    session: requests.Session,
    query: str,
    start_year: int,
    end_year: int,
    max_records: int = 25,
) -> list[dict[str, Any]]:
    """查詢 GDELT DOC 2.0 歷史新聞連結（註：2015/02 前繁中覆蓋極低）。"""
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
    try:
        resp = session.get(GDELT_DOC_API, params=params, timeout=25)
        if resp.status_code != 200:
            print(f"[WARN] GDELT HTTP {resp.status_code} for query={query}")
            return rows
        articles = resp.json().get("articles", []) or []
        for art in articles:
            url = art.get("url", "").strip()
            if not url:
                continue
            rows.append(
                {
                    "keyword": query,
                    "source_api": "GDELT_DOC_2.0",
                    "published_date": str(art.get("seendate", ""))[:8],
                    "original_url": url,
                    "archive_url": "",
                    "title": art.get("title", "").strip(),
                    "domain": art.get("domain", "").strip(),
                    "url_hash": sha256_12(url),
                }
            )
    except Exception as exc:
        print(f"[WARN] GDELT 查詢失敗（{query}）：{exc}")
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
    try:
        resp = session.get(WAYBACK_CDX_API, params=params, timeout=25)
        if resp.status_code != 200:
            return rows
        data = resp.json()
        if not data or len(data) <= 1:
            return rows
        for item in data[1:]:
            ts, orig = item[0], item[1]
            snap_url = f"https://web.archive.org/web/{ts}/{quote(orig, safe=':/?&=%')}"
            rows.append(
                {
                    "keyword": target_url,
                    "source_api": "WAYBACK_CDX",
                    "published_date": ts[:8],
                    "original_url": orig,
                    "archive_url": snap_url,
                    "title": "",
                    "domain": "",
                    "url_hash": sha256_12(snap_url),
                }
            )
    except Exception as exc:
        print(f"[WARN] Wayback CDX 查詢失敗（{target_url}）：{exc}")
    return rows


def append_to_queue(urls: list[str]) -> int:
    existing = set()
    if QUEUE_FILE.exists():
        existing = {line.strip() for line in QUEUE_FILE.read_text(encoding="utf-8").splitlines() if line.strip()}
    new_urls = [u for u in urls if u and u not in existing]
    if new_urls:
        with open(QUEUE_FILE, "a", encoding="utf-8") as f:
            for u in new_urls:
                f.write(u + "\n")
    return len(new_urls)


def main() -> None:
    parser = argparse.ArgumentParser(description="反向回溯歷史新聞與 Wayback 快照工具")
    parser.add_argument("--query", action="append", default=[], help="要回溯的關鍵字（可多次指定）")
    parser.add_argument("--url", action="append", default=[], help="要查 Wayback 快照的舊網址（可多次指定）")
    parser.add_argument("--from-year", type=int, default=2008)
    parser.add_argument("--to-year", type=int, default=2026)
    parser.add_argument("--push-queue", action="store_true", help="將結果同步加入 data/seed_urls.txt")
    args = parser.parse_args()

    session = requests.Session()
    session.headers.update({"User-Agent": "TW-OSINT-Backfill/1.0 (personal academic use)"})

    collected: list[dict[str, Any]] = []
    seen_hashes: set[str] = set()

    for q in args.query:
        print(f"[INFO] 查詢 GDELT：{q} ({args.from_year}-{args.to_year})")
        for row in search_gdelt(session, q, args.from_year, args.to_year):
            if row["url_hash"] not in seen_hashes:
                seen_hashes.add(row["url_hash"])
                collected.append(row)
        time.sleep(1.5)

    for u in args.url:
        print(f"[INFO] 查詢 Wayback CDX：{u} ({args.from_year}-{args.to_year})")
        for row in check_wayback_cdx(session, u, args.from_year, args.to_year):
            if row["url_hash"] not in seen_hashes:
                seen_hashes.add(row["url_hash"])
                collected.append(row)
        time.sleep(1.5)

    if not collected:
        print("[DONE] 未找到符合條件的歷史紀錄（請確認網路連線或調整關鍵字）。")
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

    print(f"[DONE] 已寫入 {len(collected)} 筆候選紀錄 → {OUT_CSV}")

    if args.push_queue:
        target_urls = [r["archive_url"] or r["original_url"] for r in collected]
        added = append_to_queue(target_urls)
        print(f"[DONE] 已新增 {added} 筆 URL 至 {QUEUE_FILE}，可直接交給 osint_daily_pipeline.py 處理。")


if __name__ == "__main__":
    main()
