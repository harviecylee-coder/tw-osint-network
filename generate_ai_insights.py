"""
TW-OSINT 動態 AI 戰略推理生成器（v1.0 — 雙軌自動洞見引擎之 Track 2）
職責：
  1. 計算 data/cases_all_v4.csv 與 data/signals_all_v2.csv 的確定性內容指紋（SHA-256）。
  2. 若主庫資料未異動且未帶 --force，自動跳過 API 呼叫以節省額度。
  3. 當主庫異動（新增／更新核實案件）或手動觸發時，將精簡統計摘要、Fisher 敏感度檢定、
     近期 90 天動態與最新案件清單送交 Gemini Interactions API，要求輸出嚴格 JSON 結構。
  4. 執行反幻覺後驗閘門（驗證每個 cited_case_ids 皆真實存在於主庫、欄位完整），
     通過後原子寫入 data/ai_insights.json，供 build_report.py 渲染為獨立 AI 簡報區。
  5. 嚴格區隔知識論防線：本腳本永不覆寫人工核定之「● 實證」與「◐ 推論」主幹。

環境變數：
  GEMINI_API_KEY         必填（缺少時以警告略過並保留舊版 JSON，不中斷排程建置）
  GEMINI_INSIGHTS_MODEL  選填，預設 gemini-helium（失敗時自動降級嘗試 gemini-3.5-flash-lite）
  GEMINI_MODEL           選填，若未設 GEMINI_INSIGHTS_MODEL 時採用
"""
from __future__ import annotations

import argparse
import collections
import csv
import hashlib
import json
import math
import os
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

TAIPEI_TZ = timezone(timedelta(hours=8))
DATA_DIR = Path("data")
CASES_PATH = DATA_DIR / "cases_all_v4.csv"
SIGNALS_PATH = DATA_DIR / "signals_all_v2.csv"
PENDING_PATH = DATA_DIR / "pending_review.jsonl"
OUT_PATH = DATA_DIR / "ai_insights.json"

SYSTEM_PROMPT = """你是一位嚴謹的台灣國安司法與公開來源情報（OSINT）首席方法論分析師。
你的任務是閱讀系統剛計算完成的「最新統計快照、Fisher 敏感度檢定與近期案件清單」，產出一份結構化、克制且可稽核的動態情勢簡報。
資料涵蓋 2000–2026 年陳水扁（2000-2008_陳時期）、馬英九（2008-2016_馬時期）、蔡英文（2016-2024_蔡時期）、賴清德（2024-2026_賴時期）四任政府，另有始發與結案跨越政權交替之「跨時期」案件；請兼顧近期動態與 2000 年以來的長期演化脈絡。

必須嚴格遵守以下知識論紀律：
1. 一律使用台灣繁體中文，語氣客觀、審慎、精煉，避免情緒性或誇大字眼。
2. 嚴守無罪推定：標記為 A2_起訴或審理中 的案件與 disputed 訊號只能寫「檢方指控／審理中／涉案」，絕不可寫成已定罪；標記為 A3_不起訴或無罪確定 的案件須承認舉證不足或無罪結果。
3. 禁止編造任何案號或案件編號：所有 cited_case_ids 必須嚴格選自輸入清單中實際存在的 CASE-YYYY-NNN，不得杜撰。
4. 嚴禁犯法制創設謬誤：反滲透法於 2020 年 1 月施行，陳／馬時期 0% 屬結構性零，不可據此推論早期完全無介選；2000–2008 年新聞數位庫存較稀疏，早期案量偏低可能反映資料可得性而非實際滲透強度；亦不可把「累計起訴中已定讞比例」直接當作最終結案定罪率（須留意右截斷）。
5. 必須提出具建設性的「反證／競爭假說」（如執法密度變化、選舉週期檢舉潮、媒體近因偏誤、司法審理時滯），協助讀者避免過度推論。
6. 嚴守政黨中立與防生態謬誤：藍、綠、白主流政黨皆存在個別黨員、幕僚或候選人涉案暴露，嚴禁將個人節點涉案過度推論為任何主流政黨整體「賣台」或「成為代理人」，須明確區隔個別人員違法與組織核心系統性涉案；對於外商設備商營業秘密案（如東京威力科創案），亦須明確區隔其與中共情治指揮案之性質差異。
7. 區辨「前導統戰鋪網」與「司法爆發時差」：宮廟（2009 媽祖週、2014 兩岸交流基地、2018 宗教局併統戰部）與里長（2015 平潭交流、2016 北市百名里長赴滬、2017 一代一線、2019 社區助理開罰）皆有長達 10–16 年的前導統戰訊號，至 2020《反滲透法》與 2022《國安法》核心技術修法後才大規模進入檢調偵審；解讀 2023–2026 案量攀升時須兼顧此一歷史前導與法制時差。"""

INSIGHTS_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "executive_brief": {
            "type": "string",
            "description": "100至170字之當期整體情勢摘要，須精準引用輸入數據與近期脈動。",
        },
        "emerging_patterns": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "title": {"type": "string", "description": "12至22字之趨勢標題"},
                    "epistemic_level": {
                        "type": "string",
                        "enum": ["推論", "待驗"],
                    },
                    "analysis": {
                        "type": "string",
                        "description": "80至160字之結構化推理，須區分定讞與審理中狀態。",
                    },
                    "cited_case_ids": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": "1至4個確實存在於輸入清單的 CASE-YYYY-NNN 編號。",
                    },
                },
                "required": ["title", "epistemic_level", "analysis", "cited_case_ids"],
            },
        },
        "watch_indicators": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "indicator": {"type": "string", "description": "觀測指標名稱"},
                    "trigger_condition": {"type": "string", "description": "何種具體司法或公開訊號出現時代表趨勢驗證或反轉"},
                    "rationale": {"type": "string", "description": "45至95字之簡短理由"},
                },
                "required": ["indicator", "trigger_condition", "rationale"],
            },
        },
        "counter_hypotheses": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "angle": {"type": "string", "description": "替代假說或偏差來源名稱"},
                    "explanation": {"type": "string", "description": "50至110字說明此因子如何影響數據解讀"},
                },
                "required": ["angle", "explanation"],
            },
        },
        "confidence_note": {
            "type": "string",
            "description": "40至90字之知識論免責與資料邊界聲明。",
        },
    },
    "required": [
        "executive_brief",
        "emerging_patterns",
        "watch_indicators",
        "counter_hypotheses",
        "confidence_note",
    ],
}


def read_csv_safe(path: Path) -> list[dict[str, str]]:
    if not path.exists():
        return []
    with open(path, encoding="utf-8-sig") as f:
        return list(csv.DictReader(f))


def count_pending(path: Path) -> int:
    if not path.exists():
        return 0
    return sum(1 for line in path.read_text(encoding="utf-8").splitlines() if line.strip())


def compute_fingerprint(cases: list[dict[str, str]], signals: list[dict[str, str]]) -> str:
    h = hashlib.sha256()
    for c in sorted(cases, key=lambda x: x.get("case_id", "")):
        row = "|".join(
            [
                c.get("case_id", ""),
                c.get("era_period", ""),
                c.get("incident_start_year", ""),
                c.get("disclosure_date", ""),
                c.get("evidence_tier", ""),
                c.get("tactic_tags", ""),
                c.get("legal_statutes", ""),
                c.get("judicial_outcome", ""),
            ]
        )
        h.update(row.encode("utf-8"))
        h.update(b"\n")
    for s in sorted(signals, key=lambda x: x.get("signal_id", "")):
        row = "|".join(
            [
                s.get("signal_id", ""),
                s.get("first_reported_date", ""),
                s.get("dispute_status", ""),
                s.get("promoted_case_id", ""),
                s.get("signal_title", ""),
            ]
        )
        h.update(row.encode("utf-8"))
        h.update(b"\n")
    return h.hexdigest()[:16]


def fisher_exact_two_sided(a: int, b: int, c: int, d: int) -> float:
    row1, row2, col1, total = a + b, c + d, a + c, a + b + c + d
    if total == 0 or row1 == 0 or row2 == 0 or col1 == 0 or col1 == total:
        return 1.0

    def prob(x: int) -> float:
        return (math.comb(row1, x) * math.comb(row2, col1 - x)) / math.comb(total, col1)

    p_obs = prob(a)
    lo = max(0, col1 - row2)
    hi = min(row1, col1)
    return sum(prob(x) for x in range(lo, hi + 1) if prob(x) <= p_obs + 1e-12)


def build_evidence_snapshot(
    cases: list[dict[str, str]],
    signals: list[dict[str, str]],
    pending_cnt: int,
) -> dict[str, Any]:
    cases_sorted = sorted(cases, key=lambda c: c.get("disclosure_date", ""), reverse=True)
    latest_date_str = cases_sorted[0].get("disclosure_date", "") if cases_sorted else ""
    cutoff_90 = ""
    if len(latest_date_str) == 10:
        try:
            dt = datetime.strptime(latest_date_str, "%Y-%m-%d")
            cutoff_90 = (dt - timedelta(days=90)).strftime("%Y-%m-%d")
        except ValueError:
            cutoff_90 = ""

    recent_90 = [c for c in cases_sorted if cutoff_90 and c.get("disclosure_date", "") >= cutoff_90]
    era_counts = dict(collections.Counter(c.get("era_period", "") for c in cases))
    tier_counts = dict(collections.Counter(c.get("evidence_tier", "") for c in cases))
    tactic_counts = collections.Counter()
    recent_tactics = collections.Counter()
    start_year_counts = collections.Counter()
    pairs = collections.Counter()

    for c in cases:
        sy = (c.get("incident_start_year") or "").strip()
        if sy.isdigit():
            start_year_counts[sy] += 1
        ts = sorted({t.strip() for t in (c.get("tactic_tags") or "").split(";") if t.strip()})
        for t in ts:
            tactic_counts[t] += 1
            if c in recent_90:
                recent_tactics[t] += 1
        for i in range(len(ts)):
            for j in range(i + 1, len(ts)):
                pairs[(ts[i], ts[j])] += 1

    # Fisher sensitivity summary (Pre-2016 Chen+Ma vs Post-2016 Tsai+Lai)
    ma_all = [c for c in cases if c.get("era_period") in ("2000-2008_陳時期", "2008-2016_馬時期")]
    post_all = [c for c in cases if c.get("era_period") in ("2016-2024_蔡時期", "2024-2026_賴時期")]
    ma_ex = [c for c in ma_all if c.get("evidence_tier") != "A3_不起訴或無罪確定"]
    post_ex = [c for c in post_all if c.get("evidence_tier") != "A3_不起訴或無罪確定"]

    fisher_summary = []
    for lbl, fn, struct_zero in [
        ("社團滲透", lambda c: "社團滲透" in (c.get("tactic_tags") or ""), False),
        ("介選金流", lambda c: "介選金流" in (c.get("tactic_tags") or ""), False),
        ("情報蒐集", lambda c: "情報蒐集" in (c.get("tactic_tags") or ""), False),
        ("國安法適用", lambda c: "國家安全法" in (c.get("legal_statutes") or ""), False),
        ("反滲透法適用(2020新法結構性零)", lambda c: "反滲透法" in (c.get("legal_statutes") or ""), True),
        ("發展組織", lambda c: "發展組織" in (c.get("tactic_tags") or ""), False),
        ("退役背景", lambda c: "退役" in (c.get("case_title", "") + c.get("summary_neutral", "") + c.get("judicial_outcome", "")), False),
    ]:
        a1 = sum(1 for c in ma_all if fn(c))
        c1 = sum(1 for c in post_all if fn(c))
        p_all = round(fisher_exact_two_sided(a1, len(ma_all) - a1, c1, len(post_all) - c1), 4)
        a2 = sum(1 for c in ma_ex if fn(c))
        c2 = sum(1 for c in post_ex if fn(c))
        p_ex = round(fisher_exact_two_sided(a2, len(ma_ex) - a2, c2, len(post_ex) - c2), 4)
        fisher_summary.append(
            {
                "metric": lbl,
                "structural_zero": struct_zero,
                "all": f"{a1}/{len(ma_all)} -> {c1}/{len(post_all)} (p={p_all})",
                "excl_a3": f"{a2}/{len(ma_ex)} -> {c2}/{len(post_ex)} (p={p_ex})",
            }
        )

    latest_cases_compact = [
        {
            "case_id": c.get("case_id", ""),
            "title": c.get("case_title", ""),
            "era": c.get("era_period", ""),
            "start_year": c.get("incident_start_year", ""),
            "disclosure_date": c.get("disclosure_date", ""),
            "tier": c.get("evidence_tier", ""),
            "tactics": c.get("tactic_tags", ""),
            "statutes": c.get("legal_statutes", ""),
            "outcome": (c.get("judicial_outcome") or "")[:90],
        }
        for c in cases_sorted[:24]
    ]

    def _compact(c: dict[str, str]) -> dict[str, str]:
        return {
            "case_id": c.get("case_id", ""),
            "title": c.get("case_title", ""),
            "era": c.get("era_period", ""),
            "start_year": c.get("incident_start_year", ""),
            "disclosure_date": c.get("disclosure_date", ""),
            "tier": c.get("evidence_tier", ""),
            "tactics": c.get("tactic_tags", ""),
        }

    latest_ids = {c["case_id"] for c in latest_cases_compact}
    early_origin_cases = [
        _compact(c)
        for c in sorted(cases, key=lambda x: (x.get("incident_start_year", ""), x.get("disclosure_date", "")))
        if (c.get("incident_start_year") or "").isdigit()
        and int(c["incident_start_year"]) <= 2007
        and c.get("case_id") not in latest_ids
    ][:24]

    recent_signals_compact = [
        {
            "signal_id": s.get("signal_id", ""),
            "date": s.get("first_reported_date", ""),
            "status": s.get("dispute_status", ""),
            "domain": s.get("domain_category", ""),
            "title": s.get("signal_title", ""),
            "promoted_case_id": s.get("promoted_case_id", ""),
        }
        for s in sorted(signals, key=lambda x: x.get("first_reported_date", ""), reverse=True)[:10]
    ]

    precursor_signals_compact = [
        {
            "signal_id": s.get("signal_id", ""),
            "date": s.get("first_reported_date", ""),
            "domain": s.get("domain_category", ""),
            "title": s.get("signal_title", ""),
            "promoted_case_id": s.get("promoted_case_id", ""),
        }
        for s in sorted(signals, key=lambda x: x.get("first_reported_date", ""))
        if (s.get("first_reported_date") or "") < "2024-05-20"
    ]

    signals_by_era = {
        "2000-2008_陳時期": sum(1 for s in signals if (s.get("first_reported_date") or "") < "2008-05-20"),
        "2008-2016_馬時期": sum(1 for s in signals if "2008-05-20" <= (s.get("first_reported_date") or "") < "2016-05-20"),
        "2016-2024_蔡時期": sum(1 for s in signals if "2016-05-20" <= (s.get("first_reported_date") or "") < "2024-05-20"),
        "2024-2026_賴時期": sum(1 for s in signals if (s.get("first_reported_date") or "") >= "2024-05-20"),
    }

    try:
        from osint_model import compute_osint_model

        _m = compute_osint_model(cases, signals)
        latency_mwu = _m["precursor_stats"]["mwu_trad_vs_emerg"]
        domain_counts_v8 = _m["counts"]
    except Exception:
        latency_mwu = {}
        domain_counts_v8 = {}

    return {
        "as_of_disclosure_date": latest_date_str,
        "total_cases": len(cases),
        "total_signals": len(signals),
        "signals_by_era": signals_by_era,
        "domain_counts_v8": domain_counts_v8,
        "empirical_incubation_latency_mwu": latency_mwu,
        "pending_review_count": pending_cnt,
        "era_counts": era_counts,
        "tier_counts": tier_counts,
        "top_start_years": dict(start_year_counts.most_common(6)),
        "tactic_counts": dict(tactic_counts.most_common()),
        "target_domains_note": "涵蓋國軍軍情、府院國會、基層里長宮廟、政黨媒體與半導體核心關鍵技術／海纜基礎設施；並涵蓋五大領域 2003–2024 完整前導統戰與法制轉折訊號",
        "top_cooccurrence_pairs": [
            {"pair": f"{a}+{b}", "count": cnt} for (a, b), cnt in pairs.most_common(6)
        ],
        "recent_90d": {
            "cutoff_date": cutoff_90,
            "count": len(recent_90),
            "tier_counts": dict(collections.Counter(c.get("evidence_tier", "") for c in recent_90)),
            "top_tactics": dict(recent_tactics.most_common(5)),
            "case_ids": [c.get("case_id", "") for c in recent_90],
        },
        "coverage_period": "2000-2026",
        "era_definitions": {
            "2000-2008_陳時期": "始發年<=2007 且 揭露/結案 < 2008-05-20",
            "2008-2016_馬時期": "2008<=始發年<=2015 且 揭露/結案 < 2016-05-20",
            "2016-2024_蔡時期": "始發年>=2016 且 揭露/結案 < 2024-05-20",
            "2024-2026_賴時期": "始發年>=2016 且 揭露/結案 >= 2024-05-20",
            "跨時期": "始發後跨越政權交替才揭露/結案",
        },
        "fisher_comparison": "陳+馬（2000–2016）vs 蔡+賴（2016–2026）",
        "fisher_sensitivity": fisher_summary,
        "latest_24_cases": latest_cases_compact,
        "early_origin_cases_2000_2007": early_origin_cases,
        "precursor_signals_2003_2024": precursor_signals_compact,
        "latest_10_signals": recent_signals_compact,
    }


def validate_and_sanitize(raw: dict[str, Any], valid_case_ids: set[str]) -> tuple[dict[str, Any], dict[str, Any]]:
    """後驗防幻覺閘門：過濾任何不存在於主庫的 CASE ID，確認必要結構完整。"""
    stripped_ids: list[str] = []
    valid_cited_total = 0

    brief = str(raw.get("executive_brief") or "").strip()
    if len(brief) < 30:
        raise ValueError("executive_brief 內容過短或為空")

    patterns = []
    for item in (raw.get("emerging_patterns") or [])[:4]:
        if not isinstance(item, dict):
            continue
        title = str(item.get("title") or "").strip()
        analysis = str(item.get("analysis") or "").strip()
        ep = str(item.get("epistemic_level") or "推論").strip()
        if ep not in ("推論", "待驗"):
            ep = "推論"
        cited = []
        for cid in item.get("cited_case_ids") or []:
            cid_s = str(cid).strip()
            if cid_s in valid_case_ids:
                if cid_s not in cited:
                    cited.append(cid_s)
                    valid_cited_total += 1
            elif cid_s:
                stripped_ids.append(cid_s)
        if title and analysis:
            patterns.append(
                {
                    "title": title,
                    "epistemic_level": ep,
                    "analysis": analysis,
                    "cited_case_ids": cited[:4],
                }
            )

    if len(patterns) < 2:
        raise ValueError("emerging_patterns 有效條目不足 2 筆")

    watches = []
    for item in (raw.get("watch_indicators") or [])[:4]:
        if not isinstance(item, dict):
            continue
        ind = str(item.get("indicator") or "").strip()
        trig = str(item.get("trigger_condition") or "").strip()
        rat = str(item.get("rationale") or "").strip()
        if ind and (trig or rat):
            watches.append({"indicator": ind, "trigger_condition": trig, "rationale": rat})

    counters = []
    for item in (raw.get("counter_hypotheses") or [])[:3]:
        if not isinstance(item, dict):
            continue
        ang = str(item.get("angle") or "").strip()
        exp = str(item.get("explanation") or "").strip()
        if ang and exp:
            counters.append({"angle": ang, "explanation": exp})

    conf_note = str(raw.get("confidence_note") or "").strip() or (
        "本區為依據當前正式庫統計快照自動生成之 AI 動態推估，僅供情勢追蹤參考，不取代法院終審認定。"
    )

    cleaned = {
        "executive_brief": brief,
        "emerging_patterns": patterns[:3],
        "watch_indicators": watches[:3],
        "counter_hypotheses": counters[:2],
        "confidence_note": conf_note,
    }
    report = {
        "valid_cited_ids_count": valid_cited_total,
        "stripped_invalid_ids": stripped_ids,
        "passed": True,
    }
    return cleaned, report


def call_gemini_insights(snapshot: dict[str, Any], api_key: str, candidate_models: list[str]) -> tuple[dict[str, Any], str]:
    from google import genai

    client = genai.Client(api_key=api_key)
    user_prompt = (
        "以下是 TW-OSINT 台灣國安與滲透公開司法案件資料庫的最新統計快照與近期案件清單（JSON）。\n"
        "請嚴格依據這些實證數字與案號，產出：\n"
        "1) 1 段當期整體情勢摘要（executive_brief）\n"
        "2) 3 項當前最值得注意的新興／演變型態（emerging_patterns，每項引用 1–4 個真實存在的 CASE-* 編號；其中至少 1 項須連結 2000–2008 陳時期始發案件與近期型態的長期演化）\n"
        "3) 3 項後續關鍵觀測指標與觸發條件（watch_indicators）\n"
        "4) 2 項重要的反證／競爭假說（counter_hypotheses）\n"
        "5) 1 句知識論邊界聲明（confidence_note）\n\n"
        f"統計快照 JSON：\n{json.dumps(snapshot, ensure_ascii=False, indent=2)}"
    )

    last_exc: Exception | None = None
    for model_name in candidate_models:
        try:
            print(f"[INFO] 呼叫 Gemini Interactions API（模型：{model_name}）生成動態戰略簡報...")
            interaction = client.interactions.create(
                model=model_name,
                system_instruction=SYSTEM_PROMPT,
                input=user_prompt,
                response_format={
                    "type": "text",
                    "mime_type": "application/json",
                    "schema": INSIGHTS_SCHEMA,
                },
                store=False,
            )
            if not interaction.output_text:
                raise ValueError("Gemini Interactions API 回傳空內容")
            return json.loads(interaction.output_text), model_name
        except Exception as exc:
            print(f"[WARN] 模型 {model_name} 呼叫失敗：{exc}")
            last_exc = exc
    raise RuntimeError(f"所有候選 Gemini 模型皆呼叫失敗：{last_exc}")


def main() -> None:
    parser = argparse.ArgumentParser(description="TW-OSINT 動態 AI 戰略推理生成器")
    parser.add_argument("--force", action="store_true", help="忽略資料指紋快取，強制重新呼叫 Gemini 生成")
    parser.add_argument("--dry-run", action="store_true", help="僅計算指紋與快照摘要，不呼叫 API 亦不寫檔")
    parser.add_argument("--strict", action="store_true", help="API 失敗或缺少金鑰時回傳非零結束碼")
    args = parser.parse_args()

    cases = read_csv_safe(CASES_PATH)
    signals = read_csv_safe(SIGNALS_PATH)
    pending_cnt = count_pending(PENDING_PATH)
    if not cases:
        print("[WARN] 找不到主庫案件 cases_all_v4.csv，略過生成。")
        return

    fingerprint = compute_fingerprint(cases, signals)
    valid_case_ids = {c.get("case_id", "") for c in cases if c.get("case_id")}
    snapshot = build_evidence_snapshot(cases, signals, pending_cnt)

    if args.dry_run:
        print(f"[DRY-RUN] fingerprint={fingerprint}, cases={len(cases)}, recent_90d={snapshot['recent_90d']['count']}")
        print(json.dumps(snapshot["recent_90d"], ensure_ascii=False, indent=2))
        return

    # Smart change detection: skip API call when fingerprint matches an existing valid Gemini briefing
    if not args.force and OUT_PATH.exists():
        try:
            existing = json.loads(OUT_PATH.read_text(encoding="utf-8"))
            if (
                existing.get("dataset_fingerprint") == fingerprint
                and existing.get("status") == "ok"
                and existing.get("engine") == "gemini"
            ):
                print(
                    f"[SKIP] 主庫資料未異動（fingerprint={fingerprint}，{len(cases)} 案），"
                    f"沿用 {existing.get('generated_at')} 生成之 AI 簡報。"
                )
                return
        except Exception:
            pass

    api_key = os.environ.get("GEMINI_API_KEY", "").strip()
    if not api_key:
        msg = "[WARN] 未設定 GEMINI_API_KEY，保留既有 data/ai_insights.json（待 GitHub Actions 排程補跑）。"
        print(msg)
        if args.strict:
            sys.exit(1)
        return

    primary_model = (
        os.environ.get("GEMINI_INSIGHTS_MODEL", "").strip()
        or os.environ.get("GEMINI_MODEL", "").strip()
        or "gemini-helium"
    )
    candidates = [primary_model]
    for fallback in ("gemini-helium", "gemini-3.5-flash-lite"):
        if fallback not in candidates:
            candidates.append(fallback)

    try:
        raw_out, used_model = call_gemini_insights(snapshot, api_key, candidates)
        cleaned, val_report = validate_and_sanitize(raw_out, valid_case_ids)
        now_ts = datetime.now(TAIPEI_TZ).strftime("%Y-%m-%d %H:%M CST")
        payload = {
            "schema_version": "1.0",
            "status": "ok",
            "engine": "gemini",
            "model": used_model,
            "generated_at": now_ts,
            "dataset_fingerprint": fingerprint,
            "case_count": len(cases),
            "signal_count": len(signals),
            "pending_count": pending_cnt,
            "latest_disclosure_date": snapshot["as_of_disclosure_date"],
            "recent_90d_count": snapshot["recent_90d"]["count"],
            "validation": val_report,
            "insights": cleaned,
        }
        tmp_path = OUT_PATH.with_suffix(".json.tmp")
        tmp_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        tmp_path.replace(OUT_PATH)
        print(
            f"[DONE] 已寫入 {OUT_PATH}（model={used_model}｜fingerprint={fingerprint}｜"
            f"有效引用案號 {val_report['valid_cited_ids_count']} 筆，剔除無效 {len(val_report['stripped_invalid_ids'])} 筆）"
        )
    except Exception as exc:
        print(f"[ERR] AI 動態推理生成失敗（保留舊檔不中斷建置）：{exc}")
        if args.strict:
            sys.exit(1)


if __name__ == "__main__":
    main()
