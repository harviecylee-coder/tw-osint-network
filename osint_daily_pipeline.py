"""
台灣公開案件 OSINT 每日增量追蹤與防幻覺驗證腳本（v1.2 — Interactions API + 司法院 POST Token 驗證）
資料來源（全自動 3 軌）：
  1) 司法院開放資料 API（Auth / JList / JDoc，需設定司法院資料開放平臺帳號密碼）
  2) Google News RSS 繁體中文關鍵字自動檢索（免手動貼網址，使用 Python 內建 XML 解析器）
  3) data/seed_urls.txt（手動補充網址清單）

依賴套件（全數非中國維護）：requests, trafilatura, google-genai>=3.8.0
環境變數：
  GEMINI_API_KEY     必填（來自 GitHub Secrets 或本機 .env）
  GEMINI_MODEL       選填，預設 gemini-3.5-flash-lite（複雜長篇判決書可切換 gemini-helium）
  JUDICIAL_USER      選填，司法院資料開放平臺帳號（https://opendata.judicial.gov.tw/）
  JUDICIAL_PASSWORD  選填，司法院資料開放平臺密碼
  JUDICIAL_API_TOKEN 選填，直接提供司法院 API Token（若未提供則以帳密換取）
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import time
import xml.etree.ElementTree as ET
from datetime import datetime, timezone, timedelta
from pathlib import Path
from typing import Any
from urllib.parse import quote

import requests
import trafilatura
from google import genai

TAIPEI_TZ = timezone(timedelta(hours=8))
DATA_DIR = Path("data")
DATA_DIR.mkdir(parents=True, exist_ok=True)
SEEN_FILE = DATA_DIR / "osint_seen_ids.json"
PENDING_FILE = DATA_DIR / "pending_review.jsonl"
URL_QUEUE_FILE = DATA_DIR / "seed_urls.txt"

JUDICIAL_AUTH_API = "https://data.judicial.gov.tw/jdg/api/Auth"
JUDICIAL_LIST_API = "https://data.judicial.gov.tw/jdg/api/JList"
JUDICIAL_DOC_API = "https://data.judicial.gov.tw/jdg/api/JDoc"
JUDICIAL_PUBLIC_URL = "https://judgment.judicial.gov.tw/FJUD/data.aspx?ty=JD&id={jid}"
GOOGLE_NEWS_RSS_URL = "https://news.google.com/rss/search?q={q}&hl=zh-TW&gl=TW&ceid=TW:zh-Hant"

TARGET_KEYWORDS = (
    "國家安全法",
    "反滲透法",
    "國家機密保護法",
    "國家情報工作法",
    "陸海空軍刑法",
    "國家核心關鍵技術",
    "營業秘密法",
    "電信管理法",
    "發展組織",
    "為大陸地區",
    "境外敵對勢力",
    "受滲透來源",
    "外患",
    "退除給與",
)

# Google News RSS 每日自動檢索關鍵字（涵蓋軍事、基層、宮廟、政黨、媒體、科技竊密與關鍵基建）
RSS_SEARCH_QUERIES = (
    "共諜 國安法",
    "反滲透法 台灣",
    "統促黨 統戰",
    "宮廟 統戰 滲透",
    "里長 招待 旅遊 反滲透法",
    "發展組織 國家安全法 判決",
    "國家機密保護法 洩密 判刑",
    "現役 退役軍官 共諜",
    "地下匯兌 中國 國安法",
    "台辦 介選 政治獻金法",
    "地檢署 起訴 反滲透法",
    "最高法院 定讞 共諜",
    "國家核心關鍵技術 國安法 起訴",
    "營業秘密法 域外使用 中資 挖角",
    "權宜輪 海底電纜 斷纜 判刑",
    "虛擬貨幣 泰達幣 共諜 反滲透法",
    "小額放款 國軍 共諜 投降影片",
    "國會助理 立委助理 共諜 國安法",
    "新住民 同鄉會 反滲透法 起訴",
    "網紅 自媒體 統戰 資金 介選",
    "國家情報工作法 洩密 判刑",
    "共諜 追繳 退休金 停領月退俸",
)

SYSTEM_PROMPT = """你是一位嚴謹的台灣司法與公開來源情報（OSINT）結構化分析員。
請只依據提供的原文內容抽取事實，嚴禁臆測或補腦。
所有狀態必須明確歸屬（例如：判刑定讞、一審有罪、起訴指控、無罪確定、媒體報導）。
每一條 relation 的 evidence_quote 必須是原文中的「逐字連續短句」（80字以內），找不到就直接略過該條關係。
一律使用台灣繁體中文輸出。"""

RESPONSE_SCHEMA = {
    "type": "object",
    "properties": {
        "is_relevant": {"type": "boolean"},
        "case_title": {"type": "string"},
        "docket_no": {"type": "string"},
        "county": {"type": "string"},
        "service_branch": {"type": "string"},
        "amount_twd": {"type": "string"},
        "instance": {"type": "string"},
        "summary_neutral": {"type": "string"},
        "legal_statutes": {"type": "array", "items": {"type": "string"}},
        "tactic_tags": {"type": "array", "items": {"type": "string"}},
        "evidence_tier": {
            "type": "string",
            "enum": [
                "A1_判刑定讞",
                "A2_起訴或審理中",
                "A3_不起訴或無罪確定",
                "B_官方調查報告",
                "C_主流媒體報導",
                "D_待查證線索",
            ],
        },
        "entities": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "name": {"type": "string"},
                    "entity_type": {
                        "type": "string",
                        "enum": ["PERSON", "ORG_PARTY", "ORG_NGO", "ORG_GOV_MIL", "COMPANY", "MEDIA"],
                    },
                    "is_anonymous": {"type": "boolean"},
                },
                "required": ["name", "entity_type", "is_anonymous"],
            },
        },
        "relations": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "source_name": {"type": "string"},
                    "target_name": {"type": "string"},
                    "relation_type": {
                        "type": "string",
                        "enum": [
                            "招募吸收",
                            "交付情資",
                            "資金往來",
                            "指示操控",
                            "任職兼任",
                            "共同出訪",
                            "共同被告",
                            "公開聲援",
                            "組織隸屬",
                            "聲請解散",
                        ],
                    },
                    "rel_year": {"type": "integer"},
                    "evidence_quote": {"type": "string"},
                    "status_attribution": {"type": "string"},
                },
                "required": [
                    "source_name",
                    "target_name",
                    "relation_type",
                    "evidence_quote",
                    "status_attribution",
                ],
            },
        },
    },
    "required": ["is_relevant", "case_title", "summary_neutral", "evidence_tier", "relations"],
}


def sha256_12(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:12]


def normalize_for_match(text: str) -> str:
    """移除空白與常見標點，供 evidence_quote 嚴格比對。"""
    return re.sub(r"[\s，。、；：！？「」『』（）()\"'.,;:!?-]+", "", text or "")


def verify_evidence_quotes(extracted: dict[str, Any], raw_text: str) -> dict[str, Any]:
    """防幻覺閘門：原文找不到 evidence_quote 的連線直接丟棄。"""
    norm_raw = normalize_for_match(raw_text)
    verified, rejected = [], []
    for rel in extracted.get("relations", []):
        quote = normalize_for_match(rel.get("evidence_quote", ""))
        if len(quote) >= 6 and quote in norm_raw:
            verified.append(rel)
        else:
            rejected.append(rel)
    extracted["relations"] = verified
    extracted["rejected_relations_count"] = len(rejected)
    extracted["review_status"] = "needs_review" if rejected or not verified else "auto_passed"
    return extracted


def load_seen() -> list[str]:
    if SEEN_FILE.exists():
        return json.loads(SEEN_FILE.read_text(encoding="utf-8"))
    return []


def save_seen(seen: list[str], cap: int = 5000) -> None:
    SEEN_FILE.write_text(json.dumps(seen[-cap:], ensure_ascii=False, indent=2), encoding="utf-8")


def append_pending(record: dict[str, Any]) -> None:
    with open(PENDING_FILE, "a", encoding="utf-8") as f:
        f.write(json.dumps(record, ensure_ascii=False) + "\n")


def _get_judicial_token(session: requests.Session) -> str | None:
    """取得司法院資料開放平臺 API Token（6 小時效期）。"""
    direct_token = os.environ.get("JUDICIAL_API_TOKEN", "").strip()
    if direct_token:
        return direct_token

    user = os.environ.get("JUDICIAL_USER", "").strip()
    password = os.environ.get("JUDICIAL_PASSWORD", "").strip()
    if not user or not password:
        print(
            "[INFO] 未設定司法院資料開放平臺帳密（JUDICIAL_USER / JUDICIAL_PASSWORD），"
            "略過司法院裁判書 API（可至 https://opendata.judicial.gov.tw/ 申請後加入 GitHub Secrets）。"
        )
        return None

    try:
        resp = session.post(JUDICIAL_AUTH_API, json={"user": user, "password": password}, timeout=20)
        resp.raise_for_status()
        payload = resp.json()
        if isinstance(payload, dict) and payload.get("token"):
            return str(payload["token"]).strip()
        err_msg = payload.get("error", payload) if isinstance(payload, dict) else payload
        print(f"[WARN] 司法院 Auth 驗證失敗：{err_msg}")
    except Exception as exc:
        print(f"[WARN] 無法連線司法院 Auth API：{exc}")
    return None


def _extract_jids_from_jlist(payload: Any) -> list[str]:
    """解析司法院 JList 回傳的異動清單，支援多日批次陣列與單層物件格式。"""
    jids: list[str] = []
    if isinstance(payload, list):
        # 司法院 JList 常回傳 [{"date": "YYYY-MM-DD", "list": ["JID1", ...]}, ...]
        entries = sorted(
            payload,
            key=lambda x: str(x.get("date", "")) if isinstance(x, dict) else "",
            reverse=True,
        )
        for entry in entries:
            if isinstance(entry, str):
                jids.append(entry)
            elif isinstance(entry, dict):
                if isinstance(entry.get("list"), list):
                    jids.extend(str(x) for x in entry["list"] if x)
                elif entry.get("JID"):
                    jids.append(str(entry["JID"]))
    elif isinstance(payload, dict):
        raw_list = payload.get("list") or payload.get("JID") or []
        for item in raw_list:
            jid = item if isinstance(item, str) else str(item.get("JID", "")) if isinstance(item, dict) else ""
            if jid:
                jids.append(jid)
    return jids


def fetch_judicial_recent(session: requests.Session, seen_set: set[str], max_docs: int = 20) -> list[dict]:
    """抓取司法院開放資料異動清單（POST + Token 驗證），篩選目標法條裁判書。"""
    results: list[dict] = []
    token = _get_judicial_token(session)
    if not token:
        return results

    try:
        resp = session.post(JUDICIAL_LIST_API, json={"token": token}, timeout=20)
        resp.raise_for_status()
        payload = resp.json()
        if isinstance(payload, dict) and payload.get("error"):
            print(f"[WARN] 司法院 JList API 回傳錯誤：{payload['error']}")
            return results
        jids = _extract_jids_from_jlist(payload)
    except Exception as exc:
        print(f"[WARN] 無法取得司法院 JList API：{exc}")
        return results

    checked = 0
    for jid in jids:
        if not jid or jid in seen_set or checked >= max_docs:
            continue
        checked += 1
        try:
            doc_resp = session.post(JUDICIAL_DOC_API, json={"token": token, "j": jid}, timeout=20)
            if doc_resp.status_code != 200:
                continue
            doc_json = doc_resp.json()
            if isinstance(doc_json, dict) and doc_json.get("error"):
                print(f"[WARN] 司法院 JDoc 略過 {jid}：{doc_json['error']}")
                continue
            full_text = str(doc_json.get("JFULL", ""))
            if any(kw in full_text for kw in TARGET_KEYWORDS):
                results.append(
                    {
                        "source_id": f"JDOC-{sha256_12(jid)}",
                        "source_type": "JUDICIAL_DOC",
                        "publisher": "司法院開放資料",
                        "title": str(doc_json.get("JTITLE", jid)),
                        "url": JUDICIAL_PUBLIC_URL.format(jid=quote(jid, safe="")),
                        "text": full_text[:18000],
                        "dedup_key": jid,
                    }
                )
        except Exception as exc:
            print(f"[WARN] 略過 JID {jid}：{exc}")
        time.sleep(1.0)
    return results


def fetch_google_news_rss(
    session: requests.Session,
    seen_set: set[str],
    per_query_cap: int = 3,
    total_cap: int = 12,
) -> list[dict]:
    """自動檢索 Google News 繁中 RSS 關鍵字新聞，去雜訊後加入待處理清單。"""
    results: list[dict] = []
    local_keys: set[str] = set()

    for query in RSS_SEARCH_QUERIES:
        if len(results) >= total_cap:
            break
        rss_url = GOOGLE_NEWS_RSS_URL.format(q=quote(query))
        try:
            resp = session.get(rss_url, timeout=20)
            if resp.status_code != 200:
                print(f"[WARN] RSS HTTP {resp.status_code}：{query}")
                continue
            root = ET.fromstring(resp.content)
        except Exception as exc:
            print(f"[WARN] RSS 查詢失敗（{query}）：{exc}")
            continue

        added_for_q = 0
        for item in root.findall("./channel/item"):
            if added_for_q >= per_query_cap or len(results) >= total_cap:
                break
            title = (item.findtext("title") or "").strip()
            link = (item.findtext("link") or "").strip()
            pub_date = (item.findtext("pubDate") or "").strip()
            desc = re.sub(r"<[^>]+>", "", (item.findtext("description") or "")).strip()
            source_name = (item.findtext("source") or "Google News RSS").strip()

            if not link:
                continue
            dedup_key = f"RSS-{sha256_12(title or link)}"
            if dedup_key in seen_set or dedup_key in local_keys:
                continue

            # 嘗試抓原文內文；若因 Google News 跳轉限制失敗，退回使用標題與摘要建立線索
            body_text = ""
            try:
                downloaded = trafilatura.fetch_url(link)
                if downloaded:
                    extracted = trafilatura.extract(
                        downloaded,
                        include_comments=False,
                        include_tables=False,
                    )
                    if extracted and len(extracted) >= 80:
                        body_text = extracted
            except Exception:
                pass

            final_text = body_text or f"{title}\n{desc}".strip()
            if len(final_text) < 20:
                continue

            local_keys.add(dedup_key)
            results.append(
                {
                    "source_id": dedup_key,
                    "source_type": "NEWS_PRIMARY" if body_text else "NEWS_RSS_SNIPPET",
                    "publisher": source_name,
                    "title": title,
                    "published_date": pub_date,
                    "url": link,
                    "text": final_text[:16000],
                    "dedup_key": dedup_key,
                }
            )
            added_for_q += 1
            time.sleep(1.0)
        time.sleep(1.5)
    return results


def _load_backfill_meta() -> dict[str, dict[str, str]]:
    """載入 wayback_backfill.py 產出的標題與媒體來源，供跳轉受限網址退回使用。"""
    meta_map: dict[str, dict[str, str]] = {}
    bf_csv = DATA_DIR / "backfill_candidates.csv"
    if not bf_csv.exists():
        return meta_map
    import csv

    with open(bf_csv, encoding="utf-8-sig") as f:
        for row in csv.DictReader(f):
            for col in ("archive_url", "original_url"):
                u = (row.get(col) or "").strip()
                if u:
                    meta_map[u] = row
    return meta_map


def fetch_url_queue(seen_set: set[str], max_urls: int = 25) -> list[dict]:
    """從 data/seed_urls.txt 批次抓取新聞或公告頁，使用 trafilatura 去雜訊。"""
    if not URL_QUEUE_FILE.exists():
        return []
    bf_meta = _load_backfill_meta()
    urls = [u.strip() for u in URL_QUEUE_FILE.read_text(encoding="utf-8").splitlines() if u.strip() and not u.startswith("#")]
    results = []
    for url in urls:
        key = sha256_12(url)
        if key in seen_set or len(results) >= max_urls:
            continue
        row = bf_meta.get(url)
        text = ""
        title = url
        publisher = ""
        pub_date = ""
        if url.startswith("https://news.google.com/rss/articles/") and row and len((row.get("title") or "").strip()) >= 15:
            downloaded = None
        else:
            downloaded = trafilatura.fetch_url(url)
        if downloaded:
            extracted_json = trafilatura.extract(
                downloaded,
                output_format="json",
                include_comments=False,
                include_tables=False,
            )
            if extracted_json:
                meta = json.loads(extracted_json)
                text = (meta.get("text") or "").strip()
                title = (meta.get("title") or "").strip() or title
                publisher = (meta.get("hostname") or "").strip()
                pub_date = (meta.get("date") or "").strip()

        if len(text) < 80:
            if row and len((row.get("title") or "").strip()) >= 15:
                title = row["title"].strip()
                publisher = (row.get("domain") or "Google News Backfill").strip()
                pub_date = (row.get("published_date") or "").strip()
                text = f"{title}\n（回溯日期：{pub_date}；關鍵字：{row.get('keyword', '')}；來源：{publisher}）"
                source_type = "NEWS_RSS_SNIPPET"
            else:
                print(f"[WARN] 無法下載或內文過短：{url}")
                continue
        else:
            source_type = "NEWS_PRIMARY"

        results.append(
            {
                "source_id": f"NEWS-{key}",
                "source_type": source_type,
                "publisher": publisher,
                "title": title,
                "published_date": pub_date,
                "url": url,
                "text": text[:16000],
                "dedup_key": key,
            }
        )
        time.sleep(1.2)
    return results


def extract_with_gemini(client: genai.Client, model_name: str, doc: dict) -> dict[str, Any]:
    prompt = f"標題：{doc['title']}\n來源：{doc['publisher']}\n\n正文：\n{doc['text']}"
    interaction = client.interactions.create(
        model=model_name,
        system_instruction=SYSTEM_PROMPT,
        input=prompt,
        response_format={
            "type": "text",
            "mime_type": "application/json",
            "schema": RESPONSE_SCHEMA,
        },
        store=False,
    )
    if not interaction.output_text:
        raise ValueError("Gemini Interactions API 回傳空內容")
    return json.loads(interaction.output_text)


def main() -> None:
    api_key = os.environ.get("GEMINI_API_KEY", "").strip()
    if not api_key:
        raise SystemExit("缺少環境變數 GEMINI_API_KEY")
    model_name = os.environ.get("GEMINI_MODEL", "").strip() or "gemini-3.5-flash-lite"
    max_urls = int(os.environ.get("OSINT_MAX_URLS", "25"))
    rss_total_cap = int(os.environ.get("OSINT_RSS_TOTAL_CAP", "15"))

    seen = load_seen()
    seen_set = set(seen)
    session = requests.Session()
    session.headers.update({"User-Agent": "TW-OSINT-ResearchBot/1.2 (personal academic use)"})
    client = genai.Client(api_key=api_key)

    judicial_docs = fetch_judicial_recent(session, seen_set)
    rss_docs = fetch_google_news_rss(session, seen_set, total_cap=rss_total_cap)
    queue_docs = fetch_url_queue(seen_set, max_urls=max_urls)
    docs = judicial_docs + rss_docs + queue_docs

    print(
        f"[INFO] 待處理文件：{len(docs)} 筆"
        f"（司法院 {len(judicial_docs)} / RSS {len(rss_docs)} / 手動與回溯清單 {len(queue_docs)}，模型：{model_name}）"
    )

    now_str = datetime.now(TAIPEI_TZ).isoformat(timespec="seconds")
    saved = 0
    for doc in docs:
        try:
            raw_out = extract_with_gemini(client, model_name, doc)
            verified = verify_evidence_quotes(raw_out, doc["text"])
            seen.append(doc["dedup_key"])
            seen_set.add(doc["dedup_key"])
            if verified.get("is_relevant"):
                append_pending(
                    {
                        "retrieved_at": now_str,
                        "source_id": doc["source_id"],
                        "source_type": doc["source_type"],
                        "publisher": doc["publisher"],
                        "title": doc["title"],
                        "url": doc["url"],
                        "url_hash": sha256_12(doc["url"]),
                        "model": model_name,
                        "extraction": verified,
                    }
                )
                saved += 1
        except Exception as exc:
            print(f"[ERR] 處理 {doc['title']} 失敗：{exc}")
        time.sleep(1.5)

    save_seen(seen)
    print(f"[DONE] 完成！寫入待人工複核佇列：{saved} 筆 → {PENDING_FILE}")


if __name__ == "__main__":
    main()
