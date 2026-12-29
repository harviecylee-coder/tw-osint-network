#!/usr/bin/env python3
"""Forensic URL liveness, full-text extraction, and discrepancy auditor for tw-osint-network."""
from __future__ import annotations

import argparse
import concurrent.futures
import csv
import html
import json
import re
import ssl
import sys
import time
import urllib.error
import urllib.request
from html.parser import HTMLParser
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DATA = ROOT / "data"

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)

DOCKET_RE = re.compile(
    r"(?:(?:最高|臺灣高等|台灣高等|高等|臺北地方|台北地方|新北地方|士林地方|桃園地方|"
    r"臺中地方|台中地方|臺南地方|台南地方|高雄地方|橋頭地方|屏東地方|花蓮地方|金門地方|"
    r"金門高分|高雄高分|臺中高分|臺南高分|智慧財產及商業)?(?:法院|地院|高院|高分院|地檢署|高檢署)?)?"
    r"\d{2,3}\s*年度[\u4e00-\u9fff]{1,8}字第\s*\d+\s*號"
)
MONEY_RE = re.compile(
    r"(?:新台幣|新臺幣|台幣|臺幣|人民幣|美金|美元|港幣|港元|USDT|泰達幣)?\s*"
    r"[\d,，\.一二三四五六七八九十百千萬億]+(?:萬|億|千|百)?(?:餘|多)?(?:元|萬元|億元|美元|美金|人民幣|港幣|顆USDT|枚USDT)"
)
SENTENCE_RE = re.compile(
    r"(?:判處?|處|改判|維持|量處)[^。；，\n]{0,25}(?:無期徒刑|有期徒刑[^。；，\n]{0,18}|緩刑[^。；，\n]{0,12}|拘役[^。；，\n]{0,10}|無罪)"
)


class ArticleExtractor(HTMLParser):
    SKIP_TAGS = {"script", "style", "noscript", "svg", "iframe", "template"}

    def __init__(self) -> None:
        super().__init__()
        self._skip = 0
        self._in_title = False
        self._in_p = False
        self.title_parts: list[str] = []
        self.p_parts: list[str] = []
        self.all_parts: list[str] = []
        self.meta_desc = ""
        self.og_title = ""

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        t = tag.lower()
        if t in self.SKIP_TAGS:
            self._skip += 1
            return
        if t == "title":
            self._in_title = True
        elif t in ("p", "h1", "h2", "h3", "li", "td", "dd"):
            self._in_p = True
        elif t == "meta":
            ad = {k.lower(): (v or "") for k, v in attrs}
            name = ad.get("name", "").lower()
            prop = ad.get("property", "").lower()
            content = ad.get("content", "").strip()
            if content:
                if prop == "og:title" and not self.og_title:
                    self.og_title = content
                if (name == "description" or prop == "og:description") and not self.meta_desc:
                    self.meta_desc = content

    def handle_endtag(self, tag: str) -> None:
        t = tag.lower()
        if t in self.SKIP_TAGS and self._skip > 0:
            self._skip -= 1
        elif t == "title":
            self._in_title = False
        elif t in ("p", "h1", "h2", "h3", "li", "td", "dd"):
            self._in_p = False
            self.p_parts.append("\n")

    def handle_data(self, data: str) -> None:
        if self._skip > 0:
            return
        txt = data.strip()
        if not txt:
            return
        if self._in_title:
            self.title_parts.append(txt)
        if self._in_p:
            self.p_parts.append(txt + " ")
        self.all_parts.append(txt)


def decode_bytes(raw: bytes, content_type: str) -> str:
    m = re.search(r"charset=([a-zA-Z0-9_\-]+)", content_type or "", re.I)
    encs = [m.group(1)] if m else []
    encs += ["utf-8", "big5", "cp950", "gb18030", "latin-1"]
    for enc in encs:
        try:
            return raw.decode(enc)
        except Exception:
            continue
    return raw.decode("utf-8", errors="replace")


def fetch_one(item: dict) -> dict:
    url = item["url"]
    res = {
        **item,
        "http_status": None,
        "final_url": None,
        "error": None,
        "page_title": "",
        "meta_desc": "",
        "text_len": 0,
        "excerpt": "",
        "dockets_found": [],
        "money_found": [],
        "sentences_found": [],
        "mentions_finalized": False,
        "soft_404": False,
        "keyword_overlap": 0,
    }
    ctx = ssl.create_default_context()
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE

    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": USER_AGENT,
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            "Accept-Language": "zh-TW,zh;q=0.9,en;q=0.8",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=15, context=ctx) as resp:
            res["http_status"] = getattr(resp, "status", 200)
            res["final_url"] = resp.geturl()
            ctype = resp.headers.get("Content-Type", "")
            raw = resp.read(1_500_000)
    except urllib.error.HTTPError as e:
        res["http_status"] = e.code
        res["final_url"] = getattr(e, "url", url)
        res["error"] = f"HTTP {e.code}"
        return res
    except Exception as e:
        res["error"] = f"{type(e).__name__}: {str(e)[:120]}"
        return res

    if "pdf" in ctype.lower():
        res["text_len"] = len(raw)
        res["page_title"] = "[PDF document]"
        return res

    html_text = decode_bytes(raw, ctype)
    parser = ArticleExtractor()
    try:
        parser.feed(html_text)
    except Exception:
        pass

    page_title = html.unescape(parser.og_title or " ".join(parser.title_parts)).strip()
    meta_desc = html.unescape(parser.meta_desc).strip()
    p_text = html.unescape("".join(parser.p_parts))
    p_text = re.sub(r"[ \t]+", " ", p_text)
    p_text = re.sub(r"\n\s*\n+", "\n", p_text).strip()
    if len(p_text) < 200:
        p_text = html.unescape(" ".join(parser.all_parts))
        p_text = re.sub(r"\s+", " ", p_text).strip()

    full_text = f"{page_title}\n{meta_desc}\n{p_text}"
    res["page_title"] = page_title[:200]
    res["meta_desc"] = meta_desc[:300]
    res["text_len"] = len(p_text)
    res["excerpt"] = p_text[:2000]

    # Soft-404 heuristics
    low_title = page_title.lower()
    if any(
        s in low_title
        for s in ("404", "not found", "找不到", "頁面不存在", "文章不存在", "此頁不存在", "error")
    ) or (len(p_text) < 120 and "error" in p_text.lower()):
        res["soft_404"] = True

    # Keyword overlap with expected title/case_title
    ref_tokens = set(re.findall(r"[\u4e00-\u9fff]{2,3}", item.get("ref_title", "")))
    if ref_tokens:
        hits = sum(1 for tok in ref_tokens if tok in full_text)
        res["keyword_overlap"] = round(hits / max(len(ref_tokens), 1), 2)

    # Extract forensic signals
    dockets = list(dict.fromkeys(m.group(0).strip() for m in DOCKET_RE.finditer(full_text)))
    money = list(dict.fromkeys(m.group(0).strip() for m in MONEY_RE.finditer(full_text)))[:10]
    sents = list(dict.fromkeys(m.group(0).strip() for m in SENTENCE_RE.finditer(full_text)))[:8]
    res["dockets_found"] = dockets
    res["money_found"] = money
    res["sentences_found"] = sents
    res["mentions_finalized"] = bool(re.search(r"定讞|確定判決|判刑確定|有罪確定|駁回上訴確定", full_text))
    return res


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True, help="Output JSON report path")
    ap.add_argument("--csv-out", default="", help="Optional compact CSV output path")
    ap.add_argument("--workers", type=int, default=16)
    args = ap.parse_args()

    cases_by_id = {}
    with open(DATA / "cases_all_v4.csv", encoding="utf-8-sig") as f:
        for row in csv.DictReader(f):
            cases_by_id[row["case_id"]] = row

    items: list[dict] = []
    with open(DATA / "sources_all_v4.csv", encoding="utf-8-sig") as f:
        for row in csv.DictReader(f):
            cid = row["case_id"]
            c = cases_by_id.get(cid, {})
            items.append(
                {
                    "kind": "case_source",
                    "id": row["source_id"],
                    "parent_id": cid,
                    "publisher": row.get("publisher", ""),
                    "url": row["url"].strip(),
                    "ref_title": f"{c.get('case_title', '')} {row.get('title', '')}",
                    "case_tier": c.get("evidence_tier", ""),
                    "case_docket": c.get("docket_no", ""),
                }
            )

    with open(DATA / "signals_all_v2.csv", encoding="utf-8-sig") as f:
        for row in csv.DictReader(f):
            if row.get("source_url", "").strip():
                items.append(
                    {
                        "kind": "signal_source",
                        "id": row["signal_id"],
                        "parent_id": row["signal_id"],
                        "publisher": row.get("domain_category", ""),
                        "url": row["source_url"].strip(),
                        "ref_title": row.get("signal_title", ""),
                        "case_tier": row.get("evidence_tier", ""),
                        "case_docket": "",
                    }
                )
            if row.get("counter_source_url", "").strip():
                items.append(
                    {
                        "kind": "signal_counter",
                        "id": row["signal_id"] + "_COUNTER",
                        "parent_id": row["signal_id"],
                        "publisher": "counter",
                        "url": row["counter_source_url"].strip(),
                        "ref_title": row.get("signal_title", ""),
                        "case_tier": row.get("evidence_tier", ""),
                        "case_docket": "",
                    }
                )

    t0 = time.time()
    results = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=args.workers) as ex:
        for r in ex.map(fetch_one, items):
            results.append(r)

    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")

    if args.csv_out:
        csv_path = Path(args.csv_out)
        csv_path.parent.mkdir(parents=True, exist_ok=True)
        audit_date = time.strftime("%Y-%m-%d")
        fields = [
            "id", "kind", "parent_id", "http_status", "audit_status",
            "text_len", "keyword_overlap", "docket_count", "audited_at"
        ]
        with open(csv_path, "w", encoding="utf-8-sig", newline="") as f:
            w = csv.DictWriter(f, fieldnames=fields)
            w.writeheader()
            for r in results:
                st = r["http_status"]
                if st == 200 and not r["soft_404"]:
                    ast = "LIVE_200"
                elif st in (403, 401, 429):
                    ast = "BOT_BLOCKED"
                elif st in (404, 410) or r["soft_404"]:
                    ast = "DEAD_404"
                else:
                    ast = "OTHER_ERR"
                w.writerow({
                    "id": r["id"],
                    "kind": r["kind"],
                    "parent_id": r["parent_id"],
                    "http_status": st if st is not None else "",
                    "audit_status": ast,
                    "text_len": r["text_len"],
                    "keyword_overlap": round(r.get("keyword_overlap") or 0.0, 3),
                    "docket_count": len(r.get("dockets_found") or []),
                    "audited_at": audit_date,
                })
        print(f"Wrote compact audit CSV -> {csv_path}")

    # Summary stats
    total = len(results)
    ok_200 = [r for r in results if r["http_status"] == 200 and not r["soft_404"]]
    soft_404 = [r for r in results if r["http_status"] == 200 and r["soft_404"]]
    http_404 = [r for r in results if r["http_status"] in (404, 410)]
    http_403 = [r for r in results if r["http_status"] in (403, 401, 429)]
    other_err = [r for r in results if r not in ok_200 and r not in soft_404 and r not in http_404 and r not in http_403]
    low_overlap = [r for r in ok_200 if r["text_len"] >= 150 and r["keyword_overlap"] < 0.15]
    with_dockets = [r for r in ok_200 if r["dockets_found"]]
    a2_finalized = [
        r for r in ok_200
        if r["kind"] == "case_source" and r["case_tier"] == "A2_起訴或審理中" and r["mentions_finalized"]
    ]

    print(f"Audited {total} URLs in {time.time()-t0:.1f}s -> {out_path}")
    print(f"  OK (200, live): {len(ok_200)} ({len(ok_200)/total*100:.1f}%)")
    print(f"  Soft-404 (200 but error page): {len(soft_404)}")
    print(f"  HTTP 404/410 (dead): {len(http_404)}")
    print(f"  HTTP 403/401/429 (bot-blocked): {len(http_403)}")
    print(f"  Other HTTP/Network errors: {len(other_err)}")
    print(f"  OK but low keyword overlap (<0.15): {len(low_overlap)}")
    print(f"  Articles containing court docket numbers: {len(with_dockets)}")
    print(f"  A2 cases whose own source mentions 定讞/確定: {len(a2_finalized)}")


if __name__ == "__main__":
    main()
