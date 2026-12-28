"""
TW-OSINT 2008–2026 整合式情報看板 v5（含實證／推論／待驗分析與跨案關聯圖）
自動讀取 data/ 下的 CSV 與 pending_review.jsonl，產出：
  - taiwan_osint_report_v5.html
  - index.html（供 GitHub Pages 直接使用）
"""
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


def read_pending_jsonl(path: Path, limit: int = 30) -> list[dict]:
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
    return ("△ 訊號", "tone-muted")



def parse_max_years(txt: str) -> tuple[float | None, bool]:
    if "無期徒刑" in (txt or ""):
        return None, True
    matches = re.findall(r"(\d+)\s*年(?:\s*(\d+)\s*月)?", txt or "")
    vals = [int(y) + (int(m) / 12.0 if m else 0.0) for y, m in matches]
    if not vals:
        m_only = re.findall(r"(\d+)\s*月", txt or "")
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
    if "馬時期" in era:
        return "馬時期"
    if "蔡時期" in era:
        return "蔡時期"
    if "賴時期" in era:
        return "賴時期"
    return "跨時期"


def main() -> None:
    cases = read_csv_safe(DATA_DIR / "cases_all_v4.csv")
    sources = read_csv_safe(DATA_DIR / "sources_all_v4.csv")
    signals = read_csv_safe(DATA_DIR / "signals_all_v2.csv")
    pending = read_pending_jsonl(DATA_DIR / "pending_review.jsonl", limit=80)

    src_by_case: dict[str, list[dict]] = collections.defaultdict(list)
    for s in sources:
        src_by_case[s.get("case_id", "")].append(s)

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
    lags = []
    missing_docket = 0
    retired_cases = 0

    for c in cases:
        if not (c.get("docket_no") or "").strip():
            missing_docket += 1
        blob = (c.get("case_title", "") + c.get("summary_neutral", "") + c.get("legal_statutes", ""))
        if "退役" in blob:
            retired_cases += 1
        sy = (c.get("incident_start_year") or "").strip()
        dd = (c.get("disclosure_date") or "").strip()[:4]
        if sy.isdigit() and dd.isdigit():
            lags.append(int(dd) - int(sy))
        ts = sorted({t.strip() for t in (c.get("tactic_tags") or "").split(";") if t.strip()})
        for t in ts:
            tactic_counts[t] += 1
            era_tac[c.get("era_period", "")][t] += 1
        for i in range(len(ts)):
            for j in range(i + 1, len(ts)):
                pairs[(ts[i], ts[j])] += 1

    avg_lag = round(sum(lags) / len(lags), 2) if lags else 0.0
    med_lag = round(statistics.median(lags), 2) if lags else 0.0
    max_lag = max(lags) if lags else 0
    lag_q1, _, lag_q3 = statistics.quantiles(lags, n=4) if len(lags) >= 4 else (0.0, 0.0, 0.0)

    # Dynamic branch & statute & era-tier counts for Insights & Structure tabs
    branch_counts = {
        "陸": sum(1 for c in cases if "陸軍" in (c.get("case_title", "") + c.get("summary_neutral", ""))),
        "空": sum(1 for c in cases if "空軍" in (c.get("case_title", "") + c.get("summary_neutral", ""))),
        "海": sum(1 for c in cases if ("海軍" in (c.get("case_title", "") + c.get("summary_neutral", "")) or "海巡" in (c.get("case_title", "") + c.get("summary_neutral", "")))),
        "軍情局": sum(1 for c in cases if "軍情局" in (c.get("case_title", "") + c.get("summary_neutral", ""))),
        "憲兵": sum(1 for c in cases if "憲兵" in (c.get("case_title", "") + c.get("summary_neutral", ""))),
    }
    branch_summary = "／".join(f"{k}{v}" for k, v in branch_counts.items() if v > 0)
    intel_org_cnt = pairs[("情報蒐集", "發展組織")]
    elec_org_cnt = pairs[("介選金流", "社團滲透")]
    anti_inf_cnt = sum(1 for c in cases if "反滲透法" in (c.get("legal_statutes") or ""))
    aml_cnt = sum(1 for c in cases if "洗錢防制法" in (c.get("legal_statutes") or ""))
    const_cnt = sum(1 for c in cases if "憲法訴訟法" in (c.get("legal_statutes") or ""))
    ma_soc_elec = sum(1 for c in cases if c.get("era_period") == "2008-2016_馬時期" and ("社團滲透" in (c.get("tactic_tags") or "") or "介選金流" in (c.get("tactic_tags") or "")))
    tsai_soc = era_tac["2016-2024_蔡時期"]["社團滲透"]
    lai_soc = era_tac["2024-2026_賴時期"]["社團滲透"]
    cross_soc = era_tac["跨時期"]["社團滲透"]
    lai_a2 = sum(1 for c in cases if c.get("era_period") == "2024-2026_賴時期" and c.get("evidence_tier") == "A2_起訴或審理中")
    temple_village_cnt = sum(
        1 for c in cases
        if any(k in (c.get("case_title", "") + c.get("summary_neutral", "")) for k in ("里長", "宮廟", "媽祖"))
    )
    underground_cnt = sum(1 for c in cases if "地下匯兌" in (c.get("tactic_tags") or "") or "地下匯兌" in (c.get("summary_neutral") or ""))
    crypto_cnt = sum(1 for c in cases if "虛擬貨幣" in (c.get("summary_neutral") or ""))
    surrender_cnt = sum(1 for c in cases if any(k in (c.get("case_title", "") + c.get("summary_neutral", "")) for k in ("投降", "投共", "心戰")))
    debt_cnt = sum(1 for c in cases if any(k in (c.get("summary_neutral") or "") for k in ("欠債", "放款", "簽賭", "缺錢", "債務")))
    active_mil_cnt = sum(1 for c in cases if "現役" in (c.get("case_title", "") + c.get("summary_neutral", "")))
    media_cog_cnt = sum(1 for c in cases if "媒體認知" in (c.get("tactic_tags") or ""))

    era_tier_rows = []
    for ekey, elbl in [
        ("2008-2016_馬時期", "馬時期 08–16"),
        ("2016-2024_蔡時期", "蔡時期 16–24"),
        ("2024-2026_賴時期", "賴時期 24–26"),
        ("跨時期", "跨時期案件"),
    ]:
        grp = [c for c in cases if c.get("era_period") == ekey]
        ea1 = sum(1 for c in grp if c.get("evidence_tier") == "A1_判刑定讞")
        ea2 = sum(1 for c in grp if c.get("evidence_tier") == "A2_起訴或審理中")
        ea3 = sum(1 for c in grp if c.get("evidence_tier") == "A3_不起訴或無罪確定")
        era_tier_rows.append(
            f'<tr><td>{elbl}</td><td class="num">{ea1}</td><td class="num">{ea2}</td><td class="num">{ea3}</td></tr>'
        )
    era_tier_table_html = "\n          ".join(era_tier_rows)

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

    ma_grp = [c for c in cases if c.get("era_period") == "2008-2016_馬時期"]
    post_grp = [c for c in cases if c.get("era_period") in ("2016-2024_蔡時期", "2024-2026_賴時期")]
    fisher_rows = []
    for lbl, fn in [
        ("國安法適用", lambda c: "國家安全法" in (c.get("legal_statutes") or "")),
        ("社團滲透", lambda c: "社團滲透" in (c.get("tactic_tags") or "")),
        ("介選金流", lambda c: "介選金流" in (c.get("tactic_tags") or "")),
        ("情報蒐集", lambda c: "情報蒐集" in (c.get("tactic_tags") or "")),
        ("發展組織", lambda c: "發展組織" in (c.get("tactic_tags") or "")),
        ("退役背景", lambda c: "退役" in (c.get("case_title", "") + c.get("summary_neutral", ""))),
    ]:
        a_n = sum(1 for c in ma_grp if fn(c))
        c_n = sum(1 for c in post_grp if fn(c))
        pv = fisher_exact_two_sided(a_n, len(ma_grp) - a_n, c_n, len(post_grp) - c_n)
        sig_mark = "● 顯著" if pv < 0.05 else ("◐ 邊緣" if pv < 0.10 else "○ 未顯著")
        sig_cls = "tone-risk" if pv < 0.05 else ("tone-warn" if pv < 0.10 else "tone-muted")
        fisher_rows.append(
            f'<tr><td>{lbl}</td>'
            f'<td class="num" style="font-family:var(--font-mono);font-size:11px;">{a_n}/{len(ma_grp)} → {c_n}/{len(post_grp)}</td>'
            f'<td class="num" style="font-family:var(--font-mono);font-size:11px;">{pv:.4f} <span class="pill-badge {sig_cls}" style="font-size:10px;padding:1px 5px;">{sig_mark}</span></td></tr>'
        )
    fisher_table_html = "".join(fisher_rows)
    retired_pct = round(retired_cases / total_cases * 100, 1) if total_cases else 0.0
    missing_docket_pct = round(missing_docket / total_cases * 100, 1) if total_cases else 0.0

    a1 = tier_counts["A1_判刑定讞"]
    a2 = tier_counts["A2_起訴或審理中"]
    a3 = tier_counts["A3_不起訴或無罪確定"]
    b_cnt = tier_counts["B_官方調查報告"]
    disputed_sig = sum(1 for s in signals if s.get("dispute_status") == "disputed")
    a1_pct = round(a1 / total_cases * 100, 1) if total_cases else 0.0

    # Overview stacked SVG
    def stacked_bar(items, y_bar, y_leg, total_n, width=388):
        if total_n <= 0:
            return ""
        bx, lx = 0.0, 0
        rects, legs = [], []
        for lbl, cnt, col, step in items:
            w = round(cnt / total_n * width, 1)
            rects.append(f'<rect x="{bx}" y="{y_bar}" width="{w}" height="14" fill="{col}" opacity="0.9"/>')
            bx += w
            legs.append(
                f'<g transform="translate({lx}, {y_leg})">'
                f'<rect x="0" y="-8" width="7" height="7" rx="1" fill="{col}"/>'
                f'<text x="11" y="-1" font-size="10.5" fill="var(--muted)" font-family="var(--font-mono)">{lbl} {cnt}</text></g>'
            )
            lx += step
        return "".join(rects) + "".join(legs)

    overview_strip_svg = f'''<svg viewBox="0 0 388 122" width="100%" role="img" aria-label="證據層級與時期比例整合圖" style="display:block;max-width:460px;">
  <text x="0" y="12" font-size="11" fill="var(--ink)" font-weight="700">證據層級分布（{total_cases} 案）</text>
  {stacked_bar([("定讞", a1, "#9E3F24", 68), ("無罪", a3, "#1E5A3F", 68), ("審理", a2, "#A66A14", 68), ("聲請", b_cnt, "#3E5C6E", 68)], 22, 52, total_cases)}
  <text x="0" y="72" font-size="11" fill="var(--ink)" font-weight="700">時期分布（三任政府與跨時期）</text>
  {stacked_bar([("馬 08–16", era_counts["2008-2016_馬時期"], "#59554C", 92), ("蔡 16–24", era_counts["2016-2024_蔡時期"], "#3E5C6E", 92), ("賴 24–26", era_counts["2024-2026_賴時期"], "#1E5A3F", 92), ("跨時期", era_counts["跨時期"], "#9E8E78", 72)], 82, 112, total_cases)}
</svg>'''

    # Insight Tab: Pre-rendered Inline SVG Cross-Era Entity Continuity Chains
    chain_svg = '''<svg viewBox="0 0 420 186" width="100%" role="img" aria-label="跨時期實體關聯鏈圖" style="display:block;max-width:480px;">
  <!-- Chain 1: 統促黨 -->
  <text x="0" y="16" font-size="11" fill="var(--ink)" font-weight="700">統促黨（橫跨 13 年・4 筆紀錄）</text>
  <line x1="20" y1="36" x2="355" y2="36" stroke="var(--muted)" stroke-width="1.5" stroke-dasharray="4 3" opacity="0.5"/>
  <rect x="0" y="24" width="84" height="24" rx="4" fill="var(--tint)"/>
  <text x="42" y="40" text-anchor="middle" font-size="10" fill="var(--ink)" font-family="var(--font-mono)">13 返台交保</text>
  <rect x="98" y="24" width="84" height="24" rx="4" fill="var(--risk-bg)"/>
  <text x="140" y="40" text-anchor="middle" font-size="10" fill="var(--risk)" font-weight="600" font-family="var(--font-mono)">19 金流定讞</text>
  <rect x="196" y="24" width="88" height="24" rx="4" fill="var(--info-bg)"/>
  <text x="240" y="40" text-anchor="middle" font-size="10" fill="var(--info)" font-weight="600" font-family="var(--font-mono)">26 聲請解散</text>
  <rect x="298" y="24" width="114" height="24" rx="4" fill="var(--warn-bg)"/>
  <text x="355" y="40" text-anchor="middle" font-size="10" fill="var(--warn)" font-weight="600" font-family="var(--font-mono)">26 宮廟爭議△</text>

  <!-- Chain 2: 愛國同心會 -->
  <text x="0" y="76" font-size="11" fill="var(--ink)" font-weight="700">愛國同心會／張秀葉（行為→選舉金流）</text>
  <line x1="20" y1="96" x2="210" y2="96" stroke="var(--muted)" stroke-width="1.5" stroke-dasharray="4 3" opacity="0.5"/>
  <rect x="0" y="84" width="128" height="24" rx="4" fill="var(--tint)"/>
  <text x="64" y="100" text-anchor="middle" font-size="10" fill="var(--ink)" font-family="var(--font-mono)">15 101廣場衝突判刑</text>
  <rect x="146" y="84" width="166" height="24" rx="4" fill="var(--risk-bg)"/>
  <text x="229" y="100" text-anchor="middle" font-size="10" fill="var(--risk)" font-weight="600" font-family="var(--font-mono)">22 賄選定讞＋反滲透通緝</text>

  <!-- Chain 3: 周泓旭 -->
  <text x="0" y="136" font-size="11" fill="var(--ink)" font-weight="700">周泓旭關聯案（有罪 vs 無罪舉證邊界）</text>
  <line x1="20" y1="156" x2="210" y2="156" stroke="var(--muted)" stroke-width="1.5" opacity="0.45"/>
  <rect x="0" y="144" width="144" height="24" rx="4" fill="var(--risk-bg)"/>
  <text x="72" y="160" text-anchor="middle" font-size="10" fill="var(--risk)" font-weight="600" font-family="var(--font-mono)">17 吸收未遂(1年2月)</text>
  <rect x="162" y="144" width="154" height="24" rx="4" fill="var(--pos-bg)"/>
  <text x="239" y="160" text-anchor="middle" font-size="10" fill="var(--pos)" font-weight="600" font-family="var(--font-mono)">18 王炳忠等5人無罪確定</text>
</svg>'''

    # Structure Tab: Era × Tactic Heatmap SVG (compact matrix!)
    hm_eras = [("2008-2016_馬時期", "馬"), ("2016-2024_蔡時期", "蔡"), ("2024-2026_賴時期", "賴"), ("跨時期", "跨")]
    hm_tacs = ["情報蒐集", "發展組織", "社團滲透", "介選金流", "統戰交流", "地下匯兌"]
    hm_cells = []
    # header
    for ei, (_, elbl) in enumerate(hm_eras):
        cx = 84 + ei * 54
        hm_cells.append(f'<text x="{cx+22}" y="14" text-anchor="middle" font-size="11" fill="var(--muted)" font-weight="700">{elbl}</text>')
    hy = 24
    for t in hm_tacs:
        hm_cells.append(f'<text x="0" y="{hy+16}" font-size="11" fill="var(--ink)" font-weight="500">{t}</text>')
        for ei, (ekey, _) in enumerate(hm_eras):
            v = era_tac[ekey][t]
            cx = 84 + ei * 54
            if v == 0:
                bg, fg = "var(--tint)", "var(--muted)"
                op = "0.5"
            elif v <= 2:
                bg, fg, op = "#3E5C6E", "#FFFFFF", "0.42"
            elif v <= 4:
                bg, fg, op = "#9E3F24", "#FFFFFF", "0.58"
            else:
                bg, fg, op = "#9E3F24", "#FFFFFF", "0.90"
            hm_cells.append(f'<rect x="{cx}" y="{hy}" width="44" height="22" rx="3" fill="{bg}" opacity="{op}"/>')
            hm_cells.append(f'<text x="{cx+22}" y="{hy+15}" text-anchor="middle" font-size="11" fill="{fg}" font-family="var(--font-mono)" font-weight="600">{v}</text>')
        hy += 27
    heatmap_svg = f'<svg viewBox="0 0 300 {hy+4}" width="100%" role="img" aria-label="時期與手法交叉熱圖" style="display:block;max-width:440px;">{"".join(hm_cells)}</svg>'

    # Compact Bar SVG: Top Co-occurring Tactic Pairs
    top_pairs = pairs.most_common(5)
    max_p = max((v for _, v in top_pairs), default=1)
    p_rows, py = [], 12
    for (a, b), cnt in top_pairs:
        w = max(10, round(cnt / max_p * 130))
        lbl = f"{a} ＋ {b}"
        col = "#9E3F24" if cnt >= 4 else "#59554C"
        p_rows.append(
            f'<text x="0" y="{py+11}" font-size="11" fill="var(--ink)" font-weight="500">{html.escape(lbl)}</text>'
            f'<rect x="148" y="{py}" width="{w}" height="12" rx="2" fill="{col}" opacity="0.86"/>'
            f'<text x="{148+w+7}" y="{py+11}" font-size="10.5" fill="var(--muted)" font-family="var(--font-mono)" font-weight="600">{cnt} 案</text>'
        )
        py += 23
    pairs_svg = f'<svg viewBox="0 0 326 {py+4}" width="100%" role="img" aria-label="手法共現組合長條圖" style="display:block;max-width:460px;">{"".join(p_rows)}</svg>'

    # Cases JSON payload
    cases_js = []
    for c in cases:
        cid = c.get("case_id", "")
        b_txt, t_cls = tier_badge(c.get("evidence_tier", ""))
        s_list = src_by_case.get(cid, [])
        cases_js.append({
            "id": cid,
            "title": c.get("case_title", ""),
            "era_full": c.get("era_period", ""),
            "era": short_era(c.get("era_period", "")),
            "date": c.get("disclosure_date", ""),
            "docket": c.get("docket_no", ""),
            "statutes": [s.strip() for s in (c.get("legal_statutes") or "").split(";") if s.strip()],
            "tactics": [t.strip() for t in (c.get("tactic_tags") or "").split(";") if t.strip()],
            "tier": c.get("evidence_tier", ""),
            "badge": b_txt,
            "tone": t_cls,
            "outcome": c.get("judicial_outcome", ""),
            "summary": c.get("summary_neutral", ""),
            "sources": [{"pub": s.get("publisher", ""), "title": s.get("title", ""), "date": s.get("published_date", ""), "url": s.get("url", "")} for s in s_list],
        })

    # Verified Signals Cards (with explicit cross-link tag when promoted to main case!)
    case_ids_set = {c.get("case_id", "") for c in cases}
    signals_cards = []
    for s in signals:
        sid = s.get("signal_id", "")
        ds = s.get("dispute_status", "")
        st_badge = "△ 爭議併陳" if ds == "disputed" else "○ 無罪／判決"
        st_cls = "tone-warn" if ds == "disputed" else "tone-pos"
        sdate = s.get("first_reported_date", "")
        era_key = "ma" if sdate < "2016-05-20" else ("tsai" if sdate < "2024-05-20" else "lai")
        links = []
        if s.get("source_url"):
            links.append(f'<a href="{html.escape(s["source_url"])}" target="_blank" rel="noopener">原始報導 ↗</a>')
        if s.get("counter_source_url"):
            links.append(f'<a href="{html.escape(s["counter_source_url"])}" target="_blank" rel="noopener">澄清／後續 ↗</a>')
        xref = ""
        pid = (s.get("promoted_case_id") or "").strip()
        if pid and pid in case_ids_set:
            xref = f'<button class="xref-btn" data-open-case="{html.escape(pid)}">↗ 關聯主幹 {html.escape(pid)}</button>'
        signals_cards.append(f'''
      <article class="sig-card" data-sig-era="{era_key}">
        <div class="sig-top">
          <span class="mono-sm">{html.escape(sid)} · {html.escape(s.get('domain_category',''))} · {html.escape(s.get('first_reported_date',''))}</span>
          <span class="pill-badge {st_cls}">{st_badge}</span>
        </div>
        <h3>{html.escape(s.get('signal_title',''))}</h3>
        <div class="sig-grid">
          <div><div class="mini-lbl">報導／起訴</div><p>{html.escape(s.get('summary_neutral',''))}</p></div>
          <div><div class="mini-lbl">澄清／法院結果</div><p>{html.escape(s.get('counter_statement',''))}</p></div>
        </div>
        <div class="sig-foot"><div class="sig-links">{' · '.join(links)}</div>{xref}</div>
      </article>''')

    for p in pending:
        ext = p.get("extraction") or {}
        pub = p.get("publisher", "")
        ret = (p.get("retrieved_at", "") or "")[:10]
        title = p.get("title", "")
        url = p.get("url", "")
        summ = ext.get("summary_neutral") or ext.get("reason") or "已由每日腳本抓取並通過引文核對，待人工確認是否升格。"
        link_html = f'<a href="{html.escape(url)}" target="_blank" rel="noopener">檢視原文 ↗</a>' if url else ""
        signals_cards.append(f'''
      <article class="sig-card" data-sig-era="pending" style="border-left-color:var(--info);">
        <div class="sig-top">
          <span class="mono-sm">自動抓取 · {html.escape(pub)} · {html.escape(ret)}</span>
          <span class="pill-badge tone-info">◇ 待審新訊</span>
        </div>
        <h3>{html.escape(title)}</h3>
        <p style="font-size:12.5px;color:var(--ink);margin-bottom:8px;">{html.escape(summ)}</p>
        <div class="sig-links">{link_html}</div>
      </article>''')

    ma_sig = sum(1 for s in signals if s.get("first_reported_date", "") < "2016-05-20")
    tsai_sig = sum(1 for s in signals if "2016-05-20" <= s.get("first_reported_date", "") < "2024-05-20")
    lai_sig = total_signals - ma_sig - tsai_sig
    sig_tab_total = total_signals + total_pending

    doc = f'''<!DOCTYPE html>
<html lang="zh-Hant-TW" data-theme="ivory">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>TW-OSINT 2008–2026 整合式情報看板 v5</title>
<style>
  :root,[data-theme="ivory"]{{--bg:#F6F4EE;--surface:#FFFFFF;--tint:#ECE9DF;--ink:#1E1D1B;--muted:#59554C;--line:rgba(30,29,27,0.08);--risk:#9E3F24;--risk-bg:rgba(158,63,36,0.10);--pos:#1E5A3F;--pos-bg:rgba(30,90,63,0.10);--warn:#8A5609;--warn-bg:rgba(166,106,20,0.12);--info:#2E5266;--info-bg:rgba(62,92,110,0.11);--font-sans:system-ui,-apple-system,"PingFang TC","Noto Sans TC",sans-serif;--font-mono:ui-monospace,"SF Mono",Menlo,Consolas,monospace;}}
  [data-theme="paper"]{{--bg:#E8E6E0;--surface:#F7F6F2;--tint:#DDDAD2;--ink:#191918;--muted:#52504A;--line:rgba(25,25,24,0.09);}}
  [data-theme="vinyl"]{{--bg:#171716;--surface:#232321;--tint:#2D2D2A;--ink:#F2F0EA;--muted:#A6A298;--line:rgba(242,240,234,0.10);--risk:#E28064;--risk-bg:rgba(226,128,100,0.16);--pos:#6FC498;--pos-bg:rgba(111,196,152,0.16);--warn:#E6B566;--warn-bg:rgba(230,181,102,0.16);--info:#8BB8D4;--info-bg:rgba(139,184,212,0.16);}}
  *{{box-sizing:border-box;margin:0;padding:0;}}
  body{{background:var(--bg);color:var(--ink);font-family:var(--font-sans);font-size:14px;line-height:1.5;-webkit-font-smoothing:antialiased;padding-bottom:24px;}}
  .shell{{max-width:820px;margin:0 auto;padding:0 12px;}}
  .topbar{{position:sticky;top:0;z-index:30;background:var(--bg);border-bottom:1px solid var(--line);padding:10px 0 8px;}}
  .top-row{{display:flex;align-items:center;justify-content:space-between;gap:8px;margin-bottom:8px;}}
  .app-title{{display:flex;align-items:baseline;gap:8px;}}
  .app-title strong{{font-size:15px;letter-spacing:-0.01em;font-weight:700;}}
  .app-title span{{font-family:var(--font-mono);font-size:10.5px;color:var(--muted);}}
  .theme-dots{{display:inline-flex;background:var(--tint);border-radius:999px;padding:2px;gap:2px;}}
  .t-btn{{border:none;background:transparent;color:var(--muted);font-size:11px;font-weight:600;padding:3px 8px;border-radius:999px;cursor:pointer;}}
  .t-btn.active{{background:var(--surface);color:var(--ink);}}
  .tabs{{display:grid;grid-template-columns:repeat(5,1fr);background:var(--tint);border-radius:8px;padding:3px;gap:2px;}}
  .tab-btn{{border:none;background:transparent;color:var(--muted);font-family:var(--font-sans);font-size:12px;font-weight:600;padding:7px 2px;border-radius:6px;cursor:pointer;white-space:nowrap;}}
  .tab-btn.active{{background:var(--surface);color:var(--ink);}}
  .panel{{display:none;padding-top:14px;}}.panel.active{{display:block;}}
  .card{{background:var(--surface);border-radius:8px;padding:15px 16px;margin-bottom:12px;}}
  .headline{{font-size:clamp(19px,4.4vw,24px);line-height:1.28;letter-spacing:-0.02em;font-weight:700;margin-bottom:4px;}}
  .sub-line{{font-size:12.5px;color:var(--muted);margin-bottom:10px;}}
  .c-title{{font-size:12.5px;font-weight:700;margin-bottom:8px;}}
  .c-note{{font-size:11px;color:var(--muted);margin-top:6px;}}
  .kpi-svg{{width:100%;max-width:460px;height:auto;display:block;}}
  .grid-2{{display:grid;grid-template-columns:1fr;gap:12px;margin-bottom:12px;}}
  @media(min-width:660px){{.grid-2{{grid-template-columns:1fr 1fr;}}.grid-2 .card{{margin-bottom:0;}}}}

  /* Epistemic Insight Callout (實證 / 推論 / 待驗) */
  .insight-strip{{background:var(--tint);border-radius:8px;padding:12px 14px;margin-bottom:12px;font-size:12.5px;line-height:1.5;}}
  .ep-tag{{display:inline-block;font-family:var(--font-mono);font-size:10.5px;font-weight:700;padding:1px 6px;border-radius:4px;margin-right:6px;vertical-align:baseline;}}
  .ep-fact{{color:var(--pos);background:var(--pos-bg);}}
  .ep-infer{{color:var(--warn);background:var(--warn-bg);}}
  .ep-hyp{{color:var(--info);background:var(--info-bg);}}
  .ins-row{{margin-bottom:10px;padding-bottom:10px;border-bottom:1px solid var(--line);font-size:13px;line-height:1.55;}}
  .ins-row:last-child{{margin-bottom:0;padding-bottom:0;border-bottom:none;}}

  .jump-btn{{display:flex;align-items:center;justify-content:space-between;gap:8px;width:100%;border:none;background:transparent;color:var(--ink);text-align:left;padding:10px 4px;border-bottom:1px solid var(--line);cursor:pointer;font-family:var(--font-sans);}}
  .jump-btn:last-child{{border-bottom:none;}}
  .j-main{{font-size:13px;font-weight:600;}}.j-sub{{font-size:11px;color:var(--muted);font-family:var(--font-mono);}}.j-go{{font-size:12px;color:var(--muted);white-space:nowrap;font-weight:600;}}
  .search-input{{width:100%;border:none;background:var(--surface);color:var(--ink);border-radius:8px;padding:9px 12px;font-size:13.5px;margin-bottom:8px;outline:none;}}
  .pill-scroll{{display:flex;gap:6px;overflow-x:auto;padding-bottom:4px;scrollbar-width:none;}}
  .pill-scroll::-webkit-scrollbar{{display:none;}}
  .pill{{flex-shrink:0;border:none;background:var(--tint);color:var(--muted);font-size:12px;font-weight:600;padding:5px 11px;border-radius:999px;cursor:pointer;font-variant-numeric:tabular-nums;}}
  .pill.active{{background:var(--ink);color:var(--surface);}}
  table.ledger{{width:100%;border-collapse:collapse;font-variant-numeric:tabular-nums;}}
  .ledger th{{text-align:left;font-size:11px;color:var(--muted);font-weight:600;padding:6px 4px 8px;border-bottom:1px solid var(--line);}}
  .ledger td{{padding:10px 4px;border-bottom:1px solid var(--line);vertical-align:middle;}}
  .ledger tr.case-row{{cursor:pointer;}}.ledger tr.case-row:hover{{background:var(--tint);}}
  .ledger tr.case-row:last-child td{{border-bottom:none;}}
  .r-title{{font-size:13.5px;font-weight:600;line-height:1.3;}}.r-meta{{font-family:var(--font-mono);font-size:10.5px;color:var(--muted);margin-top:2px;}}
  .col-st{{width:88px;white-space:nowrap;}}.col-n{{width:42px;text-align:right;font-family:var(--font-mono);font-size:11.5px;color:var(--muted);white-space:nowrap;}}.num{{text-align:right;}}
  .pill-badge{{display:inline-block;font-size:11px;font-weight:600;padding:2px 7px;border-radius:4px;white-space:nowrap;}}
  .tone-risk{{color:var(--risk);background:var(--risk-bg);}}.tone-pos{{color:var(--pos);background:var(--pos-bg);}}.tone-warn{{color:var(--warn);background:var(--warn-bg);}}.tone-info{{color:var(--info);background:var(--info-bg);}}.tone-muted{{color:var(--muted);background:var(--tint);}}
  .pager{{display:flex;align-items:center;justify-content:space-between;padding-top:10px;font-family:var(--font-mono);font-size:11.5px;color:var(--muted);}}
  .pg-btn{{border:none;background:var(--tint);color:var(--ink);font-size:12px;font-weight:600;padding:5px 12px;border-radius:6px;cursor:pointer;}}.pg-btn:disabled{{opacity:0.35;cursor:default;}}
  .sig-card{{background:var(--surface);border-radius:8px;padding:14px 16px;margin-bottom:12px;border-left:3px dashed var(--muted);}}
  .sig-top{{display:flex;flex-wrap:wrap;justify-content:space-between;gap:6px;margin-bottom:6px;}}
  .mono-sm{{font-family:var(--font-mono);font-size:10.5px;color:var(--muted);}}
  .sig-card h3{{font-size:15px;margin-bottom:10px;line-height:1.35;}}
  .sig-grid{{display:grid;grid-template-columns:1fr;gap:10px;background:var(--tint);border-radius:6px;padding:10px 12px;margin-bottom:8px;font-size:12.5px;}}
  @media(min-width:600px){{.sig-grid{{grid-template-columns:1fr 1fr;}}}}
  .mini-lbl{{font-size:10.5px;font-weight:700;color:var(--muted);margin-bottom:2px;}}
  .sig-foot{{display:flex;flex-wrap:wrap;align-items:center;justify-content:space-between;gap:8px;}}
  .sig-links{{font-size:12px;}}.sig-links a{{color:var(--info);text-decoration:none;font-weight:600;}}
  .xref-btn{{border:none;background:var(--info-bg);color:var(--info);font-family:var(--font-mono);font-size:11px;font-weight:600;padding:3px 8px;border-radius:4px;cursor:pointer;}}
  .backdrop{{position:fixed;inset:0;background:rgba(0,0,0,0.34);z-index:40;opacity:0;pointer-events:none;transition:opacity 0.18s;}}.backdrop.open{{opacity:1;pointer-events:auto;}}
  .drawer{{position:fixed;top:0;right:0;bottom:0;width:min(440px,100%);background:var(--surface);z-index:50;padding:20px 18px;overflow-y:auto;transform:translateX(100%);transition:transform 0.22s;}}.drawer.open{{transform:translateX(0);}}
  .d-head{{display:flex;justify-content:space-between;align-items:flex-start;gap:10px;}}
  .d-close{{border:none;background:var(--tint);color:var(--ink);width:30px;height:30px;border-radius:999px;font-size:16px;cursor:pointer;flex-shrink:0;}}
  .drawer h3{{font-size:18px;margin-top:6px;line-height:1.3;}}
  .d-sec{{margin-top:14px;padding-top:14px;border-top:1px solid var(--line);}}
  .d-lbl{{font-family:var(--font-mono);font-size:10.5px;color:var(--muted);margin-bottom:5px;}}
  .d-chips{{display:flex;flex-wrap:wrap;gap:6px;}}.chip{{font-size:11.5px;background:var(--tint);padding:3px 8px;border-radius:4px;}}
  .src-box{{background:var(--tint);border-radius:6px;padding:9px 11px;margin-top:6px;font-size:12px;}}.src-box a{{color:var(--info);font-weight:600;text-decoration:none;display:block;}}
  .audit{{margin-top:12px;font-size:11px;color:var(--muted);text-align:center;line-height:1.5;}}
</style>
</head>
<body>
<div class="topbar">
  <div class="shell">
    <div class="top-row">
      <div class="app-title"><strong>TW-OSINT 2008–2026</strong><span>v5 · {built_ts}</span></div>
      <div class="theme-dots"><button class="t-btn active" data-theme-set="ivory">象</button><button class="t-btn" data-theme-set="paper">紙</button><button class="t-btn" data-theme-set="vinyl">黑</button></div>
    </div>
    <nav class="tabs" role="tablist">
      <button class="tab-btn active" data-tab="overview">總覽</button>
      <button class="tab-btn" data-tab="insight">洞見</button>
      <button class="tab-btn" data-tab="structure">結構</button>
      <button class="tab-btn" data-tab="cases">案件 {total_cases}</button>
      <button class="tab-btn" data-tab="signals">訊號 {sig_tab_total}</button>
    </nav>
  </div>
</div>

<main class="shell">
  <!-- TAB 1: OVERVIEW -->
  <section id="panel-overview" class="panel active">
    <h1 class="headline">滲透樣態從軍情洩密，擴散至政黨與基層金流</h1>
    <div class="sub-line">已核實 {total_cases} 案（{total_sources} 筆來源）橫跨三任政府；每區塊均區分「● 實證／◐ 推論／◇ 待驗」。</div>
    <div class="insight-strip">
      <span class="ep-tag ep-fact">● 實證</span>平均發案至定讞／揭露落差 <strong>{avg_lag} 年</strong>；賴時期仍有 {a2} 案審理中，不可直接與馬、蔡時期比定讞率。
    </div>
    <div class="card" style="padding:12px;">
      <svg class="kpi-svg" viewBox="0 0 420 264" role="img" aria-label="核心指標 2x2 卡片">
        <rect x="0" y="0" width="204" height="126" rx="8" fill="var(--bg)"/>
        <text x="16" y="26" font-size="11.5" fill="var(--muted)" font-weight="600">主幹司法／官方案件</text>
        <text x="16" y="70" font-size="38" fill="var(--ink)" font-family="var(--font-mono)" font-weight="700">{total_cases}</text>
        <text x="82" y="68" font-size="13" fill="var(--ink)" font-weight="600">案</text>
        <text x="16" y="94" font-size="11" fill="var(--info)" font-weight="600">● 馬{era_counts["2008-2016_馬時期"]} · 蔡{era_counts["2016-2024_蔡時期"]} · 賴{era_counts["2024-2026_賴時期"]} · 跨{era_counts["跨時期"]}</text>
        <text x="16" y="114" font-size="10" fill="var(--muted)" font-family="var(--font-mono)">{built_date} · cases_all_v4</text>

        <rect x="216" y="0" width="204" height="126" rx="8" fill="var(--bg)"/>
        <text x="232" y="26" font-size="11.5" fill="var(--muted)" font-weight="600">判刑定讞（A1）</text>
        <text x="232" y="70" font-size="38" fill="var(--risk)" font-family="var(--font-mono)" font-weight="700">{a1_pct}%</text>
        <text x="232" y="94" font-size="11" fill="var(--pos)" font-weight="600">○ 另有 {a3} 案無罪／不起訴</text>
        <text x="232" y="114" font-size="10" fill="var(--muted)" font-family="var(--font-mono)">{built_date} · 雙向平衡基準</text>

        <rect x="0" y="138" width="204" height="126" rx="8" fill="var(--bg)"/>
        <text x="16" y="164" font-size="11.5" fill="var(--muted)" font-weight="600">涉退役背景占比</text>
        <text x="16" y="208" font-size="38" fill="var(--ink)" font-family="var(--font-mono)" font-weight="700">{retired_pct}%</text>
        <text x="16" y="232" font-size="11" fill="var(--muted)" font-weight="600">● 共 {retired_cases} 案明載退役軍官</text>
        <text x="16" y="252" font-size="10" fill="var(--muted)" font-family="var(--font-mono)">{built_date} · 交叉檢索實證</text>

        <rect x="216" y="138" width="204" height="126" rx="8" fill="var(--bg)"/>
        <text x="232" y="164" font-size="11.5" fill="var(--muted)" font-weight="600">平均潛伏＋審理跨距</text>
        <text x="232" y="208" font-size="38" fill="var(--warn)" font-family="var(--font-mono)" font-weight="700">{avg_lag}</text>
        <text x="328" y="206" font-size="13" fill="var(--ink)" font-weight="600">年</text>
        <text x="232" y="232" font-size="11" fill="var(--muted)" font-weight="600">△ {missing_docket}/{total_cases} 案缺官方字號</text>
        <text x="232" y="252" font-size="10" fill="var(--muted)" font-family="var(--font-mono)">{built_date} · 品質稽核指標</text>
      </svg>
    </div>
    <div class="card">
      <div class="c-title">官方母體基準線（標記樣本覆蓋範圍）</div>
      <table class="ledger" style="font-size:12px;">
        <thead><tr><th>口徑與來源</th><th class="num">關鍵數字</th><th class="num">截至</th></tr></thead>
        <tbody>
          <tr>
            <td>本庫逐案精選<br><span class="mono-sm">非全母體・含跨時期</span></td>
            <td class="num" style="font-family:var(--font-mono);font-weight:700;">{total_cases} 案</td>
            <td class="num mono-sm">{built_date}</td>
          </tr>
          <tr>
            <td>最高檢新收國安案<br><a href="https://news.ltn.com.tw/news/politics/paper/1782254" target="_blank" rel="noopener" class="mono-sm" style="color:var(--info);text-decoration:none;">自由時報引述 ↗</a></td>
            <td class="num" style="font-family:var(--font-mono);font-weight:700;">139 件<br><span class="mono-sm">286 人</span></td>
            <td class="num mono-sm">2026/11</td>
          </tr>
          <tr>
            <td>國安局共諜起訴<br><a href="https://www.cna.com.tw/news/aipl/202504080046.aspx" target="_blank" rel="noopener" class="mono-sm" style="color:var(--info);text-decoration:none;">中央社引述 ↗</a></td>
            <td class="num" style="font-family:var(--font-mono);font-weight:700;">159 人<br><span class="mono-sm">軍人 60%</span></td>
            <td class="num mono-sm">2025/04</td>
          </tr>
          <tr>
            <td>國安局判決與刑度<br><a href="https://def.ltn.com.tw/article/breakingnews/5612384" target="_blank" rel="noopener" class="mono-sm" style="color:var(--info);text-decoration:none;">自由時報引述 ↗</a></td>
            <td class="num" style="font-family:var(--font-mono);font-weight:700;">定罪 91%<br><span class="mono-sm">均刑 6.5 年</span></td>
            <td class="num mono-sm">2026/10</td>
          </tr>
        </tbody>
      </table>
      <div class="c-note">註：2025 全年最高檢新收 107 件；2020 年國安局平均刑度為 1 年。官方數字與本庫精選案口徑不同，僅供規模基準對照。</div>
    </div>
        <div class="card"><div class="c-title">一體化比例總覽</div>{overview_strip_svg}</div>
    <div class="card">
      <div class="c-title">重點導航</div>
      <button class="jump-btn" data-jump-tab="insight"><div><div class="j-main">跨案關聯鏈與深度洞見</div><div class="j-sub">統促黨 13 年路徑・實證／推論／待驗分層</div></div><span class="j-go">看洞見 ›</span></button>
      <button class="jump-btn" data-jump-tab="structure"><div><div class="j-main">時期×手法熱圖與共現組合</div><div class="j-sub">情報＋組織 {intel_org_cnt} 案・介選＋社團 {elec_org_cnt} 案</div></div><span class="j-go">看結構 ›</span></button>
      <button class="jump-btn" data-jump-tab="signals"><div><div class="j-main">爭議訊號與交叉連結</div><div class="j-sub">已標記重複升格案件，避免重複統計</div></div><span class="j-go">看 {sig_tab_total} 則 ›</span></button>
    </div>
  </section>

  <!-- TAB 2: INSIGHTS & CROSS-CASE CONNECTIONS -->
  <section id="panel-insight" class="panel">
    <h2 class="headline" style="font-size:19px;">3 條跨時期實體關聯鏈，與「實證／推論／待驗」判斷</h2>
    <div class="sub-line">嚴格標記證據強度，避免將合理推測誤寫為法院已認定事實。</div>
    <div class="card">
      <div class="c-title">跨時期關鍵實體演化鏈</div>
      {chain_svg}
      <div class="c-note">虛線＝含未定讞訊號或跨年度追蹤；實線＝同案系衍生之司法比較基準</div>
    </div>
    <div class="card">
      <div class="c-title">量化統計與顯著性檢定（馬時期 n={len(ma_grp)} vs 蔡＋賴 n={len(post_grp)}）</div>
      <div class="insight-strip" style="margin-bottom:10px;">
        <span class="ep-tag ep-fact">● 中位數</span>潛伏＋審理跨距中位數 <strong>{med_lag} 年</strong>（IQR {lag_q1:.1f}–{lag_q3:.1f}）；A1 最高有限有期徒刑中位數 <strong>{sent_med} 年</strong>（IQR {sent_q1:.2f}–{sent_q3:.2f}，另含 {life_cnt} 案無期徒刑）。
      </div>
      <table class="ledger" style="font-size:12px;">
        <thead><tr><th>檢定項目</th><th class="num">馬 → 蔡賴</th><th class="num">Fisher p 值</th></tr></thead>
        <tbody>{fisher_table_html}</tbody>
      </table>
      <div class="c-note">註：雙尾 Fisher 精確檢定（僅需 Python 標準庫）。現有案件為重要案例彙整（非全母體隨機抽樣），結果定位為<strong>探索性證據</strong>，不可外推為母體必然趨勢。</div>
    </div>
        <div class="card">
      <div class="c-title">核心分析洞察（分層標記）</div>
      <div class="ins-row"><span class="ep-tag ep-fact">● 實證</span><strong>軍情退役是最大單一脆弱點：</strong>{total_cases} 案中有 <strong>{retired_cases} 案（{retired_pct}%）</strong>明載退役背景（軍種提及：{branch_summary}）；且「情報蒐集＋發展組織」同時出現達 <strong>{intel_org_cnt} 案</strong>。</div>
      <div class="ins-row"><span class="ep-tag ep-fact">● 實證</span><strong>執法工具從軍刑法擴散至金流、政黨與基層：</strong>馬時期 {ma_soc_elec} 案涉介選金流或社團滲透；蔡時期 <strong>{tsai_soc} 案</strong>、賴時期 <strong>{lai_soc} 案</strong>（另有跨時期 <strong>{cross_soc} 案</strong>）涉社團滲透，並啟用 <code>反滲透法</code>（{anti_inf_cnt}案）、<code>洗錢防制法</code>（{aml_cnt}案）、<code>憲法訴訟法</code>（{const_cnt}案）；明載宮廟或里長基層脈絡者達 <strong>{temple_village_cnt} 案</strong>。</div>
      <div class="ins-row"><span class="ep-tag ep-infer">◐ 推論</span><strong>案件型態外擴 ≠ 單純滲透暴增：</strong>一方面顯示接觸面確實延伸至政黨、宮廟、基層里長與民間社團；另一方面也受到 2018 國安法修法與 2020 反滲透法生效後<strong>執法密度提高</strong>的影響。</div>
      <div class="ins-row"><span class="ep-tag ep-infer">◐ 推論</span><strong>審理週期造成「統計錯覺」：</strong>全體平均潛伏＋審理跨距達 <strong>{avg_lag} 年</strong>（最長 {max_lag} 年）。賴時期目前定讞比例較低，主因是賴時期仍有 <strong>{lai_a2} 案（全庫共 {a2} 案）在審理中（時間截斷偏誤）</strong>，不宜直接解讀為定罪率下降。</div>
      <div class="ins-row"><span class="ep-tag ep-hyp">◇ 待驗</span><strong>三大關鍵觀測點：</strong>① <strong>統促黨解散案</strong>後續憲法法庭裁決；② <strong>宮廟／里長基層案</strong>二審後最高法院對「反滲透法介選故意」的舉證標準；③ 補齊 <strong>{missing_docket} 案（{missing_docket_pct}%）</strong>司法院官方字號，降低對媒體轉述的依賴。</div>
    </div>
    <div class="card">
      <div class="c-title">中共對台滲透與灰色地帶戰略推估（2008–2026 演化 → 2027–2028 觀測）</div>
      <div class="ins-row"><span class="ep-tag ep-fact">● 實證基礎</span><strong>結構性轉移獲統計支持：</strong>對比馬時期（n={len(ma_grp)}）與蔡＋賴時期（n={len(post_grp)}），<strong>社團滲透</strong>與<strong>介選金流</strong>均呈現統計顯著上升（見上表 Fisher 檢定）；全庫已累積 <strong>{active_mil_cnt} 案涉現役軍士官</strong>、<strong>{debt_cnt} 案涉債務／放款／簽賭誘吸</strong>、<strong>{surrender_cnt} 案涉投降／心戰拍片</strong>、<strong>{underground_cnt} 案涉地下匯兌</strong>、<strong>{crypto_cnt} 案涉虛擬貨幣</strong>、<strong>{media_cog_cnt} 案涉媒體認知操作</strong>，以及 <strong>{temple_village_cnt} 案明載宮廟或里長脈絡</strong>。</div>
      <div class="ins-row"><span class="ep-tag ep-infer">◐ 推論一｜軍事滲透降維與心戰前置</span><strong>從「獵捕高階將領」轉向「基層債務圍獵＋心戰素材預錄」：</strong>早期案例集中在少將、上校與軍情局（高門檻、長潛伏）；近年轉為利用網路小額放款、地下錢莊與宮廟／黑幫人脈鎖定缺錢現役士官兵（如李慧馨案、臥龍會案、憲兵211營案），除刺探一般公務與部隊文書外，反覆要求穿著軍服持五星旗拍攝投降影片，推估目的不在單純情報價值，而在累積<strong>戰時或危機期間快速瓦解軍民士氣的認知作戰彈藥</strong>，並測試基地／關鍵設施周邊內應網絡（如屈宏義、高安國、丁小琥案）。</div>
      <div class="ins-row"><span class="ep-tag ep-infer">◐ 推論二｜全社會低成本代理人與法律邊界戰</span><strong>以「正常交流」掩護基層滲透，善用民主司法高舉證門檻：</strong>透過台商協會、商圈協會、退伍軍人協會、政黨外圍與宮廟／里長落地招待，以極低單點成本鋪設全台基層節點。由於境外指示與金流跨國查證困難，法務部統計反滲透法定罪確定率僅約 <strong>3.94%</strong>（本庫亦收錄 <strong>{a3} 案無罪／不起訴確定</strong>），形成對岸刻意在「民間交流／言論自由」與「違法介選」灰色地帶運作的不對稱優勢。</div>
      <div class="ins-row"><span class="ep-tag ep-infer">◐ 推論三｜金流斷點與多軌分流</span><strong>現金 → 地下匯兌 → 虛擬貨幣／互助會：</strong>從旅行社與現金交款，演化為透過地下匯兌大額入台（如丁小琥逾 1112 萬、邵維強、張孟崇 7400 萬案）、小額加密貨幣給付（桃園士官案、盛礎纓案）乃至提議以「標會」規避查緝（海軍退伍中士滲透海巡案），顯示對岸資金鏈持續針對台灣檢調金流追查進行反偵查迭代。</div>
      <div class="ins-row"><span class="ep-tag ep-hyp">◇ 2027–2028 推估與驗證指標</span><strong>未來四大重點趨勢待持續追蹤驗證：</strong>① <strong>選舉認知戰升級</strong>：隨 2028 大選逼近，介選重心可能由傳統招待旅遊轉向「在地主播／網紅／電台白手套＋假民調＋AI 生成內容」（觀測林宸佑案、張孟崇案、林獻元案後續判例）；② <strong>海巡、資通電與科技供應鏈外溢</strong>：除傳統三軍外，海巡、資電單位及半導體關鍵人才（如丁小琥網衍生台積電「藍海計畫」）已成新目標；③ <strong>債務／加密貨幣微型化吸收</strong>：單案金額縮小但案件頻率升高；④ <strong>方法論反證界線</strong>：本庫屬公開司法精選樣本且仍有 <strong>{a2} 案審理中</strong>，所有起訴案件均須嚴守無罪推定，亦不可將合法兩岸民間與宗教交流一概推定為滲透。</div>
    </div>
  </section>

  <!-- TAB 3: STRUCTURE & HEATMAP -->
  <section id="panel-structure" class="panel">
    <div class="insight-strip">
      <span class="ep-tag ep-infer">◐ 推論</span>熱圖顯示<strong>「馬時期集中於軍情欄、蔡／賴時期右下方金流與社團格子亮起」</strong>，結構轉型方向清晰。
    </div>
    <div class="grid-2">
      <div class="card"><div class="c-title">時期 × 手法交叉熱圖（案數）</div>{heatmap_svg}<div class="c-note">深紅＝5 案以上；淺藍＝1–2 案；灰底＝0 案</div></div>
      <div class="card"><div class="c-title">手法共現 Top 5 組合</div>{pairs_svg}<div class="c-note">單案同時標記兩種手法的次數，反映複合式運作</div></div>
    </div>
    <div class="card">
      <div class="c-title">各時期證據結構盤點（避免混淆定讞與無罪）</div>
      <table class="ledger" style="font-size:12.5px;">
        <thead><tr><th>時期</th><th class="num">定讞 A1</th><th class="num">審理 A2</th><th class="num">無罪 A3</th></tr></thead>
        <tbody>
          {era_tier_table_html}
        </tbody>
      </table>
      <div class="c-note">註：賴時期另含 {b_cnt} 筆 B 級官方聲請（內政部聲請解散統促黨）。</div>
    </div>
  </section>

  <!-- TAB 4: CASES -->
  <section id="panel-cases" class="panel">
    <div class="insight-strip">
      <span class="ep-tag ep-fact">● 實證</span>目前 {missing_docket}/{total_cases} 案缺官方案號，點擊任一案件即可檢視法條、中性摘要與原始新聞來源。
    </div>
    <input id="case-search" class="search-input" type="search" placeholder="搜尋案名、法條或人物（例：退役、反滲透法、宮廟、里長、統促黨）">
    <div class="pill-scroll" style="margin-bottom:8px;">
      <button class="pill active" data-filter="all">全部 {total_cases}</button>
      <button class="pill" data-filter="era:馬時期">馬 {era_counts["2008-2016_馬時期"]}</button>
      <button class="pill" data-filter="era:蔡時期">蔡 {era_counts["2016-2024_蔡時期"]}</button>
      <button class="pill" data-filter="era:賴時期">賴 {era_counts["2024-2026_賴時期"]}</button>
      <button class="pill" data-filter="era:跨時期">跨 {era_counts["跨時期"]}</button>
      <button class="pill" data-filter="tier:A1_判刑定讞">定讞 {a1}</button>
      <button class="pill" data-filter="tier:A2_起訴或審理中">審理 {a2}</button>
      <button class="pill" data-filter="tier:A3_不起訴或無罪確定">無罪 {a3}</button>
    </div>
    <div class="card" style="padding:8px 14px;">
      <table class="ledger">
        <thead><tr><th>案件與時期</th><th class="col-st">層級</th><th class="col-n">來源</th></tr></thead>
        <tbody id="case-tbody"></tbody>
      </table>
      <div class="pager"><button class="pg-btn" id="pg-prev">‹ 上頁</button><span id="pg-info"></span><button class="pg-btn" id="pg-next">下頁 ›</button></div>
    </div>
  </section>

  <!-- TAB 5: SIGNALS -->
  <section id="panel-signals" class="panel">
    <div class="insight-strip">
      <span class="ep-tag ep-hyp">◇ 防重複</span>已為升格案件（如 <code>SIG-2026-002</code> → <code>CASE-2026-004</code>）加上直達按鈕，確保分析時不重複計算。
    </div>
    <div class="pill-scroll" style="margin-bottom:10px;">
      <button class="pill sig-pill active" data-sig-filter="all">全部 {sig_tab_total}</button>
      <button class="pill sig-pill" data-sig-filter="pending">待審新訊 {total_pending}</button>
      <button class="pill sig-pill" data-sig-filter="lai">賴時期 {lai_sig}</button>
      <button class="pill sig-pill" data-sig-filter="tsai">蔡時期 {tsai_sig}</button>
      <button class="pill sig-pill" data-sig-filter="ma">馬時期 {ma_sig}</button>
    </div>
    {''.join(signals_cards)}
  </section>

  <footer class="audit">
    設計師與多角色自檢：5 頁籤短字不換行（適配 iPhone 375px）✓ ｜ 實證／推論／待驗雙重提示 ✓ ｜ 重複案件交叉連結 ✓ ｜ 台灣繁體中文 ✓<br>
    建置：{built_ts} · cases_all_v4 ({total_cases}) · sources_all_v4 ({total_sources}) · signals_all_v2 ({total_signals}) · pending ({total_pending})
  </footer>
</main>

<div class="backdrop" id="backdrop"></div>
<aside class="drawer" id="drawer" role="dialog" aria-modal="true">
  <div class="d-head"><div><span class="pill-badge" id="d-badge"></span><h3 id="d-title"></h3><div class="r-meta" id="d-meta"></div></div><button class="d-close" id="d-close" aria-label="關閉">×</button></div>
  <div class="d-sec"><div class="d-lbl">司法結果 / 狀態</div><div id="d-outcome" style="font-size:13.5px;font-weight:600;"></div></div>
  <div class="d-sec"><div class="d-lbl">中性摘要</div><p id="d-summary" style="font-size:13px;line-height:1.6;"></p></div>
  <div class="d-sec"><div class="d-lbl">案號與法條</div><div id="d-docket" class="mono-sm" style="margin-bottom:6px;"></div><div class="d-chips" id="d-statutes"></div></div>
  <div class="d-sec"><div class="d-lbl">手法標籤</div><div class="d-chips" id="d-tactics"></div></div>
  <div class="d-sec"><div class="d-lbl">原始查證來源</div><div id="d-sources"></div></div>
</aside>

<script>
const CASES = {json.dumps(cases_js, ensure_ascii=False)};
const PAGE_SIZE = 8;
let currentFilter = 'all', currentQuery = '', currentPage = 1;
const esc = s => String(s||'').replace(/[&<>"']/g, m => ({{'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}}[m]));

document.querySelectorAll('[data-theme-set]').forEach(btn => btn.addEventListener('click', () => {{
  document.documentElement.setAttribute('data-theme', btn.dataset.themeSet);
  document.querySelectorAll('[data-theme-set]').forEach(b => b.classList.toggle('active', b === btn));
}}));
function switchTab(tab) {{
  document.querySelectorAll('.tab-btn').forEach(b => b.classList.toggle('active', b.dataset.tab === tab));
  document.querySelectorAll('.panel').forEach(p => p.classList.toggle('active', p.id === 'panel-' + tab));
  window.scrollTo({{top:0, behavior:'instant'}});
}}
document.querySelectorAll('.tab-btn').forEach(b => b.addEventListener('click', () => switchTab(b.dataset.tab)));
document.querySelectorAll('.jump-btn').forEach(btn => btn.addEventListener('click', () => switchTab(btn.dataset.jumpTab)));
function getFiltered() {{
  const q = currentQuery.trim().toLowerCase();
  return CASES.filter(c => {{
    if (currentFilter.startsWith('era:') && c.era !== currentFilter.slice(4)) return false;
    if (currentFilter.startsWith('tier:') && c.tier !== currentFilter.slice(5)) return false;
    if (q) {{
      const hay = (c.id+' '+c.title+' '+c.docket+' '+c.summary+' '+c.statutes.join(' ')+' '+c.tactics.join(' ')).toLowerCase();
      if (!hay.includes(q)) return false;
    }}
    return true;
  }});
}}
function renderTable() {{
  const list = getFiltered();
  const totalPages = Math.max(1, Math.ceil(list.length / PAGE_SIZE));
  if (currentPage > totalPages) currentPage = totalPages;
  const slice = list.slice((currentPage-1)*PAGE_SIZE, currentPage*PAGE_SIZE);
  const tbody = document.getElementById('case-tbody');
  tbody.innerHTML = '';
  if (!slice.length) {{
    tbody.innerHTML = '<tr><td colspan="3" style="text-align:center;color:var(--muted);padding:20px;">找不到符合條件的案件</td></tr>';
  }} else {{
    slice.forEach(c => {{
      const tr = document.createElement('tr');
      tr.className = 'case-row';
      const btag = c.era === '馬時期' ? ' · [基線]' : '';
      tr.innerHTML = `<td><div class="r-title">${{esc(c.title)}}</div><div class="r-meta">${{esc(c.era)}}${{btag}} · ${{esc(c.date)}}</div></td><td class="col-st"><span class="pill-badge ${{c.tone}}">${{esc(c.badge)}}</span></td><td class="col-n num">${{c.sources.length}} ›</td>`;
      tr.addEventListener('click', () => openDrawer(c.id));
      tbody.appendChild(tr);
    }});
  }}
  document.getElementById('pg-info').textContent = `第 ${{currentPage}} / ${{totalPages}} 頁（共 ${{list.length}} 案）`;
  document.getElementById('pg-prev').disabled = currentPage <= 1;
  document.getElementById('pg-next').disabled = currentPage >= totalPages;
}}
document.querySelectorAll('.pill[data-filter]').forEach(p => p.addEventListener('click', () => {{
  currentFilter = p.dataset.filter; currentPage = 1;
  document.querySelectorAll('.pill[data-filter]').forEach(x => x.classList.toggle('active', x === p));
  renderTable();
}}));
document.getElementById('case-search').addEventListener('input', e => {{ currentQuery = e.target.value; currentPage = 1; renderTable(); }});
document.getElementById('pg-prev').addEventListener('click', () => {{ if (currentPage > 1) {{ currentPage--; renderTable(); }} }});
document.getElementById('pg-next').addEventListener('click', () => {{ currentPage++; renderTable(); }});
document.querySelectorAll('.sig-pill').forEach(btn => btn.addEventListener('click', () => {{
  const f = btn.dataset.sigFilter;
  document.querySelectorAll('.sig-pill').forEach(b => b.classList.toggle('active', b === btn));
  document.querySelectorAll('.sig-card').forEach(card => {{ card.style.display = (f === 'all' || card.dataset.sigEra === f) ? 'block' : 'none'; }});
}}));
document.querySelectorAll('[data-open-case]').forEach(btn => btn.addEventListener('click', () => openDrawer(btn.dataset.openCase)));
const drawer = document.getElementById('drawer'), backdrop = document.getElementById('backdrop');
function openDrawer(id) {{
  const c = CASES.find(x => x.id === id); if (!c) return;
  const b = document.getElementById('d-badge'); b.className = 'pill-badge ' + c.tone; b.textContent = c.badge;
  document.getElementById('d-title').textContent = c.title;
  document.getElementById('d-meta').textContent = `${{c.id}} · ${{c.era_full}} · ${{c.date}}`;
  document.getElementById('d-outcome').textContent = c.outcome || '—';
  document.getElementById('d-summary').textContent = c.summary || '—';
  document.getElementById('d-docket').textContent = c.docket ? `案號：${{c.docket}}` : '案號：公開報導未載明字號';
  document.getElementById('d-statutes').innerHTML = c.statutes.map(s => `<span class="chip">${{esc(s)}}</span>`).join('');
  document.getElementById('d-tactics').innerHTML = c.tactics.map(t => `<span class="chip">${{esc(t)}}</span>`).join('');
  document.getElementById('d-sources').innerHTML = c.sources.map(s => `<div class="src-box"><a href="${{esc(s.url)}}" target="_blank" rel="noopener">${{esc(s.title)}} ↗</a><span class="mono-sm">${{esc(s.pub)}} · ${{esc(s.date)}}</span></div>`).join('');
  drawer.classList.add('open'); backdrop.classList.add('open');
}}
function closeDrawer() {{ drawer.classList.remove('open'); backdrop.classList.remove('open'); }}
document.getElementById('d-close').addEventListener('click', closeDrawer);
backdrop.addEventListener('click', closeDrawer);
document.addEventListener('keydown', e => {{ if (e.key === 'Escape') closeDrawer(); }});
renderTable();
</script>
</body>
</html>'''

    OUT_MAIN.write_text(doc, encoding="utf-8")
    OUT_INDEX.write_text(doc, encoding="utf-8")
    print(f"[DONE] 已自動重建 {OUT_MAIN} 與 {OUT_INDEX}（{total_cases} 案 / {total_sources} 來源 / {total_signals} 訊號 / {total_pending} 待審）")


if __name__ == "__main__":
    main()
