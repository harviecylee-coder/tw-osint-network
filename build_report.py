"""
TW-OSINT 2008–2026 整合式情報看板 v6（以人為本的調查新聞視覺化與多維互動系統）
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


def safe_json_for_script(obj: object) -> str:
    return json.dumps(obj, ensure_ascii=False).replace("</", "<\\/")


def main() -> None:
    cases = read_csv_safe(DATA_DIR / "cases_all_v4.csv")
    sources = read_csv_safe(DATA_DIR / "sources_all_v4.csv")
    signals = read_csv_safe(DATA_DIR / "signals_all_v2.csv")
    pending = read_pending_jsonl(DATA_DIR / "pending_review.jsonl", limit=120)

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
    year_tier = collections.defaultdict(collections.Counter)
    lags: list[int] = []
    missing_docket = 0
    retired_cases = 0

    for c in cases:
        if not (c.get("docket_no") or "").strip():
            missing_docket += 1
        blob = c.get("case_title", "") + c.get("summary_neutral", "") + c.get("legal_statutes", "")
        if "退役" in blob:
            retired_cases += 1
        sy = (c.get("incident_start_year") or "").strip()
        dd = (c.get("disclosure_date") or "").strip()[:4]
        if sy.isdigit() and dd.isdigit():
            lags.append(max(0, int(dd) - int(sy)))
        if dd.isdigit():
            year_tier[int(dd)][c.get("evidence_tier", "")] += 1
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

    # Dynamic thematic & legal metrics
    branch_counts = {
        "陸": sum(1 for c in cases if "陸軍" in (c.get("case_title", "") + c.get("summary_neutral", ""))),
        "空": sum(1 for c in cases if "空軍" in (c.get("case_title", "") + c.get("summary_neutral", ""))),
        "海": sum(
            1
            for c in cases
            if ("海軍" in (c.get("case_title", "") + c.get("summary_neutral", "")) or "海巡" in (c.get("case_title", "") + c.get("summary_neutral", "")))
        ),
        "軍情局": sum(1 for c in cases if "軍情局" in (c.get("case_title", "") + c.get("summary_neutral", ""))),
        "憲兵": sum(1 for c in cases if "憲兵" in (c.get("case_title", "") + c.get("summary_neutral", ""))),
    }
    branch_summary = "／".join(f"{k}{v}" for k, v in branch_counts.items() if v > 0)
    intel_org_cnt = pairs[("情報蒐集", "發展組織")]
    elec_org_cnt = pairs[("介選金流", "社團滲透")]
    anti_inf_cnt = sum(1 for c in cases if "反滲透法" in (c.get("legal_statutes") or ""))
    aml_cnt = sum(1 for c in cases if "洗錢防制法" in (c.get("legal_statutes") or ""))
    const_cnt = sum(1 for c in cases if "憲法訴訟法" in (c.get("legal_statutes") or ""))
    ma_soc_elec = sum(
        1
        for c in cases
        if c.get("era_period") == "2008-2016_馬時期"
        and ("社團滲透" in (c.get("tactic_tags") or "") or "介選金流" in (c.get("tactic_tags") or ""))
    )
    tsai_soc = era_tac["2016-2024_蔡時期"]["社團滲透"]
    lai_soc = era_tac["2024-2026_賴時期"]["社團滲透"]
    cross_soc = era_tac["跨時期"]["社團滲透"]
    lai_a2 = sum(
        1
        for c in cases
        if c.get("era_period") == "2024-2026_賴時期" and c.get("evidence_tier") == "A2_起訴或審理中"
    )
    temple_village_cnt = sum(
        1
        for c in cases
        if any(k in (c.get("case_title", "") + c.get("summary_neutral", "")) for k in ("里長", "宮廟", "媽祖"))
    )
    underground_cnt = sum(
        1 for c in cases if "地下匯兌" in (c.get("tactic_tags") or "") or "地下匯兌" in (c.get("summary_neutral") or "")
    )
    crypto_cnt = sum(1 for c in cases if "虛擬貨幣" in (c.get("summary_neutral") or ""))
    surrender_cnt = sum(
        1
        for c in cases
        if any(k in (c.get("case_title", "") + c.get("summary_neutral", "")) for k in ("投降", "投共", "心戰"))
    )
    debt_cnt = sum(
        1 for c in cases if any(k in (c.get("summary_neutral") or "") for k in ("欠債", "放款", "簽賭", "缺錢", "債務"))
    )
    active_mil_cnt = sum(1 for c in cases if "現役" in (c.get("case_title", "") + c.get("summary_neutral", "")))
    media_cog_cnt = sum(1 for c in cases if "媒體認知" in (c.get("tactic_tags") or ""))

    a1 = tier_counts["A1_判刑定讞"]
    a2 = tier_counts["A2_起訴或審理中"]
    a3 = tier_counts["A3_不起訴或無罪確定"]
    b_cnt = tier_counts["B_官方調查報告"]
    a1_pct = round(a1 / total_cases * 100, 1) if total_cases else 0.0
    retired_pct = round(retired_cases / total_cases * 100, 1) if total_cases else 0.0
    missing_docket_pct = round(missing_docket / total_cases * 100, 1) if total_cases else 0.0

    # Sentencing statistics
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

    # Fisher exact tests (Ma vs Tsai+Lai)
    ma_grp = [c for c in cases if c.get("era_period") == "2008-2016_馬時期"]
    post_grp = [c for c in cases if c.get("era_period") in ("2016-2024_蔡時期", "2024-2026_賴時期")]
    fisher_rows = []
    for lbl, fn, drill_attr in [
        ("國安法適用", lambda c: "國家安全法" in (c.get("legal_statutes") or ""), 'data-drill-q="國家安全法"'),
        ("社團滲透", lambda c: "社團滲透" in (c.get("tactic_tags") or ""), 'data-drill-tactic="社團滲透"'),
        ("介選金流", lambda c: "介選金流" in (c.get("tactic_tags") or ""), 'data-drill-tactic="介選金流"'),
        ("反滲透法適用", lambda c: "反滲透法" in (c.get("legal_statutes") or ""), 'data-drill-q="反滲透法"'),
        ("情報蒐集", lambda c: "情報蒐集" in (c.get("tactic_tags") or ""), 'data-drill-tactic="情報蒐集"'),
        ("發展組織", lambda c: "發展組織" in (c.get("tactic_tags") or ""), 'data-drill-tactic="發展組織"'),
        ("退役背景", lambda c: "退役" in (c.get("case_title", "") + c.get("summary_neutral", "")), 'data-drill-q="退役"'),
    ]:
        a_n = sum(1 for c in ma_grp if fn(c))
        c_n = sum(1 for c in post_grp if fn(c))
        p_ma = round(a_n / len(ma_grp) * 100) if ma_grp else 0
        p_post = round(c_n / len(post_grp) * 100) if post_grp else 0
        pv = fisher_exact_two_sided(a_n, len(ma_grp) - a_n, c_n, len(post_grp) - c_n)
        sig_mark = "● 顯著" if pv < 0.05 else ("◐ 邊緣" if pv < 0.10 else "○ 未顯著")
        sig_cls = "tone-risk" if pv < 0.05 else ("tone-warn" if pv < 0.10 else "tone-muted")
        fisher_rows.append(
            f'<tr class="click-row" {drill_attr} title="點擊下鑽檢視相關案件">'
            f'<td><strong>{lbl}</strong></td>'
            f'<td class="num mono-cell">{a_n}/{len(ma_grp)} ({p_ma}%) → {c_n}/{len(post_grp)} ({p_post}%)</td>'
            f'<td class="num mono-cell">{pv:.4f} <span class="pill-badge {sig_cls} mini-badge">{sig_mark}</span></td></tr>'
        )
    fisher_table_html = "\n".join(fisher_rows)

    # Interactive Annual Timeline SVG (2010–2026)
    min_y = min(year_tier.keys(), default=2010)
    max_y = max(year_tier.keys(), default=2026)
    all_years = list(range(min_y, max_y + 1))
    max_y_total = max((sum(year_tier[y].values()) for y in all_years), default=1)
    tl_w, tl_h = 740, 196
    pad_l, pad_r, pad_t, pad_b = 30, 16, 28, 30
    plot_w = tl_w - pad_l - pad_r
    plot_h = tl_h - pad_t - pad_b
    slot_w = plot_w / max(1, len(all_years))
    bar_w = max(14, min(28, slot_w * 0.64))

    tl_parts = []
    # Subtle horizontal gridlines
    for frac in (0.5, 1.0):
        val = max(1, round(max_y_total * frac))
        gy = pad_t + plot_h - (val / max_y_total) * plot_h
        tl_parts.append(
            f'<line x1="{pad_l}" y1="{gy:.1f}" x2="{tl_w - pad_r}" y2="{gy:.1f}" stroke="var(--line)" stroke-dasharray="3 3"/>'
            f'<text x="{pad_l - 6}" y="{gy + 3.5:.1f}" text-anchor="end" font-size="9.5" fill="var(--muted)" font-family="var(--font-mono)">{val}</text>'
        )
    tl_parts.append(f'<line x1="{pad_l}" y1="{pad_t + plot_h}" x2="{tl_w - pad_r}" y2="{pad_t + plot_h}" stroke="var(--line-strong)"/>')

    # Regime boundary markers (2016 & 2024)
    for split_y, era_lbl in [(2016, "蔡時期 →"), (2024, "賴時期 →")]:
        if min_y < split_y <= max_y:
            idx = split_y - min_y
            sx = pad_l + idx * slot_w
            tl_parts.append(
                f'<line x1="{sx:.1f}" y1="{pad_t - 10}" x2="{sx:.1f}" y2="{pad_t + plot_h}" stroke="var(--muted)" stroke-width="1" stroke-dasharray="3 3" opacity="0.45"/>'
                f'<text x="{sx + 4:.1f}" y="{pad_t - 12}" font-size="10" fill="var(--muted)" font-weight="600">{era_lbl}</text>'
            )
    tl_parts.append(f'<text x="{pad_l + 2}" y="{pad_t - 12}" font-size="10" fill="var(--muted)" font-weight="600">馬時期</text>')

    tier_stack_order = [
        ("A1_判刑定讞", "var(--risk)", "定讞"),
        ("A2_起訴或審理中", "var(--warn)", "審理"),
        ("A3_不起訴或無罪確定", "var(--pos)", "無罪"),
        ("B_官方調查報告", "var(--info)", "聲請"),
    ]
    for i, y in enumerate(all_years):
        cx = pad_l + i * slot_w + slot_w / 2
        bx = cx - bar_w / 2
        tot = sum(year_tier[y].values())
        tip_parts = [f"{lbl} {year_tier[y][tk]}" for tk, _, lbl in tier_stack_order if year_tier[y][tk] > 0]
        tip_txt = f"{y} 年：{tot} 案（" + "・".join(tip_parts) + "）｜點擊下鑽檢視" if tot else f"{y} 年：0 案"
        if tot > 0:
            tl_parts.append(f'<g class="tl-bar" data-drill-year="{y}" data-tip="{html.escape(tip_txt)}" tabindex="0" role="button" aria-label="{html.escape(tip_txt)}">')
            # Invisible hit target for easy touch/click
            tl_parts.append(f'<rect x="{bx - 3:.1f}" y="{pad_t}" width="{bar_w + 6:.1f}" height="{plot_h}" fill="transparent"/>')
            cur_y = pad_t + plot_h
            for tk, col, _ in tier_stack_order:
                cnt = year_tier[y][tk]
                if cnt <= 0:
                    continue
                seg_h = max(3.0, (cnt / max_y_total) * plot_h)
                cur_y -= seg_h
                tl_parts.append(f'<rect x="{bx:.1f}" y="{cur_y:.1f}" width="{bar_w:.1f}" height="{seg_h:.1f}" rx="2" fill="{col}" opacity="0.9"/>')
            tl_parts.append(f'<text x="{cx:.1f}" y="{cur_y - 4:.1f}" text-anchor="middle" font-size="10" fill="var(--ink)" font-family="var(--font-mono)" font-weight="700">{tot}</text>')
            tl_parts.append("</g>")
        else:
            tl_parts.append(f'<rect x="{bx:.1f}" y="{pad_t + plot_h - 2}" width="{bar_w:.1f}" height="2" rx="1" fill="var(--tint)"/>')
        # Year tick label (show every 2 years or key years to prevent crowding)
        if y in (min_y, max_y, 2012, 2014, 2016, 2018, 2020, 2022, 2024, 2025, 2026) or len(all_years) <= 12:
            short_y = str(y) if y in (min_y, 2016, 2024, max_y) else f"'{str(y)[2:]}"
            tl_parts.append(f'<text x="{cx:.1f}" y="{tl_h - 10}" text-anchor="middle" font-size="10" fill="var(--muted)" font-family="var(--font-mono)">{short_y}</text>')

    timeline_svg = (
        f'<svg class="chart-svg" viewBox="0 0 {tl_w} {tl_h}" role="img" aria-label="2010至2026年度案件揭露與審理進度堆疊圖">'
        + "".join(tl_parts)
        + "</svg>"
    )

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
        ("馬時期 08–16", era_counts["2008-2016_馬時期"], "var(--era-ma)", 'data-drill-era="馬時期"'),
        ("蔡時期 16–24", era_counts["2016-2024_蔡時期"], "var(--era-tsai)", 'data-drill-era="蔡時期"'),
        ("賴時期 24–26", era_counts["2024-2026_賴時期"], "var(--era-lai)", 'data-drill-era="賴時期"'),
        ("跨時期", era_counts["跨時期"], "var(--era-cross)", 'data-drill-era="跨時期"'),
    ])

    # Structure Tab: Complete Dynamic Interactive Heatmap (ALL tactics × 4 eras)
    hm_eras = [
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
          <div class="chain-head"><strong>宗教／社團掩護 → 現役軍士官滲透鏈</strong><span>以媽祖交流、宮廟問事與政黨外圍接觸退／現役軍人</span></div>
          <div class="chain-track">
            {chain_node("2025", "國安局宮廟警示", "tone-warn", target_sig="SIG-2025-002")}
            <span class="cn-arr">→</span>
            {chain_node("2025", "屈宏義復康聯盟黨", "tone-warn", target_case="CASE-2025-008")}
            <span class="cn-arr">→</span>
            {chain_node("2026", "丁小琥媽祖交流網", "tone-warn", target_case="CASE-2026-007")}
            <span class="cn-arr">→</span>
            {chain_node("2026", "周宇平空軍上校案", "tone-warn", target_case="CASE-2026-008")}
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
        <div class="chain-item">
          <div class="chain-head"><strong>周泓旭關聯案系</strong><span>同案系對照：有罪確定 vs 無罪確定的法院舉證門檻</span></div>
          <div class="chain-track">
            {chain_node("2017", "吸收外交人員未遂(1年2月)", "tone-risk", target_case="CASE-2017-001")}
            <span class="cn-arr">↔</span>
            {chain_node("2018", "王炳忠等5人無罪確定", "tone-pos", target_case="CASE-2018-001")}
          </div>
        </div>
      </div>'''

    # Cases JSON payload (enriched with start_year, lag, disclosure_year for sorting & drawer timeline)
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
        cases_js.append(
            {
                "id": cid,
                "title": c.get("case_title", ""),
                "era_full": c.get("era_period", ""),
                "era": short_era(c.get("era_period", "")),
                "start_year": int(sy_raw) if sy_raw.isdigit() else None,
                "year": int(dy_str) if dy_str.isdigit() else None,
                "lag": lag_val,
                "date": dd_raw,
                "docket": c.get("docket_no", ""),
                "statutes": [s.strip() for s in (c.get("legal_statutes") or "").split(";") if s.strip()],
                "tactics": [t.strip() for t in (c.get("tactic_tags") or "").split(";") if t.strip()],
                "tier": c.get("evidence_tier", ""),
                "badge": b_txt,
                "tone": t_cls,
                "outcome": c.get("judicial_outcome", ""),
                "summary": c.get("summary_neutral", ""),
                "sources": [
                    {
                        "pub": s.get("publisher", ""),
                        "title": s.get("title", ""),
                        "date": s.get("published_date", ""),
                        "url": s.get("url", ""),
                    }
                    for s in s_list
                ],
            }
        )

    # Signals & Pending JSON payload (enables client-side search, split triage, and pagination!)
    signals_js = []
    for s in signals:
        sid = s.get("signal_id", "")
        ds = s.get("dispute_status", "")
        st_badge = "△ 爭議併陳" if ds == "disputed" else "○ 無罪／判決"
        st_cls = "tone-warn" if ds == "disputed" else "tone-pos"
        sdate = s.get("first_reported_date", "")
        era_key = "ma" if sdate < "2016-05-20" else ("tsai" if sdate < "2024-05-20" else "lai")
        pid = (s.get("promoted_case_id") or "").strip()
        signals_js.append(
            {
                "kind": "verified",
                "id": sid,
                "era": era_key,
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

    pending_auto_passed = 0
    pending_needs_review = 0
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
                "review_status": rs,
                "summary": summ,
                "counter": "",
                "source_url": p.get("url", ""),
                "counter_url": "",
                "promoted_case_id": "",
            }
        )

    ma_sig = sum(1 for s in signals if s.get("first_reported_date", "") < "2016-05-20")
    tsai_sig = sum(1 for s in signals if "2016-05-20" <= s.get("first_reported_date", "") < "2024-05-20")
    lai_sig = total_signals - ma_sig - tsai_sig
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
<meta name="description" content="TW-OSINT 2008–2026 台灣國安與滲透司法案件整合式情報分析看板，區分實證、推論與待驗，提供跨時期互動視覺化與多維案件檢索。">
<title>TW-OSINT 2008–2026 整合式情報看板 v6</title>
<link rel="icon" href="data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 32 32'%3E%3Crect width='32' height='32' rx='7' fill='%231B1A18'/%3E%3Cpath d='M8 22V10h4.5l3.5 6.8L19.5 10H24v12h-2.8v-7.6L17.4 22h-2.8l-3.8-7.6V22H8z' fill='%23F5F2EB'/%3E%3Ccircle cx='24.5' cy='8.5' r='3' fill='%239E3A20'/%3E%3C/svg%3E">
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
    --era-ma:#5D594F; --era-tsai:#2E596E; --era-lai:#1D5C3F; --era-cross:#9B8A72;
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
    --muted:#A7A297;
    --line:rgba(241,239,233,0.10);
    --line-strong:rgba(241,239,233,0.22);
    --shadow:0 2px 12px rgba(0,0,0,0.30);
    --risk:#E48468; --risk-bg:rgba(228,132,104,0.17);
    --pos:#72C89C;  --pos-bg:rgba(114,200,156,0.16);
    --warn:#E8B86A; --warn-bg:rgba(232,184,106,0.16);
    --info:#8CBAD6; --info-bg:rgba(140,186,214,0.17);
    --era-ma:#8F8A7E; --era-tsai:#7CA8C2; --era-lai:#6EBF95; --era-cross:#B8A488;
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
  @media(max-width:420px){{.tab-btn{{font-size:11.5px;padding:7px 2px;}}}}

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
  .kpi-top{{display:flex;align-items:center;justify-content:space-between;gap:4px;}}
  .kpi-lbl{{font-size:11.5px;color:var(--muted);font-weight:600;line-height:1.25;}}
  .kpi-go{{font-size:10.5px;color:var(--muted);opacity:0.75;white-space:nowrap;flex-shrink:0;transition:transform 0.15s;}}
  .kpi-card:hover .kpi-go{{transform:translateX(2px);opacity:1;color:var(--ink);}}
  @media(max-width:440px){{.kpi-card{{padding:12px 11px;}}.kpi-lbl{{font-size:11px;}}.kpi-go{{font-size:10px;}}}}
  .kpi-val{{font-family:var(--font-mono);font-size:clamp(26px,3.5vw,32px);font-weight:700;line-height:1.1;letter-spacing:-0.02em;font-variant-numeric:tabular-nums;}}
  .kpi-unit{{font-family:var(--font-sans);font-size:13px;font-weight:600;color:var(--muted);margin-left:3px;}}
  .kpi-meta{{font-size:11.5px;color:var(--muted);line-height:1.35;}}
  .kpi-meta strong{{color:var(--ink);font-weight:600;}}
  .kpi-foot{{font-family:var(--font-mono);font-size:10px;color:var(--muted);opacity:0.85;margin-top:2px;}}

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
  .chart-svg{{width:100%;height:auto;display:block;overflow:visible;}}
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
  .evo-grid{{display:grid;grid-template-columns:1fr;gap:10px;margin:12px 0 16px;}}
  @media(min-width:720px){{.evo-grid{{grid-template-columns:repeat(3,1fr);}}}}
  .evo-stage{{background:var(--surface-2);border:1px solid var(--line);border-radius:8px;padding:12px 13px;}}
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

  /* Structure Tab: Interactive Heatmap & Pair Bars */
  .hm-wrap{{overflow-x:auto;}}
  .hm-table{{width:100%;border-collapse:separate;border-spacing:4px;font-variant-numeric:tabular-nums;}}
  .hm-table th{{font-size:11.5px;color:var(--muted);font-weight:600;text-align:center;padding:4px;}}
  .hm-table th:first-child{{text-align:left;width:130px;}}
  .hm-col-btn, .hm-row-btn{{
    border:none;background:transparent;cursor:pointer;color:var(--ink);
    font-size:12px;font-weight:600;padding:3px 5px;border-radius:5px;transition:background 0.12s;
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
  .hm-zero{{background:var(--tint);color:var(--muted);opacity:0.55;font-weight:500;}}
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
  .filter-row{{display:flex;align-items:center;gap:8px;margin-bottom:7px;}}
  .filter-row:last-child{{margin-bottom:0;}}
  .f-label{{font-size:11px;font-weight:700;color:var(--muted);white-space:nowrap;min-width:34px;}}
  .pill-scroll{{display:flex;gap:6px;overflow-x:auto;padding:1px 0;scrollbar-width:none;flex:1;}}
  .pill-scroll::-webkit-scrollbar{{display:none;}}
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
  .r-meta{{font-family:var(--font-mono);font-size:11px;color:var(--muted);margin-top:3px;display:flex;flex-wrap:wrap;align-items:center;gap:5px;}}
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
  .src-box a{{color:var(--info);font-weight:600;text-decoration:none;display:block;margin-bottom:2px;}}
  .src-box a:hover{{text-decoration:underline;}}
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

  .audit{{margin-top:20px;padding-top:14px;border-top:1px solid var(--line);font-size:11.5px;color:var(--muted);text-align:center;line-height:1.65;}}
</style>
</head>
<body>
<div class="topbar">
  <div class="shell">
    <div class="top-row">
      <div class="app-title"><strong>TW-OSINT 2008–2026</strong><span>v6 · {built_ts}</span></div>
      <div class="top-actions">
        <span class="kbd-hint">/ 搜尋 · ←→ 切案 · Esc 關閉</span>
        <div class="theme-dots" role="group" aria-label="閱讀主題切換">
          <button type="button" class="t-btn active" data-theme-set="ivory">象</button>
          <button type="button" class="t-btn" data-theme-set="paper">紙</button>
          <button type="button" class="t-btn" data-theme-set="vinyl">黑</button>
        </div>
      </div>
    </div>
    <nav class="tabs" role="tablist" aria-label="情報看板主分頁">
      <button type="button" class="tab-btn active" role="tab" aria-selected="true" data-tab="overview">總覽</button>
      <button type="button" class="tab-btn" role="tab" aria-selected="false" data-tab="insight">洞見</button>
      <button type="button" class="tab-btn" role="tab" aria-selected="false" data-tab="structure">結構</button>
      <button type="button" class="tab-btn" role="tab" aria-selected="false" data-tab="cases">案件 {total_cases}</button>
      <button type="button" class="tab-btn" role="tab" aria-selected="false" data-tab="signals">訊號 {sig_tab_total}</button>
    </nav>
  </div>
</div>

<main class="shell">
  <!-- TAB 1: OVERVIEW -->
  <section id="panel-overview" class="panel active" role="tabpanel">
    <div class="hero-head">
      <h1 class="headline">滲透樣態從軍情洩密，擴散至政黨與基層金流</h1>
      <div class="sub-line">已核實 <strong>{total_cases} 案</strong>（{total_sources} 筆原始來源）與 {total_signals} 則查證訊號橫跨三任政府；點擊任一指標卡、年表長條或比例區塊皆可直接下鑽對應案件。</div>
    </div>

    <div class="insight-strip">
      <span class="ep-tag ep-fact">● 實證</span>平均發案至定讞／揭露落差 <strong>{avg_lag} 年</strong>（中位數 {med_lag} 年）；賴時期仍有 <strong>{lai_a2} 案（全庫 {a2} 案）審理中</strong>，解讀時須留意右截斷效應，不可直接與早期比定讞率。
    </div>

    <!-- Interactive KPI Cards -->
    <div class="kpi-grid">
      <button type="button" class="kpi-card" data-drill-reset="1">
        <div class="kpi-top"><span class="kpi-lbl">主幹司法／官方案件</span><span class="kpi-go">看全部 ›</span></div>
        <div class="kpi-val">{total_cases}<span class="kpi-unit">案</span></div>
        <div class="kpi-meta">馬 <strong>{era_counts["2008-2016_馬時期"]}</strong> · 蔡 <strong>{era_counts["2016-2024_蔡時期"]}</strong> · 賴 <strong>{era_counts["2024-2026_賴時期"]}</strong> · 跨 <strong>{era_counts["跨時期"]}</strong></div>
        <div class="kpi-foot">{total_sources} 筆查證來源 · {built_date}</div>
      </button>

      <button type="button" class="kpi-card" data-drill-tier="A1_判刑定讞">
        <div class="kpi-top"><span class="kpi-lbl">判刑定讞（A1）</span><span class="kpi-go">篩定讞 ›</span></div>
        <div class="kpi-val" style="color:var(--risk);">{a1_pct}%</div>
        <div class="kpi-meta">共 <strong>{a1} 案</strong>確定・另收 <strong>{a3} 案</strong>無罪／不起訴</div>
        <div class="kpi-foot">A1 中位數刑度 {sent_med} 年（含 {life_cnt} 案無期）</div>
      </button>

      <button type="button" class="kpi-card" data-drill-q="退役">
        <div class="kpi-top"><span class="kpi-lbl">涉退役背景占比</span><span class="kpi-go">篩退役 ›</span></div>
        <div class="kpi-val">{retired_pct}%</div>
        <div class="kpi-meta"><strong>{retired_cases} 案</strong>涉退役軍官・<strong>{active_mil_cnt} 案</strong>涉現役軍士官</div>
        <div class="kpi-foot">軍種涵蓋：{branch_summary}</div>
      </button>

      <button type="button" class="kpi-card" data-drill-sort="lag_desc">
        <div class="kpi-top"><span class="kpi-lbl">平均潛伏＋審理跨距</span><span class="kpi-go">按跨距排 ›</span></div>
        <div class="kpi-val" style="color:var(--warn);">{avg_lag}<span class="kpi-unit">年</span></div>
        <div class="kpi-meta">最長 <strong>{max_lag} 年</strong>・缺官方字號 {missing_docket}/{total_cases} 案</div>
        <div class="kpi-foot">IQR {lag_q1:.1f}–{lag_q3:.1f} 年 · 品質稽核指標</div>
      </button>
    </div>

    <!-- Interactive Annual Timeline Chart -->
    <div class="card">
      <div class="card-head">
        <div class="c-title">2010–2026 年度案件揭露與審理進度時間軸</div>
        <div class="c-sub">點擊任一年份長條 → 下鑽檢視該年案件</div>
      </div>
      {timeline_svg}
      <div class="tl-legend">
        <span><i class="dot" style="background:var(--risk);"></i>定讞 A1 ({a1})</span>
        <span><i class="dot" style="background:var(--warn);"></i>審理中 A2 ({a2})</span>
        <span><i class="dot" style="background:var(--pos);"></i>無罪／不起訴 A3 ({a3})</span>
        <span><i class="dot" style="background:var(--info);"></i>官方聲請 B ({b_cnt})</span>
      </div>
      <div class="c-note">視覺解讀：2024–2026 年揭露案數顯著上升，同時琥珀色（審理中 A2）占比提高，直觀呈現「近期起訴多、尚未三審定讞」的時間落差結構。</div>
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
          <div class="prop-lbl">時期分布（三任政府與跨時期）</div>
          {era_prop_html}
        </div>
        <div class="c-note">註：本庫同步收錄定讞、審理中與無罪確定案件，確保正反兩端平衡對照。</div>
      </div>

      <div class="card">
        <div class="card-head">
          <div class="c-title">官方母體基準線（規模對照）</div>
          <div class="c-sub">非同口徑・僅供參考</div>
        </div>
        <table class="ledger" style="font-size:12.5px;">
          <thead><tr><th>口徑與來源</th><th class="num">關鍵數字</th><th class="num">截至</th></tr></thead>
          <tbody>
            <tr class="click-row" data-drill-reset="1">
              <td><strong>本庫逐案精選</strong><br><span class="mono-sm">公開司法案彙整</span></td>
              <td class="num mono-cell"><strong>{total_cases} 案</strong></td>
              <td class="num mono-sm">{built_date}</td>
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

    <div class="card">
      <div class="c-title" style="margin-bottom:6px;">深度分析導航</div>
      <button type="button" class="jump-btn" data-jump-tab="insight"><div><div class="j-main">跨案實體關聯鏈、Fisher 檢定與中共戰略推估</div><div class="j-sub">4 條可點擊演化鏈 · 2008–2026 演化 → 2027–2028 四大觀測指標</div></div><span class="j-go">看洞見 ›</span></button>
      <button type="button" class="jump-btn" data-jump-tab="structure"><div><div class="j-main">完整 8 手法 × 4 時期互動熱圖與共現組合</div><div class="j-sub">情報＋組織 {intel_org_cnt} 案 · 介選＋社團 {elec_org_cnt} 案 · 補齊媒體認知與黑幫外圍</div></div><span class="j-go">看結構 ›</span></button>
      <button type="button" class="jump-btn" data-jump-tab="signals"><div><div class="j-main">查證爭議訊號與 AI 回填待審分流</div><div class="j-sub">已查證訊號 {total_signals} 則 · 自動回填待人工複核 {total_pending} 則（支援搜尋與分頁）</div></div><span class="j-go">看 {sig_tab_total} 則 ›</span></button>
    </div>
  </section>

  <!-- TAB 2: INSIGHTS & STRATEGIC ASSESSMENT -->
  <section id="panel-insight" class="panel" role="tabpanel">
    <div class="ep-filter-bar">
      <div>
        <h2 class="headline" style="font-size:clamp(19px,2.8vw,23px);margin-bottom:3px;">跨時期演化鏈、統計檢定與戰略推估</h2>
        <div class="sub-line">每段判斷均依證據強度分層標記，避免將合理推論誤寫為法院已認定事實。</div>
      </div>
      <div class="pill-scroll" style="flex:0 1 auto;" role="group" aria-label="知識論證據層級篩選">
        <button type="button" class="pill ep-pill active" data-ep-filter="all">全部層級</button>
        <button type="button" class="pill ep-pill" data-ep-filter="fact">● 僅看實證</button>
        <button type="button" class="pill ep-pill" data-ep-filter="infer">◐ 看推論</button>
        <button type="button" class="pill ep-pill" data-ep-filter="hyp">◇ 看待驗</button>
      </div>
    </div>

    <div class="card">
      <div class="card-head">
        <div class="c-title">4 條跨時期關鍵實體演化鏈</div>
        <div class="c-sub">點擊任一節點 → 直接開啟案件詳情或爭議訊號</div>
      </div>
      {chains_html}
      <div class="c-note">箭頭 <code>→</code> 表時序延續、<code>⇢</code> 表延伸未定讞爭議訊號、<code>↔</code> 表同案系有罪／無罪舉證門檻對照。</div>
    </div>

    <!-- Structured Strategic Assessment -->
    <div class="card">
      <div class="card-head">
        <div class="c-title">中共對台滲透與灰色地帶戰略推估（2008–2026 演化 → 2027–2028 觀測）</div>
        <div class="c-sub">點擊下方實證指標膠囊 → 立即檢視對應案例</div>
      </div>

      <div class="evo-grid" data-ep-group="fact">
        <div class="evo-stage">
          <div class="evo-yr">PHASE 1 · 2008–2016（馬時期 n={len(ma_grp)}）</div>
          <div class="evo-title">高階軍情單點滲透期</div>
          <div class="evo-desc">以退役將校、軍情局與軍購人脈為核心（高門檻、長潛伏）；公開案中「社團滲透」與「介選金流」均為 0 案。</div>
        </div>
        <div class="evo-stage">
          <div class="evo-yr">PHASE 2 · 2016–2024（蔡時期 n={era_counts["2016-2024_蔡時期"]}）</div>
          <div class="evo-title">統戰外圍與法制反制期</div>
          <div class="evo-desc">滲透面外溢至政黨、同鄉／婦聯社團與基層招待旅遊；2018 國安法修法與 2020 反滲透法生效後，金流與組織鏈開始曝露。</div>
        </div>
        <div class="evo-stage">
          <div class="evo-yr">PHASE 3 · 2024–2026（賴時期 n={era_counts["2024-2026_賴時期"]}）</div>
          <div class="evo-title">基層債務圍獵與認知前置期</div>
          <div class="evo-desc">現役基層士官兵債務吸收、投降心戰影片預錄、宮廟／里長據點與廣播網媒白手套同步浮現，金流轉向地下匯兌與虛擬貨幣。</div>
        </div>
      </div>

      <div class="strat-pills" data-ep-group="fact">
        <button type="button" class="metric-chip" data-drill-q="現役">現役軍士官 <strong>{active_mil_cnt} 案</strong> ↗</button>
        <button type="button" class="metric-chip" data-drill-q="放款">債務／放款誘吸 <strong>{debt_cnt} 案</strong> ↗</button>
        <button type="button" class="metric-chip" data-drill-q="投降">投降／心戰拍片 <strong>{surrender_cnt} 案</strong> ↗</button>
        <button type="button" class="metric-chip" data-drill-q="里長">宮廟／里長脈絡 <strong>{temple_village_cnt} 案</strong> ↗</button>
        <button type="button" class="metric-chip" data-drill-tactic="地下匯兌">地下匯兌 <strong>{underground_cnt} 案</strong> ↗</button>
        <button type="button" class="metric-chip" data-drill-q="虛擬貨幣">虛擬貨幣 <strong>{crypto_cnt} 案</strong> ↗</button>
        <button type="button" class="metric-chip" data-drill-tactic="媒體認知">媒體認知 <strong>{media_cog_cnt} 案</strong> ↗</button>
      </div>

      <div class="pillar-grid">
        <div class="pillar-card" data-ep-group="infer">
          <span class="ep-tag ep-infer">◐ 推論一｜軍事降維與心戰前置</span>
          <h4>從「獵捕高階將領」轉向「基層債務圍獵＋心戰素材預錄」</h4>
          <p>近年鎖定缺錢現役士官兵（如李慧馨案、臥龍會案、憲兵211營案），除刺探公務文書外，反覆要求著軍服持五星旗拍投降片；推估目的在累積<strong>危機期間快速瓦解軍民士氣的認知作戰彈藥</strong>，並測試基地與關鍵設施周邊內應節點。</p>
        </div>
        <div class="pillar-card" data-ep-group="infer">
          <span class="ep-tag ep-infer">◐ 推論二｜全社會代理人與法律邊界戰</span>
          <h4>以「正常交流」掩護基層滲透，善用民主司法高舉證門檻</h4>
          <p>透過台商、商圈、退軍協會、政黨外圍與宮廟／里長落地招待，以極低單點成本鋪設全台節點。因境外指示跨國舉證困難，法務部統計反滲透法定罪確定率僅約 <strong>3.94%</strong>（本庫亦收錄 <strong>{a3} 案無罪／不起訴</strong>），形成刻意在灰色地帶運作的不對稱優勢。</p>
        </div>
        <div class="pillar-card" data-ep-group="infer">
          <span class="ep-tag ep-infer">◐ 推論三｜金流斷點與反偵查迭代</span>
          <h4>現金交款 → 地下匯兌 → 虛擬貨幣／互助標會</h4>
          <p>資金鏈從早期旅行社與現金，演化為地下匯兌大額入台（丁小琥逾 1112 萬、張孟崇 7400 萬）、小額加密貨幣給付（桃園士官案、盛礎纓案）乃至提議以「標會」規避追查，顯示對岸資金管道持續針對台灣檢調追查進行反偵查微調。</p>
        </div>
        <div class="pillar-card" data-ep-group="hyp">
          <span class="ep-tag ep-hyp">◇ 2027–2028 四大推估與反證界線</span>
          <h4>選舉認知戰升級・海巡與半導體外溢・微型化吸收</h4>
          <p>① 隨 2028 大選逼近，介選可能由招待旅遊轉向「在地主播／網紅／電台白手套＋假民調＋AI 內容」；② 海巡、資通電及半導體供應鏈人才已成新目標；③ 債務／加密貨幣呈現單案金額縮小、頻率升高趨勢；④ 全庫仍有 <strong>{a2} 案審理中</strong>，須嚴守無罪推定，且不可將合法民間／宗教交流一概視為滲透。</p>
        </div>
      </div>
    </div>

    <div class="grid-2">
      <div class="card">
        <div class="card-head">
          <div class="c-title">量化統計與 Fisher 顯著性檢定</div>
          <div class="c-sub">馬 n={len(ma_grp)} vs 蔡＋賴 n={len(post_grp)}</div>
        </div>
        <div class="insight-strip" style="margin-bottom:10px;font-size:12.5px;">
          <span class="ep-tag ep-fact">● 中位數</span>潛伏＋審理跨距中位數 <strong>{med_lag} 年</strong>（IQR {lag_q1:.1f}–{lag_q3:.1f}）；A1 有限有期徒刑中位數 <strong>{sent_med} 年</strong>（IQR {sent_q1:.2f}–{sent_q3:.2f}，另含 {life_cnt} 案無期）。
        </div>
        <div class="table-scroll">
          <table class="ledger" style="font-size:12.5px;">
            <thead><tr><th>檢定項目（點擊下鑽）</th><th class="num">馬 → 蔡賴</th><th class="num">雙尾 p 值</th></tr></thead>
            <tbody>{fisher_table_html}</tbody>
          </table>
        </div>
        <div class="c-note">註：雙尾 Fisher 精確檢定屬探索性證據（非隨機抽樣母體），用於檢驗結構變化是否超越小樣本隨機波動。</div>
      </div>

      <div class="card">
        <div class="c-title" style="margin-bottom:10px;">核心分析洞察（分層檢核）</div>
        <div class="ins-row" data-ep-group="fact"><span class="ep-tag ep-fact">● 實證</span><strong>軍情退役是最大單一脆弱點：</strong>{total_cases} 案中有 <strong>{retired_cases} 案（{retired_pct}%）</strong>明載退役背景（軍種提及：{branch_summary}）；「情報蒐集＋發展組織」共現達 <strong>{intel_org_cnt} 案</strong>。</div>
        <div class="ins-row" data-ep-group="fact"><span class="ep-tag ep-fact">● 實證</span><strong>執法工具擴散至金流、政黨與基層：</strong>馬時期 {ma_soc_elec} 案涉社團／介選；蔡時期 <strong>{tsai_soc} 案</strong>、賴時期 <strong>{lai_soc} 案</strong>（跨時期 <strong>{cross_soc} 案</strong>）涉社團滲透，並啟用 <code>反滲透法</code>（{anti_inf_cnt}案）、<code>洗錢防制法</code>（{aml_cnt}案）、<code>憲法訴訟法</code>（{const_cnt}案）。</div>
        <div class="ins-row" data-ep-group="infer"><span class="ep-tag ep-infer">◐ 推論</span><strong>案件外擴 ≠ 單純滲透暴增：</strong>反映接觸面延伸至政黨、宮廟、里長與民間社團，同時也受 2018 國安法修法與 2020 反滲透法生效後<strong>執法密度提高</strong>影響。</div>
        <div class="ins-row" data-ep-group="infer"><span class="ep-tag ep-infer">◐ 推論</span><strong>審理週期造成統計錯覺：</strong>平均跨距達 <strong>{avg_lag} 年</strong>（最長 {max_lag} 年），賴時期仍有 <strong>{lai_a2} 案審理中</strong>，屬時間截斷偏誤，不宜誤讀為定罪率下滑。</div>
        <div class="ins-row" data-ep-group="hyp"><span class="ep-tag ep-hyp">◇ 待驗</span><strong>三大關鍵觀測點：</strong>① 統促黨解散案憲法法庭裁決；② 宮廟／里長案最高法院對反滲透法主觀犯意舉證標準；③ 補齊 <strong>{missing_docket} 案（{missing_docket_pct}%）</strong>司法院官方字號。</div>
      </div>
    </div>
  </section>

  <!-- TAB 3: STRUCTURE & CROSS-FILTER MATRIX -->
  <section id="panel-structure" class="panel" role="tabpanel">
    <div class="insight-strip">
      <span class="ep-tag ep-infer">◐ 互動下鑽</span>熱圖已補齊全庫 <strong>{len(all_tactics_sorted)} 種手法</strong>（含過去遺漏之「媒體認知」與「黑幫外圍」）。<strong>點擊任一非零色塊</strong>，即可直接帶著「時期＋手法」雙重條件進入案件庫。
    </div>
    <div class="grid-2-asym">
      <div class="card">
        <div class="card-head">
          <div class="c-title">時期 × 手法交叉熱圖（{len(all_tactics_sorted)} 手法全覽）</div>
          <div class="c-sub">點擊格子＝雙維篩選</div>
        </div>
        {heatmap_html}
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
        <table class="ledger" style="font-size:13px;">
          <thead><tr><th>時期（小計）</th><th class="num">定讞 A1</th><th class="num">審理 A2</th><th class="num">無罪 A3</th><th class="num">官方聲請 B</th></tr></thead>
          <tbody>
            {era_tier_table_html}
          </tbody>
        </table>
      </div>
      <div class="c-note">註：B 級官方聲請目前為內政部向憲法法庭聲請解散中華統一促進黨案（<code>CASE-2026-001</code>）。</div>
    </div>
  </section>

  <!-- TAB 4: CASES LEDGER -->
  <section id="panel-cases" class="panel" role="tabpanel">
    <div class="insight-strip">
      <span class="ep-tag ep-fact">● 多維檢索</span>支援<strong>時期 × 層級 × 手法 × 關鍵字</strong>自由疊加篩選；點擊任一案件列開啟右側詳情抽屜（支援 <code>←</code> <code>→</code> 連續閱覽與引用複製）。
    </div>

    <div class="controls-bar">
      <div class="search-wrap">
        <input id="case-search" class="search-input" type="search" placeholder="搜尋案名、案號、法條或人物（按 / 快速聚焦，例：退役、反滲透法、宮廟、里長、臥龍會）" aria-label="搜尋案件">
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
        <span class="f-label">時期</span>
        <div class="pill-scroll">
          <button type="button" class="pill era-pill active" data-era="all">全部 <span class="pill-n">{total_cases}</span></button>
          <button type="button" class="pill era-pill" data-era="馬時期">馬時期 <span class="pill-n">{era_counts["2008-2016_馬時期"]}</span></button>
          <button type="button" class="pill era-pill" data-era="蔡時期">蔡時期 <span class="pill-n">{era_counts["2016-2024_蔡時期"]}</span></button>
          <button type="button" class="pill era-pill" data-era="賴時期">賴時期 <span class="pill-n">{era_counts["2024-2026_賴時期"]}</span></button>
          <button type="button" class="pill era-pill" data-era="跨時期">跨時期 <span class="pill-n">{era_counts["跨時期"]}</span></button>
        </div>
      </div>
      <div class="filter-row">
        <span class="f-label">層級</span>
        <div class="pill-scroll">
          <button type="button" class="pill tier-pill active" data-tier="all">全部</button>
          <button type="button" class="pill tier-pill" data-tier="A1_判刑定讞">● 定讞 <span class="pill-n">{a1}</span></button>
          <button type="button" class="pill tier-pill" data-tier="A2_起訴或審理中">◐ 審理中 <span class="pill-n">{a2}</span></button>
          <button type="button" class="pill tier-pill" data-tier="A3_不起訴或無罪確定">○ 無罪 <span class="pill-n">{a3}</span></button>
          <button type="button" class="pill tier-pill" data-tier="B_官方調查報告">■ 聲請 <span class="pill-n">{b_cnt}</span></button>
        </div>
      </div>
      <div class="filter-row">
        <span class="f-label">手法</span>
        <div class="pill-scroll">
          <button type="button" class="pill tactic-pill active" data-tactic="all">全部手法</button>
          {tactic_filter_pills}
        </div>
      </div>
    </div>

    <div id="active-chips" class="active-chips" aria-live="polite"></div>

    <div class="card" style="padding:10px 16px;">
      <table class="ledger">
        <thead><tr><th>案件、時期與手法標籤</th><th class="col-st">層級</th><th class="col-n">來源</th></tr></thead>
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
  </section>

  <!-- TAB 5: SIGNALS & PENDING TRIAGE -->
  <section id="panel-signals" class="panel" role="tabpanel">
    <div class="insight-strip">
      <span class="ep-tag ep-hyp">◇ 嚴格分流</span>本分頁區隔<strong>「已人工查證之爭議／補充訊號（{total_signals} 則）」</strong>與<strong>「AI 自動回填待人工複核新訊（{total_pending} 則）」</strong>；升格案件均附直達按鈕，避免重複統計。
    </div>

    <div class="controls-bar">
      <div class="search-wrap">
        <input id="sig-search" class="search-input" type="search" placeholder="搜尋訊號標題、媒體、地區或關鍵字（例：宮廟、里長、統促黨、臥龍會）" aria-label="搜尋訊號">
        <button type="button" id="sig-search-clear" class="search-clear" aria-label="清除訊號搜尋">×</button>
      </div>
    </div>

    <div class="filter-block">
      <div class="filter-row">
        <span class="f-label">分流</span>
        <div class="pill-scroll">
          <button type="button" class="pill sig-pill active" data-sig-filter="all">全部 <span class="pill-n">{sig_tab_total}</span></button>
          <button type="button" class="pill sig-pill" data-sig-filter="verified">✓ 已查證訊號 <span class="pill-n">{total_signals}</span></button>
          <button type="button" class="pill sig-pill" data-sig-filter="pending">◇ 待審新訊 <span class="pill-n">{total_pending}</span></button>
          <button type="button" class="pill sig-pill" data-sig-filter="auto_passed">引文通過 <span class="pill-n">{pending_auto_passed}</span></button>
          <button type="button" class="pill sig-pill" data-sig-filter="needs_review">待人工核對 <span class="pill-n">{pending_needs_review}</span></button>
          <button type="button" class="pill sig-pill" data-sig-filter="lai">賴時期 <span class="pill-n">{lai_sig}</span></button>
          <button type="button" class="pill sig-pill" data-sig-filter="tsai">蔡時期 <span class="pill-n">{tsai_sig}</span></button>
          <button type="button" class="pill sig-pill" data-sig-filter="ma">馬時期 <span class="pill-n">{ma_sig}</span></button>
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
  </section>

  <footer class="audit">
    人本互動設計檢核 v6：總覽→下鑽→詳情全鏈路聯動 ✓ ｜ 8 手法完整熱圖 ✓ ｜ 實證／推論／待驗即時切換 ✓ ｜ 查證訊號與待審新訊分流分頁 ✓ ｜ 桌機 1040px＋手機 375px 適配 ✓<br>
    建置：{built_ts} · cases_all_v4 ({total_cases}) · sources_all_v4 ({total_sources}) · signals_all_v2 ({total_signals}) · pending ({total_pending})
  </footer>
</main>

<!-- Case Detail Drawer -->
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
    <span class="pill-badge" id="d-badge"></span>
    <h3 id="d-title"></h3>
    <div class="r-meta" id="d-meta"></div>
  </div>
  <div class="d-sec" id="d-lag-wrap">
    <div class="d-lbl">潛伏與審理跨距</div>
    <div class="lag-bar" id="d-lag-bar"></div>
  </div>
  <div class="d-sec"><div class="d-lbl">司法結果 / 目前狀態</div><div id="d-outcome" style="font-size:14px;font-weight:700;line-height:1.5;"></div></div>
  <div class="d-sec"><div class="d-lbl">中性案情摘要</div><p id="d-summary" style="font-size:13.5px;line-height:1.68;"></p></div>
  <div class="d-sec"><div class="d-lbl">案號與適用法條（點擊法條可篩選同類案）</div><div id="d-docket" class="mono-sm" style="margin-bottom:7px;"></div><div class="d-chips" id="d-statutes"></div></div>
  <div class="d-sec"><div class="d-lbl">滲透手法標籤（點擊標籤可篩選同類案）</div><div class="d-chips" id="d-tactics"></div></div>
  <div class="d-sec"><div class="d-lbl">原始查證來源</div><div id="d-sources"></div></div>
  <div class="d-sec" id="d-related-sec"><div class="d-lbl">同脈絡關聯案件（依共享手法與時期）</div><div id="d-related"></div></div>
</aside>

<div class="tooltip" id="tooltip" role="tooltip"></div>
<div class="toast" id="toast" role="status" aria-live="polite"></div>

<script>
const CASES = {safe_json_for_script(cases_js)};
const SIGNALS = {safe_json_for_script(signals_js)};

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
document.querySelectorAll('.jump-btn').forEach(btn => btn.addEventListener('click', () => switchTab(btn.dataset.jumpTab)));

// ---- Insight Epistemic Filter ----
document.querySelectorAll('.ep-pill').forEach(btn => btn.addEventListener('click', () => {{
  const f = btn.dataset.epFilter;
  document.querySelectorAll('.ep-pill').forEach(b => b.classList.toggle('active', b === btn));
  document.querySelectorAll('[data-ep-group]').forEach(el => {{
    el.style.display = (f === 'all' || el.dataset.epGroup === f) ? '' : 'none';
  }});
}}));

// ---- Multi-Dimensional Case State ----
const caseState = {{
  era: 'all',
  tier: 'all',
  tactics: [], // supports 1 or 2 simultaneous tactics (e.g. co-occurrence drilldown!)
  year: null,
  q: '',
  sort: 'date_desc',
  page: 1,
  showAll: false,
}};
const CASE_PAGE_SIZE = 12;

function resetCaseFilters() {{
  caseState.era = 'all';
  caseState.tier = 'all';
  caseState.tactics = [];
  caseState.year = null;
  caseState.q = '';
  caseState.page = 1;
  syncCaseUI();
  renderCaseTable();
}}

function drillToCases(opts = {{}}) {{
  caseState.era = opts.era || 'all';
  caseState.tier = opts.tier || 'all';
  caseState.tactics = opts.tactics ? [...opts.tactics] : (opts.tactic ? [opts.tactic] : []);
  caseState.year = opts.year ? Number(opts.year) : null;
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
  document.querySelectorAll('.tier-pill').forEach(b => b.classList.toggle('active', b.dataset.tier === caseState.tier));
  document.querySelectorAll('.tactic-pill').forEach(b => {{
    const t = b.dataset.tactic;
    b.classList.toggle('active', t === 'all' ? caseState.tactics.length === 0 : caseState.tactics.includes(t));
  }});

  // Active filter chips bar
  const chips = [];
  if (caseState.era !== 'all') chips.push({{k:'era', lbl:`時期：${{caseState.era}}`}});
  if (caseState.tier !== 'all') chips.push({{k:'tier', lbl:`層級：${{caseState.tier.split('_')[1] || caseState.tier}}`}});
  caseState.tactics.forEach(t => chips.push({{k:'tactic:' + t, lbl:`手法：${{t}}`}}));
  if (caseState.year) chips.push({{k:'year', lbl:`揭露年份：${{caseState.year}}`}});
  if (caseState.q.trim()) chips.push({{k:'q', lbl:`關鍵字：「${{caseState.q.trim()}}」`}});

  const bar = document.getElementById('active-chips');
  if (chips.length) {{
    bar.classList.add('show');
    bar.innerHTML = `<span style="color:var(--info);font-weight:700;">已套用條件：</span>` +
      chips.map(ch => `<button type="button" class="a-chip" data-remove-chip="${{esc(ch.k)}}">${{esc(ch.lbl)}} <span>×</span></button>`).join('') +
      `<button type="button" class="reset-btn" id="btn-reset-all">清除全部</button>`;
    bar.querySelectorAll('[data-remove-chip]').forEach(btn => btn.addEventListener('click', () => {{
      const k = btn.dataset.removeChip;
      if (k === 'era') caseState.era = 'all';
      else if (k === 'tier') caseState.tier = 'all';
      else if (k === 'year') caseState.year = null;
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
  const list = CASES.filter(c => {{
    if (caseState.era !== 'all' && c.era !== caseState.era) return false;
    if (caseState.tier !== 'all' && c.tier !== caseState.tier) return false;
    if (caseState.year && c.year !== caseState.year) return false;
    for (const t of caseState.tactics) {{
      if (!c.tactics.includes(t)) return false;
    }}
    if (q) {{
      const hay = (c.id + ' ' + c.title + ' ' + c.docket + ' ' + c.summary + ' ' + c.outcome + ' ' + c.statutes.join(' ') + ' ' + c.tactics.join(' ')).toLowerCase();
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
      const lagTxt = c.lag !== null ? ` · 跨距 ${{c.lag}} 年` : '';
      const tacsHtml = c.tactics.slice(0, 3).map(t => `<span class="micro-tag">${{esc(t)}}</span>`).join('');
      tr.innerHTML =
        `<td><div class="r-title">${{esc(c.title)}}</div>` +
        `<div class="r-meta"><span>${{esc(c.era)}}</span><span>·</span><span>${{esc(c.date)}}</span><span>${{lagTxt}}</span></div>` +
        `<div class="r-tacs">${{tacsHtml}}</div></td>` +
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
document.querySelectorAll('.tier-pill').forEach(b => b.addEventListener('click', () => {{
  caseState.tier = b.dataset.tier; caseState.page = 1; syncCaseUI(); renderCaseTable();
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
document.querySelectorAll('[data-drill-year]').forEach(el => {{
  const run = () => drillToCases({{year: el.dataset.drillYear}});
  el.addEventListener('click', run);
  el.addEventListener('keydown', e => {{ if (e.key === 'Enter' || e.key === ' ') {{ e.preventDefault(); run(); }} }});
}});
document.querySelectorAll('[data-drill-tactics]').forEach(el => el.addEventListener('click', () => {{
  drillToCases({{tactics: el.dataset.drillTactics.split('|')}});
}}));
document.querySelectorAll('[data-drill-era],[data-drill-tier],[data-drill-tactic],[data-drill-q],[data-drill-sort]').forEach(el => {{
  if (el.dataset.drillYear || el.dataset.drillTactics || el.dataset.drillReset) return;
  el.addEventListener('click', () => drillToCases({{
    era: el.dataset.drillEra || 'all',
    tier: el.dataset.drillTier || 'all',
    tactic: el.dataset.drillTactic || '',
    q: el.dataset.drillQ || '',
    sort: el.dataset.drillSort || undefined,
  }}));
}});

// ---- Signals & Pending Triage (Search + Split + Pagination) ----
const sigState = {{ filter: 'all', q: '', page: 1 }};
const SIG_PAGE_SIZE = 10;

function getFilteredSignals() {{
  const q = sigState.q.trim().toLowerCase();
  return SIGNALS.filter(s => {{
    const f = sigState.filter;
    if (f === 'verified' && s.kind !== 'verified') return false;
    if (f === 'pending' && s.kind !== 'pending') return false;
    if (f === 'auto_passed' && !(s.kind === 'pending' && s.review_status === 'auto_passed')) return false;
    if (f === 'needs_review' && !(s.kind === 'pending' && s.review_status !== 'auto_passed')) return false;
    if (['ma', 'tsai', 'lai'].includes(f) && s.era !== f) return false;
    if (q) {{
      const hay = (s.id + ' ' + s.category + ' ' + s.title + ' ' + (s.raw_title || '') + ' ' + s.summary + ' ' + s.counter).toLowerCase();
      if (!hay.includes(q)) return false;
    }}
    return true;
  }});
}}

function renderSignals() {{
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
      const revBadge = s.review_status === 'auto_passed'
        ? '<span class="pill-badge tone-pos mini-badge">✓ 引文核對通過</span>'
        : '<span class="pill-badge tone-info mini-badge">◇ 待人工核對</span>';
      const rawLine = s.raw_title ? `<div class="mono-sm" style="margin-bottom:6px;">原標：${{esc(s.raw_title)}}</div>` : '';
      const linkHtml = s.source_url ? `<a href="${{esc(s.source_url)}}" target="_blank" rel="noopener">檢視原文 ↗</a>` : '';
      return `<article class="sig-card is-pending">
        <div class="sig-top">
          <span class="mono-sm">AI 回填待審 · ${{esc(s.category)}} · ${{esc(s.date)}}</span>
          <div class="sig-badges"><span class="pill-badge ${{s.tone}} mini-badge">${{esc(s.badge)}}</span>${{revBadge}}</div>
        </div>
        <h3>${{esc(s.title)}}</h3>
        ${{rawLine}}
        <p style="font-size:13px;color:var(--ink);margin-bottom:9px;line-height:1.58;">${{esc(s.summary)}}</p>
        <div class="sig-foot"><div class="sig-links">${{linkHtml}}</div><span class="mono-sm">${{esc(s.id)}}</span></div>
      </article>`;
    }}).join('');
    box.querySelectorAll('[data-open-case]').forEach(btn => btn.addEventListener('click', () => openDrawer(btn.dataset.openCase)));
  }}
  document.getElementById('sig-pg-info').textContent = `第 ${{sigState.page}} / ${{totalPages}} 頁（共 ${{total}} 則）`;
  document.getElementById('sig-prev').disabled = sigState.page <= 1;
  document.getElementById('sig-next').disabled = sigState.page >= totalPages;
}}

document.querySelectorAll('.sig-pill').forEach(btn => btn.addEventListener('click', () => {{
  sigState.filter = btn.dataset.sigFilter; sigState.page = 1;
  document.querySelectorAll('.sig-pill').forEach(b => b.classList.toggle('active', b === btn));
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

// Open specific verified signal from Entity Chain
document.querySelectorAll('[data-open-sig]').forEach(btn => btn.addEventListener('click', () => {{
  const sid = btn.dataset.openSig;
  sigState.filter = 'verified'; sigState.q = sid; sigState.page = 1;
  document.getElementById('sig-search').value = sid;
  document.getElementById('sig-search-clear').classList.add('show');
  document.querySelectorAll('.sig-pill').forEach(b => b.classList.toggle('active', b.dataset.sigFilter === 'verified'));
  renderSignals();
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
  document.getElementById('d-title').textContent = c.title;
  document.getElementById('d-meta').textContent = `${{c.id}} · ${{c.era_full}} · 揭露 ${{c.date}}`;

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
  document.getElementById('d-docket').textContent = c.docket ? `案號：${{c.docket}}` : '案號：公開報導未載明官方字號';

  document.getElementById('d-statutes').innerHTML = c.statutes.map(s =>
    `<button type="button" class="chip-btn" data-chip-q="${{esc(s)}}">${{esc(s)}} ↗</button>`
  ).join('');
  document.getElementById('d-tactics').innerHTML = c.tactics.map(t =>
    `<button type="button" class="chip-btn" data-chip-tactic="${{esc(t)}}">${{esc(t)}} ↗</button>`
  ).join('');
  document.getElementById('d-sources').innerHTML = c.sources.map(s =>
    `<div class="src-box"><a href="${{esc(s.url)}}" target="_blank" rel="noopener">${{esc(s.title)}} ↗</a><span class="mono-sm">${{esc(s.pub)}} · ${{esc(s.date)}}</span></div>`
  ).join('') || '<div class="mono-sm">尚無附加連結</div>';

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
  drawer.scrollTop = 0;
  history.replaceState(null, '', `#tab=${{activeTab}}&case=${{encodeURIComponent(id)}}`);
}}

function closeDrawer() {{
  drawer.classList.remove('open');
  backdrop.classList.remove('open');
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
  const cite = `[${{c.id}}] ${{c.title}}（${{c.era_full}}，揭露：${{c.date}}，狀態：${{c.outcome}}${{c.docket ? '，案號：' + c.docket : ''}}）`;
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
    print(f"[DONE] 已自動重建 {OUT_MAIN} 與 {OUT_INDEX}（v6｜{total_cases} 案 / {total_sources} 來源 / {total_signals} 訊號 / {total_pending} 待審）")


if __name__ == "__main__":
    main()
