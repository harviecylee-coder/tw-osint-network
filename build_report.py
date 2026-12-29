"""
TW-OSINT 2000–2026 整合式情報看板 v8.2（以人為本的調查新聞視覺化與多維互動系統）
自動讀取 data/ 下的 CSV 與 pending_review.jsonl，產出：
  - taiwan_osint_report_v5.html（相容舊檔名）
  - index.html（供 GitHub Pages 直接使用）
"""
from __future__ import annotations

import collections
import csv
import html
import json
import math
import re
import statistics
from datetime import datetime, timedelta, timezone
from pathlib import Path

TAIPEI_TZ = timezone(timedelta(hours=8))
DATA_DIR = Path("data")
OUT_MAIN = Path("taiwan_osint_report_v5.html")
OUT_INDEX = Path("index.html")


def read_csv_safe(path: Path) -> list[dict]:
    if not path.exists():
        print(f"[WARN] 找不到 {path}，略過")
        return []
    with open(path, encoding="utf-8-sig") as f:
        return list(csv.DictReader(f))


def read_pending_jsonl(path: Path, limit: int = 120) -> list[dict]:
    if not path.exists():
        return []
    items = []
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                items.append(json.loads(line))
            except json.JSONDecodeError:
                continue
    items.sort(key=lambda x: x.get("retrieved_at", ""), reverse=True)
    return items[:limit]


def tier_badge(tier: str) -> tuple[str, str]:
    if tier == "A1_判刑定讞":
        return ("● 定讞", "tone-risk")
    if tier == "A2_起訴或審理中":
        return ("◐ 審理中", "tone-warn")
    if tier == "A3_不起訴或無罪確定":
        return ("○ 無罪", "tone-pos")
    if tier == "B_官方調查報告":
        return ("■ 聲請", "tone-info")
    if tier == "C_主流媒體報導":
        return ("△ 報導", "tone-muted")
    return ("△ 訊號", "tone-muted")


def parse_max_years(txt: str) -> tuple[float | None, bool]:
    if "無期徒刑" in (txt or ""):
        return None, True
    # Exclude probation (緩刑), deprivation of civil rights (褫奪公權), pension clawback periods, and calendar dates
    cleaned = txt or ""
    cleaned = re.sub(r"20\d{2}\s*年(?:\s*\d+\s*月)?", " ", cleaned)
    cleaned = re.sub(r"(?:緩刑|褫奪公權|追繳|停領)\s*\d+\s*年(?:\s*\d+\s*月)?", " ", cleaned)
    cleaned = re.sub(r"\d+\s*年半", lambda m: f"{m.group(0)[:-2]}年6月", cleaned)
    matches = re.findall(r"(\d+)\s*年(?:\s*(\d+)\s*月)?", cleaned)
    vals = [int(y) + (int(m) / 12.0 if m else 0.0) for y, m in matches if int(y) < 100]
    if not vals:
        m_only = re.findall(r"(\d+)\s*月", cleaned)
        vals.extend(int(m) / 12.0 for m in m_only)
    return (max(vals), False) if vals else (None, False)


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


def short_era(era: str) -> str:
    if "陳時期" in era:
        return "陳時期"
    if "馬時期" in era:
        return "馬時期"
    if "蔡時期" in era:
        return "蔡時期"
    if "賴時期" in era:
        return "賴時期"
    return "跨時期"


def safe_json_for_script(obj: object) -> str:
    return json.dumps(obj, ensure_ascii=False).replace("</", "<\\/")


def main() -> None:
    cases = read_csv_safe(DATA_DIR / "cases_all_v4.csv")
    sources = read_csv_safe(DATA_DIR / "sources_all_v4.csv")
    signals = read_csv_safe(DATA_DIR / "signals_all_v2.csv")
    pending = read_pending_jsonl(DATA_DIR / "pending_review.jsonl", limit=120)
    source_audits = read_csv_safe(DATA_DIR / "source_audit.csv")
    seed_entities = read_csv_safe(DATA_DIR / "entities_seed_v1.csv")
    seed_edges = read_csv_safe(DATA_DIR / "edges_seed_v1.csv")
    audit_changelog_path = DATA_DIR / "audit_changelog.json"
    audit_changelog = (
        json.loads(audit_changelog_path.read_text(encoding="utf-8"))
        if audit_changelog_path.exists()
        else {}
    )

    audit_by_id = {r.get("id", ""): r for r in source_audits}
    ent_by_id = {e.get("entity_id", ""): e for e in seed_entities}
    edges_by_case: dict[str, list[dict]] = collections.defaultdict(list)
    for ed in seed_edges:
        cid_e = ed.get("case_id", "")
        se = ent_by_id.get(ed.get("source_entity_id", ""), {})
        te = ent_by_id.get(ed.get("target_entity_id", ""), {})
        if cid_e and se and te:
            edges_by_case[cid_e].append(
                {
                    "src": se.get("canonical_name", ""),
                    "src_role": se.get("affiliation_hint", ""),
                    "rel": ed.get("relation_type", ""),
                    "dir": ed.get("direction", "directed"),
                    "tgt": te.get("canonical_name", ""),
                    "tgt_role": te.get("affiliation_hint", ""),
                    "years": (
                        f"{ed.get('rel_start_year','')}–{ed.get('rel_end_year','')}"
                        if ed.get("rel_start_year") and ed.get("rel_end_year") and ed.get("rel_start_year") != ed.get("rel_end_year")
                        else (ed.get("rel_start_year") or ed.get("rel_end_year") or "")
                    ),
                    "quote": ed.get("evidence_quote", ""),
                    "conf": ed.get("confidence", "HIGH"),
                }
            )

    OFFICIAL_SRC_TYPES = {"JUDICIAL_DOC", "COURT_PRESS", "JUDICIAL_OFFICIAL", "GOV_REPORT", "GOV_OFFICIAL"}
    official_src_cnt = sum(1 for s in sources if s.get("source_type", "") in OFFICIAL_SRC_TYPES)
    audit_total_cnt = len(source_audits)
    audit_live_cnt = sum(1 for r in source_audits if r.get("audit_status") == "LIVE_200")
    audit_bot_cnt = sum(1 for r in source_audits if r.get("audit_status") == "BOT_BLOCKED")
    audit_dead_cnt = sum(1 for r in source_audits if r.get("audit_status") == "DEAD_404")
    audit_live_pct = round(audit_live_cnt / audit_total_cnt * 100, 1) if audit_total_cnt else 0.0
    total_seed_edges = len(seed_edges)
    total_seed_entities = len(seed_entities)

    src_by_case: dict[str, list[dict]] = collections.defaultdict(list)
    for s in sources:
        src_by_case[s.get("case_id", "")].append(s)
    official_cases_cnt = sum(
        1 for c in cases if any(s.get("source_type", "") in OFFICIAL_SRC_TYPES for s in src_by_case.get(c.get("case_id", ""), []))
    )
    edges_cases_cnt = sum(1 for c in cases if edges_by_case.get(c.get("case_id", "")))

    cases.sort(key=lambda c: c.get("disclosure_date", ""), reverse=True)
    signals.sort(key=lambda s: s.get("first_reported_date", ""), reverse=True)

    built_date = datetime.now(TAIPEI_TZ).strftime("%Y-%m-%d")
    built_ts = datetime.now(TAIPEI_TZ).strftime("%Y-%m-%d %H:%M CST")

    total_cases = len(cases)
    total_sources = len(sources)
    total_signals = len(signals)
    total_pending = len(pending)

    era_counts = collections.Counter(c.get("era_period", "") for c in cases)
    tier_counts = collections.Counter(c.get("evidence_tier", "") for c in cases)
    tactic_counts: collections.Counter = collections.Counter()
    era_tac = collections.defaultdict(collections.Counter)
    pairs: collections.Counter = collections.Counter()
    year_tier = collections.defaultdict(collections.Counter)
    start_year_tier = collections.defaultdict(collections.Counter)
    lags: list[int] = []
    missing_docket = 0
    a1_docket_cnt = 0
    retired_ids: list[str] = []

    for c in cases:
        cid = c.get("case_id", "")
        if not (c.get("docket_no") or "").strip():
            missing_docket += 1
        elif c.get("evidence_tier") == "A1_判刑定讞":
            a1_docket_cnt += 1
        blob = c.get("case_title", "") + c.get("summary_neutral", "") + c.get("judicial_outcome", "")
        if "退役" in blob:
            retired_ids.append(cid)
        sy = (c.get("incident_start_year") or "").strip()
        dd = (c.get("disclosure_date") or "").strip()[:4]
        if sy.isdigit() and dd.isdigit():
            lags.append(max(0, int(dd) - int(sy)))
        if dd.isdigit():
            year_tier[int(dd)][c.get("evidence_tier", "")] += 1
        if sy.isdigit():
            start_year_tier[int(sy)][c.get("evidence_tier", "")] += 1
        ts = sorted({t.strip() for t in (c.get("tactic_tags") or "").split(";") if t.strip()})
        for t in ts:
            tactic_counts[t] += 1
            era_tac[c.get("era_period", "")][t] += 1
        for i in range(len(ts)):
            for j in range(i + 1, len(ts)):
                pairs[(ts[i], ts[j])] += 1

    retired_cases = len(retired_ids)
    avg_lag = round(sum(lags) / len(lags), 2) if lags else 0.0
    med_lag = round(statistics.median(lags), 2) if lags else 0.0
    max_lag = max(lags) if lags else 0
    lag_q1, _, lag_q3 = statistics.quantiles(lags, n=4) if len(lags) >= 4 else (0.0, 0.0, 0.0)

    # Dynamic thematic & legal metrics (tracked by exact case_id lists so every chip drills down 1:1)
    def match_ids(pred) -> list[str]:
        return [c.get("case_id", "") for c in cases if pred(c)]

    branch_counts = {
        "陸": sum(1 for c in cases if "陸軍" in (c.get("case_title", "") + c.get("summary_neutral", ""))),
        "空": sum(1 for c in cases if "空軍" in (c.get("case_title", "") + c.get("summary_neutral", ""))),
        "海": sum(
            1
            for c in cases
            if ("海軍" in (c.get("case_title", "") + c.get("summary_neutral", "")) or "海巡" in (c.get("case_title", "") + c.get("summary_neutral", "")))
        ),
        "軍情": sum(1 for c in cases if "軍情局" in (c.get("case_title", "") + c.get("summary_neutral", ""))),
        "憲": sum(1 for c in cases if "憲兵" in (c.get("case_title", "") + c.get("summary_neutral", ""))),
    }
    branch_summary = "·".join(f"{k}{v}" for k, v in branch_counts.items() if v > 0)
    intel_org_cnt = pairs[("情報蒐集", "發展組織")]
    elec_org_cnt = pairs[("介選金流", "社團滲透")]
    anti_inf_cnt = sum(1 for c in cases if "反滲透法" in (c.get("legal_statutes") or ""))
    aml_cnt = sum(1 for c in cases if "洗錢防制法" in (c.get("legal_statutes") or ""))
    const_cnt = sum(1 for c in cases if "憲法訴訟法" in (c.get("legal_statutes") or ""))
    ma_soc_elec = sum(
        1
        for c in cases
        if c.get("era_period") in ("2000-2008_陳時期", "2008-2016_馬時期")
        and ("社團滲透" in (c.get("tactic_tags") or "") or "介選金流" in (c.get("tactic_tags") or ""))
    )
    tsai_soc = era_tac["2016-2024_蔡時期"]["社團滲透"]
    lai_soc = era_tac["2024-2026_賴時期"]["社團滲透"]
    cross_soc = era_tac["跨時期"]["社團滲透"]
    lai_cases = [c for c in cases if c.get("era_period") == "2024-2026_賴時期"]
    lai_a2 = sum(1 for c in lai_cases if c.get("evidence_tier") == "A2_起訴或審理中")
    lai_pre2024_start = sum(
        1 for c in lai_cases if (c.get("incident_start_year") or "").isdigit() and int(c["incident_start_year"]) <= 2023
    )
    lai_post2024_start = len(lai_cases) - lai_pre2024_start
    start_2023_cnt = sum(start_year_tier[2023].values())
    chen_cases = [c for c in cases if c.get("era_period") == "2000-2008_陳時期"]
    chen_intel = sum(1 for c in chen_cases if "情報蒐集" in (c.get("tactic_tags") or ""))
    chen_origin_cross = sum(
        1
        for c in cases
        if c.get("era_period") == "跨時期" and (c.get("incident_start_year") or "").isdigit() and int(c["incident_start_year"]) <= 2007
    )
    chen_origin_total = len(chen_cases) + chen_origin_cross

    active_mil_ids = match_ids(lambda c: "現役" in (c.get("case_title", "") + c.get("summary_neutral", "") + c.get("judicial_outcome", "")))
    debt_ids = match_ids(lambda c: any(k in (c.get("case_title", "") + c.get("summary_neutral", "")) for k in ("欠債", "放款", "簽賭", "缺錢", "債務", "財務困難")))
    surrender_ids = match_ids(lambda c: any(k in (c.get("case_title", "") + c.get("summary_neutral", "")) for k in ("投降", "投共", "心戰")))
    temple_village_ids = match_ids(lambda c: any(k in (c.get("case_title", "") + c.get("summary_neutral", "")) for k in ("里長", "宮廟", "媽祖")))
    underground_ids = match_ids(lambda c: "地下匯兌" in (c.get("tactic_tags") or "") or "地下匯兌" in (c.get("summary_neutral") or ""))
    crypto_ids = match_ids(lambda c: any(k in (c.get("case_title", "") + c.get("summary_neutral", "")) for k in ("虛擬貨幣", "泰達幣", "加密貨幣")))
    media_cog_ids = match_ids(lambda c: "媒體認知" in (c.get("tactic_tags") or ""))

    active_mil_cnt = len(active_mil_ids)
    debt_cnt = len(debt_ids)
    surrender_cnt = len(surrender_ids)
    temple_village_cnt = len(temple_village_ids)
    underground_cnt = len(underground_ids)
    crypto_cnt = len(crypto_ids)
    media_cog_cnt = len(media_cog_ids)

    from osint_model import classify_target_domain, compute_osint_model

    osint_model = compute_osint_model(cases, signals)
    model_flow_svg = osint_model["flow_svg_html"]
    model_party_rows = osint_model["party_matrix_html"]
    model_domain_shift = osint_model["domain_shift_html"]
    model_precursor_lag = osint_model["precursor_lag_html"]
    model_precursor_stats = osint_model["precursor_stats"]
    model_mwu = model_precursor_stats["mwu_trad_vs_emerg"]
    model_mwu_p_disp = "<0.001" if model_mwu["p"] < 0.001 else f"={model_mwu['p']:.4f}"
    model_counts = osint_model["counts"]

    chip_groups_js = {
        "retired": {"label": "涉退役背景", "ids": retired_ids},
        "active_mil": {"label": "現役軍士官", "ids": active_mil_ids},
        "debt": {"label": "債務／放款誘吸", "ids": debt_ids},
        "surrender": {"label": "投降／心戰拍片", "ids": surrender_ids},
        "temple_village": {"label": "宮廟／里長脈絡", "ids": temple_village_ids},
        "underground": {"label": "地下匯兌", "ids": underground_ids},
        "crypto": {"label": "虛擬貨幣", "ids": crypto_ids},
        "media_cog": {"label": "媒體認知", "ids": media_cog_ids},
        **osint_model["drill_groups"],
    }

    a1 = tier_counts["A1_判刑定讞"]
    a2 = tier_counts["A2_起訴或審理中"]
    a3 = tier_counts["A3_不起訴或無罪確定"]
    b_cnt = tier_counts["B_官方調查報告"]
    a1_pct = round(a1 / total_cases * 100, 1) if total_cases else 0.0
    retired_pct = round(retired_cases / total_cases * 100, 1) if total_cases else 0.0
    missing_docket_pct = round(missing_docket / total_cases * 100, 1) if total_cases else 0.0

    # Sentencing statistics (strictly excluding probation & deprivation years)
    a1_finite, life_cnt = [], 0
    for c in cases:
        if c.get("evidence_tier") == "A1_判刑定讞":
            v, is_life = parse_max_years(c.get("judicial_outcome", ""))
            if is_life:
                life_cnt += 1
            elif v is not None:
                a1_finite.append(v)
    sent_med = round(statistics.median(a1_finite), 2) if a1_finite else 0.0
    sent_q1, _, sent_q3 = statistics.quantiles(a1_finite, n=4) if len(a1_finite) >= 4 else (0.0, 0.0, 0.0)

    # Fisher exact tests (Pre-2016 Chen+Ma vs Post-2016 Tsai+Lai): BOTH Full Sample AND Excl-A3 Sensitivity Test
    ma_only_grp = [c for c in cases if c.get("era_period") == "2008-2016_馬時期"]
    ma_grp = [c for c in cases if c.get("era_period") in ("2000-2008_陳時期", "2008-2016_馬時期")]
    post_grp = [c for c in cases if c.get("era_period") in ("2016-2024_蔡時期", "2024-2026_賴時期")]
    ma_no_a3 = [c for c in ma_grp if c.get("evidence_tier") != "A3_不起訴或無罪確定"]
    post_no_a3 = [c for c in post_grp if c.get("evidence_tier") != "A3_不起訴或無罪確定"]

    fisher_rows = []
    fisher_stats = []
    for lbl, fn, drill_attr, extra_note in [
        ("社團滲透", lambda c: "社團滲透" in (c.get("tactic_tags") or ""), 'data-drill-tactic="社團滲透"', ""),
        ("介選金流", lambda c: "介選金流" in (c.get("tactic_tags") or ""), 'data-drill-tactic="介選金流"', ""),
        ("情報蒐集", lambda c: "情報蒐集" in (c.get("tactic_tags") or ""), 'data-drill-tactic="情報蒐集"', ""),
        ("國安法適用", lambda c: "國家安全法" in (c.get("legal_statutes") or ""), 'data-drill-q="國家安全法"', ""),
        ("反滲透法適用*", lambda c: "反滲透法" in (c.get("legal_statutes") or ""), 'data-drill-q="反滲透法"', "2020新法結構性零"),
        ("發展組織", lambda c: "發展組織" in (c.get("tactic_tags") or ""), 'data-drill-tactic="發展組織"', ""),
        ("退役背景", lambda c: "退役" in (c.get("case_title", "") + c.get("summary_neutral", "") + c.get("judicial_outcome", "")), 'data-drill-group="retired"', ""),
    ]:
        a_all = sum(1 for c in ma_grp if fn(c))
        c_all = sum(1 for c in post_grp if fn(c))
        p_ma_all = round(a_all / len(ma_grp) * 100) if ma_grp else 0
        p_post_all = round(c_all / len(post_grp) * 100) if post_grp else 0
        pv_all = fisher_exact_two_sided(a_all, len(ma_grp) - a_all, c_all, len(post_grp) - c_all)

        a_ex = sum(1 for c in ma_no_a3 if fn(c))
        c_ex = sum(1 for c in post_no_a3 if fn(c))
        p_ma_ex = round(a_ex / len(ma_no_a3) * 100) if ma_no_a3 else 0
        p_post_ex = round(c_ex / len(post_no_a3) * 100) if post_no_a3 else 0
        pv_ex = fisher_exact_two_sided(a_ex, len(ma_no_a3) - a_ex, c_ex, len(post_no_a3) - c_ex)

        def p_badge(pv: float, is_struct_zero: bool = False) -> str:
            if is_struct_zero:
                return f'{pv:.4f} <span class="pill-badge tone-info mini-badge">※新法</span>'
            if pv < 0.05:
                return f'{pv:.4f} <span class="pill-badge tone-risk mini-badge">●顯著</span>'
            if pv < 0.10:
                return f'{pv:.4f} <span class="pill-badge tone-warn mini-badge">◐邊緣</span>'
            return f'{pv:.4f} <span class="pill-badge tone-muted mini-badge">○未顯</span>'

        is_sz = bool(extra_note)
        fisher_stats.append(
            {
                "label": lbl.rstrip("*"),
                "pv_all": pv_all,
                "pv_ex": pv_ex,
                "p_ma_ex": p_ma_ex,
                "p_post_ex": p_post_ex,
                "is_sz": is_sz,
            }
        )
        fisher_rows.append(
            f'<tr class="click-row" {drill_attr} title="點擊下鑽檢視相關案件">'
            f'<td><strong>{lbl}</strong></td>'
            f'<td class="num mono-cell">{p_ma_all}%→{p_post_all}%<br>{p_badge(pv_all, is_sz)}</td>'
            f'<td class="num mono-cell">{p_ma_ex}%→{p_post_ex}%<br>{p_badge(pv_ex, is_sz)}</td></tr>'
        )
    fisher_table_html = "\n".join(fisher_rows)

    # Interactive Dual-Perspective Annual Timeline SVGs (Disclosure Year vs Incident Start Year)
    tier_stack_order = [
        ("A1_判刑定讞", "var(--risk)", "定讞"),
        ("A2_起訴或審理中", "var(--warn)", "審理"),
        ("A3_不起訴或無罪確定", "var(--pos)", "無罪"),
        ("B_官方調查報告", "var(--info)", "聲請"),
    ]

    def build_timeline_svg(bucket: dict[int, collections.Counter], drill_attr_name: str, aria_lbl: str, mode_lbl: str) -> str:
        min_y = min(bucket.keys(), default=2010)
        max_y = max(bucket.keys(), default=2026)
        all_years = list(range(min_y, max_y + 1))
        max_y_total = max((sum(bucket[y].values()) for y in all_years), default=1)
        tl_w, tl_h = 760, 200
        pad_l, pad_r, pad_t, pad_b = 30, 16, 28, 30
        plot_w = tl_w - pad_l - pad_r
        plot_h = tl_h - pad_t - pad_b
        slot_w = plot_w / max(1, len(all_years))
        bar_w = max(11, min(28, slot_w * 0.66))

        tl_parts = []
        for frac in (0.5, 1.0):
            val = max(1, round(max_y_total * frac))
            gy = pad_t + plot_h - (val / max_y_total) * plot_h
            tl_parts.append(
                f'<line x1="{pad_l}" y1="{gy:.1f}" x2="{tl_w - pad_r}" y2="{gy:.1f}" stroke="var(--line)" stroke-dasharray="3 3"/>'
                f'<text x="{pad_l - 6}" y="{gy + 3.5:.1f}" text-anchor="end" font-size="9.5" fill="var(--muted)" font-family="var(--font-mono)">{val}</text>'
            )
        tl_parts.append(f'<line x1="{pad_l}" y1="{pad_t + plot_h}" x2="{tl_w - pad_r}" y2="{pad_t + plot_h}" stroke="var(--line-strong)"/>')

        for split_y, era_lbl in [(2008, "馬時期 →"), (2016, "蔡時期 →"), (2024, "賴時期 →")]:
            if min_y < split_y <= max_y:
                idx = split_y - min_y
                sx = pad_l + idx * slot_w
                tl_parts.append(
                    f'<line x1="{sx:.1f}" y1="{pad_t - 10}" x2="{sx:.1f}" y2="{pad_t + plot_h}" stroke="var(--muted)" stroke-width="1" stroke-dasharray="3 3" opacity="0.45"/>'
                    f'<text x="{sx + 4:.1f}" y="{pad_t - 12}" font-size="10" fill="var(--muted)" font-weight="600">{era_lbl}</text>'
                )
        first_lbl = "陳時期" if min_y < 2008 else "馬時期"
        tl_parts.append(f'<text x="{pad_l + 2}" y="{pad_t - 12}" font-size="10" fill="var(--muted)" font-weight="600">{first_lbl}</text>')

        for i, y in enumerate(all_years):
            cx = pad_l + i * slot_w + slot_w / 2
            bx = cx - bar_w / 2
            tot = sum(bucket[y].values())
            tip_parts = [f"{lbl} {bucket[y][tk]}" for tk, _, lbl in tier_stack_order if bucket[y][tk] > 0]
            tip_txt = f"{y} 年（{mode_lbl}）：{tot} 案（" + "・".join(tip_parts) + "）｜點擊下鑽檢視" if tot else f"{y} 年（{mode_lbl}）：0 案"
            if tot > 0:
                tl_parts.append(f'<g class="tl-bar" {drill_attr_name}="{y}" data-tip="{html.escape(tip_txt)}" tabindex="0" role="button" aria-label="{html.escape(tip_txt)}">')
                tl_parts.append(f'<rect x="{bx - 2.5:.1f}" y="{pad_t}" width="{bar_w + 5:.1f}" height="{plot_h}" fill="transparent"/>')
                cur_y = pad_t + plot_h
                for tk, col, _ in tier_stack_order:
                    cnt = bucket[y][tk]
                    if cnt <= 0:
                        continue
                    seg_h = max(3.0, (cnt / max_y_total) * plot_h)
                    cur_y -= seg_h
                    tl_parts.append(f'<rect x="{bx:.1f}" y="{cur_y:.1f}" width="{bar_w:.1f}" height="{seg_h:.1f}" rx="2" fill="{col}" opacity="0.9"/>')
                tl_parts.append(f'<text x="{cx:.1f}" y="{cur_y - 4:.1f}" text-anchor="middle" font-size="9.5" fill="var(--ink)" font-family="var(--font-mono)" font-weight="700">{tot}</text>')
                tl_parts.append("</g>")
            else:
                tl_parts.append(f'<rect x="{bx:.1f}" y="{pad_t + plot_h - 2}" width="{bar_w:.1f}" height="2" rx="1" fill="var(--tint)"/>')
            key_ticks = ({yy for yy in all_years if yy % 2 == 0} | {min_y, max_y}) if len(all_years) > 18 else {min_y, max_y, 2012, 2014, 2016, 2018, 2020, 2022, 2024, 2025, 2026}
            if len(all_years) > 18 and min_y % 2 == 1:
                key_ticks.discard(min_y + 1)
            if y in key_ticks or len(all_years) <= 12:
                short_y = str(y) if y in (min_y, 2008, 2016, 2024, max_y) else f"'{str(y)[2:]}"
                tl_parts.append(f'<text x="{cx:.1f}" y="{tl_h - 10}" text-anchor="middle" font-size="9.5" fill="var(--muted)" font-family="var(--font-mono)">{short_y}</text>')

        return f'<svg class="chart-svg" viewBox="0 0 {tl_w} {tl_h}" role="img" aria-label="{html.escape(aria_lbl)}">{"".join(tl_parts)}</svg>'

    disc_min_y = min(year_tier.keys(), default=2000)
    disc_max_y = max(year_tier.keys(), default=2026)
    start_min_y = min(start_year_tier.keys(), default=2000)
    start_max_y = max(start_year_tier.keys(), default=2026)
    tl_disc_title = f"{disc_min_y}–{disc_max_y} 年度案件揭露／定讞時間軸"
    tl_start_title = f"{start_min_y}–{start_max_y} 年度案件「案發始年」分布時間軸"
    timeline_disc_svg = build_timeline_svg(year_tier, "data-drill-year", f"{disc_min_y}至{disc_max_y}年度案件揭露與審理進度堆疊圖", "揭露／定讞年")
    timeline_start_svg = build_timeline_svg(start_year_tier, "data-drill-start-year", f"{start_min_y}至{start_max_y}年度案件案發始年堆疊圖", "案發始年")

    # Interactive HTML Proportion Bars (Overview)
    def build_prop_bar(items: list[tuple[str, int, str, str]]) -> str:
        segs, legs = [], []
        for lbl, cnt, tone_var, drill in items:
            if cnt <= 0 or total_cases <= 0:
                continue
            pct = round(cnt / total_cases * 100, 1)
            segs.append(
                f'<button type="button" class="prop-seg" style="width:{pct}%;background:{tone_var};" '
                f'{drill} data-tip="{html.escape(lbl)}：{cnt} 案（{pct}%）｜點擊篩選" aria-label="{html.escape(lbl)} {cnt} 案"></button>'
            )
            legs.append(
                f'<button type="button" class="prop-leg" {drill}>'
                f'<span class="dot" style="background:{tone_var};"></span>'
                f'<span>{html.escape(lbl)}</span><strong>{cnt}</strong><span class="leg-pct">({pct}%)</span></button>'
            )
        return f'<div class="prop-track">{"".join(segs)}</div><div class="prop-legs">{"".join(legs)}</div>'

    tier_prop_html = build_prop_bar([
        ("定讞 A1", a1, "var(--risk)", 'data-drill-tier="A1_判刑定讞"'),
        ("審理中 A2", a2, "var(--warn)", 'data-drill-tier="A2_起訴或審理中"'),
        ("無罪 A3", a3, "var(--pos)", 'data-drill-tier="A3_不起訴或無罪確定"'),
        ("聲請 B", b_cnt, "var(--info)", 'data-drill-tier="B_官方調查報告"'),
    ])
    era_prop_html = build_prop_bar([
        ("陳時期 00–08", era_counts["2000-2008_陳時期"], "var(--era-chen)", 'data-drill-era="陳時期"'),
        ("馬時期 08–16", era_counts["2008-2016_馬時期"], "var(--era-ma)", 'data-drill-era="馬時期"'),
        ("蔡時期 16–24", era_counts["2016-2024_蔡時期"], "var(--era-tsai)", 'data-drill-era="蔡時期"'),
        ("賴時期 24–26", era_counts["2024-2026_賴時期"], "var(--era-lai)", 'data-drill-era="賴時期"'),
        ("跨時期", era_counts["跨時期"], "var(--era-cross)", 'data-drill-era="跨時期"'),
    ])

    # Structure Tab: Complete Dynamic Interactive Heatmap (ALL tactics × 4 eras)
    hm_eras = [
        ("2000-2008_陳時期", "陳 00–08", "陳時期"),
        ("2008-2016_馬時期", "馬 08–16", "馬時期"),
        ("2016-2024_蔡時期", "蔡 16–24", "蔡時期"),
        ("2024-2026_賴時期", "賴 24–26", "賴時期"),
        ("跨時期", "跨時期", "跨時期"),
    ]
    all_tactics_sorted = [t for t, _ in tactic_counts.most_common()]
    max_hm_val = max((era_tac[ek][t] for ek, _, _ in hm_eras for t in all_tactics_sorted), default=1)
    hm_rows_html = []
    for t in all_tactics_sorted:
        row_total = tactic_counts[t]
        cells_html = [
            f'<th scope="row"><button type="button" class="hm-row-btn" data-drill-tactic="{html.escape(t)}">'
            f'<span>{html.escape(t)}</span><span class="hm-tot">{row_total}</span></button></th>'
        ]
        for ekey, elbl, eshort in hm_eras:
            v = era_tac[ekey][t]
            if v == 0:
                cells_html.append('<td class="hm-td"><span class="hm-cell hm-zero">0</span></td>')
            else:
                ratio = v / max_hm_val
                lvl = "hm-hi" if v >= 6 or ratio >= 0.65 else ("hm-mid" if v >= 3 or ratio >= 0.35 else "hm-lo")
                cells_html.append(
                    f'<td class="hm-td"><button type="button" class="hm-cell {lvl}" '
                    f'data-drill-era="{html.escape(eshort)}" data-drill-tactic="{html.escape(t)}" '
                    f'data-tip="{html.escape(eshort)} × {html.escape(t)}：{v} 案｜點擊下鑽檢視">{v}</button></td>'
                )
        hm_rows_html.append(f'<tr>{"".join(cells_html)}</tr>')

    heatmap_html = f'''
      <div class="hm-wrap">
        <table class="hm-table" aria-label="時期與手法交叉互動熱圖">
          <thead>
            <tr>
              <th>手法（全庫合計）</th>
              {''.join(f'<th><button type="button" class="hm-col-btn" data-drill-era="{html.escape(es)}">{html.escape(el)}</button></th>' for _, el, es in hm_eras)}
            </tr>
          </thead>
          <tbody>{"".join(hm_rows_html)}</tbody>
        </table>
      </div>'''

    # Structure Tab: Interactive Co-occurrence Pairs Bars (Top 6)
    top_pairs = pairs.most_common(6)
    max_p = max((v for _, v in top_pairs), default=1)
    pair_bars_html = []
    for (ta, tb), cnt in top_pairs:
        pct_w = max(8, round(cnt / max_p * 100, 1))
        tone = "var(--risk)" if cnt >= 8 else ("var(--warn)" if cnt >= 5 else "var(--info)")
        pair_bars_html.append(
            f'<button type="button" class="pair-row" data-drill-tactics="{html.escape(ta)}|{html.escape(tb)}" '
            f'data-tip="點擊篩選同時包含「{html.escape(ta)}」與「{html.escape(tb)}」的 {cnt} 案">'
            f'<div class="pair-head"><span class="pair-lbl">{html.escape(ta)} <span class="pair-plus">＋</span> {html.escape(tb)}</span>'
            f'<span class="pair-val">{cnt} 案</span></div>'
            f'<div class="pair-track"><div class="pair-fill" style="width:{pct_w}%;background:{tone};"></div></div>'
            f'</button>'
        )

    # Structure Tab: Era-Tier Breakdown Table (Interactive cells!)
    era_tier_rows = []
    for ekey, elbl, eshort in [
        ("2000-2008_陳時期", "陳時期 00–08", "陳時期"),
        ("2008-2016_馬時期", "馬時期 08–16", "馬時期"),
        ("2016-2024_蔡時期", "蔡時期 16–24", "蔡時期"),
        ("2024-2026_賴時期", "賴時期 24–26", "賴時期"),
        ("跨時期", "跨時期案件", "跨時期"),
    ]:
        grp = [c for c in cases if c.get("era_period") == ekey]
        tot_e = len(grp)
        ea1 = sum(1 for c in grp if c.get("evidence_tier") == "A1_判刑定讞")
        ea2 = sum(1 for c in grp if c.get("evidence_tier") == "A2_起訴或審理中")
        ea3 = sum(1 for c in grp if c.get("evidence_tier") == "A3_不起訴或無罪確定")
        eb = sum(1 for c in grp if c.get("evidence_tier") == "B_官方調查報告")

        def et_cell(val: int, tier_code: str) -> str:
            if val == 0:
                return '<td class="num mono-cell muted-zero">0</td>'
            return f'<td class="num"><button type="button" class="num-link" data-drill-era="{eshort}" data-drill-tier="{tier_code}">{val}</button></td>'

        era_tier_rows.append(
            f'<tr><td><button type="button" class="txt-link" data-drill-era="{eshort}">{elbl}</button> <span class="mono-sm">({tot_e})</span></td>'
            f'{et_cell(ea1, "A1_判刑定讞")}{et_cell(ea2, "A2_起訴或審理中")}{et_cell(ea3, "A3_不起訴或無罪確定")}{et_cell(eb, "B_官方調查報告")}</tr>'
        )
    era_tier_table_html = "\n".join(era_tier_rows)

    # Interactive Cross-Era Entity Chains (clickable nodes open Case Drawer or Signal!)
    case_ids_set = {c.get("case_id", "") for c in cases}
    sig_ids_set = {s.get("signal_id", "") for s in signals}

    def chain_node(year_txt: str, label: str, tone: str, target_case: str = "", target_sig: str = "") -> str:
        if target_case and target_case in case_ids_set:
            return (
                f'<button type="button" class="cn-node {tone} cn-clickable" data-open-case="{html.escape(target_case)}" '
                f'title="點擊開啟案件詳情 {html.escape(target_case)}">'
                f'<span class="cn-yr">{html.escape(year_txt)}</span><span class="cn-lbl">{html.escape(label)}</span></button>'
            )
        if target_sig and target_sig in sig_ids_set:
            return (
                f'<button type="button" class="cn-node {tone} cn-clickable" data-open-sig="{html.escape(target_sig)}" '
                f'title="點擊檢視爭議訊號 {html.escape(target_sig)}">'
                f'<span class="cn-yr">{html.escape(year_txt)}</span><span class="cn-lbl">{html.escape(label)} △</span></button>'
            )
        return (
            f'<span class="cn-node {tone}"><span class="cn-yr">{html.escape(year_txt)}</span>'
            f'<span class="cn-lbl">{html.escape(label)}</span></span>'
        )

    # Dynamic B-tier footnote (automatically lists all B_官方調查報告 cases)
    b_cases = [c for c in cases if c.get("evidence_tier") == "B_官方調查報告"]
    if b_cases:
        b_note_items = "、".join(
            f'{html.escape(c.get("case_title",""))}（<code>{html.escape(c.get("case_id",""))}</code>）'
            for c in b_cases
        )
        b_tier_note = f"註：B 級官方聲請／行政裁罰共 {len(b_cases)} 案，包含：{b_note_items}。"
    else:
        b_tier_note = "註：目前無 B 級官方聲請或行政裁罰紀錄。"

    chains_html = f'''
      <div class="chain-list">
        <div class="chain-item">
          <div class="chain-head"><strong>統促黨</strong><span>橫跨 13 年・從返台交保、政治金流、廣播介選到內政部聲請解散</span></div>
          <div class="chain-track">
            {chain_node("2013", "張安樂返台交保", "tone-muted", target_sig="SIG-2013-001")}
            <span class="cn-arr">→</span>
            {chain_node("2019", "旅行社金流定讞", "tone-risk", target_case="CASE-2019-001")}
            <span class="cn-arr">→</span>
            {chain_node("2024", "張孟崇7400萬介選", "tone-warn", target_case="CASE-2024-003")}
            <span class="cn-arr">→</span>
            {chain_node("2025", "溫瓏軍官共諜案", "tone-risk", target_case="CASE-2025-006")}
            <span class="cn-arr">→</span>
            {chain_node("2026", "憲法法庭聲請解散", "tone-info", target_case="CASE-2026-001")}
            <span class="cn-arr">⇢</span>
            {chain_node("2026", "15宮廟滲透爭議", "tone-warn", target_sig="SIG-2026-004")}
          </div>
        </div>
        <div class="chain-item">
          <div class="chain-head"><strong>宗教／幫派掩護 → 軍人與半導體跨界滲透鏈</strong><span>以媽祖交流、宮廟問事與黑幫放款接觸軍人，同一情報網並延伸至半導體核心技術</span></div>
          <div class="chain-track">
            {chain_node("2024", "屈宏義復康聯盟黨", "tone-risk", target_case="CASE-2024-001")}
            <span class="cn-arr">→</span>
            {chain_node("2025", "李慧馨瑞磘宮・太陽聯盟定讞", "tone-risk", target_case="CASE-2025-005")}
            <span class="cn-arr">→</span>
            {chain_node("2026", "丁小琥媽祖網(1112萬)", "tone-risk", target_case="CASE-2026-007")}
            <span class="cn-arr">→</span>
            {chain_node("2026", "周宇平空軍上校案", "tone-warn", target_case="CASE-2026-008")}
            <span class="cn-arr">→</span>
            {chain_node("2026", "陳志堅藍海計畫(115刑國營訴2)", "tone-warn", target_case="CASE-2026-026")}
          </div>
        </div>
        <div class="chain-item">
          <div class="chain-head"><strong>反滲透法與新住民／基層司法紅線演進鏈</strong><span>2026 年終審明確定義「境外敵對勢力」、更一審逆轉維持有罪，劃出資金與網軍紅線</span></div>
          <div class="chain-track">
            {chain_node("2026", "張存逢4年6月定讞(114台上5913)", "tone-risk", target_case="CASE-2026-017")}
            <span class="cn-arr">→</span>
            {chain_node("2026", "周滿芝8年定讞(115台上2886)", "tone-risk", target_case="CASE-2026-019")}
            <span class="cn-arr">→</span>
            {chain_node("2026", "馬治薇USDT定讞(115台上497)", "tone-risk", target_case="CASE-2026-020")}
            <span class="cn-arr">→</span>
            {chain_node("2026", "林雪峰定讞(114台上6571)", "tone-risk", target_case="CASE-2026-021")}
            <span class="cn-arr">→</span>
            {chain_node("2026", "徐春鶯一審7年(115訴368)", "tone-warn", target_case="CASE-2026-023")}
            <span class="cn-arr">→</span>
            {chain_node("2026", "蘇惠美更一審有罪(115國選上更一1)", "tone-warn", target_case="CASE-2025-011")}
            <span class="cn-arr">→</span>
            {chain_node("2026", "周曉芸四海幫網軍案", "tone-warn", target_case="CASE-2026-025")}
          </div>
        </div>
        <div class="chain-item">
          <div class="chain-head"><strong>同案系／同人物跨時期司法對照</strong><span>對照有罪確定、無罪獲刑補與最高法院發回更審的舉證邊界</span></div>
          <div class="chain-track">
            {chain_node("2017", "周泓旭未遂定讞", "tone-risk", target_case="CASE-2017-001")}
            <span class="cn-arr">↔</span>
            {chain_node("2018", "王炳忠等5人無罪(111台上2952)", "tone-pos", target_case="CASE-2018-001")}
            <span class="cn-arr">｜</span>
            {chain_node("2026", "夏復翔5月定讞↔羅志明刑補71萬", "tone-risk", target_case="CASE-2026-005")}
            <span class="cn-arr">｜</span>
            {chain_node("2026", "祝康明無罪↔孫海濤發回(114台上2414)", "tone-warn", target_case="CASE-2026-014")}
            <span class="cn-arr">｜</span>
            {chain_node("2026", "林德旺舊案二審無罪(114國上訴6)", "tone-pos", target_case="CASE-2025-008")}
            <span class="cn-arr">⇢</span>
            {chain_node("2026", "林德旺新案羈押", "tone-warn", target_sig="SIG-2026-007")}
          </div>
        </div>
        <div class="chain-item">
          <div class="chain-head"><strong>軍情局體系長期滲透鏈（陳 → 馬）</strong><span>從情報員名單外洩、越境誘捕到退役人員遭吸收與長潛伏重判</span></div>
          <div class="chain-track">
            {chain_node("2003", "曾昭文情報員名單洩密", "tone-risk", target_case="CASE-2003-002")}
            <span class="cn-arr">→</span>
            {chain_node("2005", "廖憲平刺探法輪功", "tone-risk", target_case="CASE-2005-001")}
            <span class="cn-arr">⇢</span>
            {chain_node("2006", "朱恭訓越境誘捕", "tone-info", target_sig="SIG-2006-001")}
            <span class="cn-arr">→</span>
            {chain_node("2008", "王惠賢遭上海國安吸收", "tone-risk", target_case="CASE-2008-002")}
            <span class="cn-arr">→</span>
            {chain_node("2010", "羅奇正18年定讞", "tone-risk", target_case="CASE-2010-001")}
            <span class="cn-arr">→</span>
            {chain_node("2013", "董建南誘騙軍情人員", "tone-risk", target_case="CASE-2013-002")}
          </div>
        </div>
        <div class="chain-item">
          <div class="chain-head"><strong>愛國同心會／張秀葉</strong><span>從街頭抗爭衝突演化至選舉賄選與反滲透法通緝</span></div>
          <div class="chain-track">
            {chain_node("2015", "101廣場衝突判刑", "tone-muted", target_sig="SIG-2015-001")}
            <span class="cn-arr">→</span>
            {chain_node("2022", "賄選定讞＋反滲透通緝", "tone-risk", target_case="CASE-2022-002")}
          </div>
        </div>
      </div>'''

    docket_cnt = total_cases - missing_docket
    docket_pct = round(docket_cnt / total_cases * 100, 1) if total_cases else 0.0
    a1_docket_pct = round(a1_docket_cnt / a1 * 100, 1) if a1 else 0.0

    # Build v9.1 forensic audit changelog HTML with clickable case drawer buttons
    yr_corr_list = audit_changelog.get("year_corrections") or []
    tier_corr_list = audit_changelog.get("tier_corrections") or []
    link_fix_list = audit_changelog.get("link_fixes") or []
    expert_fix_list = audit_changelog.get("expert_fixes") or []

    def _audit_cid_btn(cid_str: str) -> str:
        if cid_str.startswith("CASE-"):
            return f'<button type="button" class="ai-cite-btn" data-open-case="{html.escape(cid_str)}">{html.escape(cid_str)} ›</button>'
        return f'<code>{html.escape(cid_str)}</code>'

    audit_log_items = []
    for tc in tier_corr_list:
        audit_log_items.append(
            f'<li><span class="ep-tag ep-fact">審級校正</span>{_audit_cid_btn(tc.get("case_id",""))}：{html.escape(tc.get("old_tier",""))} → <strong>{html.escape(tc.get("new_tier",""))}</strong>（{html.escape(tc.get("reason",""))}）</li>'
        )
    for ef in expert_fix_list:
        audit_log_items.append(
            f'<li><span class="ep-tag ep-fact">專家校準</span>{_audit_cid_btn(ef.get("case_id",""))}：{html.escape(ef.get("issue",""))}</li>'
        )
    for yc in yr_corr_list:
        audit_log_items.append(
            f'<li><span class="ep-tag ep-inf">年份校正</span>{_audit_cid_btn(yc.get("case_id",""))}：發案年 {html.escape(yc.get("old_year",""))} → <strong>{html.escape(yc.get("new_year",""))}</strong>（{html.escape(yc.get("reason",""))}）</li>'
        )
    for lf in link_fix_list:
        tgt_s = lf.get("target", "")
        tgt_btn = _audit_cid_btn(tgt_s) if tgt_s.startswith("CASE-") else f'<code>{html.escape(tgt_s)}</code>'
        audit_log_items.append(
            f'<li><span class="ep-tag ep-hyp">連結修復</span><code>{html.escape(lf.get("id",""))}</code>（{tgt_btn}）：{html.escape(lf.get("issue",""))}</li>'
        )
    audit_log_html = "".join(audit_log_items) or "<li>本輪建置無待修異常紀錄。</li>"

    # Build Tab 3 verified relation chain explorer dataset (59 directed edges across 37 cases)
    case_lookup = {c.get("case_id", ""): c for c in cases}
    chains_js = []
    for ed in seed_edges:
        cid_e = ed.get("case_id", "")
        c_obj = case_lookup.get(cid_e)
        se = ent_by_id.get(ed.get("source_entity_id", ""), {})
        te = ent_by_id.get(ed.get("target_entity_id", ""), {})
        if not (c_obj and se and te):
            continue
        b_txt_e, t_cls_e = tier_badge(c_obj.get("evidence_tier", ""))
        dom_e = classify_target_domain(c_obj)
        src_n = se.get("canonical_name", "")
        tgt_n = te.get("canonical_name", "")
        q_txt = ed.get("evidence_quote", "")
        hay_e = f"{cid_e} {src_n} {tgt_n} {q_txt} {c_obj.get('case_title','')}"
        if any(k in hay_e for k in ("丁小琥", "南寧工作站", "藍海計畫", "周宇平", "陳志堅")):
            c_grp = "ding"
        elif any(k in hay_e for k in ("太陽聯盟", "寶陽會", "四海幫", "宮廟", "瑞磘宮")):
            c_grp = "gang_temple"
        elif dom_e == "關鍵科技與基礎設施":
            c_grp = "tech_infra"
        elif dom_e == "基層里長與宮廟社團":
            c_grp = "civic_uf"
        elif dom_e == "政黨外圍與媒體選舉":
            c_grp = "party_media"
        else:
            c_grp = "mil"
        chains_js.append(
            {
                "edge_id": ed.get("edge_id", ""),
                "case_id": cid_e,
                "case_title": c_obj.get("case_title", ""),
                "domain": dom_e,
                "group": c_grp,
                "badge": b_txt_e,
                "tone": t_cls_e,
                "src": src_n,
                "src_role": se.get("affiliation_hint", ""),
                "rel": ed.get("relation_type", ""),
                "dir": ed.get("direction", "directed"),
                "tgt": tgt_n,
                "tgt_role": te.get("affiliation_hint", ""),
                "years": (
                    f"{ed.get('rel_start_year','')}–{ed.get('rel_end_year','')}"
                    if ed.get("rel_start_year") and ed.get("rel_end_year") and ed.get("rel_start_year") != ed.get("rel_end_year")
                    else (ed.get("rel_start_year") or ed.get("rel_end_year") or "")
                ),
                "quote": q_txt,
            }
        )
    chain_grp_counts = collections.Counter(ch["group"] for ch in chains_js)

    # Cases JSON payload (enriched with start_year, lag, disclosure_year, audit depth & verified edges)
    cases_js = []
    for c in cases:
        cid = c.get("case_id", "")
        b_txt, t_cls = tier_badge(c.get("evidence_tier", ""))
        s_list = src_by_case.get(cid, [])
        sy_raw = (c.get("incident_start_year") or "").strip()
        dd_raw = (c.get("disclosure_date") or "").strip()
        dy_str = dd_raw[:4] if len(dd_raw) >= 4 and dd_raw[:4].isdigit() else ""
        lag_val = (int(dy_str) - int(sy_raw)) if (sy_raw.isdigit() and dy_str.isdigit()) else None
        if lag_val is not None and lag_val < 0:
            lag_val = 0
        docket_txt = (c.get("docket_no") or "").strip()
        has_docket = bool(docket_txt)
        has_official = any(s.get("source_type", "") in OFFICIAL_SRC_TYPES for s in s_list)
        case_edges = edges_by_case.get(cid, [])
        if has_docket and has_official:
            depth_lbl = "一手司法＋字號"
            depth_tone = "pos"
        elif has_docket:
            depth_lbl = "官方字號已核"
            depth_tone = "info"
        elif len(s_list) >= 2:
            depth_lbl = "多源原文已核"
            depth_tone = "neu"
        else:
            depth_lbl = "公開報導已核"
            depth_tone = "neu"
        # Short display docket snippet for table row badge
        short_docket = ""
        if docket_txt:
            m_dk = re.search(r"(?:最高法院|臺灣高等法院|台灣高等法院|高雄高分院|臺中高分院|臺南高分院|金門高分院|智慧財產及商業法院|臺灣\S{2}地方法院|臺北地院|新北地院|桃園地院|嘉義地院|高雄地院|橋頭地院|屏東地院|基隆地院|臺南地院|金門地院)?\d{2,3}年度[^\s（(；;]+字第\d+號", docket_txt)
            short_docket = m_dk.group(0) if m_dk else docket_txt.split("（")[0][:22]
            short_docket = short_docket.replace("臺灣高等法院", "高院").replace("智慧財產及商業法院", "智商院").replace("臺灣", "").replace("地方法院", "地院").replace("年度", "年").replace("字第", "")

        src_payload = []
        for s in s_list:
            sid_s = s.get("source_id", "")
            au = audit_by_id.get(sid_s, {})
            src_payload.append(
                {
                    "id": sid_s,
                    "pub": s.get("publisher", ""),
                    "title": s.get("title", ""),
                    "date": s.get("published_date", ""),
                    "url": s.get("url", ""),
                    "stype": s.get("source_type", "NEWS_PRIMARY"),
                    "audit": au.get("audit_status", ""),
                }
            )

        cases_js.append(
            {
                "id": cid,
                "title": c.get("case_title", ""),
                "era_full": c.get("era_period", ""),
                "era": short_era(c.get("era_period", "")),
                "domain": classify_target_domain(c),
                "start_year": int(sy_raw) if sy_raw.isdigit() else None,
                "year": int(dy_str) if dy_str.isdigit() else None,
                "lag": lag_val,
                "date": dd_raw,
                "docket": docket_txt,
                "short_docket": short_docket,
                "has_docket": has_docket,
                "has_official": has_official,
                "depth_lbl": depth_lbl,
                "depth_tone": depth_tone,
                "edges": case_edges,
                "statutes": [s.strip() for s in (c.get("legal_statutes") or "").split(";") if s.strip()],
                "tactics": [t.strip() for t in (c.get("tactic_tags") or "").split(";") if t.strip()],
                "tier": c.get("evidence_tier", ""),
                "badge": b_txt,
                "tone": t_cls,
                "outcome": c.get("judicial_outcome", ""),
                "summary": c.get("summary_neutral", ""),
                "sources": src_payload,
            }
        )

    # Entity-Case Bipartite Network Graph Data (dynamic broker centrality & clusters)
    entity_defs = [
        ("ENT-CCP-MIL", "中共軍情／國安部", "ccp", ["military"], "情治", ["解放軍", "國安部", "情治", "中共情工", "情工", "武警", "軍委", "中央軍事委員會", "廈門情報", "中共軍方", "遭策反", "遭對岸控制", "謝錫璋", "南寧工作站"]),
        ("ENT-CCP-UF", "台辦／統戰部", "ccp", ["party_org", "civic_temple"], "台辦", ["台辦", "統戰部", "國台辦", "統戰組織", "和平統一大會", "梅州台港澳", "黃埔軍校同學會"]),
        ("ENT-FIN-UG", "地下匯兌／虛擬幣", "broker", ["fin_media", "military"], "地下匯兌", ["地下匯兌", "虛擬貨幣", "泰達幣", "USDT", "標會"]),
        ("ENT-ORG-TUP", "統促黨", "broker", ["party_org", "civic_temple", "fin_media"], "統促黨", ["統促黨", "中華統一促進黨"]),
        ("ENT-ORG-BIZ", "台商／退軍協會", "broker", ["party_org", "military"], "協會", ["台商", "退伍軍人", "商圈", "交流協會", "剪刀廠", "建發國際旅行社"]),
        ("ENT-ORG-NEWCOMER", "新住民／同鄉會協會", "broker", ["party_org", "civic_temple"], "新住民", ["新住民", "同鄉會", "中配", "陸配", "婦女聯合會", "兩岸活動交流"]),
        ("ENT-ORG-SMALL", "統聯／復康／台共小黨", "broker", ["party_org", "military"], "統一聯盟", ["復康聯盟黨", "屈宏義", "人民共產黨", "林德旺", "統一聯盟黨", "和平統一黨", "愛國同心會", "工黨主席"]),
        ("ENT-BRK-GANG", "幫派橋接（四海幫・太陽聯盟）", "broker", ["military", "civic_temple", "party_org"], "太陽聯盟", ["太陽聯盟", "寶陽會", "四海幫", "陳瑞芳", "幫派"]),
        ("ENT-BRK-WOL", "臥龍會／債務放款網", "broker", ["military", "fin_media"], "欠債", ["臥龍會", "放款", "欠債", "簽賭", "地下錢莊", "負債", "財務困難", "網路借貸"]),
        ("ENT-BRK-DIN", "丁小琥跨界網（軍・廟・芯）", "broker", ["military", "civic_temple", "fin_media"], "丁小琥", ["丁小琥", "周宇平", "陳志堅", "藍海計畫", "王文豪", "譚俊明"]),
        ("ENT-BRK-SHA", "邵維強金廈網", "broker", ["military"], "邵維強", ["邵維強", "向德恩", "孔繁嘉"]),
        ("ENT-BRK-ZHO", "周泓旭／星火網", "broker", ["party_org"], "周泓旭", ["周泓旭", "王炳忠"]),
        ("ENT-CIV-VIL", "基層里長網絡", "civic", ["civic_temple", "party_org"], "里長", ["里長", "村里長"]),
        ("ENT-CIV-TMP", "宮廟／媽祖系統", "civic", ["civic_temple", "military"], "宮廟", ["宮廟", "媽祖", "寺廟", "宗教", "神明"]),
        ("ENT-POL-OFF", "政界／國會／公職", "civic", ["party_org"], "立委", ["前立委", "無黨籍立委", "立法院長", "國會助理", "民進黨黨工", "陸委會副主委", "陸委會特任副主委", "市議員", "議員候選人", "選立委", "外交人員", "政界人士"]),
        ("ENT-MED-COG", "媒體／網軍／假民調", "civic", ["fin_media", "party_org"], "媒體認知", ["主播", "記者", "廣播", "電台", "假民調", "媒體認知", "網軍"]),
        ("ENT-MIL-ARM", "陸軍體系", "mil", ["military"], "陸軍", ["陸軍"]),
        ("ENT-MIL-AIR", "空軍體系", "mil", ["military"], "空軍", ["空軍"]),
        ("ENT-MIL-NAV", "海軍／海巡體系", "mil", ["military"], "海軍", ["海軍", "海巡"]),
        ("ENT-MIL-MIB", "軍情局體系", "mil", ["military"], "軍情局", ["軍情局"]),
        ("ENT-MIL-MP", "憲兵／資通電軍", "mil", ["military"], "憲兵", ["憲兵", "資通電"]),
        ("ENT-FOR-ARMS", "對美軍購／軍售管道", "broker", ["military"], "美國", ["軍售", "軍購", "美國國防部", "美防部"]),
        ("ENT-GOV-SEC", "調查局／國安局／府院", "civic", ["party_org", "military"], "調查局", ["調查局情資", "調查局同窗", "吸收國安局", "總統府專門委員", "退休調查官"]),
        ("ENT-TECH-CHIP", "半導體／核心技術", "civic", ["fin_media", "military"], "台積電", ["台積電", "國家核心關鍵技術", "核心技術竊密", "藍海計畫"]),
        ("ENT-INFRA-CAB", "關鍵基建／海纜", "civic", ["military", "fin_media"], "海纜", ["海底電纜", "海纜", "權宜輪", "基礎設施破壞"]),
        ("ENT-MIL-OTHER", "中科院／聯勤／跨軍種", "mil", ["military"], "軍聞社", ["中山科學研究院", "中科院", "聯勤", "軍聞社", "軍備局", "魯紀賢"]),
    ]

    net_entities = []
    net_edges = []
    connected_case_ids: set[str] = set()
    era_order = {"陳時期": 0, "馬時期": 1, "蔡時期": 2, "賴時期": 3, "跨時期": 4}
    for eid, label, role, clusters, drill_q, kws in entity_defs:
        matched_ids = []
        non_a3_ids = []
        a3_cnt = 0
        eras_hit = set()
        for c in cases:
            hay = c.get("case_title", "") + " " + c.get("summary_neutral", "") + " " + c.get("tactic_tags", "")
            if any(k in hay for k in kws):
                cid = c.get("case_id", "")
                matched_ids.append(cid)
                if c.get("evidence_tier") == "A3_不起訴或無罪確定":
                    a3_cnt += 1
                else:
                    non_a3_ids.append(cid)
                eras_hit.add(short_era(c.get("era_period", "")))
                net_edges.append({"source": eid, "target": cid})
                connected_case_ids.add(cid)
        if matched_ids:
            net_entities.append(
                {
                    "id": eid,
                    "label": label,
                    "role": role,
                    "clusters": clusters,
                    "drill_q": drill_q,
                    "degree": len(matched_ids),
                    "a3_count": a3_cnt,
                    "eras": sorted(eras_hit, key=lambda x: era_order.get(x, 9)),
                    "case_ids": matched_ids,
                    "non_a3_ids": non_a3_ids,
                }
            )
    net_entities.sort(key=lambda e: (-e["degree"], -len(e["eras"]), e["label"]))

    net_cases = []
    for c in cases:
        cid = c.get("case_id", "")
        if cid not in connected_case_ids:
            continue
        b_txt, t_cls = tier_badge(c.get("evidence_tier", ""))
        net_cases.append(
            {
                "id": cid,
                "label": c.get("case_title", "")[:10],
                "title": c.get("case_title", ""),
                "era": short_era(c.get("era_period", "")),
                "year": (c.get("disclosure_date") or "")[:4],
                "tier": c.get("evidence_tier", ""),
                "badge": b_txt,
                "tone": t_cls,
            }
        )
    graph_js = {"entities": net_entities, "cases": net_cases, "edges": net_edges}

    # ---- Dual-Track Auto-Insight Engine (Track 1: Deterministic Rule Engine + Track 2: AI Briefing) ----
    try:
        from generate_ai_insights import compute_fingerprint as _calc_fp
        dataset_fingerprint = _calc_fp(cases, signals, seed_edges, sources)
    except Exception:
        import hashlib as _hl
        _h = _hl.sha256()
        for _c in sorted(cases, key=lambda x: x.get("case_id", "")):
            _h.update(("|".join([_c.get("case_id", ""), _c.get("disclosure_date", ""), _c.get("evidence_tier", ""), _c.get("docket_no", "")]) + "\n").encode("utf-8"))
        dataset_fingerprint = _h.hexdigest()[:16]

    lai_pre2024_pct = round(lai_pre2024_start / len(lai_cases) * 100, 1) if lai_cases else 0.0

    latest_disc_str = cases[0].get("disclosure_date", "") if cases else ""
    cutoff_90_str = ""
    if len(latest_disc_str) == 10:
        try:
            cutoff_90_str = (datetime.strptime(latest_disc_str, "%Y-%m-%d") - timedelta(days=90)).strftime("%Y-%m-%d")
        except ValueError:
            cutoff_90_str = ""
    recent_90_cases = [c for c in cases if cutoff_90_str and c.get("disclosure_date", "") >= cutoff_90_str]
    recent_90_ids = [c.get("case_id", "") for c in recent_90_cases]
    chip_groups_js["recent_90d"] = {"label": f"近 90 天揭露（{cutoff_90_str}起）", "ids": recent_90_ids}

    r90_a1 = sum(1 for c in recent_90_cases if c.get("evidence_tier") == "A1_判刑定讞")
    r90_a2 = sum(1 for c in recent_90_cases if c.get("evidence_tier") == "A2_起訴或審理中")
    r90_a3 = sum(1 for c in recent_90_cases if c.get("evidence_tier") == "A3_不起訴或無罪確定")
    r90_tacs = collections.Counter()
    for c in recent_90_cases:
        for t in {x.strip() for x in (c.get("tactic_tags") or "").split(";") if x.strip()}:
            r90_tacs[t] += 1
    r90_top_tacs = "／".join(f"{t}({n})" for t, n in r90_tacs.most_common(3)) or "尚無新增"
    r90_latest_btns = "".join(
        f'<button type="button" class="ai-cite-btn" data-open-case="{html.escape(c["case_id"])}" '
        f'title="{html.escape(c["case_title"])}">{html.escape(c["case_id"])} ›</button>'
        for c in recent_90_cases[:4]
    )

    robust_sig_lbls = [f["label"] for f in fisher_stats if not f["is_sz"] and f["pv_all"] < 0.05 and f["pv_ex"] < 0.05]
    marginal_lbls = [f["label"] for f in fisher_stats if not f["is_sz"] and not (f["pv_all"] < 0.05 and f["pv_ex"] < 0.05) and min(f["pv_all"], f["pv_ex"]) < 0.10]
    persist_lbls = [f["label"] for f in fisher_stats if not f["is_sz"] and min(f["pv_all"], f["pv_ex"]) >= 0.10]
    robust_txt = "、".join(robust_sig_lbls) if robust_sig_lbls else "無"
    marginal_txt = "、".join(marginal_lbls) if marginal_lbls else "無"
    persist_txt = "、".join(persist_lbls) if persist_lbls else "無"

    non_a3_ranked = sorted(net_entities, key=lambda e: (-len(e["non_a3_ids"]), -e["degree"], e["label"]))
    top3_brokers_txt = "、".join(f'{e["label"]}（{len(e["non_a3_ids"])}案）' for e in non_a3_ranked[:3])
    top_pair_lbl = f'{top_pairs[0][0][0]}＋{top_pairs[0][0][1]}（{top_pairs[0][1]}案）' if top_pairs else "—"

    rule_pulse_html = f'''
      <div class="pulse-block" data-ep-group="fact">
        <div class="pulse-head">
          <div><span class="ep-tag ep-fact">● 實證規則引擎</span><strong>全庫連動即時重算（案件＋字號＋關係鏈）</strong></div>
          <span class="mono-sm nowrap">{total_cases} 案 · {docket_cnt} 字號 · {total_seed_edges} 鏈 · #{dataset_fingerprint[:8]}</span>
        </div>
        <div class="pulse-grid">
          <div class="pulse-cell">
            <div class="pulse-k">近 90 天揭露脈動（{html.escape(cutoff_90_str)} 起）</div>
            <div class="pulse-v">共 <strong>{len(recent_90_cases)} 案</strong>（定讞 {r90_a1} · 審理 {r90_a2} · 無罪 {r90_a3}）</div>
            <div class="pulse-sub">高頻：{html.escape(r90_top_tacs)}</div>
            <div class="ai-cites" style="margin-top:6px;">
              <button type="button" class="ai-cite-btn ai-cite-strong" data-drill-group="recent_90d">下鑽 {len(recent_90_cases)} 案 ›</button>
              {r90_latest_btns}
            </div>
          </div>
          <div class="pulse-cell">
            <div class="pulse-k">Fisher 檢定與反歸因時差</div>
            <div class="pulse-v">穩健顯著：<strong>{html.escape(robust_txt)}</strong></div>
            <div class="pulse-sub">持續未降：{html.escape(persist_txt)} ｜ 賴時期 {len(lai_cases)} 案中 <strong>{lai_pre2024_start} 案（{lai_pre2024_pct}%）</strong>始發於 2024 前。</div>
          </div>
          <div class="pulse-cell">
            <div class="pulse-k">核心節點與深度稽核覆蓋</div>
            <div class="pulse-v"><strong>{html.escape(top3_brokers_txt)}</strong></div>
            <div class="pulse-sub">官方字號 {docket_cnt}/{total_cases}（A1 {a1_docket_cnt}/{a1}）· 一手司法 {official_src_cnt} 筆 · 關係鏈 {total_seed_edges} 條 · {audit_dead_cnt} 死鏈；待審 {total_pending} 則。</div>
          </div>
        </div>
      </div>'''

    # Track 2: Independent AI Dynamic Strategic Briefing (reads data/ai_insights.json safely)
    ai_path = DATA_DIR / "ai_insights.json"
    ai_data: dict = {}
    if ai_path.exists():
        try:
            ai_data = json.loads(ai_path.read_text(encoding="utf-8"))
        except Exception:
            ai_data = {}

    case_title_map = {c.get("case_id", ""): c.get("case_title", "") for c in cases}
    if ai_data and ai_data.get("status") == "ok" and isinstance(ai_data.get("insights"), dict):
        ins = ai_data["insights"]
        ai_fp = str(ai_data.get("dataset_fingerprint") or "")
        ai_cnt = ai_data.get("case_count", 0)
        ai_model = str(ai_data.get("model") or "Gemini")
        ai_gen_at = str(ai_data.get("generated_at") or "")
        is_synced = ai_fp == dataset_fingerprint
        sync_pill = (
            f'<span class="pill-badge tone-pos mini-badge">✓ 同步 #{ai_fp[:8]}</span>'
            if is_synced
            else f'<span class="pill-badge tone-warn mini-badge">◐ 待重推（{ai_cnt}→{total_cases}案）</span>'
        )
        val_info = ai_data.get("validation") or {}
        val_valid = val_info.get("valid_cited_ids_count", 0)
        val_stripped = len(val_info.get("stripped_invalid_ids") or [])

        pat_cards = []
        for p in (ins.get("emerging_patterns") or [])[:3]:
            ep_lbl = p.get("epistemic_level") or "推論"
            ep_cls = "ep-infer" if ep_lbl == "推論" else "ep-hyp"
            ep_sym = "◐" if ep_lbl == "推論" else "◇"
            cite_btns = "".join(
                f'<button type="button" class="ai-cite-btn" data-open-case="{html.escape(cid)}" '
                f'title="{html.escape(case_title_map.get(cid, cid))}">{html.escape(cid)} ›</button>'
                for cid in (p.get("cited_case_ids") or [])
                if cid in case_ids_set
            )
            pat_cards.append(
                f'<div class="ai-pat-card">'
                f'<span class="ep-tag {ep_cls}">{ep_sym} AI {html.escape(ep_lbl)}</span>'
                f'<h4>{html.escape(p.get("title", ""))}</h4>'
                f'<p>{html.escape(p.get("analysis", ""))}</p>'
                f'<div class="ai-cites">{cite_btns}</div>'
                f'</div>'
            )

        watch_rows = []
        for w in (ins.get("watch_indicators") or [])[:3]:
            watch_rows.append(
                f'<div class="ai-watch-row">'
                f'<strong>{html.escape(w.get("indicator", ""))}</strong>'
                f'<span class="ai-trig">觸發：{html.escape(w.get("trigger_condition", ""))}</span>'
                f'<div class="pulse-sub">{html.escape(w.get("rationale", ""))}</div>'
                f'</div>'
            )

        counter_rows = []
        for ch in (ins.get("counter_hypotheses") or [])[:2]:
            counter_rows.append(
                f'<div class="ai-counter-item">'
                f'<strong>反證｜{html.escape(ch.get("angle", ""))}：</strong>'
                f'{html.escape(ch.get("explanation", ""))}'
                f'</div>'
            )

        ai_briefing_html = f'''
      <div class="ai-block" data-ep-group="hyp">
        <div class="pulse-head">
          <div><span class="ep-tag ep-hyp">◇ AI 動態戰略簡報</span><strong>隨主庫異動自動重推</strong></div>
          <div class="ai-meta-bar">{sync_pill} <span class="mono-sm nowrap">{html.escape(ai_model)} · {html.escape(ai_gen_at)}</span></div>
        </div>
        <div class="ai-brief-box">{html.escape(ins.get("executive_brief", ""))}</div>
        <div class="ai-pat-grid">{"".join(pat_cards)}</div>
        <details class="ed-fold">
          <summary>AI 動態觀測指標（{len(watch_rows)}）與反證視角（{len(counter_rows)}）· 案號防幻覺核對 {val_valid}/{val_valid + val_stripped} 通過</summary>
          <div class="ed-fold-body">
            <div class="grid-2" style="margin-bottom:0;">
              <div class="pulse-cell" style="background:var(--surface);">
                <div class="pulse-k">觀測指標與觸發條件</div>
                {"".join(watch_rows)}
              </div>
              <div class="pulse-cell" style="background:var(--surface);">
                <div class="pulse-k">反證與競爭假說提醒</div>
                {"".join(counter_rows)}
                <div class="c-note" style="margin-top:8px;">{html.escape(ins.get("confidence_note", ""))}</div>
              </div>
            </div>
          </div>
        </details>
      </div>'''
    else:
        ai_briefing_html = f'''
      <div class="ai-block" data-ep-group="hyp">
        <div class="pulse-head">
          <div><span class="ep-tag ep-hyp">◇ AI 動態戰略簡報</span><strong>隨主庫異動自動重新推理</strong></div>
          <span class="pill-badge tone-muted mini-badge">待 GitHub Actions 排程生成</span>
        </div>
        <div class="c-note" style="margin-top:0;">系統已就緒 <code>generate_ai_insights.py</code>（指紋 #{dataset_fingerprint[:8]}），將於下次 GitHub Actions 排程或手動觸發時，透過 Gemini Interactions API 自動讀取最新 {total_cases} 案統計快照並生成防幻覺驗證簡報。</div>
      </div>'''

    dual_auto_insight_card_html = f'''
    <div class="card">
      <div class="card-head">
        <div class="c-title">雙軌自動洞見引擎（實證規則即時摘要 × AI 動態戰略簡報）</div>
        <div class="c-sub">資料異動即自動重算與重推 · 絕不覆寫人工核定實證</div>
      </div>
      {rule_pulse_html}
      {ai_briefing_html}
    </div>'''

    # High-Precision Duplicate Detector for Pending Review Triage
    dup_stop = {
        "共諜", "國安", "安全", "判刑", "定讞", "起訴", "案件", "中共", "中國", "台灣", "兩岸", "滲透",
        "發展", "組織", "洩密", "軍人", "軍官", "退役", "現役", "報導", "新聞", "自由", "時報", "中央",
        "公視", "檢調", "檢方", "法院", "最高", "宣判", "違反", "條例", "金流", "介選", "旅遊", "招待",
        "里長", "宮廟", "統戰", "涉案", "遭約", "約談", "涉共", "大陸", "吸收", "機密", "軍事", "國軍",
        "政府", "總統", "大選", "記者", "主播", "士官", "中校", "上校", "少校", "中將", "少將", "台商",
        "協會", "政黨", "社會", "反滲", "透法", "安法", "國安法", "反滲透", "滲透法", "國家安", "全法",
        "陸海空", "空軍刑", "軍刑法", "判刑定", "無罪確", "定讞案", "赴中旅", "中旅遊", "免費旅", "落地招",
        "地招待", "接受中", "受中共", "中共資", "共資助", "發展組", "展組織", "軍事機", "事機密", "涉反滲",
        "共諜案", "地檢署", "士官兵", "軍人拍", "投降片", "拍投降", "拍攝投", "攝投降", "判無罪", "獲判無",
        "無罪定", "有期徒", "期徒刑", "徒刑定", "退役軍", "現役軍", "退役上", "現役士", "涉共諜", "淪共諜",
        "選罷法", "收中共", "在台發", "台發展", "違反國", "反國安", "台灣人", "中華統", "華統一", "統一促",
        "促進黨", "統促黨", "民進黨", "共產黨", "宮廟吸", "中國勢", "橋頭地", "頭地檢", "新北地", "台北地",
    }

    def extract_sig_tokens(text: str) -> set[str]:
        # Remove digits and sentence duration units so "判4年" / "10年" don't cause false duplicates
        cleaned = re.sub(r"[0-9０-９一二三四五六七八九十百千萬億]+[年月日個半]*", " ", text or "")
        cleaned = re.sub(r"[^\u4e00-\u9fffA-Za-z]", " ", cleaned)
        out: set[str] = set()
        for chunk in cleaned.split():
            for n in (3, 2):
                for i in range(len(chunk) - n + 1):
                    g = chunk[i : i + n]
                    if g not in dup_stop and len(g.strip()) == n:
                        out.add(g)
        return out

    case_dup_index = [
        (c, extract_sig_tokens(c.get("case_title", "")), extract_sig_tokens(c.get("summary_neutral", "")[:100]))
        for c in cases
    ]

    def find_dup_case(ext_title: str, raw_title: str, summ: str) -> tuple[str, str, list[str]]:
        ptoks = extract_sig_tokens(f"{ext_title} {raw_title} {summ[:90]}")
        best: tuple[int, dict, list[str]] | None = None
        for c, t_toks, s_toks in case_dup_index:
            hit_t3 = [w for w in (ptoks & t_toks) if len(w) == 3]
            hit_s3 = [w for w in (ptoks & s_toks) if len(w) == 3 and w not in hit_t3]
            hit_t2 = [w for w in (ptoks & t_toks) if len(w) == 2]
            score = len(hit_t3) * 8 + len(hit_s3) * 4 + len(hit_t2) * 2
            if not best or score > best[0]:
                terms = (hit_t3 + hit_s3 + hit_t2)[:3]
                best = (score, c, terms)
        if best and best[0] >= 12:
            return best[1].get("case_id", ""), best[1].get("case_title", ""), best[2]
        return "", "", []

    # Next case sequence suggestion per year for CSV promotion template
    max_seq_by_year: dict[str, int] = collections.defaultdict(int)
    for c in cases:
        m = re.match(r"CASE-(\d{4})-(\d+)", c.get("case_id", ""))
        if m:
            max_seq_by_year[m.group(1)] = max(max_seq_by_year[m.group(1)], int(m.group(2)))
    next_src_num = len(sources) + 1

    def _signal_topic(cat: str) -> str:
        c = (cat or "").strip()
        if "宮廟" in c or "宗教" in c:
            return "宮廟宗教"
        if "里長" in c:
            return "里長基層"
        if "法制" in c or "法律" in c:
            return "法制轉折"
        if any(k in c for k in ("科技", "基建")):
            return "科技與基建"
        if any(k in c for k in ("軍", "情治", "反情報", "官方")):
            return "軍方與國安"
        return "媒體與政黨"

    # Signals & Pending JSON payload (enables client-side search, split triage, duplicate check, CSV export & pagination!)
    signals_js = []
    sig_topic_counts: collections.Counter = collections.Counter()
    for s in signals:
        sid = s.get("signal_id", "")
        ds = s.get("dispute_status", "")
        sig_blob = (s.get("counter_statement") or "") + (s.get("signal_title") or "")
        if ds == "disputed":
            st_badge, st_cls = "△ 爭議併陳", "tone-warn"
        elif any(k in sig_blob for k in ("無罪", "不起訴", "查無不法")):
            st_badge, st_cls = "○ 無罪／不起訴", "tone-pos"
        else:
            st_badge, st_cls = "■ 官方／已確認", "tone-info"
        sdate = s.get("first_reported_date", "")
        era_key = "chen" if sdate < "2008-05-20" else ("ma" if sdate < "2016-05-20" else ("tsai" if sdate < "2024-05-20" else "lai"))
        pid = (s.get("promoted_case_id") or "").strip()
        topic = _signal_topic(s.get("domain_category", ""))
        sig_topic_counts[topic] += 1
        signals_js.append(
            {
                "kind": "verified",
                "id": sid,
                "era": era_key,
                "topic": topic,
                "category": s.get("domain_category", ""),
                "date": sdate,
                "title": s.get("signal_title", ""),
                "badge": st_badge,
                "tone": st_cls,
                "summary": s.get("summary_neutral", ""),
                "counter": s.get("counter_statement", ""),
                "source_url": s.get("source_url", ""),
                "counter_url": s.get("counter_source_url", ""),
                "promoted_case_id": pid if pid in case_ids_set else "",
                "review_status": "verified",
            }
        )

    sig_topic_order = ["宮廟宗教", "里長基層", "媒體與政黨", "軍方與國安", "法制轉折", "科技與基建"]
    sig_topic_pills_html = "".join(
        f'<button type="button" class="pill sig-topic-pill" data-sig-topic="{t}">{t} <span class="pill-n">{sig_topic_counts[t]}</span></button>'
        for t in sig_topic_order
        if sig_topic_counts[t] > 0
    )

    pending_auto_passed = 0
    pending_needs_review = 0
    pending_dup_cnt = 0
    pending_new_cnt = 0
    for idx_p, p in enumerate(pending, 1):
        ext = p.get("extraction") or {}
        rs = ext.get("review_status") or "needs_review"
        if rs == "auto_passed":
            pending_auto_passed += 1
        else:
            pending_needs_review += 1
        et = ext.get("evidence_tier") or "C_主流媒體報導"
        eb_txt, eb_cls = tier_badge(et)
        pub = p.get("publisher", "") or "自動抓取"
        ret = (p.get("retrieved_at", "") or "")[:10]
        title = ext.get("case_title") or p.get("title", "")
        raw_title = p.get("title", "")
        summ = ext.get("summary_neutral") or ext.get("reason") or "已由自動化管線擷取，待人工複核確認是否納入正式庫。"
        dup_id, dup_title, dup_terms = find_dup_case(title, raw_title, summ)
        if dup_id:
            pending_dup_cnt += 1
        else:
            pending_new_cnt += 1

        # Infer suggested fields for 1-click CSV promotion
        blob = f"{title} {raw_title} {summ}"
        statutes_list = list(ext.get("legal_statutes") or [])
        if not statutes_list:
            for st_kw in ("國家安全法", "反滲透法", "陸海空軍刑法", "公職人員選舉罷免法", "洗錢防制法", "銀行法"):
                if st_kw in blob or (st_kw == "國家安全法" and "國安法" in blob) or (st_kw == "公職人員選舉罷免法" and "選罷法" in blob):
                    statutes_list.append(st_kw)
        tactics_list = list(ext.get("tactic_tags") or [])
        if not tactics_list:
            tactic_rules = [
                ("情報蒐集", ("洩密", "機密", "情蒐", "預警機", "軍事")),
                ("發展組織", ("發展組織", "吸收", "組織", "臥龍會")),
                ("社團滲透", ("統促黨", "共產黨", "婦聯", "宮廟", "協會", "里長")),
                ("介選金流", ("介選", "選罷", "反滲透", "資助選", "招待", "賄選")),
                ("地下匯兌", ("地下匯兌", "虛擬貨幣", "匯兌", "放款")),
                ("媒體認知", ("主播", "記者", "假民調", "廣播", "網媒", "投降片")),
                ("統戰交流", ("旅遊", "落地招待", "統戰", "宗教", "媽祖")),
            ]
            for tag_lbl, tag_kws in tactic_rules:
                if any(k in blob for k in tag_kws):
                    tactics_list.append(tag_lbl)

        yr_m = re.search(r"(20\d{2})", f"{ret} {raw_title} {summ}")
        sug_yr = yr_m.group(1) if yr_m else built_date[:4]
        sug_era = "2000-2008_陳時期" if int(sug_yr) <= 2007 else "2008-2016_馬時期" if int(sug_yr) <= 2015 else ("2016-2024_蔡時期" if int(sug_yr) <= 2023 else "2024-2026_賴時期")
        signals_js.append(
            {
                "kind": "pending",
                "id": p.get("source_id") or f"PEND-{idx_p:03d}",
                "era": "pending",
                "category": pub,
                "date": ret,
                "title": title,
                "raw_title": raw_title if raw_title != title else "",
                "badge": eb_txt,
                "tone": eb_cls,
                "evidence_tier": et,
                "review_status": rs,
                "summary": summ,
                "counter": "",
                "source_url": p.get("url", ""),
                "url_hash": p.get("url_hash", ""),
                "counter_url": "",
                "promoted_case_id": "",
                "dup_case_id": dup_id,
                "dup_case_title": dup_title,
                "dup_terms": dup_terms,
                "sug_era": sug_era,
                "sug_year": sug_yr,
                "sug_docket": ext.get("docket_no") or "",
                "sug_statutes": ";".join(statutes_list[:4]),
                "sug_tactics": ";".join(tactics_list[:4]),
                "sug_outcome": ext.get("instance") or ("判刑定讞（待補刑度）" if et == "A1_判刑定讞" else ("起訴／審理中" if et == "A2_起訴或審理中" else "待核對")),
            }
        )

    chen_sig = sum(1 for s in signals if s.get("first_reported_date", "") < "2008-05-20")
    ma_sig = sum(1 for s in signals if "2008-05-20" <= s.get("first_reported_date", "") < "2016-05-20")
    tsai_sig = sum(1 for s in signals if "2016-05-20" <= s.get("first_reported_date", "") < "2024-05-20")
    lai_sig = total_signals - chen_sig - ma_sig - tsai_sig
    sig_tab_total = total_signals + total_pending

    tactic_filter_pills = "".join(
        f'<button type="button" class="pill tactic-pill" data-tactic="{html.escape(t)}">{html.escape(t)} <span class="pill-n">{cnt}</span></button>'
        for t, cnt in tactic_counts.most_common()
    )

    doc = f'''<!DOCTYPE html>
<html lang="zh-Hant-TW" data-theme="ivory">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<meta name="description" content="《溯線 Traceline TW》27 年滲透全貌：從軍情洩密，擴散至政黨基層、半導體與海纜（2000–2026）。個人發起、非黨派、可稽核的台灣國安司法與開源情報共編圖譜。">
<meta property="og:type" content="website">
<meta property="og:title" content="溯線 Traceline TW｜27 年滲透全貌：從軍情洩密，擴散至政黨基層、半導體與海纜">
<meta property="og:description" content="個人發起、開放共編的台灣 2000–2026 境外滲透公開實證資料庫：涵蓋司法判決字號、人際金流關係鏈、前導訊號時差模型與 AI 雙軌推理。">
<meta property="og:url" content="https://harviecylee-coder.github.io/tw-osint-network/">
<title>溯線 Traceline TW｜27 年滲透全貌：從軍情洩密，擴散至政黨基層、半導體與海纜</title>
<link rel="icon" href="data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 32 32'%3E%3Crect width='32' height='32' rx='7' fill='%231B1A18'/%3E%3Cpath d='M8.5 22.5 L15.5 14 L23.5 9.5' stroke='%239E3A20' stroke-width='2.6' stroke-linecap='round' fill='none'/%3E%3Ccircle cx='8.5' cy='22.5' r='3' fill='%23F5F2EB'/%3E%3Ccircle cx='15.5' cy='14' r='2.6' fill='%23F5F2EB'/%3E%3Ccircle cx='23.5' cy='9.5' r='3.2' fill='%239E3A20'/%3E%3C/svg%3E">
<style>
  :root,[data-theme="ivory"]{{
    --bg:#F5F2EB;
    --surface:#FFFFFF;
    --surface-2:#FAF8F4;
    --tint:#ECE8DE;
    --ink:#1B1A18;
    --muted:#5B574E;
    --line:rgba(27,26,24,0.09);
    --line-strong:rgba(27,26,24,0.18);
    --shadow:0 1px 2px rgba(27,26,24,0.04), 0 6px 18px rgba(27,26,24,0.035);
    --risk:#9E3A20; --risk-bg:rgba(158,58,32,0.10);
    --pos:#1D5C3F;  --pos-bg:rgba(29,92,63,0.10);
    --warn:#8D5808; --warn-bg:rgba(176,112,16,0.12);
    --info:#2B5368; --info-bg:rgba(43,83,104,0.11);
    --era-chen:#6E4F73; --era-ma:#5D594F; --era-tsai:#2E596E; --era-lai:#1D5C3F; --era-cross:#9B8A72;
    --font-sans:system-ui,-apple-system,"PingFang TC","Noto Sans TC","Microsoft JhengHei",sans-serif;
    --font-serif:"Songti TC","Noto Serif TC","PMingLiU",Georgia,serif;
    --font-mono:ui-monospace,"SF Mono",Menlo,Consolas,monospace;
  }}
  [data-theme="paper"]{{
    --bg:#E7E4DC;
    --surface:#F7F5F0;
    --surface-2:#EFECE4;
    --tint:#DCD8CE;
    --ink:#181715;
    --muted:#504D46;
    --line:rgba(24,23,21,0.10);
    --line-strong:rgba(24,23,21,0.20);
    --shadow:0 1px 2px rgba(24,23,21,0.05);
  }}
  [data-theme="vinyl"]{{
    --bg:#151514;
    --surface:#20201E;
    --surface-2:#272724;
    --tint:#2C2C28;
    --ink:#F1EFE9;
    --muted:#BEB9AE;
    --line:rgba(241,239,233,0.11);
    --line-strong:rgba(241,239,233,0.24);
    --shadow:0 2px 12px rgba(0,0,0,0.30);
    --risk:#E88B6F; --risk-bg:rgba(232,139,111,0.18);
    --pos:#76CE9F;  --pos-bg:rgba(118,206,159,0.17);
    --warn:#ECC074; --warn-bg:rgba(236,192,116,0.17);
    --info:#93C2DE; --info-bg:rgba(147,194,222,0.18);
    --era-chen:#C29DC8; --era-ma:#999488; --era-tsai:#7CA8C2; --era-lai:#6EBF95; --era-cross:#B8A488;
  }}

  *{{box-sizing:border-box;margin:0;padding:0;}}
  html{{scroll-behavior:smooth;}}
  body{{
    background:var(--bg);
    color:var(--ink);
    font-family:var(--font-sans);
    font-size:14.5px;
    line-height:1.58;
    -webkit-font-smoothing:antialiased;
    padding-bottom:40px;
    transition:background 0.2s ease, color 0.2s ease;
  }}
  button,input,select{{font-family:inherit;color:inherit;}}
  button:focus-visible, input:focus-visible, select:focus-visible, a:focus-visible, [tabindex="0"]:focus-visible{{
    outline:2px solid var(--info);
    outline-offset:2px;
  }}

  .shell{{max-width:1040px;margin:0 auto;padding:0 16px;}}
  @media(max-width:480px){{.shell{{padding:0 12px;}}}}

  /* Sticky Top Navigation */
  .topbar{{
    position:sticky;top:0;z-index:30;
    background:color-mix(in srgb, var(--bg) 92%, transparent);
    backdrop-filter:blur(10px);
    -webkit-backdrop-filter:blur(10px);
    border-bottom:1px solid var(--line);
    padding:10px 0 9px;
  }}
  .top-row{{display:flex;align-items:center;justify-content:space-between;gap:10px;margin-bottom:9px;}}
  .app-title{{display:flex;align-items:baseline;gap:8px;flex-wrap:wrap;}}
  .app-title strong{{font-size:15.5px;letter-spacing:-0.015em;font-weight:800;}}
  .app-title span{{font-family:var(--font-mono);font-size:11px;color:var(--muted);}}
  .top-actions{{display:flex;align-items:center;gap:8px;}}
  .kbd-hint{{display:none;font-family:var(--font-mono);font-size:10.5px;color:var(--muted);background:var(--tint);padding:3px 7px;border-radius:5px;}}
  @media(min-width:720px){{.kbd-hint{{display:inline-flex;align-items:center;gap:4px;}}}}
  .theme-dots{{display:inline-flex;background:var(--tint);border-radius:999px;padding:2px;gap:2px;border:1px solid var(--line);}}
  .t-btn{{border:none;background:transparent;color:var(--muted);font-size:11.5px;font-weight:600;padding:3px 9px;border-radius:999px;cursor:pointer;transition:all 0.15s;}}
  .t-btn:hover{{color:var(--ink);}}
  .t-btn.active{{background:var(--surface);color:var(--ink);box-shadow:0 1px 2px rgba(0,0,0,0.08);}}

  .tabs{{display:grid;grid-template-columns:repeat(5,1fr);background:var(--tint);border-radius:9px;padding:3px;gap:3px;border:1px solid var(--line);}}
  .tab-btn{{
    border:none;background:transparent;color:var(--muted);
    font-size:12.5px;font-weight:600;padding:7px 4px;border-radius:6px;
    cursor:pointer;white-space:nowrap;transition:all 0.15s;
    font-variant-numeric:tabular-nums;
  }}
  .tab-btn:hover{{color:var(--ink);}}
  .tab-btn.active{{background:var(--surface);color:var(--ink);box-shadow:0 1px 3px rgba(0,0,0,0.07);}}
  @media(max-width:420px){{.topbar{{padding:7px 0 7px;}}.top-row{{margin-bottom:6px;}}.tab-btn{{font-size:11.5px;padding:6px 2px;}}}}

  /* Panels & Editorial Headings */
  .panel{{display:none;padding-top:18px;animation:fadeIn 0.18s ease;}}
  .panel.active{{display:block;}}
  @keyframes fadeIn{{from{{opacity:0;transform:translateY(3px);}}to{{opacity:1;transform:none;}}}}

  .hero-head{{margin-bottom:14px;}}
  .headline{{font-family:var(--font-serif);font-size:clamp(21px,3.2vw,28px);line-height:1.28;letter-spacing:-0.015em;font-weight:700;margin-bottom:5px;}}
  .sub-line{{font-size:13px;color:var(--muted);line-height:1.5;}}

  /* Surface Cards & Grids */
  .card{{
    background:var(--surface);
    border:1px solid var(--line);
    border-radius:10px;
    padding:16px 18px;
    margin-bottom:14px;
    box-shadow:var(--shadow);
  }}
  .card-head{{display:flex;align-items:baseline;justify-content:space-between;gap:10px;flex-wrap:wrap;margin-bottom:10px;}}
  .c-title{{font-size:13.5px;font-weight:700;letter-spacing:-0.01em;}}
  .c-sub{{font-size:11.5px;color:var(--muted);font-family:var(--font-mono);}}
  .c-note{{font-size:11.5px;color:var(--muted);margin-top:9px;line-height:1.5;}}

  .grid-2{{display:grid;grid-template-columns:1fr;gap:14px;margin-bottom:14px;}}
  .grid-2 > *, .grid-2-asym > *, .net-layout > *, .card{{min-width:0;}}
  @media(min-width:760px){{.grid-2{{grid-template-columns:1fr 1fr;}}.grid-2 .card{{margin-bottom:0;}}}}
  .grid-2-asym{{display:grid;grid-template-columns:1fr;gap:14px;margin-bottom:14px;}}
  @media(min-width:820px){{.grid-2-asym{{grid-template-columns:1.25fr 1fr;}}.grid-2-asym .card{{margin-bottom:0;}}}}

  /* Interactive KPI Grid */
  .kpi-grid{{display:grid;grid-template-columns:repeat(2,1fr);gap:10px;margin-bottom:14px;}}
  @media(min-width:760px){{.kpi-grid{{grid-template-columns:repeat(4,1fr);gap:12px;}}}}
  .kpi-card{{
    text-align:left;border:1px solid var(--line);background:var(--surface);
    border-radius:10px;padding:14px 15px;cursor:pointer;
    display:flex;flex-direction:column;justify-content:space-between;gap:6px;
    box-shadow:var(--shadow);transition:transform 0.15s ease, border-color 0.15s ease, background 0.15s ease;
  }}
  .kpi-card:hover{{transform:translateY(-2px);border-color:var(--line-strong);background:var(--surface-2);}}
  .kpi-top{{display:flex;align-items:flex-start;justify-content:space-between;gap:4px;min-height:28px;}}
  .kpi-lbl{{font-size:11.5px;color:var(--muted);font-weight:600;line-height:1.25;}}
  .kpi-go{{font-size:10.5px;color:var(--muted);opacity:0.75;white-space:nowrap;flex-shrink:0;transition:transform 0.15s;}}
  .kpi-card:hover .kpi-go{{transform:translateX(2px);opacity:1;color:var(--ink);}}
  @media(max-width:440px){{.kpi-card{{padding:12px 11px;}}.kpi-lbl{{font-size:11px;}}.kpi-go{{font-size:10px;}}}}
  .kpi-val{{font-family:var(--font-mono);font-size:clamp(26px,3.5vw,32px);font-weight:700;line-height:1.1;letter-spacing:-0.02em;font-variant-numeric:tabular-nums;}}
  .kpi-unit{{font-family:var(--font-sans);font-size:13px;font-weight:600;color:var(--muted);margin-left:3px;}}
  .kpi-meta{{font-size:11.5px;color:var(--muted);line-height:1.35;}}
  .kpi-meta strong{{color:var(--ink);font-weight:600;}}
  .kpi-foot{{font-family:var(--font-mono);font-size:10px;color:var(--muted);opacity:0.9;margin-top:2px;}}
  .nowrap{{white-space:nowrap;}}

  /* Epistemic Strip & Badges */
  .insight-strip{{
    background:var(--tint);border:1px solid var(--line);border-radius:9px;
    padding:11px 14px;margin-bottom:14px;font-size:13px;line-height:1.55;
  }}
  .ep-tag{{display:inline-block;font-family:var(--font-mono);font-size:10.5px;font-weight:700;padding:1.5px 7px;border-radius:4px;margin-right:6px;vertical-align:baseline;}}
  .ep-fact{{color:var(--pos);background:var(--pos-bg);}}
  .ep-infer{{color:var(--warn);background:var(--warn-bg);}}
  .ep-hyp{{color:var(--info);background:var(--info-bg);}}

  .pill-badge{{display:inline-block;font-size:11px;font-weight:600;padding:2px 7px;border-radius:5px;white-space:nowrap;}}
  .mini-badge{{font-size:10px;padding:1px 5px;}}
  .tone-risk{{color:var(--risk);background:var(--risk-bg);}}
  .tone-pos{{color:var(--pos);background:var(--pos-bg);}}
  .tone-warn{{color:var(--warn);background:var(--warn-bg);}}
  .tone-info{{color:var(--info);background:var(--info-bg);}}
  .tone-muted{{color:var(--muted);background:var(--tint);}}

  /* Charts: Timeline & Proportion Bars */
  .tl-scroll{{overflow-x:auto;-webkit-overflow-scrolling:touch;}}
  .chart-svg{{width:100%;height:auto;display:block;overflow:visible;}}
  @media(max-width:560px){{.tl-scroll .chart-svg{{min-width:600px;}}}}
  .mob-scroll-cue{{display:none;font-family:var(--font-mono);font-size:10.5px;color:var(--muted);margin-top:4px;text-align:right;}}
  @media(max-width:560px){{.mob-scroll-cue{{display:block;}}}}
  .tl-bar{{cursor:pointer;transition:opacity 0.15s;}}
  .tl-bar:hover{{opacity:0.82;}}
  .tl-legend{{display:flex;flex-wrap:wrap;gap:12px;margin-top:6px;font-size:11.5px;color:var(--muted);}}
  .tl-legend span{{display:inline-flex;align-items:center;gap:5px;}}
  .dot{{display:inline-block;width:8px;height:8px;border-radius:2px;flex-shrink:0;}}

  .prop-group{{margin-bottom:14px;}}
  .prop-group:last-child{{margin-bottom:0;}}
  .prop-lbl{{font-size:12px;font-weight:700;margin-bottom:6px;color:var(--ink);}}
  .prop-track{{display:flex;height:14px;border-radius:6px;overflow:hidden;gap:2px;background:var(--tint);}}
  .prop-seg{{border:none;height:100%;cursor:pointer;transition:filter 0.15s, transform 0.15s;padding:0;}}
  .prop-seg:hover{{filter:brightness(1.12);}}
  .prop-legs{{display:flex;flex-wrap:wrap;gap:6px 12px;margin-top:8px;}}
  .prop-leg{{
    border:none;background:transparent;cursor:pointer;padding:2px 4px;border-radius:4px;
    display:inline-flex;align-items:center;gap:5px;font-size:11.5px;color:var(--muted);
    font-variant-numeric:tabular-nums;transition:background 0.15s, color 0.15s;
  }}
  .prop-leg:hover{{background:var(--tint);color:var(--ink);}}
  .prop-leg strong{{color:var(--ink);font-family:var(--font-mono);}}
  .leg-pct{{font-family:var(--font-mono);font-size:10.5px;}}

  /* Navigation Shortcuts */
  .jump-btn{{
    display:flex;align-items:center;justify-content:space-between;gap:10px;
    width:100%;border:none;background:transparent;color:var(--ink);text-align:left;
    padding:11px 6px;border-bottom:1px solid var(--line);cursor:pointer;
    border-radius:6px;transition:background 0.15s;
  }}
  .jump-btn:last-child{{border-bottom:none;}}
  .jump-btn:hover{{background:var(--tint);}}
  .j-main{{font-size:13.5px;font-weight:600;}}
  .j-sub{{font-size:11.5px;color:var(--muted);font-family:var(--font-mono);margin-top:2px;}}
  .j-go{{font-size:12px;color:var(--info);white-space:nowrap;font-weight:600;}}

  /* Tables */
  .table-scroll{{overflow-x:auto;-webkit-overflow-scrolling:touch;}}
  table.ledger{{width:100%;border-collapse:collapse;font-variant-numeric:tabular-nums;}}
  .ledger th{{text-align:left;font-size:11.5px;color:var(--muted);font-weight:600;padding:7px 6px 9px;border-bottom:1px solid var(--line-strong);white-space:nowrap;}}
  .ledger td{{padding:10px 6px;border-bottom:1px solid var(--line);vertical-align:middle;}}
  .ledger th.num, .ledger td.num, .num{{text-align:right;}}
  .ledger tr.case-row, .ledger tr.click-row{{cursor:pointer;transition:background 0.12s;}}
  .ledger tr.case-row:hover, .ledger tr.click-row:hover{{background:var(--tint);}}
  .ledger tr:last-child td{{border-bottom:none;}}
  .mono-cell{{font-family:var(--font-mono);font-size:11.5px;white-space:nowrap;}}
  @media(max-width:440px){{.mono-cell{{font-size:10.5px;}}.ledger th, .ledger td{{padding:8px 4px;}}}}
  .mono-sm{{font-family:var(--font-mono);font-size:11px;color:var(--muted);}}
  .muted-zero{{color:var(--muted);opacity:0.5;}}
  .num-link, .txt-link{{border:none;background:transparent;cursor:pointer;font-weight:700;padding:2px 6px;border-radius:4px;transition:background 0.12s;}}
  .num-link{{font-family:var(--font-mono);font-size:12.5px;color:var(--info);}}
  .txt-link{{font-size:13px;color:var(--ink);padding-left:0;}}
  .num-link:hover, .txt-link:hover{{background:var(--info-bg);color:var(--info);}}

  /* Insight Tab: Interactive Chains, Epistemic Filter & Strategy Matrix */
  .ep-filter-bar{{display:flex;align-items:center;justify-content:space-between;flex-wrap:wrap;gap:8px;margin-bottom:14px;}}
  .chain-list{{display:flex;flex-direction:column;gap:14px;}}
  .chain-item{{padding-bottom:14px;border-bottom:1px solid var(--line);}}
  .chain-item:last-child{{padding-bottom:0;border-bottom:none;}}
  .chain-head{{display:flex;flex-wrap:wrap;align-items:baseline;gap:8px;margin-bottom:8px;}}
  .chain-head strong{{font-size:13.5px;}}
  .chain-head span{{font-size:11.5px;color:var(--muted);}}
  .chain-track{{display:flex;flex-wrap:wrap;align-items:center;gap:6px;}}
  .cn-node{{
    display:inline-flex;align-items:center;gap:5px;border:1px solid transparent;
    border-radius:6px;padding:5px 9px;font-size:12px;line-height:1.25;
  }}
  .cn-clickable{{cursor:pointer;transition:transform 0.12s, border-color 0.12s;}}
  .cn-clickable:hover{{transform:translateY(-1px);border-color:currentColor;}}
  .cn-yr{{font-family:var(--font-mono);font-size:10.5px;font-weight:700;opacity:0.85;}}
  .cn-lbl{{font-weight:600;}}
  .cn-arr{{color:var(--muted);font-family:var(--font-mono);font-size:12px;}}

  .ins-row{{margin-bottom:11px;padding-bottom:11px;border-bottom:1px solid var(--line);font-size:13.5px;line-height:1.62;}}
  .ins-row:last-child{{margin-bottom:0;padding-bottom:0;border-bottom:none;}}
  .ins-row code{{font-family:var(--font-mono);font-size:12px;background:var(--tint);padding:1px 5px;border-radius:4px;}}

  /* Strategic Evolution Timeline & Pillar Cards */
  .evo-grid{{display:grid;grid-template-columns:1fr;gap:11px;margin:12px 0 16px;}}
  @media(min-width:680px){{.evo-grid{{grid-template-columns:repeat(2,1fr);}}}}
  .evo-stage{{background:var(--surface-2);border:1px solid var(--line);border-left:3px solid var(--info);border-radius:8px;padding:13px 15px;}}
  .evo-stage.era-chen{{border-left-color:var(--era-chen);}}
  .evo-stage.era-ma{{border-left-color:var(--era-ma);}}
  .evo-stage.era-tsai{{border-left-color:var(--era-tsai);}}
  .evo-stage.era-lai{{border-left-color:var(--era-lai);}}
  .evo-yr{{font-family:var(--font-mono);font-size:11px;font-weight:700;color:var(--info);margin-bottom:3px;}}
  .evo-title{{font-size:13.5px;font-weight:700;margin-bottom:5px;}}
  .evo-desc{{font-size:12.5px;color:var(--muted);line-height:1.5;}}

  .strat-pills{{display:flex;flex-wrap:wrap;gap:6px;margin:10px 0 14px;}}
  .metric-chip{{
    border:1px solid var(--line);background:var(--surface-2);color:var(--ink);
    font-size:12px;font-weight:600;padding:4px 10px;border-radius:999px;cursor:pointer;
    display:inline-flex;align-items:center;gap:5px;transition:all 0.14s;
  }}
  .metric-chip:hover{{background:var(--ink);color:var(--surface);border-color:var(--ink);}}
  .metric-chip strong{{font-family:var(--font-mono);}}

  .pillar-grid{{display:grid;grid-template-columns:1fr;gap:12px;}}
  @media(min-width:760px){{.pillar-grid{{grid-template-columns:1fr 1fr;}}}}
  .pillar-card{{background:var(--surface-2);border:1px solid var(--line);border-radius:8px;padding:13px 15px;}}
  .pillar-card h4{{font-size:13.5px;margin:5px 0 6px;line-height:1.35;}}
  .pillar-card p{{font-size:12.5px;color:var(--ink);line-height:1.6;opacity:0.92;}}

  /* Dual-Track Auto-Insight Engine (Track 1 Rule Pulse + Track 2 AI Briefing) */
  .pulse-block, .ai-block{{padding-top:10px;border-top:1px solid var(--line);margin-top:10px;}}
  .pulse-block:first-of-type{{padding-top:0;border-top:none;margin-top:0;}}
  .pulse-head{{display:flex;flex-wrap:wrap;align-items:center;justify-content:space-between;gap:6px 10px;margin-bottom:9px;font-size:12.5px;}}
  .ai-meta-bar{{display:flex;flex-wrap:wrap;align-items:center;gap:6px;}}
  .pulse-grid{{display:grid;grid-template-columns:1fr;gap:10px;}}
  @media(min-width:760px){{.pulse-grid{{grid-template-columns:repeat(3,1fr);}}}}
  .pulse-cell{{background:var(--surface-2);border:1px solid var(--line);border-radius:8px;padding:11px 12px;min-width:0;}}
  .pulse-k{{font-family:var(--font-mono);font-size:10.5px;font-weight:700;color:var(--muted);margin-bottom:4px;}}
  .pulse-v{{font-size:13px;line-height:1.5;color:var(--ink);margin-bottom:4px;}}
  .pulse-sub{{font-size:12px;line-height:1.52;color:var(--muted);}}
  .ai-brief-box{{
    background:var(--info-bg);border-left:3px solid var(--info);border-radius:7px;
    padding:11px 13px;font-size:13.2px;line-height:1.62;color:var(--ink);margin-bottom:10px;
  }}
  .ai-pat-grid{{display:grid;grid-template-columns:1fr;gap:10px;}}
  @media(min-width:760px){{.ai-pat-grid{{grid-template-columns:repeat(3,1fr);}}}}
  .ai-pat-card{{background:var(--surface-2);border:1px solid var(--line);border-radius:8px;padding:11px 12px;display:flex;flex-direction:column;min-width:0;}}
  .ai-pat-card h4{{font-size:13px;margin:5px 0 5px;line-height:1.38;}}
  .ai-pat-card p{{font-size:12.2px;line-height:1.58;color:var(--ink);opacity:0.92;margin-bottom:8px;flex:1;}}
  .ai-cites{{display:flex;flex-wrap:wrap;gap:5px;}}
  .ai-cite-btn{{
    border:1px solid var(--line-strong);background:var(--surface);color:var(--info);
    font-family:var(--font-mono);font-size:10.5px;font-weight:600;padding:2px 7px;
    border-radius:5px;cursor:pointer;transition:all 0.12s;
  }}
  .ai-cite-btn:hover{{background:var(--info);color:#FFFFFF;border-color:var(--info);}}
  .ai-cite-strong{{background:var(--info-bg);border-color:var(--info);}}
  .ai-watch-row{{padding:6px 0;border-bottom:1px solid var(--line);font-size:12.2px;line-height:1.5;}}
  .ai-watch-row:last-child{{border-bottom:none;padding-bottom:0;}}
  .ai-watch-row strong{{display:block;font-size:12.5px;color:var(--ink);}}
  .ai-trig{{display:block;font-family:var(--font-mono);font-size:11px;color:var(--warn);margin:2px 0;}}
  .ai-counter-item{{font-size:12.2px;line-height:1.55;color:var(--ink);padding:5px 0;border-bottom:1px solid var(--line);}}
  .ai-counter-item:last-of-type{{border-bottom:none;}}
  .ed-fold{{margin-top:10px;border:1px solid var(--line);border-radius:8px;background:var(--surface-2);padding:8px 11px;}}
  .ed-fold summary{{
    cursor:pointer;font-size:12px;font-weight:700;color:var(--info);list-style:none;
    display:flex;align-items:center;justify-content:space-between;gap:8px;user-select:none;
  }}
  .ed-fold summary::-webkit-details-marker{{display:none;}}
  .ed-fold summary::after{{content:"展開 ▾";font-family:var(--font-mono);font-size:11px;color:var(--muted);flex-shrink:0;}}
  .ed-fold[open] summary::after{{content:"收合 ▲";}}
  .ed-fold-body{{margin-top:9px;}}
  .fisher-tbl .sub-th{{display:block;font-family:var(--font-mono);font-size:10px;font-weight:500;color:var(--muted);}}
  @media(max-width:440px){{
    .fisher-tbl th, .fisher-tbl td{{padding:7px 3px;font-size:11px;}}
    .fisher-tbl .mono-cell{{font-size:10px;}}
    .fisher-tbl .mini-badge{{font-size:9.5px;padding:1px 4px;}}
  }}
  .era-tier-tbl th.num, .era-tier-tbl td.num{{width:15%;}}
  .era-tier-tbl td:first-child{{white-space:nowrap;}}
  @media(max-width:560px){{.era-tier-tbl{{min-width:420px;}}}}

  /* Structure Tab: Interactive Heatmap & Pair Bars */
  .hm-wrap{{overflow-x:auto;-webkit-overflow-scrolling:touch;}}
  .hm-table{{width:100%;border-collapse:separate;border-spacing:4px;font-variant-numeric:tabular-nums;}}
  @media(max-width:560px){{.hm-table{{min-width:450px;}}}}
  .hm-table th{{font-size:11.5px;color:var(--muted);font-weight:600;text-align:center;padding:4px;white-space:nowrap;}}
  .hm-table th:first-child{{text-align:left;width:120px;}}
  .hm-col-btn, .hm-row-btn{{
    border:none;background:transparent;cursor:pointer;color:var(--ink);
    font-size:12px;font-weight:600;padding:3px 5px;border-radius:5px;transition:background 0.12s;white-space:nowrap;
  }}
  .hm-row-btn{{display:flex;align-items:center;justify-content:space-between;width:100%;gap:6px;text-align:left;}}
  .hm-tot{{font-family:var(--font-mono);font-size:10.5px;color:var(--muted);}}
  .hm-col-btn:hover, .hm-row-btn:hover{{background:var(--tint);}}
  .hm-td{{text-align:center;}}
  .hm-cell{{
    display:inline-flex;align-items:center;justify-content:center;
    width:100%;min-width:44px;height:28px;border-radius:5px;border:none;
    font-family:var(--font-mono);font-size:12px;font-weight:700;
  }}
  .hm-zero{{background:var(--tint);color:var(--muted);opacity:0.78;font-weight:500;}}
  .hm-lo{{background:var(--info-bg);color:var(--info);cursor:pointer;}}
  .hm-mid{{background:var(--warn-bg);color:var(--warn);cursor:pointer;}}
  .hm-hi{{background:var(--risk);color:#FFFFFF;cursor:pointer;}}
  [data-theme="vinyl"] .hm-hi{{color:#181715;}}
  .hm-cell:not(.hm-zero):hover{{filter:brightness(1.08);transform:scale(1.04);transition:transform 0.12s;}}

  .pair-list{{display:flex;flex-direction:column;gap:10px;}}
  .pair-row{{
    width:100%;border:1px solid transparent;background:transparent;text-align:left;
    cursor:pointer;padding:6px 8px;border-radius:7px;transition:background 0.12s, border-color 0.12s;
  }}
  .pair-row:hover{{background:var(--surface-2);border-color:var(--line);}}
  .pair-head{{display:flex;justify-content:space-between;align-items:baseline;margin-bottom:5px;font-size:12.5px;}}
  .pair-lbl{{font-weight:600;}}
  .pair-plus{{color:var(--muted);margin:0 2px;}}
  .pair-val{{font-family:var(--font-mono);font-size:12px;font-weight:700;color:var(--muted);}}
  .pair-track{{height:8px;background:var(--tint);border-radius:999px;overflow:hidden;}}
  .pair-fill{{height:100%;border-radius:999px;transition:width 0.25s ease;}}

  /* Search & Multi-Dimensional Filter Controls */
  .controls-bar{{display:flex;flex-wrap:wrap;gap:8px;margin-bottom:10px;}}
  .search-wrap{{position:relative;flex:1 1 260px;}}
  .search-input{{
    width:100%;border:1px solid var(--line-strong);background:var(--surface);color:var(--ink);
    border-radius:8px;padding:9px 34px 9px 13px;font-size:13.5px;outline:none;transition:border-color 0.15s;
  }}
  .search-input:focus{{border-color:var(--info);}}
  .search-clear{{
    position:absolute;right:8px;top:50%;transform:translateY(-50%);
    border:none;background:var(--tint);color:var(--muted);width:22px;height:22px;
    border-radius:999px;cursor:pointer;font-size:13px;display:none;align-items:center;justify-content:center;
  }}
  .search-clear.show{{display:inline-flex;}}
  .sort-select{{
    border:1px solid var(--line-strong);background:var(--surface);color:var(--ink);
    border-radius:8px;padding:8px 10px;font-size:12.5px;font-weight:600;cursor:pointer;
  }}

  .filter-block{{background:var(--surface);border:1px solid var(--line);border-radius:10px;padding:11px 14px;margin-bottom:12px;}}
  .filter-row{{display:flex;align-items:flex-start;gap:8px;margin-bottom:7px;}}
  .filter-row:last-child{{margin-bottom:0;}}
  .f-label{{font-size:11px;font-weight:700;color:var(--muted);white-space:nowrap;min-width:34px;padding-top:5px;}}
  .pill-scroll{{display:flex;gap:6px;overflow-x:auto;padding:1px 0;scrollbar-width:none;flex:1;}}
  .pill-scroll::-webkit-scrollbar{{display:none;}}
  @media(min-width:720px){{.filter-row .pill-scroll, .net-toolbar .pill-scroll{{flex-wrap:wrap;overflow-x:visible;}}}}
  @media(max-width:719px){{.filter-row .pill-scroll, .net-toolbar .pill-scroll{{
    padding-right:24px;
    -webkit-mask-image:linear-gradient(90deg, #000 86%, transparent 100%);
    mask-image:linear-gradient(90deg, #000 86%, transparent 100%);
  }}}}
  .pill{{
    flex-shrink:0;border:1px solid transparent;background:var(--tint);color:var(--muted);
    font-size:12px;font-weight:600;padding:4px 10px;border-radius:999px;cursor:pointer;
    font-variant-numeric:tabular-nums;transition:all 0.13s;
  }}
  .pill:hover{{color:var(--ink);border-color:var(--line-strong);}}
  .pill.active{{background:var(--ink);color:var(--surface);border-color:var(--ink);}}
  .pill-n{{font-family:var(--font-mono);font-size:10.5px;opacity:0.78;margin-left:2px;}}

  .active-chips{{display:none;flex-wrap:wrap;align-items:center;gap:6px;margin-bottom:10px;padding:8px 12px;background:var(--info-bg);border-radius:8px;font-size:12px;}}
  .active-chips.show{{display:flex;}}
  .a-chip{{
    display:inline-flex;align-items:center;gap:5px;background:var(--surface);color:var(--ink);
    border:1px solid var(--line);padding:2px 8px;border-radius:999px;font-size:11.5px;font-weight:600;cursor:pointer;
  }}
  .reset-btn{{margin-left:auto;border:none;background:transparent;color:var(--info);font-size:12px;font-weight:700;cursor:pointer;text-decoration:underline;}}

  .r-title{{font-size:14px;font-weight:600;line-height:1.35;}}
  .r-meta{{font-family:var(--font-mono);font-size:11px;color:var(--muted);margin-top:3px;display:flex;flex-wrap:wrap;align-items:center;gap:4px 8px;}}
  .r-meta span{{white-space:nowrap;}}
  .r-tacs{{display:flex;flex-wrap:wrap;gap:4px;margin-top:5px;}}
  .micro-tag{{font-size:10.5px;background:var(--tint);color:var(--muted);padding:1px 6px;border-radius:4px;}}
  .col-st{{width:92px;white-space:nowrap;}}
  .col-n{{width:52px;text-align:right;font-family:var(--font-mono);font-size:11.5px;color:var(--muted);white-space:nowrap;}}

  .pager{{display:flex;align-items:center;justify-content:space-between;flex-wrap:wrap;gap:8px;padding-top:12px;font-family:var(--font-mono);font-size:11.5px;color:var(--muted);}}
  .pg-group{{display:flex;align-items:center;gap:6px;}}
  .pg-btn{{border:1px solid var(--line);background:var(--tint);color:var(--ink);font-size:12px;font-weight:600;padding:5px 12px;border-radius:6px;cursor:pointer;transition:background 0.12s;}}
  .pg-btn:hover:not(:disabled){{background:var(--surface-2);border-color:var(--line-strong);}}
  .pg-btn:disabled{{opacity:0.35;cursor:default;}}

  /* Signals & Pending Cards */
  .sig-card{{background:var(--surface);border:1px solid var(--line);border-radius:10px;padding:15px 17px;margin-bottom:12px;border-left:3px solid var(--muted);box-shadow:var(--shadow);}}
  .sig-card.is-pending{{border-left:3px dashed var(--info);}}
  .sig-top{{display:flex;flex-wrap:wrap;justify-content:space-between;align-items:center;gap:6px;margin-bottom:7px;}}
  .sig-badges{{display:flex;flex-wrap:wrap;gap:5px;align-items:center;}}
  .sig-card h3{{font-size:15.5px;margin-bottom:8px;line-height:1.4;}}
  .sig-grid{{display:grid;grid-template-columns:1fr;gap:10px;background:var(--surface-2);border:1px solid var(--line);border-radius:7px;padding:11px 13px;margin-bottom:10px;font-size:13px;}}
  @media(min-width:640px){{.sig-grid{{grid-template-columns:1fr 1fr;}}}}
  .mini-lbl{{font-size:11px;font-weight:700;color:var(--muted);margin-bottom:3px;}}
  .sig-foot{{display:flex;flex-wrap:wrap;align-items:center;justify-content:space-between;gap:8px;}}
  .sig-links{{font-size:12.5px;display:flex;flex-wrap:wrap;gap:10px;}}
  .sig-links a{{color:var(--info);text-decoration:none;font-weight:600;}}
  .sig-links a:hover{{text-decoration:underline;}}
  .xref-btn{{border:none;background:var(--info-bg);color:var(--info);font-family:var(--font-mono);font-size:11.5px;font-weight:600;padding:4px 9px;border-radius:5px;cursor:pointer;}}
  .xref-btn:hover{{filter:brightness(0.95);}}

  /* Case Detail Drawer */
  .backdrop{{position:fixed;inset:0;background:rgba(15,14,12,0.42);z-index:40;opacity:0;pointer-events:none;transition:opacity 0.2s;}}
  .backdrop.open{{opacity:1;pointer-events:auto;}}
  .drawer{{
    position:fixed;top:0;right:0;bottom:0;width:min(500px,100%);
    background:var(--surface);z-index:50;padding:20px 20px 32px;
    overflow-y:auto;transform:translateX(100%);visibility:hidden;
    transition:transform 0.22s cubic-bezier(0.22,1,0.36,1), visibility 0.22s;
    box-shadow:-6px 0 28px rgba(0,0,0,0.18);
  }}
  .drawer.open{{transform:translateX(0);visibility:visible;}}
  .d-nav{{display:flex;align-items:center;justify-content:space-between;gap:8px;padding-bottom:12px;margin-bottom:12px;border-bottom:1px solid var(--line);}}
  .d-nav-group{{display:flex;align-items:center;gap:6px;}}
  .d-tool-btn{{
    border:1px solid var(--line);background:var(--surface-2);color:var(--ink);
    font-size:11.5px;font-weight:600;padding:4px 9px;border-radius:6px;cursor:pointer;
  }}
  .d-tool-btn:hover:not(:disabled){{background:var(--tint);}}
  .d-tool-btn:disabled{{opacity:0.35;cursor:default;}}
  .d-close{{border:none;background:var(--tint);color:var(--ink);width:30px;height:30px;border-radius:999px;font-size:17px;cursor:pointer;flex-shrink:0;}}
  .drawer h3{{font-family:var(--font-serif);font-size:19px;margin-top:7px;line-height:1.35;}}
  .d-sec{{margin-top:15px;padding-top:14px;border-top:1px solid var(--line);}}
  .d-lbl{{font-family:var(--font-mono);font-size:10.5px;color:var(--muted);letter-spacing:0.03em;margin-bottom:6px;font-weight:700;}}
  .lag-bar{{display:flex;align-items:center;gap:8px;background:var(--surface-2);border:1px solid var(--line);border-radius:7px;padding:8px 11px;font-family:var(--font-mono);font-size:11.5px;}}
  .lag-line{{flex:1;height:4px;border-radius:999px;background:linear-gradient(90deg,var(--info),var(--warn));}}
  .d-chips{{display:flex;flex-wrap:wrap;gap:6px;}}
  .chip-btn{{
    border:1px solid var(--line);font-size:12px;background:var(--tint);color:var(--ink);
    padding:3px 9px;border-radius:5px;cursor:pointer;transition:all 0.12s;
  }}
  .chip-btn:hover{{background:var(--ink);color:var(--surface);border-color:var(--ink);}}
  .src-box{{background:var(--surface-2);border:1px solid var(--line);border-radius:7px;padding:10px 12px;margin-top:7px;font-size:12.5px;}}
  .src-box a{{color:var(--info);font-weight:600;text-decoration:none;display:block;margin-bottom:4px;}}
  .src-box a:hover{{text-decoration:underline;}}
  .src-meta-row{{display:flex;flex-wrap:wrap;align-items:center;gap:6px;}}
  .src-badge{{display:inline-flex;align-items:center;font-family:var(--font-mono);font-size:10px;font-weight:700;padding:1px 6px;border-radius:4px;white-space:nowrap;}}
  .src-badge.is-court{{background:#E7F3EC;color:#14532D;border:1px solid #BBDFC9;}}
  .src-badge.is-live{{background:var(--surface);color:var(--muted);border:1px solid var(--line);}}
  .src-badge.is-bot{{background:#FEF5E7;color:#9A5B13;border:1px solid #F3D9B1;}}
  .docket-tag{{display:inline-flex;align-items:center;gap:3px;font-family:var(--font-mono);font-size:10.5px;font-weight:600;padding:1px 6px;border-radius:4px;background:#EEF4FA;color:#1D4E89;border:1px solid #D1E1F0;}}
  .chain-tag{{display:inline-flex;align-items:center;gap:3px;font-family:var(--font-mono);font-size:10.5px;font-weight:600;padding:1px 6px;border-radius:4px;background:#F4EFFA;color:#5B2E91;border:1px solid #DFD2F2;}}
  .edge-card{{background:var(--surface-2);border:1px solid var(--line);border-left:3px solid #5B2E91;border-radius:7px;padding:9px 11px;margin-top:7px;font-size:12.5px;}}
  .edge-flow{{display:flex;flex-wrap:wrap;align-items:center;gap:5px;font-weight:700;color:var(--ink);margin-bottom:4px;line-height:1.45;}}
  .edge-rel{{font-family:var(--font-mono);font-size:10.5px;font-weight:700;padding:1px 6px;border-radius:999px;background:#F4EFFA;color:#5B2E91;border:1px solid #DFD2F2;}}
  .edge-quote{{font-size:12px;color:var(--muted);line-height:1.5;}}
  .audit-fold{{margin:0 0 12px;background:var(--surface);border:1px solid var(--line);border-radius:10px;overflow:hidden;}}
  .audit-fold summary{{list-style:none;cursor:pointer;padding:9px 13px;display:flex;flex-wrap:wrap;align-items:center;justify-content:space-between;gap:8px;font-size:12px;font-weight:600;color:var(--ink);background:linear-gradient(90deg,var(--surface),var(--surface-2));}}
  .audit-fold summary::-webkit-details-marker{{display:none;}}
  .audit-fold[open] summary{{border-bottom:1px solid var(--line);}}
  .audit-kpis{{display:flex;flex-wrap:wrap;gap:5px;align-items:center;}}
  .audit-pill{{font-family:var(--font-mono);font-size:10.5px;font-weight:700;padding:2px 7px;border-radius:999px;background:var(--surface-2);border:1px solid var(--line);color:var(--ink);white-space:nowrap;}}
  .audit-pill.is-ok{{background:#E7F3EC;color:#14532D;border-color:#BBDFC9;}}
  .audit-pill.is-btn{{cursor:pointer;transition:all 0.12s;}}
  .audit-pill.is-btn:hover{{border-color:var(--info);color:var(--info);background:var(--info-bg);}}
  .audit-body{{padding:13px 16px 15px;font-size:12.5px;line-height:1.62;color:var(--ink);}}
  .audit-log-list{{margin:8px 0 0 0;padding:0;list-style:none;display:grid;gap:6px;}}
  .audit-log-list li{{padding:6px 9px;background:var(--surface-2);border-radius:6px;border:1px solid var(--line);font-size:12px;line-height:1.55;}}
  .audit-bound{{margin-top:10px;padding:9px 11px;background:var(--surface-2);border-left:3px solid var(--warn);border-radius:6px;font-size:12px;color:var(--muted);}}
  .chain-grid{{display:grid;grid-template-columns:repeat(auto-fill,minmax(min(320px,100%),1fr));gap:10px;margin-top:10px;}}
  .chain-card{{display:flex;flex-direction:column;gap:6px;background:var(--surface-2);border:1px solid var(--line);border-left:3px solid #5B2E91;border-radius:8px;padding:11px 13px;cursor:pointer;text-align:left;transition:transform 0.12s,box-shadow 0.12s,border-color 0.12s;color:var(--ink);}}
  .chain-card:hover{{transform:translateY(-1px);box-shadow:0 4px 12px rgba(0,0,0,0.06);border-color:#5B2E91;}}
  .chain-top{{display:flex;align-items:center;justify-content:space-between;gap:6px;flex-wrap:wrap;}}
  .chain-case-ttl{{font-size:12px;font-weight:700;color:var(--info);line-height:1.35;}}
  .adv-filter-fold{{margin-top:6px;border-top:1px dashed var(--line);padding-top:6px;}}
  .adv-filter-fold summary{{list-style:none;cursor:pointer;display:inline-flex;align-items:center;gap:6px;font-size:12px;font-weight:600;color:var(--muted);padding:3px 2px;user-select:none;}}
  .adv-filter-fold summary::-webkit-details-marker{{display:none;}}
  .adv-filter-fold summary:hover{{color:var(--ink);}}
  .adv-filter-fold[open] summary{{color:var(--ink);margin-bottom:6px;}}
  .adv-badge{{font-family:var(--font-mono);font-size:10.5px;font-weight:700;padding:1px 6px;border-radius:999px;background:var(--info-bg);color:var(--info);display:none;}}
  .adv-badge.show{{display:inline-flex;}}
  .rel-btn{{
    display:flex;align-items:center;justify-content:space-between;gap:8px;width:100%;
    border:1px solid var(--line);background:var(--surface-2);color:var(--ink);
    border-radius:7px;padding:8px 10px;margin-top:6px;text-align:left;cursor:pointer;font-size:12.5px;
  }}
  .rel-btn:hover{{background:var(--tint);}}

  /* Floating Tooltip & Toast */
  .tooltip{{
    position:fixed;z-index:80;pointer-events:none;
    background:var(--ink);color:var(--surface);font-size:11.5px;font-weight:500;
    padding:5px 9px;border-radius:6px;max-width:280px;line-height:1.4;
    opacity:0;transform:translateY(4px);transition:opacity 0.12s, transform 0.12s;
    box-shadow:0 4px 14px rgba(0,0,0,0.22);
  }}
  .tooltip.show{{opacity:1;transform:none;}}
  .toast{{
    position:fixed;left:50%;bottom:20px;transform:translateX(-50%) translateY(16px);
    z-index:90;background:var(--ink);color:var(--surface);font-size:12.5px;font-weight:600;
    padding:8px 16px;border-radius:999px;opacity:0;pointer-events:none;transition:all 0.2s;
    box-shadow:0 6px 20px rgba(0,0,0,0.22);
  }}
  .toast.show{{opacity:1;transform:translateX(-50%) translateY(0);}}

  /* ---- Feature #2: Interactive Entity-Case Network Graph ---- */
  .net-layout{{display:grid;grid-template-columns:1fr;gap:14px;}}
  @media(min-width:860px){{.net-layout{{grid-template-columns:1.65fr 1fr;align-items:start;}}}}
  @media(max-width:859px){{.broker-panel{{order:-1;}}}}
  .net-toolbar{{display:flex;flex-wrap:wrap;align-items:center;justify-content:space-between;gap:8px;margin-bottom:10px;}}
  .net-toolbar .pill-scroll{{flex:1 1 300px;min-width:0;}}
  .net-zoom{{display:inline-flex;align-items:center;gap:4px;flex-wrap:wrap;}}
  .net-zbtn{{
    border:1px solid var(--line);background:var(--surface-2);color:var(--ink);
    font-family:var(--font-mono);font-size:12px;font-weight:700;padding:3px 8px;border-radius:6px;cursor:pointer;
  }}
  .net-zbtn:hover{{background:var(--tint);}}
  .net-stage{{
    position:relative;background:var(--surface-2);border:1px solid var(--line);
    border-radius:9px;overflow-x:auto;overflow-y:hidden;-webkit-overflow-scrolling:touch;user-select:none;
  }}
  #net-svg{{width:100%;height:450px;display:block;cursor:grab;touch-action:none;}}
  #net-svg.dragging{{cursor:grabbing;}}
  @media(max-width:600px){{#net-svg{{min-width:560px;height:360px;}}}}
  .net-edge{{stroke:var(--line-strong);stroke-width:1.1;opacity:0.5;transition:opacity 0.15s, stroke 0.15s, stroke-width 0.15s;}}
  .net-edge.hi{{stroke:var(--info);stroke-width:2.1;opacity:0.95;}}
  .net-edge.dim{{opacity:0.08;}}
  .net-node{{cursor:pointer;transition:opacity 0.15s;}}
  .net-node.dim{{opacity:0.15;}}
  .net-node circle{{transition:stroke-width 0.14s, filter 0.14s;}}
  .net-node:hover circle, .net-node.hi circle{{filter:brightness(1.08);stroke:var(--ink);stroke-width:2px;}}
  .net-lbl-pill{{transition:opacity 0.15s;pointer-events:none;}}
  .net-lbl-pill.dim{{opacity:0.14;}}
  .net-lbl-bg{{fill:var(--surface);fill-opacity:0.92;stroke:var(--line);stroke-width:0.8px;}}
  .net-lbl{{font-size:10px;font-weight:700;fill:var(--ink);pointer-events:none;}}
  .net-case-lbl{{font-size:9px;font-weight:600;fill:var(--ink);pointer-events:none;opacity:0;transition:opacity 0.15s;paint-order:stroke;stroke:var(--surface-2);stroke-width:2.5px;}}
  .net-node.hi .net-case-lbl, .net-node:hover .net-case-lbl{{opacity:1;}}
  .net-legend{{display:flex;flex-wrap:wrap;gap:10px 14px;margin-top:8px;font-size:11.5px;color:var(--muted);}}
  .net-legend span{{display:inline-flex;align-items:center;gap:5px;}}
  .net-dot{{width:9px;height:9px;border-radius:999px;display:inline-block;}}
  .net-inspector{{
    margin-top:10px;padding:10px 12px;border-radius:8px;
    background:var(--tint);border:1px solid var(--line);
    display:flex;flex-wrap:wrap;align-items:center;justify-content:space-between;gap:8px;font-size:12.5px;
  }}
  .broker-panel{{background:var(--surface-2);border:1px solid var(--line);border-radius:9px;padding:11px 12px;}}
  .broker-list{{display:flex;flex-direction:column;gap:5px;margin-top:7px;}}
  .broker-row{{
    width:100%;border:1px solid transparent;background:var(--surface);border-radius:7px;
    padding:6px 9px;text-align:left;cursor:pointer;transition:all 0.13s;
  }}
  .broker-row:hover, .broker-row.active{{border-color:var(--info);background:var(--info-bg);}}
  .broker-top{{display:flex;align-items:center;justify-content:space-between;gap:4px 8px;font-size:12px;}}
  .broker-name{{font-weight:700;display:inline-flex;align-items:center;gap:6px;min-width:0;}}
  .broker-meta{{font-family:var(--font-mono);font-size:10.5px;color:var(--muted);white-space:nowrap;flex-shrink:0;}}
  @media(max-width:440px){{.broker-top{{flex-wrap:wrap;}}}}
  .broker-bar-track{{height:4px;background:var(--tint);border-radius:999px;overflow:hidden;margin-top:4px;}}
  .broker-bar-fill{{height:100%;border-radius:999px;}}

  /* ---- Feature #3: Pending Review Triage Workbench ---- */
  .triage-bar{{
    background:var(--surface);border:1px solid var(--line-strong);border-radius:10px;
    padding:10px 14px;margin-bottom:10px;box-shadow:var(--shadow);
    display:flex;flex-wrap:wrap;align-items:center;justify-content:space-between;gap:8px 10px;
  }}
  .triage-stats{{display:flex;flex-wrap:wrap;align-items:center;gap:8px 10px;font-size:12.5px;font-variant-numeric:tabular-nums;}}
  .t-stat strong{{font-family:var(--font-mono);}}
  .triage-actions{{display:flex;flex-wrap:wrap;gap:6px;}}
  @media(max-width:600px){{
    .triage-bar{{padding:9px 11px;}}
    .triage-stats .mono-sm{{display:none;}}
    .tri-btn{{font-size:11px;padding:4px 8px;}}
  }}
  .tri-btn{{
    border:1px solid var(--line-strong);background:var(--surface-2);color:var(--ink);
    font-size:11.5px;font-weight:600;padding:5px 10px;border-radius:6px;cursor:pointer;transition:all 0.13s;
  }}
  .tri-btn:hover:not(:disabled){{background:var(--tint);}}
  .tri-btn.primary{{background:var(--pos);color:#FFFFFF;border-color:var(--pos);}}
  [data-theme="vinyl"] .tri-btn.primary{{color:#151514;}}
  .tri-btn.primary:hover:not(:disabled){{filter:brightness(1.08);}}
  .tri-btn:disabled{{opacity:0.4;cursor:default;}}

  .sig-card.is-promote{{border-left:4px solid var(--pos);background:color-mix(in srgb, var(--surface) 94%, var(--pos));}}
  .sig-card.is-dismiss{{opacity:0.55;border-left:3px dotted var(--muted);}}
  .dup-alert{{
    display:flex;flex-wrap:wrap;align-items:center;justify-content:space-between;gap:8px;
    background:var(--warn-bg);color:var(--warn);border-radius:7px;
    padding:7px 10px;margin-bottom:9px;font-size:12px;font-weight:600;
  }}
  .dup-btn{{border:1px solid currentColor;background:transparent;color:inherit;font-size:11px;font-weight:700;padding:2px 8px;border-radius:5px;cursor:pointer;}}
  .dup-btn:hover{{background:var(--surface);}}
  .card-triage{{display:flex;flex-wrap:wrap;align-items:center;gap:6px;margin-top:8px;padding-top:9px;border-top:1px solid var(--line);}}
  .ct-btn{{
    border:1px solid var(--line);background:var(--surface-2);color:var(--ink);
    font-size:11.5px;font-weight:600;padding:4px 9px;border-radius:6px;cursor:pointer;transition:all 0.12s;
  }}
  .ct-btn:hover{{background:var(--tint);border-color:var(--line-strong);}}
  .ct-btn.on-promote{{background:var(--pos-bg);color:var(--pos);border-color:var(--pos);}}
  .ct-btn.on-dismiss{{background:var(--tint);color:var(--muted);border-color:var(--muted);}}
  .csv-drawer{{
    margin-top:10px;padding:11px 12px;border-radius:8px;
    background:var(--surface-2);border:1px solid var(--line-strong);font-size:12px;
  }}
  .csv-grid{{display:grid;grid-template-columns:1fr;gap:8px;margin-bottom:9px;}}
  @media(min-width:640px){{.csv-grid{{grid-template-columns:repeat(3,1fr);}}}}
  .csv-field label{{display:block;font-family:var(--font-mono);font-size:10px;color:var(--muted);margin-bottom:3px;font-weight:700;}}
  .csv-field input, .csv-field select{{
    width:100%;border:1px solid var(--line-strong);background:var(--surface);color:var(--ink);
    border-radius:5px;padding:5px 7px;font-size:12px;
  }}
  .csv-pre{{
    font-family:var(--font-mono);font-size:11px;background:var(--tint);color:var(--ink);
    padding:8px 10px;border-radius:6px;overflow-x:auto;white-space:pre;margin-bottom:8px;
    border:1px solid var(--line);
  }}
  .csv-btns{{display:flex;flex-wrap:wrap;gap:6px;}}

  /* ---- v8.2 Systematized Model Visualizations (Sankey Flow, Party Guardrail, Domain Shift) ---- */
  .flow-scroll{{overflow-x:auto;-webkit-overflow-scrolling:touch;}}
  .flow-svg{{width:100%;height:auto;display:block;}}
  @media(max-width:720px){{.flow-scroll .flow-svg{{min-width:700px;}}}}
  .flow-node{{cursor:pointer;transition:transform 0.14s ease, filter 0.14s ease;}}
  .flow-node:hover rect:first-child{{filter:brightness(0.97);stroke-width:2px;}}
  .flow-link{{transition:opacity 0.16s ease;}}
  .flow-link:hover{{opacity:0.55;}}

  .model-split{{display:grid;grid-template-columns:1fr;gap:14px;align-items:start;}}
  .model-split > *{{min-width:0;}}
  @media(min-width:880px){{.model-split{{grid-template-columns:1.5fr 1fr;}}}}
  .party-tbl td:first-child{{line-height:1.45;}}
  @media(max-width:560px){{.party-tbl{{min-width:480px;}}}}
  .guardrail-box{{
    background:var(--surface-2);border:1px solid var(--line-strong);
    border-left:3px solid var(--info);border-radius:9px;padding:13px 15px;
  }}
  .guardrail-box h4{{font-size:13.5px;margin:5px 0 8px;line-height:1.38;}}
  .guardrail-list{{list-style:none;display:flex;flex-direction:column;gap:8px;font-size:12.4px;line-height:1.58;color:var(--ink);opacity:0.92;}}
  .guardrail-list li strong{{color:var(--ink);}}

  .de-list{{display:flex;flex-direction:column;gap:12px;}}
  .de-row{{background:var(--surface-2);border:1px solid var(--line);border-radius:8px;padding:10px 12px;}}
  .de-head{{display:flex;align-items:center;justify-content:space-between;margin-bottom:6px;font-size:12.5px;}}
  .de-era{{font-weight:700;display:inline-flex;align-items:center;gap:6px;}}
  .de-chips{{display:flex;flex-wrap:wrap;gap:6px;margin-top:7px;}}
  .de-chip{{
    border:1px solid var(--line);background:var(--surface);color:var(--muted);
    font-size:11px;font-weight:600;padding:2px 8px;border-radius:999px;cursor:pointer;
    display:inline-flex;align-items:center;gap:4px;transition:all 0.12s;
  }}
  .de-chip:hover{{border-color:var(--ink);color:var(--ink);background:var(--tint);}}
  .de-chip strong{{color:var(--ink);font-family:var(--font-mono);}}

  /* ---- v8.2 Precursor-to-Prosecution Lag Model ---- */
  .lag-kpi-grid{{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:10px;margin-bottom:14px;}}
  @media(min-width:760px){{.lag-kpi-grid{{grid-template-columns:repeat(4,minmax(0,1fr));}}}}
  .lag-kpi{{
    background:var(--surface-2);border:1px solid var(--line);border-radius:9px;padding:10px 12px;min-width:0;
  }}
  .lag-kpi-v{{font-size:20px;font-weight:800;font-family:var(--font-mono);color:var(--ink);line-height:1.15;}}
  .lag-kpi-v span{{font-size:11.5px;font-weight:600;color:var(--muted);}}
  .lag-kpi-l{{font-size:12px;font-weight:700;color:var(--ink);margin-top:3px;}}
  .lag-kpi-s{{font-size:11px;color:var(--muted);margin-top:2px;line-height:1.35;}}
  .lag-tracks{{display:flex;flex-direction:column;gap:12px;}}
  .lag-track{{
    background:var(--surface-2);border:1px solid var(--line);border-radius:10px;padding:12px 14px;min-width:0;
  }}
  .lag-head{{margin-bottom:10px;}}
  .lag-title{{display:flex;flex-wrap:wrap;align-items:center;gap:8px;font-size:13.5px;color:var(--ink);}}
  .lag-sub{{font-size:11.8px;color:var(--muted);margin-top:4px;line-height:1.45;}}
  .lag-rail{{display:flex;flex-wrap:wrap;align-items:center;gap:8px;}}
  .lag-phase{{display:flex;flex-wrap:wrap;align-items:center;gap:6px;max-width:100%;}}
  .lag-phase-jud{{
    padding:5px 8px;border-radius:9px;background:var(--surface);border:1px solid var(--line);
  }}
  .lag-arrow{{color:var(--muted);font-size:12px;font-weight:700;user-select:none;}}
  .lag-divider{{
    font-size:10.5px;font-weight:700;font-family:var(--font-mono);color:var(--risk);
    background:var(--risk-bg);border:1px solid var(--risk);border-radius:999px;
    padding:2px 8px;white-space:nowrap;
  }}
  .lag-node{{
    display:inline-flex;flex-direction:column;align-items:flex-start;gap:2px;
    padding:6px 9px;border-radius:8px;background:var(--surface);color:var(--ink);
    border:1px solid var(--line-strong);cursor:pointer;text-align:left;max-width:100%;
    transition:transform 0.12s ease,border-color 0.12s ease,background 0.12s ease;
  }}
  .lag-node:hover{{transform:translateY(-1px);border-color:var(--ink);background:var(--tint);}}
  .lag-node.is-sig{{border-style:dashed;border-color:var(--warn);}}
  .lag-node.is-law{{border-style:solid;border-color:var(--info);background:var(--info-bg);}}
  .lag-node.is-case{{border-style:solid;border-color:var(--risk);background:var(--risk-bg);}}
  .lag-node.is-a2{{border-style:solid;border-color:var(--warn);background:var(--warn-bg);}}
  .lag-node.is-a3{{border-style:solid;border-color:var(--pos);background:var(--pos-bg);}}
  .lag-yr{{font-size:10.5px;font-family:var(--font-mono);font-weight:700;color:var(--muted);}}
  .lag-lbl{{font-size:12px;font-weight:700;color:var(--ink);line-height:1.3;}}
  .lag-tag{{font-size:10px;font-weight:700;color:var(--muted);}}
  .lag-node.is-case .lag-tag{{color:var(--risk);}}
  .lag-node.is-law .lag-tag{{color:var(--info);}}
  .lag-node.is-a2 .lag-tag{{color:var(--warn);}}
  .lag-node.is-a3 .lag-tag{{color:var(--pos);}}
  .lag-note-box{{
    margin-top:12px;padding:12px 14px;border-radius:9px;
    background:var(--surface-2);border:1px solid var(--line);border-left:3px solid var(--warn);
    font-size:12.2px;line-height:1.58;color:var(--ink);
  }}
  .lag-note-cols{{
    display:grid;grid-template-columns:1fr;gap:10px;margin-top:8px;color:var(--ink);opacity:0.92;
  }}
  @media(min-width:760px){{.lag-note-cols{{grid-template-columns:repeat(3,minmax(0,1fr));}}}}
  .inline-sig-link{{
    border:none;background:var(--info-bg);color:var(--info);font-family:var(--font-mono);
    font-size:11px;font-weight:700;padding:1px 6px;border-radius:4px;cursor:pointer;
  }}
  .inline-sig-link:hover{{text-decoration:underline;}}

  /* ---- v8.2 Unified System Architecture Blueprint, Section Navigator & Latency SVG ---- */
  .card[id]{{scroll-margin-top:114px;}}
  .arch-map{{
    display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:8px;margin-bottom:16px;
  }}
  @media(min-width:860px){{.arch-map{{grid-template-columns:repeat(4,minmax(0,1fr));}}}}
  .arch-step{{
    display:flex;flex-direction:column;gap:4px;padding:11px 13px;border-radius:10px;
    background:var(--surface);border:1px solid var(--line);border-top:2.5px solid var(--info);
    text-align:left;cursor:pointer;transition:transform 0.13s ease,border-color 0.13s ease,background 0.13s ease;
    min-width:0;
  }}
  .arch-step:hover{{transform:translateY(-1px);border-color:var(--ink);background:var(--surface-2);}}
  .arch-step.is-l1{{border-top-color:var(--risk);}}
  .arch-step.is-l2{{border-top-color:var(--info);}}
  .arch-step.is-l3{{border-top-color:var(--warn);}}
  .arch-step.is-l4{{border-top-color:var(--pos);}}
  .arch-top{{display:flex;align-items:center;justify-content:space-between;gap:6px;}}
  .arch-tag{{font-size:10px;font-family:var(--font-mono);font-weight:800;color:var(--muted);letter-spacing:0.03em;}}
  .arch-go{{font-size:11px;font-weight:700;color:var(--info);}}
  .arch-ttl{{font-size:13px;font-weight:800;color:var(--ink);line-height:1.3;}}
  .arch-meta{{font-size:11.2px;color:var(--muted);line-height:1.38;}}

  /* ---- v8.2 Human-Centered Insight Sub-Views & Interactive Single-Track Focus ---- */
  .ins-dock{{
    display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap;
    margin-bottom:14px;padding:6px 8px;border-radius:11px;
    background:var(--surface);border:1px solid var(--line);
  }}
  .ins-tabs{{
    display:flex;flex-wrap:nowrap;overflow-x:auto;-webkit-overflow-scrolling:touch;gap:5px;
    scrollbar-width:none;min-width:0;flex:1 1 auto;
  }}
  .ins-tabs::-webkit-scrollbar{{display:none;}}
  .ins-tab{{
    flex:0 0 auto;border:1px solid transparent;background:transparent;color:var(--muted);
    font-size:12.5px;font-weight:700;padding:7px 12px;border-radius:8px;cursor:pointer;
    transition:all 0.14s ease;white-space:nowrap;display:inline-flex;align-items:center;gap:5px;
  }}
  .ins-tab:hover{{color:var(--ink);background:var(--tint);}}
  .ins-tab.active{{
    background:var(--ink);color:var(--bg);border-color:var(--ink);
    box-shadow:0 1px 4px rgba(0,0,0,0.12);
  }}
  .ins-tab-all{{
    flex:0 0 auto;border:1px solid var(--line-strong);background:var(--surface-2);color:var(--muted);
    font-size:11.5px;font-weight:700;padding:6px 10px;border-radius:8px;cursor:pointer;
    transition:all 0.14s ease;white-space:nowrap;
  }}
  .ins-tab-all:hover{{border-color:var(--ink);color:var(--ink);}}
  .ins-tab-all.active{{background:var(--info-bg);color:var(--info);border-color:var(--info);}}

  .ins-view{{display:none;}}
  .ins-view.active{{display:block;animation:insFade 0.18s ease;}}
  #panel-insight.show-all-views .ins-view{{display:block;}}
  #panel-insight.show-all-views .chap-foot{{display:none;}}
  @keyframes insFade{{from{{opacity:0;transform:translateY(3px);}}to{{opacity:1;transform:translateY(0);}}}}

  .chap-foot{{
    display:flex;align-items:center;justify-content:space-between;gap:10px;flex-wrap:wrap;
    margin-top:4px;margin-bottom:8px;padding:10px 14px;border-radius:10px;
    background:var(--surface);border:1px solid var(--line);
  }}
  .chap-btn{{
    border:1px solid var(--line-strong);background:var(--surface-2);color:var(--ink);
    font-size:12.5px;font-weight:700;padding:7px 13px;border-radius:8px;cursor:pointer;
    transition:all 0.13s ease;display:inline-flex;align-items:center;gap:6px;
  }}
  .chap-btn:hover{{border-color:var(--ink);background:var(--tint);}}
  .chap-btn.is-next{{background:var(--ink);color:var(--bg);border-color:var(--ink);margin-left:auto;}}
  .chap-btn.is-next:hover{{opacity:0.9;}}

  .latency-chart-box{{
    background:var(--surface-2);border:1px solid var(--line);border-radius:10px;
    padding:12px 14px;margin-bottom:12px;min-width:0;
  }}
  .latency-chart-head{{
    display:flex;flex-wrap:wrap;align-items:baseline;justify-content:space-between;gap:6px;
    margin-bottom:8px;font-size:12.8px;color:var(--ink);
  }}
  .latency-svg{{width:100%;height:auto;display:block;}}
  @media(max-width:720px){{.flow-scroll .latency-svg{{min-width:680px;}}}}
  .lat-row{{cursor:pointer;}}
  .lat-row:hover .lat-row-bg{{opacity:0.85 !important;stroke:var(--line-strong);stroke-width:1;}}
  .lat-row.active .lat-row-bg{{opacity:0.92 !important;stroke:var(--warn);stroke-width:1.4;}}

  .lag-tabs-wrap{{margin-bottom:10px;}}
  .lag-tabs-hint{{display:block;font-size:11.2px;color:var(--muted);margin-bottom:6px;}}
  .lag-tabs{{
    display:flex;flex-wrap:nowrap;overflow-x:auto;-webkit-overflow-scrolling:touch;gap:6px;
    scrollbar-width:none;padding-bottom:2px;
  }}
  .lag-tabs::-webkit-scrollbar{{display:none;}}
  .lag-tab{{
    flex:0 0 auto;border:1px solid var(--line-strong);background:var(--surface);color:var(--muted);
    font-size:11.8px;font-weight:700;padding:5px 11px;border-radius:999px;cursor:pointer;
    transition:all 0.13s ease;white-space:nowrap;
  }}
  .lag-tab:hover{{border-color:var(--ink);color:var(--ink);}}
  .lag-tab.active{{background:var(--ink);color:var(--bg);border-color:var(--ink);}}
  .lag-tracks .lag-track{{display:none;}}
  .lag-tracks .lag-track.active{{display:block;animation:insFade 0.16s ease;}}
  .lag-tracks.show-all .lag-track{{display:block;}}

  /* ---- v8.2 Full-Site Unified Information Flow (Tabs 1/3/4/5) ---- */
  .tab-step{{
    display:inline-flex;align-items:center;justify-content:center;
    font-family:var(--font-mono);font-size:10px;font-weight:800;opacity:0.58;margin-right:4px;
  }}
  .tab-btn.active .tab-step{{opacity:0.9;color:var(--info);}}
  @media(max-width:520px){{.tab-step{{display:none;}}}}

  .str-view{{display:none;}}
  .str-view.active{{display:block;animation:insFade 0.18s ease;}}
  #panel-structure.show-all-views .str-view{{display:block;}}
  #panel-structure.show-all-views .chap-foot{{display:none;}}

  .filter-row .pill-scroll.no-wrap{{flex-wrap:nowrap;overflow-x:auto;-webkit-overflow-scrolling:touch;scrollbar-width:none;}}
  .filter-row .pill-scroll.no-wrap::-webkit-scrollbar{{display:none;}}
  .dom-tag{{
    display:inline-flex;align-items:center;padding:1px 6px;border-radius:4px;
    font-size:10.5px;font-weight:700;background:var(--info-bg);color:var(--info);
  }}

  #panel-signals[data-sig-mode="verified"] .sig-triage-only{{display:none !important;}}
  #panel-signals[data-sig-mode="pending"] .sig-verified-only{{display:none !important;}}

  /* 《溯線 Traceline TW》 Brand Lockup & Open-Source Contributor Invitation Card */
  .brand-mark{{
    display:inline-flex;align-items:center;gap:6px;
    font-family:var(--font-serif);font-size:18px;font-weight:800;letter-spacing:0.04em;color:var(--ink);
  }}
  .brand-dot{{width:7px;height:7px;border-radius:50%;background:var(--risk);display:inline-block;flex-shrink:0;}}
  .brand-en{{font-family:var(--font-mono);font-size:11px;font-weight:700;letter-spacing:0.05em;color:var(--info);text-transform:uppercase;}}
  .brand-meta{{font-family:var(--font-mono);font-size:10.5px;color:var(--muted);}}
  @media(max-width:560px){{.brand-meta{{display:none;}}}}
  .top-collab-link{{
    display:inline-flex;align-items:center;gap:4px;text-decoration:none;
    font-size:11.5px;font-weight:700;color:var(--info);
    background:var(--info-bg);border:1px solid color-mix(in srgb, var(--info) 24%, transparent);
    padding:3px 9px;border-radius:999px;white-space:nowrap;transition:all 0.15s;
  }}
  .top-collab-link:hover{{background:var(--info);color:#fff;}}
  @media(max-width:420px){{.top-collab-link .top-collab-ext{{display:none;}}}}

  .hero-eyebrow{{
    display:inline-flex;align-items:center;gap:6px;margin-bottom:6px;
    font-family:var(--font-mono);font-size:11px;font-weight:700;letter-spacing:0.04em;
    color:var(--info);text-transform:uppercase;
  }}
  .hero-eyebrow::before{{content:"";width:18px;height:2px;background:var(--risk);border-radius:2px;}}

  .collab-card{{
    margin-top:24px;padding:18px 20px;border-radius:12px;
    background:var(--surface);border:1px solid var(--line-strong);box-shadow:var(--shadow);
  }}
  .collab-top{{display:flex;flex-wrap:wrap;align-items:center;justify-content:space-between;gap:8px;margin-bottom:8px;}}
  .collab-badge{{
    display:inline-flex;align-items:center;gap:5px;padding:3px 9px;border-radius:999px;
    font-size:11px;font-weight:700;background:var(--pos-bg);color:var(--pos);
  }}
  .collab-title{{
    font-family:var(--font-serif);font-size:clamp(16px,2.2vw,18.5px);font-weight:800;
    color:var(--ink);line-height:1.38;margin-bottom:6px;
  }}
  .collab-desc{{font-size:13px;color:var(--muted);line-height:1.65;margin-bottom:13px;}}
  .collab-roles{{display:grid;grid-template-columns:repeat(4,1fr);gap:8px;margin-bottom:14px;}}
  @media(max-width:860px){{.collab-roles{{grid-template-columns:repeat(2,1fr);}}}}
  @media(max-width:480px){{.collab-roles{{grid-template-columns:1fr;}}}}
  .collab-role{{
    padding:10px 11px;border-radius:8px;background:var(--surface-2);border:1px solid var(--line);
    font-size:12px;line-height:1.5;color:var(--muted);
  }}
  .collab-role strong{{display:block;font-size:12.5px;color:var(--ink);margin-bottom:3px;}}
  .collab-actions{{display:flex;flex-wrap:wrap;align-items:center;gap:8px;}}
  .collab-btn{{
    display:inline-flex;align-items:center;gap:5px;text-decoration:none;
    font-size:12.5px;font-weight:700;padding:7px 13px;border-radius:8px;
    border:1px solid var(--line-strong);background:var(--surface-2);color:var(--ink);
    transition:all 0.15s;white-space:nowrap;
  }}
  .collab-btn:hover{{border-color:var(--info);color:var(--info);background:var(--surface);}}
  .collab-btn.is-primary{{background:var(--ink);color:var(--bg);border-color:var(--ink);}}
  .collab-btn.is-primary:hover{{opacity:0.9;color:var(--bg);}}
  .collab-btn.is-secondary{{background:var(--info-bg);color:var(--info);border-color:color-mix(in srgb, var(--info) 30%, transparent);}}
  .collab-btn.is-secondary:hover{{background:var(--info);color:#fff;}}

  .audit{{margin-top:16px;padding-top:14px;border-top:1px solid var(--line);font-size:11.5px;color:var(--muted);text-align:center;line-height:1.65;}}
</style>
</head>
<body>
<div class="topbar">
  <div class="shell">
    <div class="top-row">
      <div class="app-title">
        <strong class="brand-mark"><span class="brand-dot" aria-hidden="true"></span>溯線</strong>
        <span class="brand-en">Traceline TW</span>
        <span class="brand-meta">2000–2026 公開實證共編 · v9.2</span>
      </div>
      <div class="top-actions">
        <a class="top-collab-link" href="#open-collab" title="個人發起・歡迎勘誤與共創">✎ 勘誤<span class="top-collab-ext">／共編</span></a>
        <span class="kbd-hint">/ 搜尋 · ←→ 切案 · Esc 關閉</span>
        <div class="theme-dots" role="group" aria-label="閱讀主題切換">
          <button type="button" class="t-btn active" data-theme-set="ivory">象</button>
          <button type="button" class="t-btn" data-theme-set="paper">紙</button>
          <button type="button" class="t-btn" data-theme-set="vinyl">黑</button>
        </div>
      </div>
    </div>
    <nav class="tabs" role="tablist" aria-label="情報看板主分頁">
      <button type="button" class="tab-btn active" role="tab" aria-selected="true" data-tab="overview"><span class="tab-step">1</span>總覽</button>
      <button type="button" class="tab-btn" role="tab" aria-selected="false" data-tab="insight"><span class="tab-step">2</span>模型洞見</button>
      <button type="button" class="tab-btn" role="tab" aria-selected="false" data-tab="structure"><span class="tab-step">3</span>網絡結構</button>
      <button type="button" class="tab-btn" role="tab" aria-selected="false" data-tab="cases"><span class="tab-step">4</span>案件 {total_cases}</button>
      <button type="button" class="tab-btn" role="tab" aria-selected="false" data-tab="signals"><span class="tab-step">5</span>訊號 {sig_tab_total}</button>
    </nav>
  </div>
</div>

<main class="shell">
  <!-- TAB 1: OVERVIEW (v9.2 Unified 3-Tier Editorial Rhythm) -->
  <section id="panel-overview" class="panel active" role="tabpanel">
    <div class="hero-head">
      <div class="hero-eyebrow">溯線 Traceline TW · 台灣 2000–2026 境外滲透公開實證共編圖譜</div>
      <h1 class="headline">27 年滲透全貌：從軍情洩密，擴散至政黨基層、半導體與海纜</h1>
      <div class="sub-line">已核實 <strong>{total_cases} 案</strong>（{total_sources} 筆來源）與 {total_signals} 則前導訊號橫跨四任政府（2000–2026）；平均發案至揭露跨距 <strong>{avg_lag} 年</strong>，賴時期仍有 <strong>{lai_a2} 案審理中</strong>（全庫 {a2} 案，解讀須防右截斷）。</div>
    </div>

    <!-- v9.2 Unified Compact Editorial Audit Bar (Expandable Changelog with Clickable Case Links) -->
    <details class="audit-fold" id="v9-audit-panel">
      <summary>
        <span>🔬 <strong>v9.2 雙軌推理 × 深度稽核通過</strong> · 全庫 {audit_total_cnt} 連結</span>
        <span class="audit-kpis">
          <span class="audit-pill is-ok">0 死鏈（存活 {audit_live_pct}%）</span>
          <span class="audit-pill">一手司法 {official_src_cnt} 筆</span>
          <span class="audit-pill">官方字號 {docket_cnt}/{total_cases} 案</span>
          <span class="audit-pill">人際金流鏈 {total_seed_edges} 條</span>
          <span style="color:var(--info);font-size:11.5px;">稽核日誌 ▾</span>
        </span>
      </summary>
      <div class="audit-body">
        <div style="display:flex;flex-wrap:wrap;align-items:center;justify-content:space-between;gap:8px;margin-bottom:8px;">
          <span>已完成全庫 <strong>{audit_total_cnt} 筆連結</strong>存活稽核、司法院 FJUD 批次字號核對與重點案原文深讀（點擊編號可直開詳情抽屜）：</span>
          <span class="audit-kpis">
            <button type="button" class="audit-pill is-btn" data-drill-audit="docket">篩 {docket_cnt} 案含官方字號 ›</button>
            <button type="button" class="audit-pill is-btn" data-jump-str="chains">看 {total_seed_edges} 條人際金流鏈 ›</button>
          </span>
        </div>
        <ul class="audit-log-list">
          {audit_log_html}
        </ul>
        <div class="audit-bound">
          <strong>未公開資料邊界透明揭露：</strong>其餘 {missing_docket} 案尚無司法院公開字號，主因包括：(1) 2000–2013 年軍事法院審判時期判決未納入司法院 FJUD 公開庫；(2) 近年涉國防機密之國安法／外患罪判決依法不公開全文或採去識別化處理；(3) 美國聯邦法院案件（如 <code>CASE-2005-003</code>、<code>CASE-2008-001</code>）；(4) 尚在檢調偵審階段案件。另 {audit_bot_cnt} 筆新聞／官方網站因防爬蟲機制回傳 HTTP 403／429，已逐筆標記並人工確認連結有效。
        </div>
      </div>
    </details>

    <!-- Interactive KPI Cards -->
    <div class="kpi-grid">
      <button type="button" class="kpi-card" data-drill-reset="1">
        <div class="kpi-top"><span class="kpi-lbl">主幹司法／官方案件</span><span class="kpi-go">看全部 ›</span></div>
        <div class="kpi-val">{total_cases}<span class="kpi-unit">案</span></div>
        <div class="kpi-meta">陳 <strong>{era_counts["2000-2008_陳時期"]}</strong> · 馬 <strong>{era_counts["2008-2016_馬時期"]}</strong> · 蔡 <strong>{era_counts["2016-2024_蔡時期"]}</strong> · 賴 <strong>{era_counts["2024-2026_賴時期"]}</strong> · 跨 <strong>{era_counts["跨時期"]}</strong></div>
        <div class="kpi-foot">賴時期 {len(lai_cases)} 案中有 <strong>{lai_pre2024_start} 案始發於 2024 前</strong></div>
      </button>

      <button type="button" class="kpi-card" data-drill-tier="A1_判刑定讞">
        <div class="kpi-top"><span class="kpi-lbl">判刑定讞（A1）</span><span class="kpi-go">篩定讞 ›</span></div>
        <div class="kpi-val" style="color:var(--risk);">{a1_pct}%</div>
        <div class="kpi-meta">共 <strong>{a1} 案</strong>確定・另收 <strong>{a3} 案</strong>無罪／不起訴</div>
        <div class="kpi-foot">A1 中位數刑度 {sent_med} 年（含 {life_cnt} 案無期）</div>
      </button>

      <button type="button" class="kpi-card" data-drill-group="retired">
        <div class="kpi-top"><span class="kpi-lbl">涉退役背景占比</span><span class="kpi-go">篩退役 ›</span></div>
        <div class="kpi-val">{retired_pct}%</div>
        <div class="kpi-meta"><strong>{retired_cases} 案</strong>涉退役軍官・<strong>{active_mil_cnt} 案</strong>涉現役軍士官</div>
        <div class="kpi-foot">軍種：{branch_summary}</div>
      </button>

      <button type="button" class="kpi-card" data-drill-sort="lag_desc">
        <div class="kpi-top"><span class="kpi-lbl">平均潛伏＋審理跨距</span><span class="kpi-go">按跨距排 ›</span></div>
        <div class="kpi-val" style="color:var(--warn);">{avg_lag}<span class="kpi-unit">年</span></div>
        <div class="kpi-meta">官方字號 <strong>{docket_cnt}/{total_cases} 案</strong>（A1 {a1_docket_cnt}/{a1}）</div>
        <div class="kpi-foot">最長 {max_lag} 年 · IQR {lag_q1:.1f}–{lag_q3:.1f} 年</div>
      </button>
    </div>

    <!-- Unified 4-Layer System Architecture Blueprint (v9.1) -->
    <div class="arch-map" aria-label="TW-OSINT 系統四層分析架構導覽">
      <button type="button" class="arch-step is-l1" data-jump-anchor="overview:layer-1-flow">
        <div class="arch-top"><span class="arch-tag">LAYER 1 · 流向守恆</span><span class="arch-go">檢視 ›</span></div>
        <div class="arch-ttl">端對端滲透流向架構</div>
        <div class="arch-meta">{total_cases} 案 · 境外來源 → 手法 → 五大部門 → 司法層級</div>
      </button>
      <button type="button" class="arch-step is-l2" data-jump-ins="party">
        <div class="arch-top"><span class="arch-tag">LAYER 2 · 政黨中立</span><span class="arch-go">進入章節 ›</span></div>
        <div class="arch-ttl">政黨與組織暴露矩陣</div>
        <div class="arch-meta">組織核心涉案 vs 藍綠白個別節點 · 反生態謬誤防線</div>
      </button>
      <button type="button" class="arch-step is-l3" data-jump-ins="lag">
        <div class="arch-top"><span class="arch-tag">LAYER 3 · 五軌時差</span><span class="arch-go">進入章節 ›</span></div>
        <div class="arch-ttl">前導訊號與潛伏關聯</div>
        <div class="arch-meta">5 領域 {total_signals} 訊號 · 軍政 {model_mwu["trad_median"]:g}年 vs 新興 {model_mwu["emerg_median"]:g}年（p{model_mwu_p_disp}）</div>
      </button>
      <button type="button" class="arch-step is-l4" data-jump-str="chains">
        <div class="arch-top"><span class="arch-tag">LAYER 4 · 網絡結構</span><span class="arch-go">看關係鏈 ›</span></div>
        <div class="arch-ttl">實體網絡與金流關係鏈</div>
        <div class="arch-meta">{len(net_entities)} 實體圖譜 · {total_seed_edges} 條查證關係鏈 · Fisher 檢定</div>
      </button>
    </div>

    <!-- Layer 1: End-to-End Threat Flow Architecture Model (Sankey SVG) -->
    <div class="card" id="layer-1-flow">
      <div class="card-head">
        <div>
          <div class="c-title">系統一體化滲透流向模型（境外來源 → 手法維度 → 台灣目標部門 → 司法結果）</div>
          <div class="c-sub">全庫 {total_cases} 案結構化映射 · 點擊任一節點即 1:1 下鑽對應案件</div>
        </div>
        <span class="ep-tag ep-fact" style="margin-right:0;">● 模型第 1 層</span>
      </div>
      <div class="flow-scroll">{model_flow_svg}</div>
      <div class="mob-scroll-cue">← 左右滑動檢視 4 階段系統流向圖 →</div>
      <div class="c-note">分類準則：採<strong>主標的互斥歸類</strong>（已排除辦案機關名稱干擾），流向寬度嚴格等比於實際案件數；假借宮廟／媽祖吸收現役軍人案（如 <code>CASE-2025-005</code>、<code>CASE-2026-007</code>）於本層歸入國軍主標的，並於第 3B 層顯式串聯宮廟前導訊號；<code>外商經濟間諜*</code>（1 案，<code>CASE-2026-027</code>）納入核心技術防線對照，與中共情治指揮案清楚區隔。</div>
    </div>

    <!-- Interactive Dual-Perspective Annual Timeline Chart -->
    <div class="card">
      <div class="card-head">
        <div>
          <div class="c-title" id="tl-title" data-title-disc="{html.escape(tl_disc_title)}" data-title-start="{html.escape(tl_start_title)}">{html.escape(tl_disc_title)}</div>
          <div class="c-sub">點擊任一年份長條 → 下鑽檢視該年案件</div>
        </div>
        <div class="pill-scroll" style="flex:0 1 auto;" role="group" aria-label="時間軸視角切換">
          <button type="button" class="pill tl-mode-pill active" data-tl-mode="disc">按揭露／定讞年</button>
          <button type="button" class="pill tl-mode-pill" data-tl-mode="start">按案發始年</button>
        </div>
      </div>
      <div class="tl-scroll">
        <div id="tl-view-disc">{timeline_disc_svg}</div>
        <div id="tl-view-start" style="display:none;">{timeline_start_svg}</div>
      </div>
      <div class="mob-scroll-cue">← 左右滑動檢視完整年份刻度 →</div>
      <div class="tl-legend">
        <span><i class="dot" style="background:var(--risk);"></i>定讞 A1 ({a1})</span>
        <span><i class="dot" style="background:var(--warn);"></i>審理中 A2 ({a2})</span>
        <span><i class="dot" style="background:var(--pos);"></i>無罪／不起訴 A3 ({a3})</span>
        <span><i class="dot" style="background:var(--info);"></i>官方聲請 B ({b_cnt})</span>
      </div>
      <div class="c-note" id="tl-note">視覺解讀：賴時期共 {len(lai_cases)} 案，其中 <strong>{lai_pre2024_start} 案始發於 2016–2023 年</strong>（單 2023 大選前夕即始發 {start_2023_cnt} 案），真正 2024–2026 年始發者為 {lai_post2024_start} 案；點擊上方「按案發始年」可拆解司法揭露高峰與實際滲透始發時差。</div>
    </div>

    <!-- Proportion Bars + Official Baseline -->
    <div class="grid-2-asym">
      <div class="card">
        <div class="card-head">
          <div class="c-title">一體化比例雙軌總覽</div>
          <div class="c-sub">點擊色塊即時篩選</div>
        </div>
        <div class="prop-group">
          <div class="prop-lbl">證據層級分布（{total_cases} 案）</div>
          {tier_prop_html}
        </div>
        <div class="prop-group">
          <div class="prop-lbl">時期分布（依統一口徑：始發年 × 司法節點）</div>
          {era_prop_html}
        </div>
        <div class="c-note">時期定義：陳時期（2007前始發且2008/05/20前結案）· 馬時期（2008–2015始發且2016/05/20前結案）· 跨時期（始發後跨越政權交替才揭露／結案，其中 {chen_origin_cross} 案始發於陳時期）· 蔡／賴時期（2016後始發，依2024/05/20區分最新司法節點）。</div>
      </div>

      <div class="card">
        <div class="card-head">
          <div class="c-title">官方母體基準線（規模對照）</div>
          <div class="c-sub">非同口徑・僅供參考</div>
        </div>
        <table class="ledger" style="font-size:12.5px;">
          <thead><tr><th>口徑與來源</th><th class="num">關鍵數字</th><th class="num">截至</th></tr></thead>
          <tbody>
            <tr class="click-row" data-drill-reset="1" title="點擊開啟完整案件庫">
              <td><strong>本庫逐案精選</strong> <span class="mono-sm" style="color:var(--info);">看全庫 ›</span><br><span class="mono-sm">公開司法案彙整</span></td>
              <td class="num mono-cell"><strong>{total_cases} 案</strong></td>
              <td class="num mono-sm nowrap">{built_date}</td>
            </tr>
            <tr>
              <td>最高檢新收國安案<br><a href="https://news.ltn.com.tw/news/politics/paper/1782254" target="_blank" rel="noopener" class="mono-sm" style="color:var(--info);text-decoration:none;">自由時報引述 ↗</a></td>
              <td class="num mono-cell"><strong>139 件</strong><br><span class="mono-sm">286 人</span></td>
              <td class="num mono-sm">2026/11</td>
            </tr>
            <tr>
              <td>國安局共諜起訴<br><a href="https://www.cna.com.tw/news/aipl/202504080046.aspx" target="_blank" rel="noopener" class="mono-sm" style="color:var(--info);text-decoration:none;">中央社引述 ↗</a></td>
              <td class="num mono-cell"><strong>159 人</strong><br><span class="mono-sm">軍人 60%</span></td>
              <td class="num mono-sm">2025/04</td>
            </tr>
            <tr>
              <td>國安局判決與刑度<br><a href="https://def.ltn.com.tw/article/breakingnews/5612384" target="_blank" rel="noopener" class="mono-sm" style="color:var(--info);text-decoration:none;">自由時報引述 ↗</a></td>
              <td class="num mono-cell"><strong>定罪 91%</strong><br><span class="mono-sm">均刑 6.5 年</span></td>
              <td class="num mono-sm">2026/10</td>
            </tr>
          </tbody>
        </table>
      </div>
    </div>

    <div class="chap-foot">
      <span class="mono-sm">第 1 / 5 站 · 宏觀全貌與 L1 端對端流向</span>
      <button type="button" class="chap-btn is-next" data-jump-tab="insight">下一站：2 模型洞見（AI 簡報 · 政黨暴露 · 五軌時差） ›</button>
    </div>
  </section>

  <!-- TAB 2: INSIGHTS & STRATEGIC ASSESSMENT (v8.2 Focused 4-Chapter Sub-Views) -->
  <section id="panel-insight" class="panel" role="tabpanel">
    <div class="ep-filter-bar">
      <div>
        <h2 class="headline" style="font-size:clamp(19px,2.8vw,23px);margin-bottom:3px;">系統模型洞見與戰略推估</h2>
        <div class="sub-line">依分析維度拆分為 4 個聚焦章節（免無止盡下滑）；亦可點擊右側切換「全頁閱讀」或篩選證據強度層級。</div>
      </div>
      <div class="pill-scroll" style="flex:0 1 auto;" role="group" aria-label="知識論證據層級篩選">
        <button type="button" class="pill ep-pill active" data-ep-filter="all">全部層級</button>
        <button type="button" class="pill ep-pill" data-ep-filter="fact">● 僅看實證</button>
        <button type="button" class="pill ep-pill" data-ep-filter="infer">◐ 看推論</button>
        <button type="button" class="pill ep-pill" data-ep-filter="hyp">◇ 看待驗</button>
      </div>
    </div>

    <div class="ins-dock">
      <div class="ins-tabs" role="tablist" aria-label="模型洞見四大聚焦章節">
        <button type="button" class="ins-tab active" role="tab" aria-selected="true" data-ins-view="brief">✦ 情勢簡報與戰略</button>
        <button type="button" class="ins-tab" role="tab" aria-selected="false" data-ins-view="party">L2 政黨暴露與位移</button>
        <button type="button" class="ins-tab" role="tab" aria-selected="false" data-ins-view="lag">L3 五軌前導時差</button>
        <button type="button" class="ins-tab" role="tab" aria-selected="false" data-ins-view="evidence">L4 演化鏈與統計檢定</button>
      </div>
      <button type="button" class="ins-tab-all" data-ins-view="all" title="展開全部 4 章以長文閱讀或列印">☰ 全頁模式</button>
    </div>

    <!-- CHAPTER 1: AI BRIEFING & STRATEGIC ASSESSMENT -->
    <div class="ins-view active" data-ins-panel="brief">
      <div id="sec-ai" style="scroll-margin-top:114px;">{dual_auto_insight_card_html}</div>

      <!-- Structured Strategic Assessment -->
      <div class="card" id="sec-strategy">
        <div class="card-head">
          <div class="c-title">中共對台滲透與灰色地帶戰略推估（2000–2026 演化 → 2027–2028 觀測）</div>
          <div class="c-sub">點擊實證指標膠囊 → 1:1 案件清單</div>
        </div>

        <details class="ed-fold" data-ep-group="fact" style="margin-top:0;margin-bottom:12px;">
          <summary>展開四階段歷史演化脈絡（2000–2026：陳 → 馬 → 蔡 → 賴 · 含始發／跨時期拆解）</summary>
          <div class="ed-fold-body">
            <div class="evo-grid" style="margin-bottom:0;">
              <div class="evo-stage era-chen">
                <div class="evo-yr">PHASE 0 · 2000–2008（陳 n={len(chen_cases)}；另 {chen_origin_cross} 案陳時期始發跨期）</div>
                <div class="evo-title">軍事情治傳統諜報＋制度化統戰佈局期</div>
                <div class="evo-desc">標的集中於海軍艦艇、軍情局情報員名單、中科院飛彈、電展室破譯與對美軍購機密（情報蒐集 {chen_intel}/{len(chen_cases)} 案）；同期 2003 三戰、2005 反分裂國家法與國共論壇、2007 台企聯成立，鋪設後續統戰平台。</div>
              </div>
              <div class="evo-stage era-ma">
                <div class="evo-yr">PHASE 1 · 2008–2016（馬 n={len(ma_only_grp)}；跨時期 {era_counts["跨時期"]}）</div>
                <div class="evo-title">高階軍情單點滲透期</div>
                <div class="evo-desc">延續陳時期始發之長潛伏案於此期集中定讞，並以退役將校、軍情局與台商人脈為核心（高門檻、長潛伏）；公開案中社團滲透與介選金流均為 0 案。</div>
              </div>
              <div class="evo-stage era-tsai">
                <div class="evo-yr">PHASE 2 · 2016–2024（蔡結案 n={era_counts["2016-2024_蔡時期"]}；16–23 始發高峰）</div>
                <div class="evo-title">統戰外圍與法制反制期</div>
                <div class="evo-desc">滲透外溢至政黨、同鄉／婦聯與基層旅遊；2019/06 國安五法修法（重判 7 年以上）與 2020/01 反滲透法施行後執法工具成形。</div>
              </div>
              <div class="evo-stage era-lai">
                <div class="evo-yr">PHASE 3 · 2024–2026（賴節點 n={len(lai_cases)}｜{lai_pre2024_start} 案 16–23 始發）</div>
                <div class="evo-title">基層債務圍獵、認知前置與餘波揭露期</div>
                <div class="evo-desc">2023 大選前夕發案潮（{start_2023_cnt} 案）集中於此期偵審；同期新發 {lai_post2024_start} 案轉向現役士官兵債務吸收、投降心戰拍片與加密貨幣。</div>
              </div>
            </div>
          </div>
        </details>

        <div class="strat-pills" data-ep-group="fact">
          <button type="button" class="metric-chip" data-drill-group="active_mil">現役軍士官 <strong>{active_mil_cnt} 案</strong> ↗</button>
          <button type="button" class="metric-chip" data-drill-group="debt">債務／放款誘吸 <strong>{debt_cnt} 案</strong> ↗</button>
          <button type="button" class="metric-chip" data-drill-group="surrender">投降／心戰拍片 <strong>{surrender_cnt} 案</strong> ↗</button>
          <button type="button" class="metric-chip" data-drill-group="temple_village">宮廟／里長脈絡 <strong>{temple_village_cnt} 案</strong> ↗</button>
          <button type="button" class="metric-chip" data-drill-group="underground">地下匯兌 <strong>{underground_cnt} 案</strong> ↗</button>
          <button type="button" class="metric-chip" data-drill-group="crypto">虛擬貨幣 <strong>{crypto_cnt} 案</strong> ↗</button>
          <button type="button" class="metric-chip" data-drill-group="media_cog">媒體認知 <strong>{media_cog_cnt} 案</strong> ↗</button>
          <button type="button" class="metric-chip" data-drill-group="flow_d_tech">核心技術／海纜 <strong>{model_counts["tech_infra"]} 案</strong> ↗</button>
        </div>

        <div class="pillar-grid">
          <div class="pillar-card" data-ep-group="infer">
            <span class="ep-tag ep-infer">◐ 推論一｜軍事降維、黑幫雙棲橋接與心戰前置</span>
            <h4>債務圍獵現役基層（{active_mil_cnt} 案）＋黑幫串聯軍方與網軍節點</h4>
            <p>鎖定財務吃緊現役官兵（{debt_cnt} 案債務誘吸、{surrender_cnt} 案拍投降片），最新深度查證顯示台灣幫派已成雙棲在地橋接點：太陽聯盟寶陽會（新北蘆洲瑞磘宮主委李慧馨 <code>CASE-2025-005</code> 判 6 年 8 月定讞）主攻現役軍人拍五星旗投降片，四海幫（<code>CASE-2026-025</code> 審理中）則切入地方政界與 2 萬假帳號網軍，與憲兵 211 營案同指<strong>戰時瓦解軍民士氣之心戰前置部署</strong>。</p>
          </div>
          <div class="pillar-card" data-ep-group="infer">
            <span class="ep-tag ep-infer">◐ 推論二｜全社會代理人與 2026 反滲透法終審見解轉折</span>
            <h4>高舉證門檻下的司法拉鋸：定讞基準確立與無罪確定並存</h4>
            <p>本庫反滲透法適用 <strong>{anti_inf_cnt} 案</strong>，2026 出現重要司法分水嶺：<code>最高法院 114 台上 6571</code>（<code>CASE-2026-021</code> 定讞）終審明確認定中共為「境外敵對勢力」，<code>高雄高分院 115 國選上更一 1</code>（<code>CASE-2025-011</code>）二審無罪發回後逆轉改判有罪；同時 <code>114 台上 2414</code>（<code>CASE-2026-014</code>）維持祝康明國安法無罪但撤銷孫海濤等 3 人反滲透法無罪發回，對照林德旺二審無罪（<code>CASE-2025-008</code>）、吳石金無罪確定（<code>CASE-2025-010</code>）及全庫 <strong>{a3} 案無罪／不起訴確定</strong>，顯示灰色地帶交流仍受嚴格證據門檻檢驗。</p>
          </div>
          <div class="pillar-card" data-ep-group="infer">
            <span class="ep-tag ep-infer">◐ 推論三｜金流四代反偵查迭代與跨領域情報網外溢</span>
            <h4>現金 → 地下匯兌（{underground_cnt} 案）→ USDT（{crypto_cnt} 案）→ 互助標會</h4>
            <p>由全庫 <strong>{total_seed_edges} 條實證人際金流鏈</strong>（{edges_cases_cnt} 案）可見資金斷點四代演化：巨額地下匯兌（邵維強 9,011 萬、張孟崇 7,400 萬、徐春鶯 2,875 萬審理中、丁小琥 1,112 萬）→ 虛擬貨幣（馬治薇 <code>115 台上 497</code> 34,322 美元定讞、林宸佑 4,325 USDT 審理中）→ 標會掩護（<code>115 國訴 1</code>）。尤須關注丁小琥網（<code>CASE-2026-007</code>）以媽祖交流掩護橫跨軍情與台積電「藍海計畫」21 件核心技術（<code>CASE-2026-026</code>，<code>115 刑國營訴 2</code> 審理中）；此類情治指揮案須與外商設備商營業秘密案（東京威力科創 <code>115 刑國營訴 1</code> 罰金 1.5 億定讞）嚴格區辨。</p>
          </div>
          <div class="pillar-card" data-ep-group="hyp">
            <span class="ep-tag ep-hyp">◇ 2027–2028 四大推估與反證界線</span>
            <h4>選舉網軍主播化・關鍵科技與海纜外溢・反歸因防線</h4>
            <p>① 隨 2028 大選逼近，介選將加速結合「在地主播／網紅白手套＋黑幫網軍＋假民調與 AI 內容」；② 海巡、資通電、半導體核心技術與權宜輪拖斷海纜（宏泰 58 號定讞）成為混合戰新焦點；③ 債務圍獵與加密貨幣／標會將呈小額高頻化；④ <strong>反證與無罪推定界線：</strong>賴時期 {len(lai_cases)} 案中有 <strong>{lai_pre2024_start} 案（{lai_pre2024_pct}%）</strong>始發於 2024 前，且全庫仍有 <strong>{a2} 案審理中</strong>，不可簡化為單一政權因果或將正常民間交流一概視為滲透。</p>
          </div>
        </div>
      </div>

      <div class="chap-foot">
        <span class="mono-sm">第 1 / 4 章 · 情勢簡報與戰略推估</span>
        <button type="button" class="chap-btn is-next" data-ins-view="party">下一章：L2 政黨暴露與領域位移 ›</button>
      </div>
    </div>

    <!-- CHAPTER 2: LAYER 2 PARTY EXPOSURE + LAYER 3 DOMAIN SHIFT -->
    <div class="ins-view" data-ins-panel="party">
      <!-- Layer 2: Non-Partisan Party & Organizational Exposure Model -->
      <div class="card" id="layer-2-party" data-ep-group="fact">
        <div class="card-head">
          <div>
            <div class="c-title">政黨與組織暴露度中立量化模型（區分組織核心 vs 個別成員暴露）</div>
            <div class="c-sub">點擊任一列 → 1:1 稽核該類別所有案件（含審理中與無罪對照）</div>
          </div>
          <span class="ep-tag ep-fact" style="margin-right:0;">● 模型第 2 層</span>
        </div>
        <div class="model-split">
          <div>
            <div class="table-scroll">
              <table class="ledger party-tbl" style="font-size:12.5px;">
                <thead>
                  <tr>
                    <th>政黨／組織類別與涉案節點層級</th>
                    <th class="num">合計</th>
                    <th class="num">定讞 A1</th>
                    <th class="num">審理 A2</th>
                    <th class="num">無罪 A3</th>
                    <th class="num">處分 B</th>
                  </tr>
                </thead>
                <tbody>
                  {model_party_rows}
                </tbody>
              </table>
            </div>
            <div class="mob-scroll-cue">← 左右滑動檢視完整司法層級分布 →</div>
            <div class="c-note">註：<code>CASE-2022-003</code>（前國會助理林雍達曾歷任跨藍綠立委辦公室）於藍／綠個人節點中均透明列出；基層村里長群已排除重複計入特定政黨列之案件。</div>
          </div>
          <div class="guardrail-box">
            <span class="ep-tag ep-infer">◐ 方法論防線</span>
            <h4>為何不能據此推論主流政黨「成為代理人／賣台」？</h4>
            <ul class="guardrail-list">
              <li><strong>① 跨藍、綠、白皆有暴露：</strong>實證庫顯示執政黨幕僚（總統府／外交部／立院助理）與在野黨候選人／黨代表同為滲透目標，反映的是<strong>權力、機密與選票節點導向</strong>，而非單一陣營獨有現象。</li>
              <li><strong>② 個人違法 ≠ 政黨中央代理：</strong>司法認定「組織性代理」須具黨中央指揮鏈、財務依附或組織綱領受控等實證（如統促黨解散案仍待憲法法庭裁判）；將個別黨員或候選人涉案推論為整個政黨賣台，屬於<strong>生態謬誤</strong>。</li>
              <li><strong>③ 嚴守無罪推定與右截斷：</strong>表內多位主流政黨個人節點（如徐春鶯、周曉芸、翁語含、盛礎纓、高金素梅）仍屬 <strong>A2 審理中</strong>，且同庫亦收錄 <strong>A3 無罪／不起訴確定</strong>案例（如王炳忠等 5 人、何建華、多起里長案）。</li>
            </ul>
          </div>
        </div>
      </div>

      <!-- Layer 3: 5 Target Domains × 5 Eras Structural Shift Matrix -->
      <div class="card" id="layer-3-domain" data-ep-group="fact">
        <div class="card-head">
          <div>
            <div class="c-title">五大目標領域 × 五時期結構位移模型（2000–2026）</div>
            <div class="c-sub">軍事單軸 → 政黨社團外溢 → 科技與海纜混合戰 · 點擊色塊或標籤下鑽</div>
          </div>
          <span class="ep-tag ep-fact" style="margin-right:0;">● 模型第 3 層</span>
        </div>
        <div class="de-list">{model_domain_shift}</div>
        <div class="c-note">結構判讀：陳時期（100% 集中軍情／國軍／府院）與馬時期以傳統軍情為主；蔡時期擴散至國會與社團；賴時期已全面外溢至基層宮廟里長、政黨選舉，並首度出現<strong>半導體核心關鍵技術竊密</strong>（含丁小琥共諜網衍生之台積電「藍海計畫」案）與<strong>權宜輪拖斷海纜</strong>定罪案。</div>
      </div>

      <div class="chap-foot">
        <button type="button" class="chap-btn" data-ins-view="brief">‹ 上一章：情勢簡報</button>
        <span class="mono-sm">第 2 / 4 章</span>
        <button type="button" class="chap-btn is-next" data-ins-view="lag">下一章：L3 五軌前導時差 ›</button>
      </div>
    </div>

    <!-- CHAPTER 3: LAYER 3B 5-TRACK PRECURSOR LAG & LATENCY MODEL -->
    <div class="ins-view" data-ins-panel="lag">
      <!-- Layer 3B: 5-Domain Unified Precursor-to-Prosecution Lag & Latency Model (v8.2) -->
      <div class="card" id="precursor-lag-card" data-ep-group="fact">
        <div class="card-head">
          <div>
            <div class="c-title">五大領域全景：前導統戰訊號 → 司法案爆發時差與潛伏關聯模型（2003–2026）</div>
            <div class="c-sub">點擊對照圖任一列或下方軌跡標籤即時切換單軌聚焦 · 虛線＝前導訊號（跳訊號庫）· 實線＝司法案（開抽屜）</div>
          </div>
          <span class="ep-tag ep-fact" style="margin-right:0;">● 模型第 3B 層｜五軌時差</span>
        </div>
        {model_precursor_lag}
      </div>

      <div class="chap-foot">
        <button type="button" class="chap-btn" data-ins-view="party">‹ 上一章：政黨與位移</button>
        <span class="mono-sm">第 3 / 4 章</span>
        <button type="button" class="chap-btn is-next" data-ins-view="evidence">下一章：L4 演化鏈與統計檢定 ›</button>
      </div>
    </div>

    <!-- CHAPTER 4: ENTITY CHAINS + FISHER STATISTICS & COMPETING HYPOTHESES -->
    <div class="ins-view" data-ins-panel="evidence">
      <div class="card" id="sec-chains">
        <div class="card-head">
          <div class="c-title">6 條跨時期關鍵實體演化鏈</div>
          <div class="c-sub">點擊任一節點 → 直接開啟案件詳情或爭議訊號</div>
        </div>
        {chains_html}
        <div class="c-note">箭頭 <code>→</code> 表時序延續、<code>⇢</code> 表延伸未定讞爭議訊號、<code>↔</code> 表同案系有罪／無罪舉證門檻對照。</div>
      </div>

      <div class="grid-2">
        <div class="card">
          <div class="card-head">
            <div class="c-title">量化統計與 Fisher 敏感度檢定</div>
            <div class="c-sub">陳＋馬 vs 2016後始發</div>
          </div>
          <div class="insight-strip" style="margin-bottom:10px;font-size:12.5px;">
            <span class="ep-tag ep-fact">● 中位數</span>潛伏＋審理跨距中位數 <strong>{med_lag} 年</strong>（IQR {lag_q1:.1f}–{lag_q3:.1f}）；A1 實判徒刑中位數 <strong>{sent_med} 年</strong>（IQR {sent_q1:.2f}–{sent_q3:.2f}，已排除緩刑，含 {life_cnt} 案無期）。
          </div>
          <div class="table-scroll">
            <table class="ledger fisher-tbl" style="font-size:12px;">
              <thead><tr><th>檢定項目</th><th class="num">全案<span class="sub-th">{len(ma_grp)}→{len(post_grp)}</span></th><th class="num">剔除A3<span class="sub-th">{len(ma_no_a3)}→{len(post_no_a3)}</span></th></tr></thead>
              <tbody>{fisher_table_html}</tbody>
            </table>
          </div>
          <div class="c-note">註：排除跨時期 {era_counts["跨時期"]} 案以防汙染對照組。<code>*反滲透法</code> 於 2020/01 施行，陳＋馬時期為結構性零（僅反映新法啟用）。雙尾檢定屬探索性證據。</div>
        </div>

        <div class="card">
          <div class="c-title" style="margin-bottom:10px;">核心分析洞察與競爭假說檢核</div>
          <div class="ins-row" data-ep-group="fact"><span class="ep-tag ep-fact">● 實證</span><strong>陳時期為長潛伏源頭：</strong>{chen_origin_total} 案始發於 2000–2007 年（陳時期結案 {len(chen_cases)} 案＋跨期 {chen_origin_cross} 案），情報蒐集占陳時期 {chen_intel}/{len(chen_cases)} 案，多於馬時期才偵破定讞，顯示「始發」與「揭露」間存在跨政權時差。</div>
          <div class="ins-row" data-ep-group="fact"><span class="ep-tag ep-fact">● 實證</span><strong>軍情退役是跨時期持續脆弱點：</strong>{total_cases} 案中有 <strong>{retired_cases} 案（{retired_pct}%）</strong>明載退役背景（軍種：{branch_summary}）；「情報蒐集＋發展組織」共現 <strong>{intel_org_cnt} 案</strong>，跨時期未見下降。</div>
          <div class="ins-row" data-ep-group="fact"><span class="ep-tag ep-fact">● 實證</span><strong>執法工具與標的同步外溢：</strong>陳＋馬時期 {len(ma_grp)} 案中僅 {ma_soc_elec} 案涉社團／介選；2016 後始發案中社團滲透達 <strong>{tsai_soc + lai_soc} 案</strong>（跨時期另 {cross_soc} 案），啟用 <code>反滲透法</code>（{anti_inf_cnt}）、<code>洗錢防制法</code>（{aml_cnt}）、<code>憲法訴訟法</code>（{const_cnt}）。</div>
          <div class="ins-row" data-ep-group="infer"><span class="ep-tag ep-infer">◐ 競爭假說</span><strong>案量上升受三項結構因子共同驅動：</strong>① 2019 國安五法、2020 反滲透法與 2022 經濟間諜修法後<strong>執法密度提高</strong>；② 2024 大選檢舉潮（單 2023 始發即 {start_2023_cnt} 案）；③ OSINT 媒體數位庫存之<strong>近因偏誤</strong>（2000–2008 年報導數位化較稀疏，陳時期 {len(chen_cases)} 案多為重大軍事共諜，基層案可能低估）。</div>
          <div class="ins-row" data-ep-group="infer"><span class="ep-tag ep-infer">◐ 推論</span><strong>審理時滯造成右截斷錯覺：</strong>平均跨距 <strong>{avg_lag} 年</strong>（最長 {max_lag} 年），賴時期仍有 <strong>{lai_a2} 案審理中</strong>，且 <strong>{lai_pre2024_start}/{len(lai_cases)} 案（{lai_pre2024_pct}%）</strong>實係 2016–2023 始發，不宜逕以近期定讞比例推論定罪率或簡化為單一政權因果。</div>
          <div class="ins-row" data-ep-group="hyp"><span class="ep-tag ep-hyp">◇ 待驗</span><strong>三大關鍵觀測點：</strong>① 統促黨解散案憲法法庭裁決與反滲透法最高法院統一見解（追蹤 <code>CASE-2026-014</code> 孫海濤更審與 <code>CASE-2025-011</code> 上訴審）；② 丁小琥軍情網串聯台積電「藍海計畫」（<code>115 刑國營訴 2</code>）與四海幫網軍案（<code>CASE-2026-025</code>）審理結果；③ 司法公開邊界：已完成 <strong>{docket_cnt}/{total_cases} 案</strong>官方字號（A1 {a1_docket_cnt}/{a1}）、{official_src_cnt} 筆一手司法來源與 {total_seed_edges} 條人際金流鏈，其餘 <strong>{missing_docket} 案（{missing_docket_pct}%）</strong>將隨判決公開持續補錄。</div>
        </div>
      </div>

      <div class="chap-foot">
        <button type="button" class="chap-btn" data-ins-view="lag">‹ 上一章：五軌前導時差</button>
        <span class="mono-sm">第 4 / 4 章 · 模型洞見完結</span>
        <button type="button" class="chap-btn is-next" data-jump-tab="structure">下一站：3 網絡結構與手法熱圖 ›</button>
      </div>
    </div>
  </section>

  <!-- TAB 3: STRUCTURE & VERIFIED RELATION CHAINS (v9.1 Unified 3-View Dock) -->
  <section id="panel-structure" class="panel" role="tabpanel">
    <div class="ep-filter-bar" style="margin-bottom:10px;">
      <div>
        <h2 class="headline" style="font-size:clamp(19px,2.8vw,23px);margin-bottom:3px;">實體網絡、人際金流鏈與手法結構</h2>
        <div class="sub-line">整合「宏觀實體網絡圖」「{total_seed_edges} 條實證人際與金流鏈」「手法熱圖與證據盤點」三視圖；點擊任一節點或關係鏈卡皆可直開案件詳情。</div>
      </div>
    </div>

    <div class="ins-dock">
      <div class="ins-tabs" role="tablist" aria-label="網絡結構三大聚焦視圖">
        <button type="button" class="ins-tab str-tab active" role="tab" aria-selected="true" data-str-view="network">🕸 實體網絡圖（{len(net_entities)} 實體）</button>
        <button type="button" class="ins-tab str-tab" role="tab" aria-selected="false" data-str-view="chains">⛓ 人際與金流鏈（{total_seed_edges} 條）</button>
        <button type="button" class="ins-tab str-tab" role="tab" aria-selected="false" data-str-view="matrix">▤ 手法熱圖與證據盤點</button>
      </div>
      <button type="button" class="ins-tab-all str-tab-all" data-str-view="all" title="展開全部結構圖表">☰ 全頁模式</button>
    </div>

    <!-- VIEW 3A: ENTITY-CASE NETWORK GRAPH -->
    <div class="str-view active" data-str-panel="network">
      <!-- Interactive Entity-Case Network Graph (Feature #2) -->
      <div class="card">
        <div class="card-head">
          <div class="c-title">實體 × 案件互動關係網絡圖譜（核心中介者與滲透聚落）</div>
          <div class="c-sub">拖曳節點 · 懸停聚光 1-hop 鄰居 · 點擊案件開抽屜 · 支援隱藏 A3 無罪案</div>
        </div>

        <div class="net-toolbar">
          <div class="pill-scroll" role="group" aria-label="網絡子群篩選">
            <button type="button" class="pill net-cluster-pill active" data-net-cluster="all">全部網絡</button>
            <button type="button" class="pill net-cluster-pill" data-net-cluster="military">軍情與國軍</button>
            <button type="button" class="pill net-cluster-pill" data-net-cluster="party_org">政黨與社團</button>
            <button type="button" class="pill net-cluster-pill" data-net-cluster="civic_temple">宮廟與里長</button>
            <button type="button" class="pill net-cluster-pill" data-net-cluster="fin_media">金流與媒體</button>
          </div>
          <div class="net-zoom">
            <button type="button" class="pill" id="net-hide-a3" aria-pressed="false" title="切換是否從圖譜與中介排行排除無罪／不起訴確定案件">隱藏 A3 無罪案</button>
            <button type="button" class="net-zbtn" id="net-zin" title="放大">＋</button>
            <button type="button" class="net-zbtn" id="net-zout" title="縮小">－</button>
            <button type="button" class="net-zbtn" id="net-reset" title="重設視角與選取">重設</button>
          </div>
        </div>

        <div class="net-layout">
          <div>
            <div class="net-stage">
              <svg id="net-svg" viewBox="0 0 680 450" role="img" aria-label="實體與案件關係網絡圖譜"></svg>
            </div>
            <div class="mob-scroll-cue">← 左右滑動平移高解析網絡圖譜 →</div>
            <div class="net-legend">
              <span><i class="net-dot" style="background:var(--risk);"></i>對岸系統</span>
              <span><i class="net-dot" style="background:var(--warn);"></i>政黨／中介／金流</span>
              <span><i class="net-dot" style="background:var(--info);"></i>宮廟／里長／政媒</span>
              <span><i class="net-dot" style="background:var(--pos);"></i>國軍體系</span>
              <span><i class="net-dot" style="background:var(--muted);width:7px;height:7px;"></i>司法案件（紅定讞·黃審理·綠無罪）</span>
            </div>
            <div id="net-inspector" class="net-inspector">
              <span class="mono-sm">提示：移入任一節點可聚光關聯網絡；點擊「大圓實體」鎖定並精準下鑽，點擊「小圓案件」直接開啟詳情抽屜。</span>
            </div>
          </div>

          <div class="broker-panel">
            <div class="card-head" style="margin-bottom:4px;">
              <div class="c-title" style="font-size:12.5px;">核心中介節點排行（Broker Centrality）</div>
              <div class="c-sub" id="broker-sub">全案（含無罪對照標註）</div>
            </div>
            <div class="mono-sm" style="margin-bottom:6px;">移入聯動高亮圖譜，點擊精準下鑽完全相符之案件清單</div>
            <div id="broker-list" class="broker-list"></div>
          </div>
        </div>
      </div>

      <div class="chap-foot">
        <button type="button" class="chap-btn" data-jump-tab="insight">‹ 返回 2 模型洞見</button>
        <span class="mono-sm">網絡結構 1 / 3 · 宏觀實體圖譜</span>
        <button type="button" class="chap-btn is-next" data-str-view="chains">下一視圖：實證人際與金流鏈（{total_seed_edges} 條） ›</button>
      </div>
    </div>

    <!-- VIEW 3B: VERIFIED PERSON & MONEY FLOW RELATION CHAINS (v9.1 Exclusive Deep-Read View) -->
    <div class="str-view" data-str-panel="chains">
      <div class="card">
        <div class="card-head">
          <div>
            <div class="c-title">實證人際、對口與金流有向關係鏈（{total_seed_edges} 條 ／ {edges_cases_cnt} 案 ／ {total_seed_entities} 實體）</div>
            <div class="c-sub">逐筆萃取自司法院裁判書與一手新聞原文 · 點擊任一張關係卡直接開啟該案詳情抽屜</div>
          </div>
          <span class="ep-tag ep-fact" style="margin-right:0;">● v9.1 原文深讀</span>
        </div>

        <div class="pill-scroll no-wrap" role="group" aria-label="關係鏈脈絡篩選" style="margin-bottom:8px;">
          <button type="button" class="pill chain-grp-pill active" data-chain-grp="all">全部關係鏈 <span class="pill-n">{len(chains_js)}</span></button>
          <button type="button" class="pill chain-grp-pill" data-chain-grp="ding">丁小琥跨界網（軍·廟·芯） <span class="pill-n">{chain_grp_counts["ding"]}</span></button>
          <button type="button" class="pill chain-grp-pill" data-chain-grp="gang_temple">幫派與宮廟橋接 <span class="pill-n">{chain_grp_counts["gang_temple"]}</span></button>
          <button type="button" class="pill chain-grp-pill" data-chain-grp="mil">軍情與退將線 <span class="pill-n">{chain_grp_counts["mil"]}</span></button>
          <button type="button" class="pill chain-grp-pill" data-chain-grp="party_media">政黨媒體與假民調 <span class="pill-n">{chain_grp_counts["party_media"]}</span></button>
          <button type="button" class="pill chain-grp-pill" data-chain-grp="civic_uf">地方台辦與基層里長 <span class="pill-n">{chain_grp_counts["civic_uf"]}</span></button>
          <button type="button" class="pill chain-grp-pill" data-chain-grp="tech_infra">半導體與海纜 <span class="pill-n">{chain_grp_counts["tech_infra"]}</span></button>
        </div>

        <div id="chain-grid" class="chain-grid"></div>
        <div class="c-note" style="margin-top:12px;">判讀防線：關係箭頭方向嚴格依起訴書／裁判書認定之指揮、資金或招募流向繪製；標記為「審理中」或「無罪」之案件（如 <code>CASE-2018-001</code>、<code>CASE-2026-026</code>）係呈現檢方指控或法院審理脈絡，嚴守無罪推定原則。</div>
      </div>

      <div class="chap-foot">
        <button type="button" class="chap-btn" data-str-view="network">‹ 上一視圖：宏觀實體圖譜</button>
        <span class="mono-sm">網絡結構 2 / 3 · 實證人際金流鏈</span>
        <button type="button" class="chap-btn is-next" data-str-view="matrix">下一視圖：手法熱圖與證據盤點 ›</button>
      </div>
    </div>

    <!-- VIEW 3C: TACTIC HEATMAP, CO-OCCURRENCE & ERA-TIER LEDGER -->
    <div class="str-view" data-str-panel="matrix">
      <div class="grid-2-asym">
        <div class="card">
          <div class="card-head">
            <div class="c-title">時期 × 手法交叉熱圖（{len(all_tactics_sorted)} 手法全覽）</div>
            <div class="c-sub">點擊格子＝雙維篩選</div>
          </div>
          {heatmap_html}
          <div class="mob-scroll-cue">← 左右滑動檢視 5 時期熱圖 →</div>
          <div class="c-note">色階：深紅磚＝高頻熱區（≥6 案）；琥珀＝中頻（3–5 案）；靜藍＝低頻（1–2 案）；淺灰＝0 案。</div>
        </div>

        <div class="card">
          <div class="card-head">
            <div class="c-title">手法共現 Top 6 組合</div>
            <div class="c-sub">點擊長條＝篩選同時具備兩手法案件</div>
          </div>
          <div class="pair-list">
            {"".join(pair_bars_html)}
          </div>
          <div class="c-note">單案同時標記兩種手法的次數，反映滲透行動的複合式（情報×組織、金流×社團）運作結構。</div>
        </div>
      </div>

      <div class="card">
        <div class="card-head">
          <div class="c-title">各時期證據結構盤點（避免混淆定讞與無罪）</div>
          <div class="c-sub">點擊任一數字直接下鑽</div>
        </div>
        <div class="table-scroll">
          <table class="ledger era-tier-tbl" style="font-size:13px;">
            <thead><tr><th>時期（小計）</th><th class="num">定讞 A1</th><th class="num">審理 A2</th><th class="num">無罪 A3</th><th class="num">官方處分 B</th></tr></thead>
            <tbody>
              {era_tier_table_html}
            </tbody>
          </table>
        </div>
        <div class="mob-scroll-cue">← 左右滑動檢視完整證據層級 →</div>
        <div class="c-note">{b_tier_note}</div>
      </div>

      <div class="chap-foot">
        <button type="button" class="chap-btn" data-str-view="chains">‹ 上一視圖：實證人際與金流鏈</button>
        <span class="mono-sm">第 3 / 5 站 · 網絡結構完結</span>
        <button type="button" class="chap-btn is-next" data-jump-tab="cases">下一站：4 案件 {total_cases} 多維實證檢索 ›</button>
      </div>
    </div>
  </section>

  <!-- TAB 4: CASES LEDGER (v9.1 Progressive Disclosure & High-Density Readability) -->
  <section id="panel-cases" class="panel" role="tabpanel">
    <div class="controls-bar" style="margin-top:0;">
      <div class="search-wrap">
        <input id="case-search" class="search-input" type="search" placeholder="搜尋案名、字號、法條或人物（按 / 快速聚焦，例：丁小琥、馬治薇、反滲透法、115台上）" aria-label="搜尋案件">
        <button type="button" id="case-search-clear" class="search-clear" aria-label="清除搜尋">×</button>
      </div>
      <select id="case-sort" class="sort-select" aria-label="排序方式">
        <option value="date_desc">排序：最新揭露 ↓</option>
        <option value="date_asc">排序：最早揭露 ↑</option>
        <option value="lag_desc">排序：潛伏跨距最長 ↓</option>
        <option value="src_desc">排序：查證來源最多 ↓</option>
      </select>
    </div>

    <div class="filter-block">
      <div class="filter-row">
        <span class="f-label">領域</span>
        <div class="pill-scroll no-wrap">
          <button type="button" class="pill dom-pill active" data-domain="all">全部領域 <span class="pill-n">{total_cases}</span></button>
          <button type="button" class="pill dom-pill" data-domain="國軍現退役與軍情">國軍軍情 <span class="pill-n">{model_counts["mil"]}</span></button>
          <button type="button" class="pill dom-pill" data-domain="政黨外圍與媒體選舉">政黨媒體 <span class="pill-n">{model_counts["party_media"]}</span></button>
          <button type="button" class="pill dom-pill" data-domain="府院國會與情治文官">府院情治 <span class="pill-n">{model_counts["gov_parl"]}</span></button>
          <button type="button" class="pill dom-pill" data-domain="基層里長與宮廟社團">宮廟里長 <span class="pill-n">{model_counts["civic"]}</span></button>
          <button type="button" class="pill dom-pill" data-domain="關鍵科技與基礎設施">科技海纜 <span class="pill-n">{model_counts["tech_infra"]}</span></button>
        </div>
      </div>
      <div class="filter-row">
        <span class="f-label">層級</span>
        <div class="pill-scroll no-wrap">
          <button type="button" class="pill tier-pill active" data-tier="all">全部</button>
          <button type="button" class="pill tier-pill" data-tier="A1_判刑定讞">● 定讞 <span class="pill-n">{a1}</span></button>
          <button type="button" class="pill tier-pill" data-tier="A2_起訴或審理中">◐ 審理中 <span class="pill-n">{a2}</span></button>
          <button type="button" class="pill tier-pill" data-tier="A3_不起訴或無罪確定">○ 無罪 <span class="pill-n">{a3}</span></button>
          <button type="button" class="pill tier-pill" data-tier="B_官方調查報告">■ 聲請 <span class="pill-n">{b_cnt}</span></button>
        </div>
      </div>

      <details class="adv-filter-fold" id="adv-filter-fold">
        <summary>
          <span>⚙ 進階篩選：時期・深度稽核（字號／關係鏈）・滲透手法 ▾</span>
          <span class="adv-badge" id="adv-filter-badge"></span>
        </summary>
        <div class="filter-row">
          <span class="f-label">時期</span>
          <div class="pill-scroll no-wrap">
            <button type="button" class="pill era-pill active" data-era="all">全部 <span class="pill-n">{total_cases}</span></button>
            <button type="button" class="pill era-pill" data-era="陳時期">陳時期 <span class="pill-n">{era_counts["2000-2008_陳時期"]}</span></button>
            <button type="button" class="pill era-pill" data-era="馬時期">馬時期 <span class="pill-n">{era_counts["2008-2016_馬時期"]}</span></button>
            <button type="button" class="pill era-pill" data-era="蔡時期">蔡時期 <span class="pill-n">{era_counts["2016-2024_蔡時期"]}</span></button>
            <button type="button" class="pill era-pill" data-era="賴時期">賴時期 <span class="pill-n">{era_counts["2024-2026_賴時期"]}</span></button>
            <button type="button" class="pill era-pill" data-era="跨時期">跨時期 <span class="pill-n">{era_counts["跨時期"]}</span></button>
          </div>
        </div>
        <div class="filter-row">
          <span class="f-label">稽核</span>
          <div class="pill-scroll no-wrap">
            <button type="button" class="pill audit-pill-btn active" data-audit="all">全部證據深度</button>
            <button type="button" class="pill audit-pill-btn" data-audit="docket">⚖ 含官方字號 <span class="pill-n">{docket_cnt}</span></button>
            <button type="button" class="pill audit-pill-btn" data-audit="official">🏛 含一手司法／官方 <span class="pill-n">{official_cases_cnt}</span></button>
            <button type="button" class="pill audit-pill-btn" data-audit="edges">⛓ 含人際金流鏈 <span class="pill-n">{edges_cases_cnt}</span></button>
          </div>
        </div>
        <div class="filter-row">
          <span class="f-label">手法</span>
          <div class="pill-scroll no-wrap">
            <button type="button" class="pill tactic-pill active" data-tactic="all">全部手法</button>
            {tactic_filter_pills}
          </div>
        </div>
      </details>
    </div>

    <div id="active-chips" class="active-chips" aria-live="polite"></div>

    <div class="card" style="padding:10px 16px;">
      <table class="ledger">
        <thead><tr><th>案件、目標領域與手法標籤</th><th class="col-st">層級</th><th class="col-n">來源</th></tr></thead>
        <tbody id="case-tbody"></tbody>
      </table>
      <div class="pager">
        <div class="pg-group">
          <button type="button" class="pg-btn" id="pg-prev">‹ 上頁</button>
          <button type="button" class="pg-btn" id="pg-next">下頁 ›</button>
        </div>
        <span id="pg-info"></span>
        <button type="button" class="pg-btn" id="pg-toggle-all">顯示全部</button>
      </div>
    </div>

    <div class="chap-foot">
      <button type="button" class="chap-btn" data-jump-tab="structure">‹ 返回 3 網絡結構</button>
      <span class="mono-sm">第 4 / 5 站 · 司法主幹實證庫</span>
      <button type="button" class="chap-btn is-next" data-jump-tab="signals">下一站：5 訊號 {sig_tab_total}（前導訊號庫與待審） ›</button>
    </div>
  </section>

  <!-- TAB 5: SIGNALS & PENDING TRIAGE (v8.2 Dual-Mode Reader vs Analyst Split) -->
  <section id="panel-signals" class="panel" role="tabpanel" data-sig-mode="verified">
    <div class="ep-filter-bar" style="margin-bottom:10px;">
      <div>
        <h2 class="headline" style="font-size:clamp(19px,2.8vw,23px);margin-bottom:3px;">歷史前導訊號庫與 AI 待審工作台</h2>
        <div class="sub-line">將「讀者閱讀用之 43 則歷史前導與查證訊號」與「編審專用之 AI 回填待審工作台」徹底分離，降低干擾並減少下滑長度。</div>
      </div>
    </div>

    <div class="ins-dock">
      <div class="ins-tabs" role="tablist" aria-label="訊號頁雙模式切換">
        <button type="button" class="ins-tab sig-mode-btn active" role="tab" aria-selected="true" data-sig-mode-set="verified">✓ 歷史前導與查證訊號（{total_signals}）</button>
        <button type="button" class="ins-tab sig-mode-btn" role="tab" aria-selected="false" data-sig-mode-set="pending">◇ AI 回填待審工作台（{total_pending}）</button>
      </div>
    </div>

    <!-- Triage Workbench Toolbar (Only shown in Analyst Pending Mode) -->
    <div class="triage-bar sig-triage-only" id="triage-bar">
      <div class="triage-stats">
        <span class="t-stat" style="color:var(--pos);">★ 擬升格 <strong id="tri-cnt-promote">0</strong></span>
        <span class="t-stat" style="color:var(--muted);">✕ 已略過 <strong id="tri-cnt-dismiss">0</strong></span>
        <span class="t-stat">未處理 <strong id="tri-cnt-todo">{total_pending}</strong></span>
        <span class="mono-sm">（本機瀏覽器儲存 · 疑似新案 {pending_new_cnt} · 重複 {pending_dup_cnt}）</span>
      </div>
      <div class="triage-actions">
        <button type="button" class="tri-btn primary" id="tri-copy-batch" disabled>複製案件 CSV</button>
        <button type="button" class="tri-btn" id="tri-dl-cases" disabled>下載 cases</button>
        <button type="button" class="tri-btn" id="tri-dl-sources" disabled>下載 sources</button>
        <button type="button" class="tri-btn" id="tri-reset-marks">清除</button>
      </div>
    </div>

    <div class="controls-bar">
      <div class="search-wrap">
        <input id="sig-search" class="search-input" type="search" placeholder="搜尋訊號標題、前導脈絡、媒體或關鍵字（例：媽祖、里長、反滲透法、退將、海纜）" aria-label="搜尋訊號">
        <button type="button" id="sig-search-clear" class="search-clear" aria-label="清除訊號搜尋">×</button>
      </div>
    </div>

    <div class="filter-block">
      <!-- Reader Filters: Era + Topic -->
      <div class="filter-row sig-verified-only">
        <span class="f-label">時期</span>
        <div class="pill-scroll no-wrap">
          <button type="button" class="pill sig-era-pill active" data-sig-era="all">全部時期 <span class="pill-n">{total_signals}</span></button>
          <button type="button" class="pill sig-era-pill" data-sig-era="chen">陳時期 00–08 <span class="pill-n">{chen_sig}</span></button>
          <button type="button" class="pill sig-era-pill" data-sig-era="ma">馬時期 08–16 <span class="pill-n">{ma_sig}</span></button>
          <button type="button" class="pill sig-era-pill" data-sig-era="tsai">蔡時期 16–24 <span class="pill-n">{tsai_sig}</span></button>
          <button type="button" class="pill sig-era-pill" data-sig-era="lai">賴時期 24–26 <span class="pill-n">{lai_sig}</span></button>
        </div>
      </div>
      <div class="filter-row sig-verified-only">
        <span class="f-label">主題</span>
        <div class="pill-scroll no-wrap">
          <button type="button" class="pill sig-topic-pill active" data-sig-topic="all">全部主題</button>
          {sig_topic_pills_html}
        </div>
      </div>

      <!-- Analyst Triage Filters (Only in Pending Mode) -->
      <div class="filter-row sig-triage-only">
        <span class="f-label">編審</span>
        <div class="pill-scroll no-wrap">
          <button type="button" class="pill sig-tri-pill active" data-sig-tri="pending">全部待審 <span class="pill-n">{total_pending}</span></button>
          <button type="button" class="pill sig-tri-pill" data-sig-tri="new_only">✨ 疑似新案 <span class="pill-n">{pending_new_cnt}</span></button>
          <button type="button" class="pill sig-tri-pill" data-sig-tri="dup_only">⚠ 疑似重複 <span class="pill-n">{pending_dup_cnt}</span></button>
          <button type="button" class="pill sig-tri-pill" data-sig-tri="todo">待處理 <span class="pill-n" id="pill-todo-n">{total_pending}</span></button>
          <button type="button" class="pill sig-tri-pill" data-sig-tri="promoted_mark">★ 擬升格 <span class="pill-n" id="pill-prom-n">0</span></button>
          <button type="button" class="pill sig-tri-pill" data-sig-tri="auto_passed">引文通過 <span class="pill-n">{pending_auto_passed}</span></button>
        </div>
      </div>
    </div>

    <div id="sig-list"></div>
    <div class="card" style="padding:10px 16px;">
      <div class="pager" style="padding-top:0;">
        <div class="pg-group">
          <button type="button" class="pg-btn" id="sig-prev">‹ 上頁</button>
          <button type="button" class="pg-btn" id="sig-next">下頁 ›</button>
        </div>
        <span id="sig-pg-info"></span>
      </div>
    </div>

    <div class="chap-foot">
      <button type="button" class="chap-btn" data-jump-tab="cases">‹ 返回 4 案件檢索</button>
      <span class="mono-sm">第 5 / 5 站 · 歷史前導與待審訊號</span>
      <button type="button" class="chap-btn is-next" data-jump-tab="overview">回到起點：1 總覽全貌 ›</button>
    </div>
  </section>

  <section class="collab-card" id="open-collab" aria-label="個人發起・歡迎勘誤與共創">
    <div class="collab-top">
      <span class="collab-badge">● 個人發起 · 無政黨／機構資助 · 開放檢驗與共編</span>
      <span class="mono-sm">GitHub: harviecylee-coder/tw-osint-network</span>
    </div>
    <h2 class="collab-title">拋磚引玉：《溯線》是一份由個人興趣發起的開源實證草圖，歡迎更厲害的你一起勘誤與壯大</h2>
    <p class="collab-desc">本站出於個人對公共議題與資料視覺化的好奇建立，所有案件、判決字號與人際金流關係鏈皆取自公開司法與媒體資料，嚴守無罪推定與非黨派中立原則。個人力量能查核的邊界有限，如果你發現審級變動、字號遺漏、事實誤植，或有更好的統計、法學與視覺設計想法，誠摯歡迎直接來「打臉」、提報勘誤或發起 PR 一起接力！</p>
    <div class="collab-roles">
      <div class="collab-role"><strong>⚖ 法學與司法實務</strong>補齊剩餘 {missing_docket} 案公開字號、校對審級變動與《國安法／反滲透法》法理邊界</div>
      <div class="collab-role"><strong>📊 統計與資料科學</strong>強化潛伏期存活分析、網絡中心性量化與抽樣／右截斷偏誤校正模型</div>
      <div class="collab-role"><strong>📰 記者與地方研究</strong>補充案件原文細節、宮廟／里長／社團前導統戰訊號與歷史脈絡</div>
      <div class="collab-role"><strong>💻 開源工程與設計</strong>升級每日爬蟲與回溯管線、強化 AI 雙軌推理防幻覺與互動閱讀體驗</div>
    </div>
    <div class="collab-actions">
      <a class="collab-btn is-primary" href="https://github.com/harviecylee-coder/tw-osint-network/issues/new?template=correction.yml" target="_blank" rel="noopener noreferrer">✎ 提報勘誤／補字號（30 秒表單）↗</a>
      <a class="collab-btn is-secondary" href="https://github.com/harviecylee-coder/tw-osint-network/issues/new?template=new_case.yml" target="_blank" rel="noopener noreferrer">＋ 推薦遺漏案件／前導訊號 ↗</a>
      <a class="collab-btn" href="https://github.com/harviecylee-coder/tw-osint-network/tree/main/data" target="_blank" rel="noopener noreferrer">📂 下載原始 CSV 資料 ↗</a>
      <a class="collab-btn" href="https://github.com/harviecylee-coder/tw-osint-network/blob/main/CONTRIBUTING.md" target="_blank" rel="noopener noreferrer">📖 共編指南 CONTRIBUTING ↗</a>
    </div>
  </section>

  <footer class="audit">
    <strong>溯線 Traceline TW</strong>（原 TW-OSINT 2000–2026）深度稽核與雙軌推理一體化檢核 v9.2：<span style="white-space:nowrap;">全量來源 0 死鏈 ✓</span> ｜ <span style="white-space:nowrap;">官方字號 {docket_cnt}/{total_cases} 案 ✓</span> ｜ <span style="white-space:nowrap;">一手司法來源 {official_src_cnt} 筆 ✓</span> ｜ <span style="white-space:nowrap;">人際金流鏈 {total_seed_edges} 條 ✓</span> ｜ <span style="white-space:nowrap;">雙軌指紋全庫連動 ✓</span><br>
    建置：{built_ts} · cases_all_v4 ({total_cases}) · sources_all_v4 ({total_sources}) · edges_seed ({total_seed_edges}) · signals_all_v2 ({total_signals}) · pending ({total_pending}) · fp #{dataset_fingerprint[:8]}
  </footer>
</main>

<!-- Case Detail Drawer (v9.1 Human-Centered Investigative Reading Arc) -->
<div class="backdrop" id="backdrop"></div>
<aside class="drawer" id="drawer" role="dialog" aria-modal="true" aria-labelledby="d-title">
  <div class="d-nav">
    <div class="d-nav-group">
      <button type="button" class="d-tool-btn" id="d-prev" title="上一案（鍵盤 ←）">← 上一案</button>
      <button type="button" class="d-tool-btn" id="d-next" title="下一案（鍵盤 →）">下一案 →</button>
      <button type="button" class="d-tool-btn" id="d-copy" title="複製標準化引用格式">複製引用</button>
    </div>
    <button type="button" class="d-close" id="d-close" aria-label="關閉詳情">×</button>
  </div>
  <div>
    <div style="display:flex;flex-wrap:wrap;align-items:center;gap:6px;">
      <span class="pill-badge" id="d-badge"></span>
      <span class="docket-tag" id="d-depth"></span>
    </div>
    <h3 id="d-title"></h3>
    <div class="r-meta" id="d-meta"></div>
  </div>
  <div class="d-sec"><div class="d-lbl">① 司法結果 / 目前狀態</div><div id="d-outcome" style="font-size:14px;font-weight:700;line-height:1.5;"></div></div>
  <div class="d-sec">
    <div class="d-lbl">② 中性案情摘要與潛伏跨距</div>
    <p id="d-summary" style="font-size:13.5px;line-height:1.68;margin-bottom:8px;"></p>
    <div id="d-lag-wrap"><div class="lag-bar" id="d-lag-bar"></div></div>
  </div>
  <div class="d-sec" id="d-edges-sec" style="display:none;"><div class="d-lbl">③ 已查證人際／金流／情資關係鏈</div><div id="d-edges"></div></div>
  <div class="d-sec"><div class="d-lbl">④ 司法院案號與適用法條（點擊法條可篩選同類案）</div><div id="d-docket" class="mono-sm" style="margin-bottom:7px;line-height:1.55;"></div><div class="d-chips" id="d-statutes"></div></div>
  <div class="d-sec"><div class="d-lbl">⑤ 原始查證來源（含司法院一手法源與存活狀態）</div><div id="d-sources"></div></div>
  <div class="d-sec"><div class="d-lbl">⑥ 滲透手法標籤（點擊標籤可篩選同類案）</div><div class="d-chips" id="d-tactics"></div></div>
  <div class="d-sec" id="d-related-sec"><div class="d-lbl">⑦ 同脈絡關聯案件（依共享手法與時期）</div><div id="d-related"></div></div>
</aside>

<div class="tooltip" id="tooltip" role="tooltip"></div>
<div class="toast" id="toast" role="status" aria-live="polite"></div>

<script>
const CASES = {safe_json_for_script(cases_js)};
const SIGNALS = {safe_json_for_script(signals_js)};
const GRAPH_DATA = {safe_json_for_script(graph_js)};
const CHAINS = {safe_json_for_script(chains_js)};
const CHIP_GROUPS = {safe_json_for_script(chip_groups_js)};
const MAX_SEQ_BY_YEAR = {safe_json_for_script(dict(max_seq_by_year))};
const NEXT_SRC_NUM = {next_src_num};
const BUILT_DATE = {safe_json_for_script(built_date)};

const esc = s => String(s || '').replace(/[&<>"']/g, m => ({{'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}}[m]));

// ---- Toast & Tooltip ----
let toastTimer = null;
function showToast(msg) {{
  const el = document.getElementById('toast');
  el.textContent = msg;
  el.classList.add('show');
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => el.classList.remove('show'), 2200);
}}

const tooltipEl = document.getElementById('tooltip');
function bindTooltips(root = document) {{
  root.querySelectorAll('[data-tip]').forEach(el => {{
    if (el.dataset.tipBound) return;
    el.dataset.tipBound = '1';
    el.addEventListener('mouseenter', e => {{
      tooltipEl.textContent = el.dataset.tip;
      tooltipEl.classList.add('show');
      moveTip(e);
    }});
    el.addEventListener('mousemove', moveTip);
    el.addEventListener('mouseleave', () => tooltipEl.classList.remove('show'));
  }});
}}
function moveTip(e) {{
  const pad = 12;
  let x = e.clientX + 12, y = e.clientY - 34;
  if (x + tooltipEl.offsetWidth > window.innerWidth - pad) x = window.innerWidth - tooltipEl.offsetWidth - pad;
  if (y < pad) y = e.clientY + 18;
  tooltipEl.style.left = Math.max(pad, x) + 'px';
  tooltipEl.style.top = y + 'px';
}}

// ---- Theme Persistence ----
function applyTheme(theme) {{
  if (!['ivory', 'paper', 'vinyl'].includes(theme)) theme = 'ivory';
  document.documentElement.setAttribute('data-theme', theme);
  document.querySelectorAll('[data-theme-set]').forEach(b => b.classList.toggle('active', b.dataset.themeSet === theme));
  try {{ localStorage.setItem('tw_osint_theme', theme); }} catch (e) {{}}
}}
try {{
  const savedTheme = localStorage.getItem('tw_osint_theme');
  if (savedTheme) applyTheme(savedTheme);
}} catch (e) {{}}
document.querySelectorAll('[data-theme-set]').forEach(btn => btn.addEventListener('click', () => applyTheme(btn.dataset.themeSet)));

// ---- Tab Switching & Hash Sync ----
let activeTab = 'overview';
function switchTab(tab, updateHash = true) {{
  if (!['overview', 'insight', 'structure', 'cases', 'signals'].includes(tab)) tab = 'overview';
  activeTab = tab;
  document.querySelectorAll('.tab-btn').forEach(b => {{
    const isAct = b.dataset.tab === tab;
    b.classList.toggle('active', isAct);
    b.setAttribute('aria-selected', isAct ? 'true' : 'false');
  }});
  document.querySelectorAll('.panel').forEach(p => p.classList.toggle('active', p.id === 'panel-' + tab));
  window.scrollTo({{top: 0, behavior: 'instant'}});
  if (updateHash) history.replaceState(null, '', '#tab=' + tab);
}}
document.querySelectorAll('.tab-btn').forEach(b => b.addEventListener('click', () => switchTab(b.dataset.tab)));
document.querySelectorAll('[data-jump-tab]').forEach(btn => btn.addEventListener('click', () => switchTab(btn.dataset.jumpTab)));
document.querySelectorAll('[data-jump-anchor]').forEach(btn => btn.addEventListener('click', () => {{
  const [tab, anchorId] = (btn.dataset.jumpAnchor || '').split(':');
  if (tab) switchTab(tab);
  if (anchorId) {{
    requestAnimationFrame(() => {{
      const el = document.getElementById(anchorId);
      if (el) el.scrollIntoView({{ behavior: 'smooth', block: 'start' }});
    }});
  }}
}}));

// ---- v8.2 Human-Centered Insight Sub-Views & Interactive Single-Track Focus ----
let activeInsView = 'brief';
function setInsightView(viewKey, scrollTop = false) {{
  const panel = document.getElementById('panel-insight');
  if (!panel) return;
  const isAll = viewKey === 'all';
  activeInsView = viewKey;
  panel.classList.toggle('show-all-views', isAll);
  document.querySelectorAll('.ins-tab').forEach(b => {{
    const isAct = !isAll && b.dataset.insView === viewKey;
    b.classList.toggle('active', isAct);
    b.setAttribute('aria-selected', isAct ? 'true' : 'false');
  }});
  const allBtn = document.querySelector('.ins-tab-all');
  if (allBtn) allBtn.classList.toggle('active', isAll);
  if (!isAll) {{
    document.querySelectorAll('.ins-view').forEach(v => v.classList.toggle('active', v.dataset.insPanel === viewKey));
  }}
  if (scrollTop) window.scrollTo({{ top: 0, behavior: 'smooth' }});
}}
document.querySelectorAll('[data-ins-view]').forEach(btn => btn.addEventListener('click', () => {{
  const v = btn.dataset.insView;
  const isFromFooter = btn.classList.contains('chap-btn');
  setInsightView(v, isFromFooter);
}}));
document.querySelectorAll('[data-jump-ins]').forEach(btn => btn.addEventListener('click', () => {{
  switchTab('insight');
  setInsightView(btn.dataset.jumpIns || 'brief', false);
}}));

function setLagTrack(trackKey) {{
  const box = document.getElementById('lag-tracks-box');
  if (!box) return;
  const isAll = trackKey === 'all';
  box.classList.toggle('show-all', isAll);
  document.querySelectorAll('.lag-tab').forEach(b => b.classList.toggle('active', b.dataset.lagTrackPick === trackKey));
  document.querySelectorAll('.lat-row').forEach(r => r.classList.toggle('active', !isAll && r.dataset.lagTrackPick === trackKey));
  if (!isAll) {{
    box.querySelectorAll('.lag-track').forEach(t => t.classList.toggle('active', t.dataset.lagTrack === trackKey));
  }}
}}
document.querySelectorAll('[data-lag-track-pick]').forEach(el => {{
  const fire = () => setLagTrack(el.dataset.lagTrackPick);
  el.addEventListener('click', fire);
  el.addEventListener('keydown', e => {{
    if (e.key === 'Enter' || e.key === ' ') {{ e.preventDefault(); fire(); }}
  }});
}});

// ---- Dual-Perspective Timeline Mode Toggle ----
document.querySelectorAll('.tl-mode-pill').forEach(btn => btn.addEventListener('click', () => {{
  const mode = btn.dataset.tlMode;
  document.querySelectorAll('.tl-mode-pill').forEach(b => b.classList.toggle('active', b === btn));
  const isStart = mode === 'start';
  document.getElementById('tl-view-disc').style.display = isStart ? 'none' : '';
  document.getElementById('tl-view-start').style.display = isStart ? '' : 'none';
  const tlTitle = document.getElementById('tl-title');
  tlTitle.textContent = isStart ? tlTitle.dataset.titleStart : tlTitle.dataset.titleDisc;
  showToast(isStart ? '已切換：按案發始年（2023 大選前夕為始發高峰）' : '已切換：按司法揭露／定讞年');
}}));

// ---- Insight Epistemic Filter (with smart chapter sync so reader never hits an empty view) ----
document.querySelectorAll('.ep-pill').forEach(btn => btn.addEventListener('click', () => {{
  const f = btn.dataset.epFilter;
  document.querySelectorAll('.ep-pill').forEach(b => b.classList.toggle('active', b === btn));
  document.querySelectorAll('[data-ep-group]').forEach(el => {{
    el.style.display = (f === 'all' || el.dataset.epGroup === f) ? '' : 'none';
  }});
  if ((f === 'infer' || f === 'hyp') && (activeInsView === 'party' || activeInsView === 'lag')) {{
    setInsightView('brief', false);
    showToast('已自動切至含推論／待驗之「情勢簡報與戰略」章節');
  }}
}}));

// ---- v9.1 Tab 3 Structure Focused 3-View Switcher & Relation Chain Explorer ----
function setStructureView(viewKey, scrollTop = false) {{
  const panel = document.getElementById('panel-structure');
  if (!panel) return;
  const isAll = viewKey === 'all';
  panel.classList.toggle('show-all-views', isAll);
  document.querySelectorAll('.str-tab').forEach(b => {{
    const isAct = !isAll && b.dataset.strView === viewKey;
    b.classList.toggle('active', isAct);
    b.setAttribute('aria-selected', isAct ? 'true' : 'false');
  }});
  const allBtn = document.querySelector('.str-tab-all');
  if (allBtn) allBtn.classList.toggle('active', isAll);
  if (!isAll) {{
    document.querySelectorAll('.str-view').forEach(v => v.classList.toggle('active', v.dataset.strPanel === viewKey));
  }}
  if (scrollTop) window.scrollTo({{ top: 0, behavior: 'smooth' }});
}}
document.querySelectorAll('[data-str-view]').forEach(btn => btn.addEventListener('click', () => {{
  setStructureView(btn.dataset.strView, btn.classList.contains('chap-btn'));
}}));

let activeChainGrp = 'all';
function renderChainGrid(grp = 'all') {{
  activeChainGrp = grp;
  const box = document.getElementById('chain-grid');
  if (!box) return;
  document.querySelectorAll('.chain-grp-pill').forEach(b => b.classList.toggle('active', b.dataset.chainGrp === grp));
  const list = grp === 'all' ? CHAINS : CHAINS.filter(c => c.group === grp);
  box.innerHTML = list.map(ch => {{
    const arrow = ch.dir === 'undirected' ? '↔' : '→';
    const yr = ch.years ? `<span class="mono-sm">(${{esc(ch.years)}})</span>` : '';
    return `<button type="button" class="chain-card" data-open-chain-case="${{esc(ch.case_id)}}">` +
      `<div class="chain-top"><span class="dom-tag">${{esc(ch.domain)}}</span><span class="pill-badge ${{ch.tone}} mini-badge">${{esc(ch.badge)}}</span></div>` +
      `<div class="edge-flow"><span>${{esc(ch.src)}}</span><span class="edge-rel">${{esc(ch.rel)}} ${{arrow}}</span><span>${{esc(ch.tgt)}}</span>${{yr}}</div>` +
      `<div class="edge-quote">${{esc(ch.quote)}}</div>` +
      `<div class="chain-case-ttl">${{esc(ch.case_id)}} · ${{esc(ch.case_title)}} ›</div>` +
      `</button>`;
  }}).join('');
  box.querySelectorAll('[data-open-chain-case]').forEach(btn => btn.addEventListener('click', () => openDrawer(btn.dataset.openChainCase)));
}}
document.querySelectorAll('.chain-grp-pill').forEach(b => b.addEventListener('click', () => renderChainGrid(b.dataset.chainGrp)));
renderChainGrid('all');

document.querySelectorAll('[data-jump-str]').forEach(btn => btn.addEventListener('click', () => {{
  switchTab('structure');
  setStructureView(btn.dataset.jumpStr, true);
}}));
document.querySelectorAll('[data-drill-audit]').forEach(btn => btn.addEventListener('click', () => {{
  drillToCases({{ audit: btn.dataset.drillAudit }});
}}));
const auditPanelEl = document.getElementById('v9-audit-panel');
if (auditPanelEl) {{
  auditPanelEl.querySelectorAll('[data-open-case]').forEach(btn => btn.addEventListener('click', e => {{
    e.stopPropagation();
    openDrawer(btn.dataset.openCase);
  }}));
}}

// ---- Multi-Dimensional Case State (v9.1 Unified 5-Domain Taxonomy) ----
const caseState = {{
  era: 'all',
  domain: 'all',
  tier: 'all',
  audit: 'all',
  tactics: [], // supports 1 or 2 simultaneous tactics (e.g. co-occurrence drilldown!)
  year: null,
  startYear: null,
  ids: null,
  idsLabel: '',
  q: '',
  sort: 'date_desc',
  page: 1,
  showAll: false,
}};
const CASE_PAGE_SIZE = 12;

function resetCaseFilters() {{
  caseState.era = 'all';
  caseState.domain = 'all';
  caseState.tier = 'all';
  caseState.audit = 'all';
  caseState.tactics = [];
  caseState.year = null;
  caseState.startYear = null;
  caseState.ids = null;
  caseState.idsLabel = '';
  caseState.q = '';
  caseState.page = 1;
  syncCaseUI();
  renderCaseTable();
}}

function drillToCases(opts = {{}}) {{
  caseState.era = opts.era || 'all';
  caseState.domain = opts.domain || 'all';
  caseState.tier = opts.tier || 'all';
  caseState.audit = opts.audit || 'all';
  caseState.tactics = opts.tactics ? [...opts.tactics] : (opts.tactic ? [opts.tactic] : []);
  caseState.year = opts.year ? Number(opts.year) : null;
  caseState.startYear = opts.startYear ? Number(opts.startYear) : null;
  caseState.ids = Array.isArray(opts.ids) ? [...opts.ids] : null;
  caseState.idsLabel = opts.idsLabel || '';
  caseState.q = opts.q || '';
  if (opts.sort) caseState.sort = opts.sort;
  caseState.page = 1;
  syncCaseUI();
  renderCaseTable();
  switchTab('cases');
  const cnt = getFilteredCases().length;
  showToast(`已下鑽篩選：共 ${{cnt}} 案符合條件`);
}}

function syncCaseUI() {{
  const searchEl = document.getElementById('case-search');
  searchEl.value = caseState.q;
  document.getElementById('case-search-clear').classList.toggle('show', caseState.q.length > 0);
  document.getElementById('case-sort').value = caseState.sort;

  document.querySelectorAll('.era-pill').forEach(b => b.classList.toggle('active', b.dataset.era === caseState.era));
  document.querySelectorAll('.dom-pill').forEach(b => b.classList.toggle('active', b.dataset.domain === caseState.domain));
  document.querySelectorAll('.tier-pill').forEach(b => b.classList.toggle('active', b.dataset.tier === caseState.tier));
  document.querySelectorAll('.audit-pill-btn').forEach(b => b.classList.toggle('active', b.dataset.audit === caseState.audit));
  document.querySelectorAll('.tactic-pill').forEach(b => {{
    const t = b.dataset.tactic;
    b.classList.toggle('active', t === 'all' ? caseState.tactics.length === 0 : caseState.tactics.includes(t));
  }});

  // Update progressive-disclosure advanced filter badge
  const advCnt = (caseState.era !== 'all' ? 1 : 0) + (caseState.audit !== 'all' ? 1 : 0) + caseState.tactics.length;
  const advBadge = document.getElementById('adv-filter-badge');
  if (advBadge) {{
    advBadge.classList.toggle('show', advCnt > 0);
    advBadge.textContent = advCnt > 0 ? `已選 ${{advCnt}} 項` : '';
  }}

  // Active filter chips bar
  const chips = [];
  if (caseState.ids) chips.push({{k:'ids', lbl:`精準群組：${{caseState.idsLabel || '選定集合'}}（${{caseState.ids.length}}案）`}});
  if (caseState.era !== 'all') chips.push({{k:'era', lbl:`時期：${{caseState.era}}`}});
  if (caseState.domain !== 'all') chips.push({{k:'domain', lbl:`領域：${{caseState.domain}}`}});
  if (caseState.tier !== 'all') chips.push({{k:'tier', lbl:`層級：${{caseState.tier.split('_')[1] || caseState.tier}}`}});
  if (caseState.audit !== 'all') {{
    const aMap = {{docket:'含官方字號', official:'含一手司法／官方', edges:'含人際金流鏈'}};
    chips.push({{k:'audit', lbl:`稽核：${{aMap[caseState.audit] || caseState.audit}}`}});
  }}
  caseState.tactics.forEach(t => chips.push({{k:'tactic:' + t, lbl:`手法：${{t}}`}}));
  if (caseState.year) chips.push({{k:'year', lbl:`揭露年份：${{caseState.year}}`}});
  if (caseState.startYear) chips.push({{k:'startYear', lbl:`案發始年：${{caseState.startYear}}`}});
  if (caseState.q.trim()) chips.push({{k:'q', lbl:`關鍵字：「${{caseState.q.trim()}}」`}});

  const bar = document.getElementById('active-chips');
  if (chips.length) {{
    bar.classList.add('show');
    bar.innerHTML = `<span style="color:var(--info);font-weight:700;">已套用條件：</span>` +
      chips.map(ch => `<button type="button" class="a-chip" data-remove-chip="${{esc(ch.k)}}">${{esc(ch.lbl)}} <span>×</span></button>`).join('') +
      `<button type="button" class="reset-btn" id="btn-reset-all">清除全部</button>`;
    bar.querySelectorAll('[data-remove-chip]').forEach(btn => btn.addEventListener('click', () => {{
      const k = btn.dataset.removeChip;
      if (k === 'ids') {{ caseState.ids = null; caseState.idsLabel = ''; }}
      else if (k === 'era') caseState.era = 'all';
      else if (k === 'domain') caseState.domain = 'all';
      else if (k === 'tier') caseState.tier = 'all';
      else if (k === 'audit') caseState.audit = 'all';
      else if (k === 'year') caseState.year = null;
      else if (k === 'startYear') caseState.startYear = null;
      else if (k === 'q') caseState.q = '';
      else if (k.startsWith('tactic:')) caseState.tactics = caseState.tactics.filter(x => x !== k.slice(7));
      caseState.page = 1;
      syncCaseUI();
      renderCaseTable();
    }}));
    document.getElementById('btn-reset-all').addEventListener('click', resetCaseFilters);
  }} else {{
    bar.classList.remove('show');
    bar.innerHTML = '';
  }}
}}

function getFilteredCases() {{
  const q = caseState.q.trim().toLowerCase();
  const idSet = caseState.ids ? new Set(caseState.ids) : null;
  const list = CASES.filter(c => {{
    if (idSet && !idSet.has(c.id)) return false;
    if (caseState.era !== 'all' && c.era !== caseState.era) return false;
    if (caseState.domain !== 'all' && c.domain !== caseState.domain) return false;
    if (caseState.tier !== 'all' && c.tier !== caseState.tier) return false;
    if (caseState.audit === 'docket' && !c.has_docket) return false;
    if (caseState.audit === 'official' && !c.has_official) return false;
    if (caseState.audit === 'edges' && !(c.edges && c.edges.length)) return false;
    if (caseState.year && c.year !== caseState.year) return false;
    if (caseState.startYear && c.start_year !== caseState.startYear) return false;
    for (const t of caseState.tactics) {{
      if (!c.tactics.includes(t)) return false;
    }}
    if (q) {{
      const hay = (c.id + ' ' + c.title + ' ' + (c.domain || '') + ' ' + c.docket + ' ' + c.summary + ' ' + c.outcome + ' ' + c.statutes.join(' ') + ' ' + c.tactics.join(' ')).toLowerCase();
      if (!hay.includes(q)) return false;
    }}
    return true;
  }});

  const s = caseState.sort;
  list.sort((a, b) => {{
    if (s === 'date_asc') return (a.date || '').localeCompare(b.date || '');
    if (s === 'lag_desc') return (b.lag ?? -1) - (a.lag ?? -1) || (b.date || '').localeCompare(a.date || '');
    if (s === 'src_desc') return b.sources.length - a.sources.length || (b.date || '').localeCompare(a.date || '');
    return (b.date || '').localeCompare(a.date || '');
  }});
  return list;
}}

let currentFilteredCases = [];
function renderCaseTable() {{
  currentFilteredCases = getFilteredCases();
  const total = currentFilteredCases.length;
  const pageSize = caseState.showAll ? Math.max(1, total) : CASE_PAGE_SIZE;
  const totalPages = Math.max(1, Math.ceil(total / pageSize));
  if (caseState.page > totalPages) caseState.page = totalPages;
  const slice = currentFilteredCases.slice((caseState.page - 1) * pageSize, caseState.page * pageSize);

  const tbody = document.getElementById('case-tbody');
  tbody.innerHTML = '';
  if (!slice.length) {{
    tbody.innerHTML = '<tr><td colspan="3" style="text-align:center;color:var(--muted);padding:26px;">找不到符合目前多重條件的案件 — <button type="button" class="txt-link" style="color:var(--info);" onclick="resetCaseFilters()">點此重設篩選</button></td></tr>';
  }} else {{
    slice.forEach(c => {{
      const tr = document.createElement('tr');
      tr.className = 'case-row';
      const lagTxt = c.lag !== null ? `<span>跨距 ${{c.lag}} 年</span>` : '';
      const domHtml = c.domain ? `<span class="dom-tag">${{esc(c.domain)}}</span>` : '';
      const dkHtml = c.short_docket ? `<span class="docket-tag" title="已核對司法院案號">⚖ ${{esc(c.short_docket)}}</span>` : '';
      const chHtml = (c.edges && c.edges.length) ? `<span class="chain-tag" title="含已查證人際／金流關係鏈">⛓ ${{c.edges.length}} 鏈</span>` : '';
      const tacsHtml = c.tactics.slice(0, 2).map(t => `<span class="micro-tag">${{esc(t)}}</span>`).join('') +
        (c.tactics.length > 2 ? `<span class="micro-tag">+${{c.tactics.length - 2}}</span>` : '');
      tr.innerHTML =
        `<td><div class="r-title">${{esc(c.title)}}</div>` +
        `<div class="r-meta"><span>${{esc(c.era)}}</span><span>${{esc(c.date)}}</span>${{lagTxt}}</div>` +
        `<div class="r-tacs">${{domHtml}}${{dkHtml}}${{chHtml}}${{tacsHtml}}</div></td>` +
        `<td class="col-st"><span class="pill-badge ${{c.tone}}">${{esc(c.badge)}}</span></td>` +
        `<td class="col-n num">${{c.sources.length}} 筆 ›</td>`;
      tr.addEventListener('click', () => openDrawer(c.id));
      tbody.appendChild(tr);
    }});
  }}
  document.getElementById('pg-info').textContent = caseState.showAll
    ? `全部顯示（共 ${{total}} 案）`
    : `第 ${{caseState.page}} / ${{totalPages}} 頁（共 ${{total}} 案）`;
  document.getElementById('pg-prev').disabled = caseState.showAll || caseState.page <= 1;
  document.getElementById('pg-next').disabled = caseState.showAll || caseState.page >= totalPages;
  document.getElementById('pg-toggle-all').textContent = caseState.showAll ? '恢復分頁' : `展開全部 (${{total}})`;
}}

// Bind Case Controls
document.querySelectorAll('.era-pill').forEach(b => b.addEventListener('click', () => {{
  caseState.era = b.dataset.era; caseState.page = 1; syncCaseUI(); renderCaseTable();
}}));
document.querySelectorAll('.dom-pill').forEach(b => b.addEventListener('click', () => {{
  caseState.domain = b.dataset.domain; caseState.page = 1; syncCaseUI(); renderCaseTable();
}}));
document.querySelectorAll('.tier-pill').forEach(b => b.addEventListener('click', () => {{
  caseState.tier = b.dataset.tier; caseState.page = 1; syncCaseUI(); renderCaseTable();
}}));
document.querySelectorAll('.audit-pill-btn').forEach(b => b.addEventListener('click', () => {{
  caseState.audit = b.dataset.audit; caseState.page = 1; syncCaseUI(); renderCaseTable();
}}));
document.querySelectorAll('.tactic-pill').forEach(b => b.addEventListener('click', () => {{
  const t = b.dataset.tactic;
  if (t === 'all') {{
    caseState.tactics = [];
  }} else if (caseState.tactics.includes(t)) {{
    caseState.tactics = caseState.tactics.filter(x => x !== t);
  }} else {{
    caseState.tactics = [...caseState.tactics, t];
  }}
  caseState.page = 1; syncCaseUI(); renderCaseTable();
}}));
document.getElementById('case-search').addEventListener('input', e => {{
  caseState.q = e.target.value; caseState.page = 1; syncCaseUI(); renderCaseTable();
}});
document.getElementById('case-search-clear').addEventListener('click', () => {{
  caseState.q = ''; caseState.page = 1; syncCaseUI(); renderCaseTable();
  document.getElementById('case-search').focus();
}});
document.getElementById('case-sort').addEventListener('change', e => {{
  caseState.sort = e.target.value; caseState.page = 1; renderCaseTable();
}});
document.getElementById('pg-prev').addEventListener('click', () => {{ if (caseState.page > 1) {{ caseState.page--; renderCaseTable(); }} }});
document.getElementById('pg-next').addEventListener('click', () => {{ caseState.page++; renderCaseTable(); }});
document.getElementById('pg-toggle-all').addEventListener('click', () => {{
  caseState.showAll = !caseState.showAll; caseState.page = 1; renderCaseTable();
}});

// Bind Cross-Filter Drilldown Triggers Across All Tabs
document.querySelectorAll('[data-drill-reset]').forEach(el => el.addEventListener('click', () => drillToCases({{}})));
document.querySelectorAll('[data-drill-group]').forEach(el => {{
  const run = () => {{
    const grp = CHIP_GROUPS[el.dataset.drillGroup];
    if (grp) drillToCases({{ ids: grp.ids, idsLabel: grp.label }});
  }};
  el.addEventListener('click', run);
  if (el.getAttribute('tabindex') === '0') {{
    el.addEventListener('keydown', e => {{ if (e.key === 'Enter' || e.key === ' ') {{ e.preventDefault(); run(); }} }});
  }}
}});
document.querySelectorAll('[data-drill-year]').forEach(el => {{
  const run = () => drillToCases({{year: el.dataset.drillYear}});
  el.addEventListener('click', run);
  el.addEventListener('keydown', e => {{ if (e.key === 'Enter' || e.key === ' ') {{ e.preventDefault(); run(); }} }});
}});
document.querySelectorAll('[data-drill-start-year]').forEach(el => {{
  const run = () => drillToCases({{startYear: el.dataset.drillStartYear}});
  el.addEventListener('click', run);
  el.addEventListener('keydown', e => {{ if (e.key === 'Enter' || e.key === ' ') {{ e.preventDefault(); run(); }} }});
}});
document.querySelectorAll('[data-drill-tactics]').forEach(el => el.addEventListener('click', () => {{
  drillToCases({{tactics: el.dataset.drillTactics.split('|')}});
}}));
document.querySelectorAll('[data-drill-era],[data-drill-tier],[data-drill-tactic],[data-drill-q],[data-drill-sort]').forEach(el => {{
  if (el.dataset.drillYear || el.dataset.drillStartYear || el.dataset.drillTactics || el.dataset.drillReset || el.dataset.drillGroup) return;
  el.addEventListener('click', () => drillToCases({{
    era: el.dataset.drillEra || 'all',
    tier: el.dataset.drillTier || 'all',
    tactic: el.dataset.drillTactic || '',
    q: el.dataset.drillQ || '',
    sort: el.dataset.drillSort || undefined,
  }}));
}});

// ---- Feature #2: Interactive Entity-Case Network Graph Engine ----
const NET_W = 680, NET_H = 450;
const netState = {{
  cluster: 'all',
  hideA3: false,
  zoom: 1,
  lockedId: null,
  nodes: [],
  edges: [],
  adj: new Map(),
  dragging: null,
}};

function roleColor(role) {{
  if (role === 'ccp') return 'var(--risk)';
  if (role === 'broker') return 'var(--warn)';
  if (role === 'civic') return 'var(--info)';
  return 'var(--pos)';
}}
function roleLabel(role) {{
  if (role === 'ccp') return '對岸系統';
  if (role === 'broker') return '政黨／中介／金流';
  if (role === 'civic') return '宮廟／里長／政媒';
  return '國軍體系';
}}
function tierColor(tier) {{
  if (tier === 'A1_判刑定讞') return 'var(--risk)';
  if (tier === 'A2_起訴或審理中') return 'var(--warn)';
  if (tier === 'A3_不起訴或無罪確定') return 'var(--pos)';
  return 'var(--info)';
}}

function computeNetworkLayout(cluster) {{
  const caseById = new Map(GRAPH_DATA.cases.map(c => [c.id, c]));
  const rawEntities = cluster === 'all'
    ? GRAPH_DATA.entities
    : GRAPH_DATA.entities.filter(e => e.clusters.includes(cluster));

  // Filter out A3 acquitted/non-prosecution cases when hideA3 is active, and recompute degrees accurately
  const entities = rawEntities.map(e => {{
    const activeIds = netState.hideA3 ? e.non_a3_ids : e.case_ids;
    const activeEras = Array.from(new Set(activeIds.map(id => (caseById.get(id) || {{}}).era).filter(Boolean)));
    return {{
      ...e,
      active_ids: activeIds,
      active_degree: activeIds.length,
      active_a3: netState.hideA3 ? 0 : e.a3_count,
      active_eras: activeEras.length ? activeEras : e.eras,
    }};
  }}).filter(e => e.active_degree > 0).sort((a, b) => b.active_degree - a.active_degree || b.active_eras.length - a.active_eras.length);

  const entSet = new Set(entities.map(e => e.id));
  const allowedCases = new Set(
    GRAPH_DATA.cases.filter(c => !netState.hideA3 || c.tier !== 'A3_不起訴或無罪確定').map(c => c.id)
  );
  const edges = GRAPH_DATA.edges.filter(ed => entSet.has(ed.source) && allowedCases.has(ed.target));
  const caseSet = new Set(edges.map(ed => ed.target));
  const cases = GRAPH_DATA.cases.filter(c => caseSet.has(c.id));

  // Deterministic pseudo-random generator for reproducible non-jittery layout
  let seed = 4219;
  const rand = () => {{ seed = (seed * 16807) % 2147483647; return (seed - 1) / 2147483646; }};

  // Semantic horizontal anchor bands: CCP left -> Brokers/Civic middle -> Military right
  const roleX = {{ ccp: 105, broker: 265, civic: 395, mil: 565 }};
  const nodes = [];
  const nodeMap = new Map();

  entities.forEach((e, idx) => {{
    const ax = roleX[e.role] || 340;
    const ay = 46 + ((idx + 0.5) / Math.max(1, entities.length)) * (NET_H - 96);
    const r = Math.min(18, Math.max(8.5, 6.5 + Math.sqrt(e.active_degree) * 2.8));
    const n = {{
      id: e.id, kind: 'entity', label: e.label, role: e.role, degree: e.active_degree,
      a3_count: e.active_a3, eras: e.active_eras, drill_q: e.drill_q, case_ids: e.active_ids,
      r, x: ax + (rand() - 0.5) * 45, y: ay + (rand() - 0.5) * 30, vx: 0, vy: 0, ax,
    }};
    nodes.push(n);
    nodeMap.set(n.id, n);
  }});

  cases.forEach(c => {{
    const inc = edges.filter(ed => ed.target === c.id).map(ed => nodeMap.get(ed.source)).filter(Boolean);
    const mx = inc.length ? inc.reduce((s, x) => s + x.x, 0) / inc.length : NET_W / 2;
    const my = inc.length ? inc.reduce((s, x) => s + x.y, 0) / inc.length : NET_H / 2;
    const ang = rand() * Math.PI * 2;
    const dist = 38 + rand() * 34;
    const n = {{
      id: c.id, kind: 'case', label: c.label, title: c.title, era: c.era, year: c.year,
      tier: c.tier, badge: c.badge, tone: c.tone,
      r: 5, x: Math.max(24, Math.min(NET_W - 24, mx + Math.cos(ang) * dist)),
      y: Math.max(24, Math.min(NET_H - 28, my + Math.sin(ang) * dist)), vx: 0, vy: 0, ax: null,
    }};
    nodes.push(n);
    nodeMap.set(n.id, n);
  }});

  // Fast deterministic force relaxation (160 steps with entity label-zone clearance)
  for (let step = 0; step < 160; step++) {{
    const alpha = 0.36 * (1 - step / 170);
    // Repulsion & collision avoidance
    for (let i = 0; i < nodes.length; i++) {{
      const a = nodes[i];
      for (let j = i + 1; j < nodes.length; j++) {{
        const b = nodes[j];
        let dx = b.x - a.x, dy = b.y - a.y;
        let d2 = dx * dx + dy * dy + 0.01;
        let d = Math.sqrt(d2);
        const bothEnt = a.kind === 'entity' && b.kind === 'entity';
        const rep = bothEnt ? 5200 : (a.kind !== b.kind ? 1250 : 460);
        const f = (rep / d2) * alpha;
        const ux = dx / d, uy = dy / d;
        a.vx -= ux * f; a.vy -= uy * f;
        b.vx += ux * f; b.vy += uy * f;
        const minD = a.r + b.r + (bothEnt ? 52 : (a.kind !== b.kind ? 24 : 14));
        if (d < minD) {{
          const push = (minD - d) * 0.45;
          a.vx -= ux * push; a.vy -= uy * push;
          b.vx += ux * push; b.vy += uy * push;
        }}
        // Push nodes gently out of an entity's bottom label capsule zone
        if (a.kind === 'entity' && b.kind === 'case') {{
          const ldx = b.x - a.x, ldy = b.y - (a.y + a.r + 12);
          if (Math.abs(ldx) < 42 && Math.abs(ldy) < 13) {{
            b.vy += (ldy >= 0 ? 1 : -1) * 1.4;
            b.vx += (ldx >= 0 ? 1 : -1) * 0.8;
          }}
        }} else if (b.kind === 'entity' && a.kind === 'case') {{
          const ldx = a.x - b.x, ldy = a.y - (b.y + b.r + 12);
          if (Math.abs(ldx) < 42 && Math.abs(ldy) < 13) {{
            a.vy += (ldy >= 0 ? 1 : -1) * 1.4;
            a.vx += (ldx >= 0 ? 1 : -1) * 0.8;
          }}
        }}
      }}
    }}
    // Spring attraction along edges
    edges.forEach(ed => {{
      const a = nodeMap.get(ed.source), b = nodeMap.get(ed.target);
      if (!a || !b) return;
      const dx = b.x - a.x, dy = b.y - a.y;
      const d = Math.sqrt(dx * dx + dy * dy) || 1;
      const targetLen = 64 + a.r * 1.4;
      const f = (d - targetLen) * 0.05 * alpha;
      const ux = dx / d, uy = dy / d;
      a.vx += ux * f * 0.30; a.vy += uy * f * 0.30;
      b.vx -= ux * f; b.vy -= uy * f;
    }});
    // Gentle semantic band & center gravity with generous label margin
    nodes.forEach(n => {{
      if (n.ax !== null) n.vx += (n.ax - n.x) * 0.032 * alpha;
      n.vy += (NET_H / 2 - n.y) * 0.015 * alpha;
      const padX = n.kind === 'entity' ? 54 : 18;
      const padTop = n.r + 18;
      const padBot = n.kind === 'entity' ? n.r + 28 : 18;
      n.x = Math.max(padX, Math.min(NET_W - padX, n.x + n.vx));
      n.y = Math.max(padTop, Math.min(NET_H - padBot, n.y + n.vy));
      n.vx *= 0.62; n.vy *= 0.62;
    }});
  }}

  const adj = new Map();
  nodes.forEach(n => adj.set(n.id, new Set([n.id])));
  edges.forEach(ed => {{
    if (adj.has(ed.source) && adj.has(ed.target)) {{
      adj.get(ed.source).add(ed.target);
      adj.get(ed.target).add(ed.source);
    }}
  }});

  netState.nodes = nodes;
  netState.edges = edges;
  netState.adj = adj;
  netState.lockedId = null;
  renderNetworkSVG();
  renderBrokerList(entities);
  updateNetInspector(null);
}}

function renderNetworkSVG() {{
  const svg = document.getElementById('net-svg');
  if (!svg) return;
  const cx = NET_W / 2, cy = NET_H / 2;
  const vw = NET_W / netState.zoom, vh = NET_H / netState.zoom;
  svg.setAttribute('viewBox', `${{(cx - vw / 2).toFixed(1)}} ${{(cy - vh / 2).toFixed(1)}} ${{vw.toFixed(1)}} ${{vh.toFixed(1)}}`);

  const nodeMap = new Map(netState.nodes.map(n => [n.id, n]));
  const edgesHtml = netState.edges.map((ed, i) => {{
    const a = nodeMap.get(ed.source), b = nodeMap.get(ed.target);
    if (!a || !b) return '';
    return `<line class="net-edge" data-edge="${{i}}" data-src="${{esc(ed.source)}}" data-tgt="${{esc(ed.target)}}" x1="${{a.x.toFixed(1)}}" y1="${{a.y.toFixed(1)}}" x2="${{b.x.toFixed(1)}}" y2="${{b.y.toFixed(1)}}"/>`;
  }}).join('');

  // Render case nodes first, entity hubs above them, and entity label pills in a dedicated top layer
  const caseNodes = netState.nodes.filter(n => n.kind === 'case');
  const entNodes = netState.nodes.filter(n => n.kind === 'entity');
  const nodesHtml = [...caseNodes, ...entNodes].map(n => {{
    if (n.kind === 'entity') {{
      return `<g class="net-node" data-nid="${{esc(n.id)}}" transform="translate(${{n.x.toFixed(1)}},${{n.y.toFixed(1)}})">` +
        `<circle r="${{n.r.toFixed(1)}}" fill="${{roleColor(n.role)}}" fill-opacity="0.92" stroke="var(--surface)" stroke-width="1.5"/></g>`;
    }}
    return `<g class="net-node" data-nid="${{esc(n.id)}}" transform="translate(${{n.x.toFixed(1)}},${{n.y.toFixed(1)}})">` +
      `<circle r="${{n.r}}" fill="${{tierColor(n.tier)}}" fill-opacity="0.84" stroke="var(--surface)" stroke-width="1.1"/>` +
      `<text class="net-case-lbl" y="-8" text-anchor="middle">${{esc(n.year)}} ${{esc(n.label)}}</text></g>`;
  }}).join('');

  // Deterministic 2D label-capsule collision resolver so entity pills never overlap
  const lblItems = entNodes.map(n => {{
    const pw = Math.max(44, n.label.length * 10.2 + 10);
    return {{ n, pw, ph: 15.5, x: n.x, y: n.y + n.r + 12 }};
  }});
  for (let pass = 0; pass < 40; pass++) {{
    let moved = false;
    for (let i = 0; i < lblItems.length; i++) {{
      for (let j = i + 1; j < lblItems.length; j++) {{
        const a = lblItems[i], b = lblItems[j];
        const ox = (a.pw + b.pw) / 2 + 4 - Math.abs(b.x - a.x);
        const oy = (a.ph + b.ph) / 2 + 2 - Math.abs(b.y - a.y);
        if (ox > 0 && oy > 0) {{
          moved = true;
          if (oy <= ox) {{
            const dy = (b.y >= a.y ? 1 : -1) * (oy / 2 + 0.6);
            a.y -= dy; b.y += dy;
          }} else {{
            const dx = (b.x >= a.x ? 1 : -1) * (ox / 2 + 0.6);
            a.x -= dx; b.x += dx;
          }}
        }}
      }}
    }}
    lblItems.forEach(it => {{
      it.x = Math.max(it.pw / 2 + 4, Math.min(NET_W - it.pw / 2 - 4, it.x));
      it.y = Math.max(12, Math.min(NET_H - 8, it.y));
    }});
    if (!moved) break;
  }}

  const labelsHtml = lblItems.map(it => {{
    return `<g class="net-lbl-pill" data-lid="${{esc(it.n.id)}}" transform="translate(${{it.x.toFixed(1)}},${{it.y.toFixed(1)}})">` +
      `<rect class="net-lbl-bg" x="${{(-it.pw / 2).toFixed(1)}}" y="-9.5" width="${{it.pw.toFixed(1)}}" height="14" rx="3.5"/>` +
      `<text class="net-lbl" y="1" text-anchor="middle">${{esc(it.n.label)}}</text></g>`;
  }}).join('');

  svg.innerHTML = `<g id="net-edges-g">${{edgesHtml}}</g><g id="net-nodes-g">${{nodesHtml}}</g><g id="net-labels-g">${{labelsHtml}}</g>`;

  // Attach hover, click & drag handlers
  svg.querySelectorAll('.net-node').forEach(g => {{
    const nid = g.dataset.nid;
    const node = nodeMap.get(nid);
    if (!node) return;
    g.addEventListener('mouseenter', () => {{
      if (!netState.lockedId) applyNetSpotlight(nid);
    }});
    g.addEventListener('mouseleave', () => {{
      if (!netState.lockedId) applyNetSpotlight(null);
    }});
    g.addEventListener('pointerdown', e => {{
      e.stopPropagation();
      const pt = svgPoint(svg, e);
      netState.dragging = {{ node, g, startX: pt.x, startY: pt.y, moved: false }};
      svg.classList.add('dragging');
      try {{ g.setPointerCapture(e.pointerId); }} catch (_) {{}}
    }});
    g.addEventListener('pointermove', e => {{
      if (!netState.dragging || netState.dragging.node.id !== nid) return;
      const pt = svgPoint(svg, e);
      if (Math.hypot(pt.x - netState.dragging.startX, pt.y - netState.dragging.startY) > 3) {{
        netState.dragging.moved = true;
      }}
      node.x = Math.max(24, Math.min(NET_W - 24, pt.x));
      node.y = Math.max(24, Math.min(NET_H - 28, pt.y));
      g.setAttribute('transform', `translate(${{node.x.toFixed(1)}},${{node.y.toFixed(1)}})`);
      const lp = svg.querySelector(`.net-lbl-pill[data-lid="${{nid}}"]`);
      if (lp) lp.setAttribute('transform', `translate(${{node.x.toFixed(1)}},${{(node.y + node.r + 12).toFixed(1)}})`);
      svg.querySelectorAll(`.net-edge[data-src="${{nid}}"]`).forEach(l => {{ l.setAttribute('x1', node.x.toFixed(1)); l.setAttribute('y1', node.y.toFixed(1)); }});
      svg.querySelectorAll(`.net-edge[data-tgt="${{nid}}"]`).forEach(l => {{ l.setAttribute('x2', node.x.toFixed(1)); l.setAttribute('y2', node.y.toFixed(1)); }});
    }});
    g.addEventListener('pointerup', e => {{
      const wasMoved = netState.dragging && netState.dragging.moved;
      netState.dragging = null;
      svg.classList.remove('dragging');
      if (wasMoved) return;
      if (node.kind === 'case') {{
        openDrawer(node.id);
      }} else {{
        netState.lockedId = (netState.lockedId === nid) ? null : nid;
        applyNetSpotlight(netState.lockedId);
        updateNetInspector(netState.lockedId ? node : null);
      }}
    }});
  }});
}}

function svgPoint(svg, evt) {{
  const rect = svg.getBoundingClientRect();
  const vb = svg.viewBox.baseVal;
  return {{
    x: vb.x + ((evt.clientX - rect.left) / rect.width) * vb.width,
    y: vb.y + ((evt.clientY - rect.top) / rect.height) * vb.height,
  }};
}}

function applyNetSpotlight(focusId) {{
  const svg = document.getElementById('net-svg');
  if (!svg) return;
  const nbrs = focusId ? (netState.adj.get(focusId) || new Set()) : null;
  svg.querySelectorAll('.net-node').forEach(g => {{
    const id = g.dataset.nid;
    g.classList.toggle('hi', Boolean(nbrs && nbrs.has(id)));
    g.classList.toggle('dim', Boolean(nbrs && !nbrs.has(id)));
  }});
  svg.querySelectorAll('.net-lbl-pill').forEach(lp => {{
    const id = lp.dataset.lid;
    lp.classList.toggle('dim', Boolean(nbrs && !nbrs.has(id)));
  }});
  svg.querySelectorAll('.net-edge').forEach(l => {{
    const hit = focusId && (l.dataset.src === focusId || l.dataset.tgt === focusId);
    l.classList.toggle('hi', Boolean(hit));
    l.classList.toggle('dim', Boolean(focusId && !hit));
  }});
  document.querySelectorAll('.broker-row').forEach(r => r.classList.toggle('active', r.dataset.bid === focusId));
}}

function updateNetInspector(node) {{
  const box = document.getElementById('net-inspector');
  if (!box) return;
  if (!node) {{
    box.innerHTML = '<span class="mono-sm">提示：移入任一節點可聚光關聯網絡；點擊「大圓實體」鎖定並精準下鑽，點擊「小圓案件」直接開啟詳情抽屜。</span>';
    return;
  }}
  const a3Note = node.a3_count > 0 ? `（含 ${{node.a3_count}} 無罪）` : '';
  const suffix = netState.hideA3 ? '（不含無罪）' : '';
  box.innerHTML = `<div><strong>${{esc(node.label)}}</strong> <span class="pill-badge tone-info mini-badge">${{esc(roleLabel(node.role))}}</span> ` +
    `<span class="mono-sm">連結 ${{node.degree}} 案${{a3Note}} · 橫跨 ${{esc(node.eras.join('／'))}}</span></div>` +
    `<div style="display:flex;gap:6px;"><button type="button" class="tri-btn primary" id="net-insp-drill">篩選這 ${{node.degree}} 案 ›</button>` +
    `<button type="button" class="tri-btn" id="net-insp-clear">解除鎖定</button></div>`;
  document.getElementById('net-insp-drill').addEventListener('click', () => drillToCases({{ ids: node.case_ids, idsLabel: node.label + suffix }}));
  document.getElementById('net-insp-clear').addEventListener('click', () => {{
    netState.lockedId = null; applyNetSpotlight(null); updateNetInspector(null);
  }});
}}

function renderBrokerList(entities) {{
  const box = document.getElementById('broker-list');
  const sub = document.getElementById('broker-sub');
  if (sub) sub.textContent = netState.hideA3 ? '僅計定讞／審理／官方處分（已隱藏 A3）' : '全案（含無罪對照標註）';
  if (!box) return;
  const top = entities.slice(0, 10);
  const entMap = new Map(top.map(e => [e.id, e]));
  const maxD = Math.max(1, ...top.map(e => e.active_degree));
  box.innerHTML = top.map(e => {{
    const pct = Math.max(10, Math.round((e.active_degree / maxD) * 100));
    const a3Tag = e.active_a3 > 0 ? `<span style="color:var(--pos);">含${{e.active_a3}}無罪</span> · ` : '';
    return `<button type="button" class="broker-row" data-bid="${{esc(e.id)}}">` +
      `<div class="broker-top"><span class="broker-name"><i class="net-dot" style="background:${{roleColor(e.role)}};"></i>${{esc(e.label)}}</span>` +
      `<span class="broker-meta">${{e.active_degree}} 案 · ${{a3Tag}}${{esc(e.active_eras.map(x => x.slice(0,1)).join('/'))}}</span></div>` +
      `<div class="broker-bar-track"><div class="broker-bar-fill" style="width:${{pct}}%;background:${{roleColor(e.role)}};"></div></div>` +
      `</button>`;
  }}).join('');
  box.querySelectorAll('.broker-row').forEach(btn => {{
    const ent = entMap.get(btn.dataset.bid);
    btn.addEventListener('mouseenter', () => {{ if (!netState.lockedId) applyNetSpotlight(btn.dataset.bid); }});
    btn.addEventListener('mouseleave', () => {{ if (!netState.lockedId) applyNetSpotlight(null); }});
    btn.addEventListener('click', () => {{
      if (ent) drillToCases({{ ids: ent.active_ids, idsLabel: ent.label + (netState.hideA3 ? '（不含無罪）' : '') }});
    }});
  }});
}}

document.querySelectorAll('.net-cluster-pill').forEach(btn => btn.addEventListener('click', () => {{
  netState.cluster = btn.dataset.netCluster;
  netState.zoom = 1;
  document.querySelectorAll('.net-cluster-pill').forEach(b => b.classList.toggle('active', b === btn));
  computeNetworkLayout(netState.cluster);
}}));
document.getElementById('net-hide-a3').addEventListener('click', e => {{
  netState.hideA3 = !netState.hideA3;
  e.currentTarget.classList.toggle('active', netState.hideA3);
  e.currentTarget.setAttribute('aria-pressed', netState.hideA3 ? 'true' : 'false');
  computeNetworkLayout(netState.cluster);
  showToast(netState.hideA3 ? '已從網絡圖譜與中介排行隱藏 A3 無罪案' : '已恢復顯示全部案件（含 A3 無罪對照）');
}});
document.getElementById('net-zin').addEventListener('click', () => {{
  netState.zoom = Math.min(2.2, +(netState.zoom + 0.25).toFixed(2));
  renderNetworkSVG();
  if (netState.lockedId) applyNetSpotlight(netState.lockedId);
}});
document.getElementById('net-zout').addEventListener('click', () => {{
  netState.zoom = Math.max(0.75, +(netState.zoom - 0.25).toFixed(2));
  renderNetworkSVG();
  if (netState.lockedId) applyNetSpotlight(netState.lockedId);
}});
document.getElementById('net-reset').addEventListener('click', () => {{
  netState.zoom = 1;
  computeNetworkLayout(netState.cluster);
}});

// ---- Feature #3: Signals & Pending Triage Workbench (localStorage + CSV Promote) ----
const TRIAGE_KEY = 'tw_osint_triage_v1';
let triageMap = {{}};
try {{ triageMap = JSON.parse(localStorage.getItem(TRIAGE_KEY) || '{{}}') || {{}}; }} catch (e) {{ triageMap = {{}}; }}
function saveTriage() {{
  try {{ localStorage.setItem(TRIAGE_KEY, JSON.stringify(triageMap)); }} catch (e) {{}}
}}
function getTriage(id) {{
  return triageMap[id] || {{ status: '', edits: {{}} }};
}}

function csvCell(v) {{
  const s = String(v ?? '');
  return /[",\\r\\n]/.test(s) ? '"' + s.replace(/"/g, '""') + '"' : s;
}}
function csvRow(arr) {{
  return arr.map(csvCell).join(',');
}}

function buildPromoteDraft(s, seqOffset = 0) {{
  const t = getTriage(s.id);
  const ed = t.edits || {{}};
  const yr = (ed.year || s.sug_year || BUILT_DATE.slice(0, 4)).toString();
  const baseSeq = (MAX_SEQ_BY_YEAR[yr] || 0) + 1 + seqOffset;
  const cid = ed.case_id || `CASE-${{yr}}-${{String(baseSeq).padStart(3, '0')}}`;
  const era = ed.era || s.sug_era || '2024-2026_賴時期';
  const startYear = ed.start_year || yr;
  const discDate = ed.date || s.date || BUILT_DATE;
  const docket = ed.docket ?? s.sug_docket ?? '';
  const statutes = ed.statutes ?? s.sug_statutes ?? '';
  const tactics = ed.tactics ?? s.sug_tactics ?? '';
  const tier = ed.tier || s.evidence_tier || 'A2_起訴或審理中';
  const outcome = ed.outcome ?? s.sug_outcome ?? '';
  const title = ed.title || s.title;
  const summary = ed.summary || s.summary;
  const srcId = `SRC-${{String(NEXT_SRC_NUM + seqOffset).padStart(5, '0')}}`;
  const caseArr = [cid, title, era, startYear, discDate, docket, statutes, tactics, tier, outcome, summary, 'verified'];
  const srcArr = [srcId, cid, 'NEWS_PRIMARY', s.category, s.raw_title || title, discDate, s.source_url, s.url_hash || '', tier, BUILT_DATE];
  return {{ cid, srcId, title, era, startYear, discDate, docket, statutes, tactics, tier, outcome, summary, caseCsv: csvRow(caseArr), srcCsv: csvRow(srcArr) }};
}}

function updateTriageCounters() {{
  const pendings = SIGNALS.filter(s => s.kind === 'pending');
  let prom = 0, dism = 0;
  pendings.forEach(s => {{
    const st = getTriage(s.id).status;
    if (st === 'promote') prom++;
    else if (st === 'dismiss') dism++;
  }});
  const todo = pendings.length - prom - dism;
  document.getElementById('tri-cnt-promote').textContent = prom;
  document.getElementById('tri-cnt-dismiss').textContent = dism;
  document.getElementById('tri-cnt-todo').textContent = todo;
  document.getElementById('pill-todo-n').textContent = todo;
  document.getElementById('pill-prom-n').textContent = prom;
  document.getElementById('tri-copy-batch').disabled = prom === 0;
  document.getElementById('tri-dl-cases').disabled = prom === 0;
  document.getElementById('tri-dl-sources').disabled = prom === 0;
}}

function downloadCsvFile(filename, header, rows) {{
  const content = '\\uFEFF' + [header, ...rows].join('\\n') + '\\n';
  const blob = new Blob([content], {{ type: 'text/csv;charset=utf-8;' }});
  const a = document.createElement('a');
  a.href = URL.createObjectURL(blob);
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  setTimeout(() => {{ URL.revokeObjectURL(a.href); a.remove(); }}, 200);
}}

const CASE_CSV_HEADER = 'case_id,case_title,era_period,incident_start_year,disclosure_date,docket_no,legal_statutes,tactic_tags,evidence_tier,judicial_outcome,summary_neutral,review_status';
const SRC_CSV_HEADER = 'source_id,case_id,source_type,publisher,title,published_date,url,url_hash,evidence_tier,retrieved_at';

function getPromotedDrafts() {{
  const promoted = SIGNALS.filter(s => s.kind === 'pending' && getTriage(s.id).status === 'promote');
  const yearCounter = {{}};
  return promoted.map((s, idx) => {{
    const ed = getTriage(s.id).edits || {{}};
    const yr = (ed.year || s.sug_year || BUILT_DATE.slice(0, 4)).toString();
    const off = yearCounter[yr] || 0;
    yearCounter[yr] = off + 1;
    const d = buildPromoteDraft(s, off);
    // keep sequential source id across batch
    const srcParts = d.srcCsv.split(',');
    srcParts[0] = `SRC-${{String(NEXT_SRC_NUM + idx).padStart(5, '0')}}`;
    d.srcCsv = srcParts.join(',');
    return d;
  }});
}}

document.getElementById('tri-copy-batch').addEventListener('click', async () => {{
  const drafts = getPromotedDrafts();
  if (!drafts.length) return;
  try {{
    await navigator.clipboard.writeText(drafts.map(d => d.caseCsv).join('\\n'));
    showToast(`已複製 ${{drafts.length}} 筆案件 CSV 列（可直接貼入 cases_all_v4.csv）`);
  }} catch (e) {{
    showToast('剪貼簿受限，請改用「下載 cases_promote.csv」');
  }}
}});
document.getElementById('tri-dl-cases').addEventListener('click', () => {{
  const drafts = getPromotedDrafts();
  if (!drafts.length) return;
  downloadCsvFile(`cases_promote_${{BUILT_DATE}}.csv`, CASE_CSV_HEADER, drafts.map(d => d.caseCsv));
  showToast(`已下載 ${{drafts.length}} 筆 cases_promote CSV`);
}});
document.getElementById('tri-dl-sources').addEventListener('click', () => {{
  const drafts = getPromotedDrafts();
  if (!drafts.length) return;
  downloadCsvFile(`sources_promote_${{BUILT_DATE}}.csv`, SRC_CSV_HEADER, drafts.map(d => d.srcCsv));
  showToast(`已下載 ${{drafts.length}} 筆 sources_promote CSV`);
}});
document.getElementById('tri-reset-marks').addEventListener('click', () => {{
  triageMap = {{}};
  saveTriage();
  updateTriageCounters();
  renderSignals();
  showToast('已清除本機所有審核標記');
}});

const sigState = {{ mode: 'verified', era: 'all', topic: 'all', tri: 'pending', q: '', page: 1, openCsvId: null }};
const SIG_PAGE_SIZE = 6;

function setSigMode(mode) {{
  sigState.mode = mode === 'pending' ? 'pending' : 'verified';
  sigState.page = 1;
  const panel = document.getElementById('panel-signals');
  if (panel) panel.setAttribute('data-sig-mode', sigState.mode);
  document.querySelectorAll('.sig-mode-btn').forEach(b => {{
    const isAct = b.dataset.sigModeSet === sigState.mode;
    b.classList.toggle('active', isAct);
    b.setAttribute('aria-selected', isAct ? 'true' : 'false');
  }});
  renderSignals();
}}

function getFilteredSignals() {{
  const q = sigState.q.trim().toLowerCase();
  return SIGNALS.filter(s => {{
    if (sigState.mode === 'verified') {{
      if (s.kind !== 'verified') return false;
      if (sigState.era !== 'all' && s.era !== sigState.era) return false;
      if (sigState.topic !== 'all' && s.topic !== sigState.topic) return false;
    }} else {{
      if (s.kind !== 'pending') return false;
      const st = getTriage(s.id).status;
      const f = sigState.tri;
      if (f === 'new_only' && s.dup_case_id) return false;
      if (f === 'dup_only' && !s.dup_case_id) return false;
      if (f === 'todo' && st) return false;
      if (f === 'promoted_mark' && st !== 'promote') return false;
      if (f === 'auto_passed' && s.review_status !== 'auto_passed') return false;
    }}
    if (q) {{
      const hay = (s.id + ' ' + s.category + ' ' + (s.topic || '') + ' ' + s.title + ' ' + (s.raw_title || '') + ' ' + s.summary + ' ' + s.counter + ' ' + (s.dup_case_id || '')).toLowerCase();
      if (!hay.includes(q)) return false;
    }}
    return true;
  }});
}}

function renderSignals() {{
  updateTriageCounters();
  const list = getFilteredSignals();
  const total = list.length;
  const totalPages = Math.max(1, Math.ceil(total / SIG_PAGE_SIZE));
  if (sigState.page > totalPages) sigState.page = totalPages;
  const slice = list.slice((sigState.page - 1) * SIG_PAGE_SIZE, sigState.page * SIG_PAGE_SIZE);
  const box = document.getElementById('sig-list');
  if (!slice.length) {{
    box.innerHTML = '<div class="card" style="text-align:center;color:var(--muted);padding:26px;">找不到符合條件的訊號紀錄</div>';
  }} else {{
    box.innerHTML = slice.map(s => {{
      if (s.kind === 'verified') {{
        const links = [];
        if (s.source_url) links.push(`<a href="${{esc(s.source_url)}}" target="_blank" rel="noopener">原始報導 ↗</a>`);
        if (s.counter_url) links.push(`<a href="${{esc(s.counter_url)}}" target="_blank" rel="noopener">澄清／後續 ↗</a>`);
        const xref = s.promoted_case_id ? `<button type="button" class="xref-btn" data-open-case="${{esc(s.promoted_case_id)}}">↗ 關聯主幹 ${{esc(s.promoted_case_id)}}</button>` : '';
        return `<article class="sig-card" id="sig-${{esc(s.id)}}">
          <div class="sig-top">
            <span class="mono-sm">${{esc(s.id)}} · ${{esc(s.category)}} · ${{esc(s.date)}}</span>
            <div class="sig-badges"><span class="pill-badge ${{s.tone}}">${{esc(s.badge)}}</span></div>
          </div>
          <h3>${{esc(s.title)}}</h3>
          <div class="sig-grid">
            <div><div class="mini-lbl">報導／起訴</div><p>${{esc(s.summary)}}</p></div>
            <div><div class="mini-lbl">澄清／法院結果</div><p>${{esc(s.counter)}}</p></div>
          </div>
          <div class="sig-foot"><div class="sig-links">${{links.join('')}}</div>${{xref}}</div>
        </article>`;
      }}
      const tri = getTriage(s.id);
      const clsExtra = tri.status === 'promote' ? ' is-promote' : (tri.status === 'dismiss' ? ' is-dismiss' : '');
      const revBadge = s.review_status === 'auto_passed'
        ? '<span class="pill-badge tone-pos mini-badge">✓ 引文通過</span>'
        : '<span class="pill-badge tone-info mini-badge">◇ 待核對</span>';
      const dupHtml = s.dup_case_id
        ? `<div class="dup-alert"><span>⚠ 疑似與正式庫 <code>${{esc(s.dup_case_id)}}</code> 重複（${{esc(s.dup_case_title.slice(0,22))}}… · 命中：${{esc((s.dup_terms||[]).join('／'))}}）</span>` +
          `<button type="button" class="dup-btn" data-open-case="${{esc(s.dup_case_id)}}">開啟比對 ›</button></div>`
        : '';
      const rawLine = s.raw_title ? `<div class="mono-sm" style="margin-bottom:6px;">原標：${{esc(s.raw_title)}}</div>` : '';
      const linkHtml = s.source_url ? `<a href="${{esc(s.source_url)}}" target="_blank" rel="noopener">檢視原文 ↗</a>` : '';
      const isOpen = sigState.openCsvId === s.id;
      let csvHtml = '';
      if (isOpen) {{
        const d = buildPromoteDraft(s, 0);
        csvHtml = `<div class="csv-drawer" data-csv-for="${{esc(s.id)}}">
          <div class="csv-grid">
            <div class="csv-field"><label>case_id</label><input data-f="case_id" value="${{esc(d.cid)}}"></div>
            <div class="csv-field"><label>era_period</label>
              <select data-f="era">
                <option value="2024-2026_賴時期" ${{d.era==='2024-2026_賴時期'?'selected':''}}>2024-2026_賴時期</option>
                <option value="2016-2024_蔡時期" ${{d.era==='2016-2024_蔡時期'?'selected':''}}>2016-2024_蔡時期</option>
                <option value="2008-2016_馬時期" ${{d.era==='2008-2016_馬時期'?'selected':''}}>2008-2016_馬時期</option>
                <option value="2000-2008_陳時期" ${{d.era==='2000-2008_陳時期'?'selected':''}}>2000-2008_陳時期</option>
                <option value="跨時期" ${{d.era==='跨時期'?'selected':''}}>跨時期</option>
              </select>
            </div>
            <div class="csv-field"><label>evidence_tier</label>
              <select data-f="tier">
                <option value="A1_判刑定讞" ${{d.tier==='A1_判刑定讞'?'selected':''}}>A1_判刑定讞</option>
                <option value="A2_起訴或審理中" ${{d.tier==='A2_起訴或審理中'?'selected':''}}>A2_起訴或審理中</option>
                <option value="A3_不起訴或無罪確定" ${{d.tier==='A3_不起訴或無罪確定'?'selected':''}}>A3_不起訴或無罪確定</option>
                <option value="B_官方調查報告" ${{d.tier==='B_官方調查報告'?'selected':''}}>B_官方調查報告</option>
              </select>
            </div>
            <div class="csv-field"><label>legal_statutes（分號隔開）</label><input data-f="statutes" value="${{esc(d.statutes)}}"></div>
            <div class="csv-field"><label>tactic_tags（分號隔開）</label><input data-f="tactics" value="${{esc(d.tactics)}}"></div>
            <div class="csv-field"><label>judicial_outcome</label><input data-f="outcome" value="${{esc(d.outcome)}}"></div>
          </div>
          <div class="mini-lbl">cases_all_v4.csv 升格列預覽</div>
          <div class="csv-pre" data-preview="case">${{esc(d.caseCsv)}}</div>
          <div class="mini-lbl">sources_all_v4.csv 來源列預覽</div>
          <div class="csv-pre" data-preview="src">${{esc(d.srcCsv)}}</div>
          <div class="csv-btns">
            <button type="button" class="tri-btn primary" data-copy-one="case" data-sid="${{esc(s.id)}}">複製案件 CSV 列</button>
            <button type="button" class="tri-btn" data-copy-one="src" data-sid="${{esc(s.id)}}">複製來源 CSV 列</button>
          </div>
        </div>`;
      }}
      return `<article class="sig-card is-pending${{clsExtra}}">
        <div class="sig-top">
          <span class="mono-sm">AI 回填待審 · ${{esc(s.category)}} · ${{esc(s.date)}}</span>
          <div class="sig-badges"><span class="pill-badge ${{s.tone}} mini-badge">${{esc(s.badge)}}</span>${{revBadge}}</div>
        </div>
        ${{dupHtml}}
        <h3>${{esc(s.title)}}</h3>
        ${{rawLine}}
        <p style="font-size:13px;color:var(--ink);margin-bottom:9px;line-height:1.58;">${{esc(s.summary)}}</p>
        <div class="sig-foot"><div class="sig-links">${{linkHtml}}</div><span class="mono-sm">${{esc(s.id)}}</span></div>
        <div class="card-triage">
          <button type="button" class="ct-btn ${{tri.status==='promote'?'on-promote':''}}" data-tri-act="promote" data-sid="${{esc(s.id)}}">${{tri.status==='promote'?'★ 已標記擬升格':'☆ 標記擬升格'}}</button>
          <button type="button" class="ct-btn ${{tri.status==='dismiss'?'on-dismiss':''}}" data-tri-act="dismiss" data-sid="${{esc(s.id)}}">${{tri.status==='dismiss'?'✕ 已略過（點此復原）':'✕ 暫略過'}}</button>
          <button type="button" class="ct-btn" data-toggle-csv="${{esc(s.id)}}">${{isOpen ? '收合 CSV 範本 ▲' : '預覽／複製 CSV 升格列 ▾'}}</button>
        </div>
        ${{csvHtml}}
      </article>`;
    }}).join('');

    box.querySelectorAll('[data-open-case]').forEach(btn => btn.addEventListener('click', () => openDrawer(btn.dataset.openCase)));
    box.querySelectorAll('[data-tri-act]').forEach(btn => btn.addEventListener('click', () => {{
      const sid = btn.dataset.sid, act = btn.dataset.triAct;
      const cur = getTriage(sid);
      const nextStatus = cur.status === act ? '' : act;
      triageMap[sid] = {{ ...cur, status: nextStatus }};
      saveTriage();
      renderSignals();
      showToast(nextStatus === 'promote' ? '已標記為「擬升格」' : (nextStatus === 'dismiss' ? '已標記為「略過」' : '已恢復未處理'));
    }}));
    box.querySelectorAll('[data-toggle-csv]').forEach(btn => btn.addEventListener('click', () => {{
      const sid = btn.dataset.toggleCsv;
      sigState.openCsvId = (sigState.openCsvId === sid) ? null : sid;
      renderSignals();
    }}));
    box.querySelectorAll('.csv-drawer').forEach(panel => {{
      const sid = panel.dataset.csvFor;
      const sigObj = SIGNALS.find(x => x.id === sid);
      if (!sigObj) return;
      panel.querySelectorAll('[data-f]').forEach(inp => inp.addEventListener('input', () => {{
        const cur = getTriage(sid);
        const edits = {{ ...(cur.edits || {{}}), [inp.dataset.f]: inp.value }};
        triageMap[sid] = {{ ...cur, edits }};
        saveTriage();
        const d = buildPromoteDraft(sigObj, 0);
        panel.querySelector('[data-preview="case"]').textContent = d.caseCsv;
        panel.querySelector('[data-preview="src"]').textContent = d.srcCsv;
      }}));
    }});
    box.querySelectorAll('[data-copy-one]').forEach(btn => btn.addEventListener('click', async () => {{
      const sigObj = SIGNALS.find(x => x.id === btn.dataset.sid);
      if (!sigObj) return;
      const d = buildPromoteDraft(sigObj, 0);
      const txt = btn.dataset.copyOne === 'case' ? d.caseCsv : d.srcCsv;
      try {{
        await navigator.clipboard.writeText(txt);
        showToast(btn.dataset.copyOne === 'case' ? '已複製 cases_all_v4.csv 升格列' : '已複製 sources_all_v4.csv 來源列');
      }} catch (e) {{
        showToast('瀏覽器限制剪貼簿存取');
      }}
    }}));
  }}
  document.getElementById('sig-pg-info').textContent = `第 ${{sigState.page}} / ${{totalPages}} 頁（共 ${{total}} 則）`;
  document.getElementById('sig-prev').disabled = sigState.page <= 1;
  document.getElementById('sig-next').disabled = sigState.page >= totalPages;
}}

document.querySelectorAll('.sig-mode-btn').forEach(btn => btn.addEventListener('click', () => {{
  setSigMode(btn.dataset.sigModeSet);
}}));
document.querySelectorAll('.sig-era-pill').forEach(btn => btn.addEventListener('click', () => {{
  sigState.era = btn.dataset.sigEra; sigState.page = 1;
  document.querySelectorAll('.sig-era-pill').forEach(b => b.classList.toggle('active', b === btn));
  renderSignals();
}}));
document.querySelectorAll('.sig-topic-pill').forEach(btn => btn.addEventListener('click', () => {{
  sigState.topic = btn.dataset.sigTopic; sigState.page = 1;
  document.querySelectorAll('.sig-topic-pill').forEach(b => b.classList.toggle('active', b === btn));
  renderSignals();
}}));
document.querySelectorAll('.sig-tri-pill').forEach(btn => btn.addEventListener('click', () => {{
  sigState.tri = btn.dataset.sigTri; sigState.page = 1;
  document.querySelectorAll('.sig-tri-pill').forEach(b => b.classList.toggle('active', b === btn));
  renderSignals();
}}));
document.getElementById('sig-search').addEventListener('input', e => {{
  sigState.q = e.target.value; sigState.page = 1;
  document.getElementById('sig-search-clear').classList.toggle('show', sigState.q.length > 0);
  renderSignals();
}});
document.getElementById('sig-search-clear').addEventListener('click', () => {{
  sigState.q = ''; sigState.page = 1;
  document.getElementById('sig-search').value = '';
  document.getElementById('sig-search-clear').classList.remove('show');
  renderSignals();
}});
document.getElementById('sig-prev').addEventListener('click', () => {{ if (sigState.page > 1) {{ sigState.page--; renderSignals(); window.scrollTo({{top:0,behavior:'smooth'}}); }} }});
document.getElementById('sig-next').addEventListener('click', () => {{ sigState.page++; renderSignals(); window.scrollTo({{top:0,behavior:'smooth'}}); }});

// Open specific verified signal from Precursor Lag Model or Entity Chain
document.querySelectorAll('[data-open-sig]').forEach(btn => btn.addEventListener('click', () => {{
  const sid = btn.dataset.openSig;
  sigState.era = 'all'; sigState.topic = 'all'; sigState.q = sid; sigState.page = 1;
  document.getElementById('sig-search').value = sid;
  document.getElementById('sig-search-clear').classList.add('show');
  document.querySelectorAll('.sig-era-pill').forEach(b => b.classList.toggle('active', b.dataset.sigEra === 'all'));
  document.querySelectorAll('.sig-topic-pill').forEach(b => b.classList.toggle('active', b.dataset.sigTopic === 'all'));
  setSigMode('verified');
  switchTab('signals');
  showToast(`已定位查證訊號 ${{sid}}`);
}}));

// ---- Human-Centered Case Detail Drawer ----
const drawer = document.getElementById('drawer'), backdrop = document.getElementById('backdrop');
let currentDrawerCaseId = null;

function getDrawerNavList() {{
  return currentFilteredCases.length && currentFilteredCases.some(x => x.id === currentDrawerCaseId)
    ? currentFilteredCases
    : CASES;
}}

function openDrawer(id) {{
  const c = CASES.find(x => x.id === id);
  if (!c) return;
  currentDrawerCaseId = id;
  const navList = getDrawerNavList();
  const idx = navList.findIndex(x => x.id === id);
  document.getElementById('d-prev').disabled = idx <= 0;
  document.getElementById('d-next').disabled = idx < 0 || idx >= navList.length - 1;

  const b = document.getElementById('d-badge');
  b.className = 'pill-badge ' + c.tone;
  b.textContent = c.badge;
  const depthEl = document.getElementById('d-depth');
  if (depthEl) {{
    depthEl.textContent = c.has_docket ? `⚖ ${{c.depth_lbl}}` : `● ${{c.depth_lbl}}`;
  }}
  document.getElementById('d-title').textContent = c.title;
  document.getElementById('d-meta').innerHTML =
    `<span>${{esc(c.id)}}</span><span>${{esc(c.era)}}</span><span>揭露 ${{esc(c.date)}}</span>`;

  const lagWrap = document.getElementById('d-lag-wrap');
  if (c.start_year && c.year) {{
    lagWrap.style.display = '';
    document.getElementById('d-lag-bar').innerHTML =
      `<span>${{c.start_year}} 發案</span><span class="lag-line"></span><strong>跨距 ${{c.lag}} 年</strong><span class="lag-line"></span><span>${{c.year}} 揭露</span>`;
  }} else {{
    lagWrap.style.display = 'none';
  }}

  document.getElementById('d-outcome').textContent = c.outcome || '—';
  document.getElementById('d-summary').textContent = c.summary || '—';
  document.getElementById('d-docket').textContent = c.docket ? `案號：${{c.docket}}` : '案號：公開報導／FJUD 未公開或尚無官方字號';

  document.getElementById('d-statutes').innerHTML = c.statutes.map(s =>
    `<button type="button" class="chip-btn" data-chip-q="${{esc(s)}}">${{esc(s)}} ↗</button>`
  ).join('');

  const edgeSec = document.getElementById('d-edges-sec');
  if (edgeSec) {{
    if (c.edges && c.edges.length) {{
      edgeSec.style.display = '';
      document.getElementById('d-edges').innerHTML = c.edges.map(ed => {{
        const arrow = ed.dir === 'undirected' ? '↔' : '→';
        const yr = ed.years ? `<span class="mono-sm">(${{esc(ed.years)}})</span>` : '';
        return `<div class="edge-card">` +
          `<div class="edge-flow"><span>${{esc(ed.src)}}</span><span class="edge-rel">${{esc(ed.rel)}} ${{arrow}}</span><span>${{esc(ed.tgt)}}</span>${{yr}}</div>` +
          `<div class="edge-quote">${{esc(ed.quote)}}</div></div>`;
      }}).join('');
    }} else {{
      edgeSec.style.display = 'none';
    }}
  }}

  document.getElementById('d-tactics').innerHTML = c.tactics.map(t =>
    `<button type="button" class="chip-btn" data-chip-tactic="${{esc(t)}}">${{esc(t)}} ↗</button>`
  ).join('');
  const OFFICIAL_ST = new Set(['JUDICIAL_DOC', 'COURT_PRESS', 'JUDICIAL_OFFICIAL', 'GOV_REPORT', 'GOV_OFFICIAL']);
  document.getElementById('d-sources').innerHTML = c.sources.map(s => {{
    const isOff = OFFICIAL_ST.has(s.stype);
    const typeTag = s.stype === 'JUDICIAL_DOC'
      ? '<span class="src-badge is-court">⚖ 司法院裁判書</span>'
      : (isOff ? '<span class="src-badge is-court">🏛 官方新聞稿／公報</span>' : '');
    const auditTag = s.audit === 'LIVE_200'
      ? '<span class="src-badge is-live">✓ 全文存活 200</span>'
      : (s.audit === 'BOT_BLOCKED' ? '<span class="src-badge is-bot">◐ 擋爬・人工查核</span>' : '');
    return `<div class="src-box"><a href="${{esc(s.url)}}" target="_blank" rel="noopener">${{esc(s.title)}} ↗</a>` +
      `<div class="src-meta-row"><span class="mono-sm">${{esc(s.pub)}} · ${{esc(s.date)}}</span>${{typeTag}}${{auditTag}}</div></div>`;
  }}).join('') || '<div class="mono-sm">尚無附加連結</div>';

  // Compute Top 3 Related Cases by shared tactics + era
  const scored = CASES.filter(x => x.id !== c.id).map(x => {{
    const sharedT = x.tactics.filter(t => c.tactics.includes(t)).length;
    const sharedS = x.statutes.filter(s => c.statutes.includes(s)).length;
    const sameEra = x.era === c.era ? 1 : 0;
    return {{ c: x, score: sharedT * 3 + sharedS * 2 + sameEra }};
  }}).filter(o => o.score >= 3).sort((a, b) => b.score - a.score).slice(0, 3);

  const relSec = document.getElementById('d-related-sec');
  if (scored.length) {{
    relSec.style.display = '';
    document.getElementById('d-related').innerHTML = scored.map(o =>
      `<button type="button" class="rel-btn" data-open-case="${{esc(o.c.id)}}">` +
      `<span><strong>${{esc(o.c.title)}}</strong><br><span class="mono-sm">${{esc(o.c.era)}} · ${{esc(o.c.date)}} · ${{esc(o.c.tactics.slice(0,2).join('／'))}}</span></span>` +
      `<span class="pill-badge ${{o.c.tone}} mini-badge">${{esc(o.c.badge)}}</span></button>`
    ).join('');
    relSec.querySelectorAll('[data-open-case]').forEach(btn => btn.addEventListener('click', () => openDrawer(btn.dataset.openCase)));
  }} else {{
    relSec.style.display = 'none';
  }}

  drawer.querySelectorAll('[data-chip-q]').forEach(btn => btn.addEventListener('click', () => {{
    closeDrawer(); drillToCases({{q: btn.dataset.chipQ}});
  }}));
  drawer.querySelectorAll('[data-chip-tactic]').forEach(btn => btn.addEventListener('click', () => {{
    closeDrawer(); drillToCases({{tactic: btn.dataset.chipTactic}});
  }}));

  drawer.classList.add('open');
  backdrop.classList.add('open');
  document.body.style.overflow = 'hidden';
  drawer.scrollTop = 0;
  history.replaceState(null, '', `#tab=${{activeTab}}&case=${{encodeURIComponent(id)}}`);
}}

function closeDrawer() {{
  drawer.classList.remove('open');
  backdrop.classList.remove('open');
  document.body.style.overflow = '';
  currentDrawerCaseId = null;
  history.replaceState(null, '', `#tab=${{activeTab}}`);
}}

document.querySelectorAll('[data-open-case]').forEach(btn => btn.addEventListener('click', () => openDrawer(btn.dataset.openCase)));
document.getElementById('d-close').addEventListener('click', closeDrawer);
backdrop.addEventListener('click', closeDrawer);
document.getElementById('d-prev').addEventListener('click', () => {{
  const nav = getDrawerNavList();
  const idx = nav.findIndex(x => x.id === currentDrawerCaseId);
  if (idx > 0) openDrawer(nav[idx - 1].id);
}});
document.getElementById('d-next').addEventListener('click', () => {{
  const nav = getDrawerNavList();
  const idx = nav.findIndex(x => x.id === currentDrawerCaseId);
  if (idx >= 0 && idx < nav.length - 1) openDrawer(nav[idx + 1].id);
}});
document.getElementById('d-copy').addEventListener('click', async () => {{
  const c = CASES.find(x => x.id === currentDrawerCaseId);
  if (!c) return;
  const cite = `[${{c.id}}] ${{c.title}}（${{c.era}}，揭露：${{c.date}}，狀態：${{c.outcome}}${{c.docket ? '，案號：' + c.docket : ''}}）`;
  try {{
    await navigator.clipboard.writeText(cite);
    showToast('已複製案件引用文字');
  }} catch (e) {{
    showToast('瀏覽器限制剪貼簿存取');
  }}
}});

// Global Keyboard Shortcuts (/, Esc, Left/Right in drawer)
document.addEventListener('keydown', e => {{
  const tag = (e.target && e.target.tagName) || '';
  if (e.key === 'Escape' && drawer.classList.contains('open')) {{
    closeDrawer();
    return;
  }}
  if (drawer.classList.contains('open')) {{
    if (e.key === 'ArrowLeft') {{ document.getElementById('d-prev').click(); return; }}
    if (e.key === 'ArrowRight') {{ document.getElementById('d-next').click(); return; }}
  }}
  if (e.key === '/' && tag !== 'INPUT' && tag !== 'TEXTAREA' && tag !== 'SELECT') {{
    e.preventDefault();
    if (activeTab === 'signals') {{
      document.getElementById('sig-search').focus();
    }} else {{
      switchTab('cases');
      document.getElementById('case-search').focus();
    }}
  }}
}});

// Initial Render & URL Hash Restore
bindTooltips();
syncCaseUI();
renderCaseTable();
renderSignals();
computeNetworkLayout('all');

(function restoreFromHash() {{
  const h = location.hash.replace(/^#/, '');
  if (!h) return;
  const params = new URLSearchParams(h);
  const tab = params.get('tab');
  const cid = params.get('case');
  if (tab) switchTab(tab, false);
  if (cid) openDrawer(cid);
}})();
</script>
</body>
</html>'''

    OUT_MAIN.write_text(doc, encoding="utf-8")
    OUT_INDEX.write_text(doc, encoding="utf-8")
    print(f"[DONE] 已自動重建 {OUT_MAIN} 與 {OUT_INDEX}（v9.2 雙軌推理一體化｜{total_cases} 案 / {total_sources} 來源 / {docket_cnt} 字號 / {total_seed_edges} 關係鏈 / {total_signals} 訊號 / {total_pending} 待審 / fp #{dataset_fingerprint[:8]}）")


if __name__ == "__main__":
    main()
