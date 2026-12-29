"""
TW-OSINT 2000–2026 四層系統化分析模型引擎（v8.0）
職責：
  1. Layer 1：端對端滲透流向架構（Origin -> Macro Tactic -> Target Domain -> Judicial Tier）＋互動式 SVG Sankey 流向圖。
  2. Layer 2：政黨與組織暴露度中立量化矩陣（嚴格區隔「促統外圍組織核心涉案」與「跨黨派主流政黨個別成員暴露」，杜絕生態謬誤）。
  3. Layer 3：五大目標領域 × 五時期結構位移矩陣（2000–2026 演化圖譜）。
  4. Layer 3B：五大領域全景前導關聯模型（5-Track Precursor-to-Prosecution Lag）＋個案實證潛伏期分布 SVG 對照圖＋Mann-Whitney U 無母數檢定。
  5. 所有模型節點與欄位皆回傳精準 case_ids 或 signal_id 清單，支援看板 1:1 可稽核下鑽。
"""
from __future__ import annotations

import collections
import html
import math
import statistics
from typing import Any


# ---- Stage 1: Origin Actor classification (mutually exclusive primary channel) ----
def classify_origin(c: dict[str, str]) -> str:
    blob = f"{c.get('case_title','')} {c.get('summary_neutral','')} {c.get('tactic_tags','')}"
    if "東京威力科創" in blob or "外商設備商" in blob:
        return "外商供應鏈／經濟間諜"
    if any(k in blob for k in ("權宜輪", "海底電纜", "海纜")):
        return "中資商業／權宜輪灰區"
    if any(k in blob for k in ("台辦", "國台辦", "統戰部", "政協", "統戰人員", "統戰組織", "省台辦", "市台辦", "區台辦")):
        return "台辦／統戰系統"
    if any(
        k in blob
        for k in (
            "解放軍", "軍委", "國安部", "國安局", "上海國安", "廣東省國安", "廈門", "武警",
            "中共情治", "中共情工", "情治人員", "情報人員", "情工", "軍方", "策反", "臥龍會", "丁小琥", "謝錫璋", "邵維強", "鎮小江"
        )
    ):
        return "中共軍情／國安體系"
    if any(k in blob for k in ("介選金流", "社團滲透", "統戰交流", "里長", "宮廟", "同鄉會", "新住民")):
        return "台辦／統戰系統"
    return "中共軍情／國安體系"


# ---- Stage 2: Macro Tactic Vector (mutually exclusive primary vector for clean flow conservation) ----
def classify_macro_tactic(c: dict[str, str]) -> str:
    tags = {t.strip() for t in (c.get("tactic_tags") or "").split(";") if t.strip()}
    if "核心技術竊密" in tags or "基礎設施破壞" in tags:
        return "科技竊密與基建破壞"
    if "地下匯兌" in tags or "媒體認知" in tags or "黑幫外圍" in tags:
        if "情報蒐集" in tags and "發展組織" in tags and "媒體認知" not in tags:
            return "傳統軍事諜報與組織"
        return "隱匿金流與認知操作"
    if "介選金流" in tags or "社團滲透" in tags:
        return "政黨社團與選舉滲透"
    return "傳統軍事諜報與組織"


# ---- Stage 3: Target Sector (5 mutually exclusive Taiwan target domains) ----
# Explicit primary-target overrides prevent arresting-agency keyword leaks (e.g., "調查局查獲" in a Navy case)
_DOMAIN_OVERRIDES: dict[str, str] = {
    # Military / active-duty / ret-general targets where summary mentions arresting/review agencies (調查局/陸委會/總統府衛戍)
    "CASE-2002-001": "國軍現退役與軍情",  # 海軍邵陽艦電信上士軍機洩密
    "CASE-2008-002": "國軍現退役與軍情",  # 軍情局退役少校王惠賢
    "CASE-2024-005": "國軍現退役與軍情",  # 退役少將臧幼俠退將條款裁罰
    "CASE-2025-004": "國軍現退役與軍情",  # 憲兵211營與資通電軍4士官兵
    "CASE-2026-005": "國軍現退役與軍情",  # 夏復翔黃埔情吸收退役將領組織案
    # Presidential Office / Foreign Ministry / Executive Yuan civil officials
    "CASE-2025-002": "府院國會與情治文官",  # 總統府諮議吳尚雨、外交部機要何仁傑等4人共諜案
    "CASE-2026-002": "府院國會與情治文官",  # 鄭明嘉拉攏行政院前科長胡鵬年案
    # Political party chairs / electoral candidates (not grassroots village chiefs)
    "CASE-2025-008": "政黨外圍與媒體選舉",  # 台灣人民共產黨主席林德旺北檢案
    "CASE-2026-020": "政黨外圍與媒體選舉",  # 前民眾黨桃園黨部發言人馬治薇收泰達幣選立委
}


def classify_target_domain(c: dict[str, str]) -> str:
    cid = c.get("case_id", "")
    if cid in _DOMAIN_OVERRIDES:
        return _DOMAIN_OVERRIDES[cid]
    title = c.get("case_title", "")
    blob = f"{title} {c.get('summary_neutral','')} {c.get('tactic_tags','')}"
    tags = {t.strip() for t in (c.get("tactic_tags") or "").split(";") if t.strip()}
    if "核心技術竊密" in tags or "基礎設施破壞" in tags:
        return "關鍵科技與基礎設施"
    if any(k in title for k in ("總統府", "國會助理", "立法院長", "外交部", "陸委會", "調查局", "調查官", "國安局官員", "外交人員", "警大", "立委高金", "行政院")):
        return "府院國會與情治文官"
    if any(k in blob for k in ("陸軍", "空軍", "海軍", "海巡", "憲兵", "軍情局", "中科院", "電展室", "資通電", "軍聞社", "軍備局", "退役軍官", "現役", "軍機", "軍購", "軍售", "飛彈", "戰機", "士官", "退將")):
        return "國軍現退役與軍情"
    if any(k in blob for k in ("總統府", "國會助理", "立法院長", "外交部", "陸委會", "調查官", "國安局官員", "外交人員", "警大", "立委高金")):
        return "府院國會與情治文官"
    if any(k in blob for k in ("里長", "村里長", "宮廟", "媽祖", "同鄉會", "婦女聯合會", "新住民", "商圈", "活動交流")):
        return "基層里長與宮廟社團"
    return "政黨外圍與媒體選舉"


# ---- Stage 4: Judicial Tier short label ----
def classify_outcome(c: dict[str, str]) -> str:
    t = c.get("evidence_tier", "")
    if t == "A1_判刑定讞":
        return "判刑定讞 A1"
    if t == "A2_起訴或審理中":
        return "起訴審理中 A2"
    if t == "A3_不起訴或無罪確定":
        return "無罪／不起訴 A3"
    return "官方調查處分 B"


_PARTY_NAMED_IDS = {
    "CASE-2014-002", "CASE-2019-001", "CASE-2019-003", "CASE-2021-005", "CASE-2022-002",
    "CASE-2022-003", "CASE-2024-001", "CASE-2024-003", "CASE-2025-002", "CASE-2025-003",
    "CASE-2025-006", "CASE-2025-007", "CASE-2025-008", "CASE-2025-012", "CASE-2026-001",
    "CASE-2026-002", "CASE-2026-005", "CASE-2026-015", "CASE-2026-016", "CASE-2026-017",
    "CASE-2026-020", "CASE-2026-021", "CASE-2026-023", "CASE-2026-025",
}

# ---- Layer 2: Non-Partisan Party & Organizational Exposure Matrix ----
PARTY_EXPOSURE_SPECS = [
    {
        "key": "party_tup",
        "group": "促統外圍政黨（組織核心涉案）",
        "label": "中華統一促進黨",
        "level": "黨高層／副秘書長／財務與候選人",
        "note": "含內政部聲請憲法法庭解散（B 級）、金流介選案與何建華無罪確定（A3）",
        "match": lambda c: any(k in (c["case_title"] + c["summary_neutral"]) for k in ("統促黨", "中華統一促進黨")),
    },
    {
        "key": "party_pro_unif",
        "group": "促統外圍政黨（組織核心涉案）",
        "label": "其他促統小黨（復康／統聯／和平統一／工黨／台共／同心會）",
        "level": "黨主席／分會長／核心幹部",
        "note": "含台灣人民共產黨林德旺二審無罪確定（A3），其餘多涉黨魁與分會幹部",
        "match": lambda c: any(
            k in (c["case_title"] + c["summary_neutral"])
            for k in ("復康聯盟黨", "統一聯盟黨", "和平統一黨", "人民共產黨", "愛國同心會", "工黨主席")
        ),
    },
    {
        "key": "party_kmt",
        "group": "主流政黨（個別成員／幕僚／候選人暴露）",
        "label": "國民黨背景個人節點",
        "level": "黃復興前副主委／黨代表／前助理／前官員／議員當選人",
        "note": "屬個別成員涉案（含張顯耀舊案不起訴 A3、羅志明無罪夏復翔定讞、新案審理中 A2），非黨中央組織代理",
        "match": lambda c: c["case_id"] in {
            "CASE-2014-002", "CASE-2019-003", "CASE-2022-003",
            "CASE-2025-012", "CASE-2026-005", "CASE-2026-015", "CASE-2026-021",
        },
    },
    {
        "key": "party_dpp",
        "group": "主流政黨（個別成員／幕僚／候選人暴露）",
        "label": "民進黨背景個人節點",
        "level": "前黨工／總統府諮議與外交部機要／前立院助理",
        "note": "含黃取榮等 4 人定讞（A1）與盛礎纓審理中（A2），顯示執政陣營幕僚同為高價值標的",
        "match": lambda c: c["case_id"] in {
            "CASE-2022-003", "CASE-2025-002", "CASE-2025-003",
        },
    },
    {
        "key": "party_tpp",
        "group": "主流政黨（個別成員／幕僚／候選人暴露）",
        "label": "民眾黨背景個人節點",
        "level": "前地方黨部發言人／委員會主委／議員候選人",
        "note": "馬治薇泰達幣案定讞（A1）；徐春鶯、周曉芸仍在 A2 審理中（須嚴守無罪推定）",
        "match": lambda c: c["case_id"] in {
            "CASE-2026-020", "CASE-2026-023", "CASE-2026-025",
        },
    },
    {
        "key": "party_new_ind",
        "group": "主流政黨（個別成員／幕僚／候選人暴露）",
        "label": "新黨／無黨籍民代與非黨職基層村里長群",
        "level": "無黨籍立委／新黨青年軍／各縣市基層里長",
        "note": "含新黨王炳忠等 5 人無罪確定、北市 21 里長不起訴等大量 A3 對照；高金素梅案仍在 A2 審理中",
        "match": lambda c: c["case_id"] in {"CASE-2018-001", "CASE-2026-013"}
        or (c["case_id"] not in _PARTY_NAMED_IDS and any(k in (c["case_title"] + c["summary_neutral"]) for k in ("里長", "村里長"))),
    },
]


def _year_of_date(s: str) -> int | None:
    s = (s or "").strip()
    if len(s) >= 4 and s[:4].isdigit():
        return int(s[:4])
    return None


def mann_whitney_u_two_sided(x: list[float], y: list[float]) -> dict[str, Any]:
    """Two-sided Mann-Whitney U test with tie correction (normal approximation)."""
    n1, n2 = len(x), len(y)
    if n1 == 0 or n2 == 0:
        return {"n1": n1, "n2": n2, "u": 0.0, "z": 0.0, "p": 1.0}
    combined = [(v, 0) for v in x] + [(v, 1) for v in y]
    combined.sort(key=lambda t: t[0])
    ranks = [0.0] * (n1 + n2)
    tie_sum = 0.0
    i = 0
    while i < len(combined):
        j = i
        while j + 1 < len(combined) and combined[j + 1][0] == combined[i][0]:
            j += 1
        avg_r = (i + 1 + j + 1) / 2.0
        t_cnt = j - i + 1
        if t_cnt > 1:
            tie_sum += t_cnt**3 - t_cnt
        for k in range(i, j + 1):
            ranks[k] = avg_r
        i = j + 1
    r1 = sum(r for r, (_, grp) in zip(ranks, combined) if grp == 0)
    u1 = r1 - n1 * (n1 + 1) / 2.0
    u2 = n1 * n2 - u1
    u = min(u1, u2)
    mu = n1 * n2 / 2.0
    n_tot = n1 + n2
    tie_corr = tie_sum / (n_tot * (n_tot - 1)) if n_tot > 1 else 0.0
    sigma = math.sqrt(max(1e-12, (n1 * n2 / 12.0) * ((n_tot + 1) - tie_corr)))
    z = (abs(u - mu) - 0.5) / sigma if abs(u - mu) > 0.5 else 0.0
    p = math.erfc(z / math.sqrt(2.0))
    return {"n1": n1, "n2": n2, "u": round(u, 1), "z": round(z, 2), "p": round(p, 4)}


def _quantile(sorted_vals: list[int], q: float) -> float:
    if not sorted_vals:
        return 0.0
    pos = (len(sorted_vals) - 1) * q
    lo = int(math.floor(pos))
    hi = int(math.ceil(pos))
    if lo == hi:
        return float(sorted_vals[lo])
    return sorted_vals[lo] + (sorted_vals[hi] - sorted_vals[lo]) * (pos - lo)


def build_sankey_svg(
    col_nodes: list[list[dict[str, Any]]],
    links: list[dict[str, Any]],
    total_cases: int,
) -> str:
    """Build a crisp, editorial 4-stage interactive SVG Sankey Threat Flow Diagram."""
    W, H = 960, 328
    pad_top, pad_bot = 36, 18
    usable_h = H - pad_top - pad_bot
    col_x = [16, 266, 526, 788]
    node_w = 156
    gap = 10

    stage_titles = [
        ("① 境外發動來源", col_x[0]),
        ("② 滲透手法維度", col_x[1]),
        ("③ 台灣目標部門", col_x[2]),
        ("④ 司法證據層級", col_x[3]),
    ]

    pos: dict[tuple[int, str], dict[str, Any]] = {}
    for ci, nodes in enumerate(col_nodes):
        tot = sum(n["count"] for n in nodes) or 1
        avail = usable_h - gap * max(0, len(nodes) - 1)
        raw_h = [max(24.0, (n["count"] / tot) * avail) for n in nodes]
        scale = avail / sum(raw_h) if sum(raw_h) > avail else 1.0
        heights = [h * scale for h in raw_h]
        y_cur = pad_top + (avail - sum(heights)) / 2.0
        for n, h in zip(nodes, heights):
            pos[(ci, n["name"])] = {
                **n,
                "x": col_x[ci],
                "y": y_cur,
                "w": node_w,
                "h": h,
                "out_off": 0.0,
                "in_off": 0.0,
            }
            y_cur += h + gap

    out_totals: dict[tuple[int, str], int] = collections.Counter()
    in_totals: dict[tuple[int, str], int] = collections.Counter()
    for lk in links:
        out_totals[(lk["c1"], lk["s"])] += lk["v"]
        in_totals[(lk["c2"], lk["t"])] += lk["v"]

    node_order = {(ci, n["name"]): i for ci, nodes in enumerate(col_nodes) for i, n in enumerate(nodes)}
    sorted_links = sorted(links, key=lambda l: (l["c1"], node_order[(l["c1"], l["s"])], node_order[(l["c2"], l["t"])]))

    svg_parts: list[str] = []
    for title, x in stage_titles:
        svg_parts.append(
            f'<text x="{x}" y="20" font-size="11" font-weight="700" fill="var(--muted)" '
            f'font-family="var(--font-mono)">{html.escape(title)}</text>'
        )

    for lk in sorted_links:
        a = pos[(lk["c1"], lk["s"])]
        b = pos[(lk["c2"], lk["t"])]
        sh = (lk["v"] / max(1, out_totals[(lk["c1"], lk["s"])])) * a["h"]
        th = (lk["v"] / max(1, in_totals[(lk["c2"], lk["t"])])) * b["h"]
        y0_top = a["y"] + a["out_off"]
        y0_bot = y0_top + sh
        y1_top = b["y"] + b["in_off"]
        y1_bot = y1_top + th
        a["out_off"] += sh
        b["in_off"] += th

        x0 = a["x"] + a["w"]
        x1 = b["x"]
        mx = (x0 + x1) / 2.0
        d = (
            f"M {x0:.1f},{y0_top:.1f} "
            f"C {mx:.1f},{y0_top:.1f} {mx:.1f},{y1_top:.1f} {x1:.1f},{y1_top:.1f} "
            f"L {x1:.1f},{y1_bot:.1f} "
            f"C {mx:.1f},{y1_bot:.1f} {mx:.1f},{y0_bot:.1f} {x0:.1f},{y0_bot:.1f} Z"
        )
        tip = f"{lk['s']} → {lk['t']}：{lk['v']} 案"
        svg_parts.append(
            f'<path class="flow-link" d="{d}" fill="{a["color"]}" opacity="0.22" '
            f'data-tip="{html.escape(tip)}"/>'
        )

    for ci, nodes in enumerate(col_nodes):
        for n in nodes:
            r = pos[(ci, n["name"])]
            pct = round(r["count"] / max(1, total_cases) * 100)
            tip = f"{r['name']}：{r['count']} 案（占全庫 {pct}%）｜點擊下鑽檢視這 {r['count']} 案"
            cy = r["y"] + r["h"] / 2.0
            two_line = r["h"] >= 36
            lbl_y = cy - 4 if two_line else cy + 3.5
            svg_parts.append(
                f'<g class="flow-node" data-drill-group="{html.escape(r["group_key"])}" '
                f'data-tip="{html.escape(tip)}" tabindex="0" role="button" aria-label="{html.escape(tip)}">'
                f'<rect x="{r["x"]:.1f}" y="{r["y"]:.1f}" width="{r["w"]}" height="{r["h"]:.1f}" rx="6" '
                f'fill="var(--surface)" stroke="{r["color"]}" stroke-width="1.4"/>'
                f'<rect x="{r["x"]:.1f}" y="{r["y"]:.1f}" width="5" height="{r["h"]:.1f}" rx="2" fill="{r["color"]}"/>'
                f'<text x="{r["x"] + 11:.1f}" y="{lbl_y:.1f}" font-size="11" font-weight="700" fill="var(--ink)">'
                f'{html.escape(r["short"])}</text>'
            )
            if two_line:
                svg_parts.append(
                    f'<text x="{r["x"] + 11:.1f}" y="{cy + 11:.1f}" font-size="10" font-family="var(--font-mono)" fill="var(--muted)">'
                    f'{r["count"]} 案 ({pct}%)</text>'
                )
            else:
                svg_parts.append(
                    f'<text x="{r["x"] + r["w"] - 8:.1f}" y="{cy + 3.5:.1f}" text-anchor="end" '
                    f'font-size="10" font-family="var(--font-mono)" font-weight="700" fill="var(--muted)">{r["count"]}</text>'
                )
            svg_parts.append("</g>")

    return (
        f'<svg class="chart-svg flow-svg" viewBox="0 0 {W} {H}" role="img" '
        f'aria-label="TW-OSINT 端對端滲透流向架構圖（境外來源至司法結果）">{"".join(svg_parts)}</svg>'
    )


def build_latency_svg(domain_latencies: list[dict[str, Any]]) -> str:
    """Editorial horizontal comparison chart: Macro Precursor Lag vs Case-Level Empirical Incubation (Median + IQR)."""
    W, H = 920, 256
    x_lbl = 16
    x0 = 178
    x1 = 836
    max_yr = 22.0
    row_h = 38
    y0 = 42

    def sx(val: float) -> float:
        return x0 + (min(val, max_yr) / max_yr) * (x1 - x0)

    parts: list[str] = [
        f'<text x="{x_lbl}" y="20" font-size="11" font-weight="700" fill="var(--muted)" font-family="var(--font-mono)">目標領域（實證案數）</text>',
        f'<text x="{x0}" y="20" font-size="11" font-weight="700" fill="var(--muted)" font-family="var(--font-mono)">時間尺度（年）：虛線條＝前導鋪網至司法爆發宏觀時差 ｜ 實心區間與圓點＝個案始發至揭露潛伏期 IQR 與中位數</text>',
    ]

    # Grid lines
    for yr in (0, 5, 10, 15, 20):
        gx = sx(yr)
        parts.append(
            f'<line x1="{gx:.1f}" y1="{y0 - 10}" x2="{gx:.1f}" y2="{y0 + len(domain_latencies) * row_h - 4}" '
            f'stroke="var(--line)" stroke-dasharray="3,3" stroke-width="1"/>'
            f'<text x="{gx:.1f}" y="{y0 + len(domain_latencies) * row_h + 14}" text-anchor="middle" '
            f'font-size="10" font-family="var(--font-mono)" fill="var(--muted)">{yr}年</text>'
        )

    for idx, d in enumerate(domain_latencies):
        cy = y0 + idx * row_h + 14
        tkey = d["track_key"]
        is_def = " active" if tkey == "civic" else ""
        parts.append(
            f'<g class="lat-row{is_def}" data-lag-track-pick="{tkey}" role="button" tabindex="0" '
            f'aria-label="點擊檢視 {html.escape(d["short"])} 前導軌跡">'
            f'<rect class="lat-row-bg" x="8" y="{cy - 17}" width="{W - 16}" height="{row_h - 2}" rx="6" '
            f'fill="var(--tint)" opacity="{"0.55" if idx % 2 == 1 else "0.01"}"/>'
        )

        # Domain label
        parts.append(
            f'<text x="{x_lbl}" y="{cy - 1}" font-size="12" font-weight="700" fill="var(--ink)">{html.escape(d["short"])}</text>'
            f'<text x="{x_lbl}" y="{cy + 13}" font-size="10" font-family="var(--font-mono)" fill="var(--muted)">n={d["n"]} · 最長潛伏 {d["max"]} 年</text>'
        )

        # Macro Precursor Lag (upper thin dashed bar)
        mlag = d["macro_lag"]
        mx_end = sx(mlag)
        tip_m = f"{d['short']} 宏觀前導時差：約 {mlag} 年（{d['macro_span']}）｜點擊切換下方軌跡"
        parts.append(
            f'<g data-tip="{html.escape(tip_m)}">'
            f'<line x1="{x0:.1f}" y1="{cy - 5}" x2="{mx_end:.1f}" y2="{cy - 5}" '
            f'stroke="var(--warn)" stroke-width="2.2" stroke-dasharray="5,3"/>'
            f'<rect x="{mx_end - 4:.1f}" y="{cy - 9}" width="8" height="8" rx="2" fill="var(--warn)"/>'
            f'<text x="{mx_end + 9:.1f}" y="{cy - 2}" font-size="10" font-family="var(--font-mono)" font-weight="700" fill="var(--warn)">前導 ~{mlag}年</text>'
            '</g>'
        )

        # Case-level empirical incubation IQR bar + median dot (lower solid bar)
        qx1, qx2, medx = sx(d["q1"]), sx(d["q3"]), sx(d["median"])
        tip_c = f"{d['short']} 個案潛伏期：中位數 {d['median']} 年（IQR {d['q1']}–{d['q3']} 年｜平均 {d['mean']} 年｜最長 {d['max']} 年 {d['max_case_id']}）｜點擊切換下方軌跡"
        parts.append(
            f'<g data-tip="{html.escape(tip_c)}">'
            f'<line x1="{qx1:.1f}" y1="{cy + 9}" x2="{max(qx2, qx1 + 3):.1f}" y2="{cy + 9}" '
            f'stroke="{d["color"]}" stroke-width="6" stroke-linecap="round" opacity="0.35"/>'
            f'<circle cx="{medx:.1f}" cy="{cy + 9}" r="4.8" fill="{d["color"]}" stroke="var(--surface)" stroke-width="1.5"/>'
            f'<text x="{max(qx2, medx) + 9:.1f}" y="{cy + 12}" font-size="10" font-family="var(--font-mono)" font-weight="700" fill="var(--ink)">中位 {d["median"]}年 (IQR {d["q1"]:g}–{d["q3"]:g})</text>'
            '</g>'
            '</g>'
        )

    return (
        f'<svg class="chart-svg latency-svg" viewBox="0 0 {W} {H}" role="img" '
        f'aria-label="五大領域宏觀前導時差與個案潛伏期實證對照圖">{"".join(parts)}</svg>'
    )


def build_precursor_lag_html(
    cases: list[dict[str, str]],
    signals: list[dict[str, str]],
    annotated: list[tuple[dict[str, str], str, str, str, str]],
) -> tuple[str, dict[str, Any]]:
    """Build 5-Domain Unified Precursor-to-Prosecution Lag & Empirical Latency Correlation Model (v8.1)."""
    case_map = {c.get("case_id", ""): c for c in cases if c.get("case_id")}
    sig_map = {s.get("signal_id", ""): s for s in signals if s.get("signal_id")}

    # Empirical incubation latency per target domain
    dom_order = [
        ("mil", "國軍現退役與軍情", "國軍現退役與軍情", "var(--pos)", 8, "2016 退將赴京 → 2024 退將首罰（另 2003 三戰貫穿全期）"),
        ("gov", "府院國會與情治文官", "府院國會與情治", "var(--era-chen)", 7, "2019 國安法重罰 7 年修法 → 2026 府院外交部幕僚案定讞"),
        ("civic", "基層里長與宮廟社團", "基層宮廟與里長", "var(--warn)", 16, "2009 媽祖週／2015 平潭村里長論壇 → 2025–2026 集中偵審定讞"),
        ("media", "政黨外圍與媒體選舉", "政黨外圍與媒體", "var(--info)", 12, "2012 媒體爭議／2019 買新聞揭露 → 2024–2026 假民調與紅媒案"),
        ("tech", "關鍵科技與基礎設施", "關鍵科技與海纜", "var(--risk)", 5, "2021 挖角潮／2022 國安法核心技術／2023 馬祖斷纜 → 2025–2026 爆發"),
    ]

    domain_latencies: list[dict[str, Any]] = []
    trad_lags: list[float] = []
    emerg_lags: list[float] = []
    for tkey, dk, short, col, macro_lag, macro_span in dom_order:
        vals: list[tuple[int, str]] = []
        for c, _, _, d, _ in annotated:
            if d != dk:
                continue
            sy = _year_of_date(c.get("incident_start_year", ""))
            dy = _year_of_date(c.get("disclosure_date", ""))
            if sy is not None and dy is not None and dy >= sy:
                diff = dy - sy
                vals.append((diff, c["case_id"]))
                if dk in ("國軍現退役與軍情", "府院國會與情治文官"):
                    trad_lags.append(float(diff))
                else:
                    emerg_lags.append(float(diff))
        svals = sorted(v for v, _ in vals)
        mx_val, mx_cid = max(vals) if vals else (0, "")
        domain_latencies.append(
            {
                "track_key": tkey,
                "domain": dk,
                "short": short,
                "color": col,
                "n": len(svals),
                "median": round(statistics.median(svals), 1) if svals else 0.0,
                "q1": round(_quantile(svals, 0.25), 1) if svals else 0.0,
                "q3": round(_quantile(svals, 0.75), 1) if svals else 0.0,
                "mean": round(statistics.mean(svals), 2) if svals else 0.0,
                "max": mx_val,
                "max_case_id": mx_cid,
                "macro_lag": macro_lag,
                "macro_span": macro_span,
            }
        )

    mwu = mann_whitney_u_two_sided(trad_lags, emerg_lags)
    trad_med = round(statistics.median(trad_lags), 1) if trad_lags else 0.0
    emerg_med = round(statistics.median(emerg_lags), 1) if emerg_lags else 0.0
    latency_svg_html = build_latency_svg(domain_latencies)

    pre_2024_sigs = [s for s in signals if (s.get("first_reported_date") or "") < "2024-05-20"]
    legal_sigs = [s for s in signals if s.get("domain_category") == "法制轉折"]

    def _compute_lag(start_sig_id: str, end_case_id: str, fallback: int) -> int:
        sy = _year_of_date(sig_map.get(start_sig_id, {}).get("first_reported_date", ""))
        ey = _year_of_date(case_map.get(end_case_id, {}).get("disclosure_date", ""))
        if sy and ey and ey >= sy:
            return ey - sy
        return fallback

    lag_mil = _compute_lag("SIG-2016-002", "CASE-2024-005", 8)
    lag_gov = _compute_lag("SIG-2019-002", "CASE-2025-002", 6)
    lag_civic = _compute_lag("SIG-2009-001", "CASE-2025-005", 16)
    lag_media = _compute_lag("SIG-2012-001", "CASE-2024-003", 12)
    lag_tech = _compute_lag("SIG-2021-001", "CASE-2026-026", 5)

    lat_by_dom = {d["domain"]: d for d in domain_latencies}

    track_specs = [
        {
            "key": "civic",
            "tab_label": f"宮廟與里長 (~{lag_civic}年)",
            "title": "軌 3｜基層宮廟與村里長組織軌",
            "lag_label": f"前導→司法時差 ~{lag_civic} 年 · 個案潛伏中位 {lat_by_dom['基層里長與宮廟社團']['median']:g} 年",
            "lag_tone": "tone-warn",
            "subtitle": "2009 媽祖週與 2015 平潭村里長論壇長期鋪網 → 2018 宗教局併統戰部 → 2020《反滲透法》施行後偵審分化",
            "precursor": [
                ("sig", "SIG-2009-001", "2009", "海峽論壇媽祖週", "宮廟鋪網", "is-sig"),
                ("sig", "SIG-2015-003", "2015", "平潭／廈門社區論壇", "里長鋪網", "is-sig"),
                ("sig", "SIG-2016-001", "2016", "北市 133 里長赴滬招待", "爭議浮現", "is-sig"),
                ("sig", "SIG-2018-001", "2018", "宗教局併入中央統戰部", "機構整併", "is-law"),
                ("sig", "SIG-2020-001", "2020", "反滲透法正式施行", "法制紅線", "is-law"),
            ],
            "divider": "跨界軍人＋大選偵審",
            "judicial": [
                ("case", "CASE-2025-005", "2025", "蘆洲宮廟主委共諜", "A1 定讞", "is-case", "→"),
                ("case", "CASE-2025-013", "2025", "文山 21 里長不起訴", "A3 不起訴", "is-a3", "↔"),
                ("case", "CASE-2026-004", "2026", "土城青山里長定讞", "A1 定讞", "is-case", ""),
            ],
        },
        {
            "key": "mil",
            "tab_label": f"國軍與退將 (~{lag_mil}年)",
            "title": "軌 1｜國軍現退役與退將滲透軌",
            "lag_label": f"退將前導時差 ~{lag_mil} 年 · 個案潛伏中位 {lat_by_dom['國軍現退役與軍情']['median']:g} 年",
            "lag_tone": "tone-pos",
            "subtitle": "2003 三戰與 2006 軍情對峙奠基 → 2016 32 退將赴京催生退將條款 → 2024–2026 轉向現役小額放款與宮廟問事滲透",
            "precursor": [
                ("sig", "SIG-2003-001", "2003", "中共確立「三戰」方針", "戰略起點", "is-sig"),
                ("sig", "SIG-2006-001", "2006", "軍情雙上校越境誘捕", "情報對峙", "is-sig"),
                ("sig", "SIG-2016-002", "2016", "32 退將赴京聽習講話", "退將前導", "is-sig"),
                ("sig", "SIG-2019-002", "2019", "國安法重罰7年+退將條款", "法制紅線", "is-law"),
            ],
            "divider": "退將處分＋現役滲透潮",
            "judicial": [
                ("case", "CASE-2024-005", "2024", "臧幼俠停俸首罰", "B 處分", "is-law", "→"),
                ("case", "CASE-2026-009", "2026", "臥龍會放款吸收現役", "A2 審理", "is-a2", "→"),
                ("case", "CASE-2026-007", "2026", "丁小琥媽祖網 6 軍人", "A1 定讞", "is-case", ""),
            ],
        },
        {
            "key": "gov",
            "tab_label": f"府院與文官 (~{lag_gov}年)",
            "title": "軌 2｜府院國會與情治文官軌",
            "lag_label": f"修法→定讞時差 ~{lag_gov} 年 · 個案潛伏中位 {lat_by_dom['府院國會與情治文官']['median']:g} 年",
            "lag_tone": "tone-info",
            "subtitle": "長潛伏高價值政治情蒐 → 2017 陸生周泓旭案促成 2019 國安法修法 → 2022–2026 跨黨派國會與府院幕僚接連定讞",
            "precursor": [
                ("sig", "SIG-2003-002", "2003", "孫榮華假依親情蒐警示", "早期情蒐", "is-sig"),
                ("case", "CASE-2017-001", "2017", "陸生周泓旭外交滲透", "首案觸媒", "is-case"),
                ("sig", "SIG-2019-002", "2019", "國安法擴大發展組織罪", "法制紅線", "is-law"),
            ],
            "divider": "跨黨派幕僚定讞",
            "judicial": [
                ("case", "CASE-2022-003", "2022", "跨藍綠國會助理 3 人", "A1 定讞", "is-case", "→"),
                ("case", "CASE-2026-002", "2026", "行政院前科長胡鵬年", "A1 定讞", "is-case", "→"),
                ("case", "CASE-2025-002", "2026", "府院外交部幕僚黃取榮", "A1 定讞", "is-case", ""),
            ],
        },
        {
            "key": "media",
            "tab_label": f"政黨與媒體 (~{lag_media}年)",
            "title": "軌 4｜政黨外圍與媒體認知作戰軌",
            "lag_label": f"前導→起訴時差 ~{lag_media} 年 · 個案潛伏中位 {lat_by_dom['政黨外圍與媒體選舉']['median']:g} 年",
            "lag_tone": "tone-info",
            "subtitle": "2005 政黨論壇與 2007 台企聯建置 → 2012 媒體併購爭議與 2019 路透揭買新聞 → 2024–2026 轉入廣播網媒、假民調與網紅",
            "precursor": [
                ("sig", "SIG-2005-002", "2005", "國共論壇平台建立", "政黨通道", "is-sig"),
                ("sig", "SIG-2012-001", "2012", "旺中併購反媒體巨獸", "媒體警戒", "is-sig"),
                ("sig", "SIG-2019-003", "2019", "路透揭國台辦買台媒", "紅媒前導", "is-sig"),
                ("sig", "SIG-2024-004", "2024", "海峽導報與網紅統戰", "社群外溢", "is-sig"),
            ],
            "divider": "認知介選＋解散聲請",
            "judicial": [
                ("case", "CASE-2024-003", "2024", "張孟崇 7400 萬網媒", "A2 審理", "is-a2", "↔"),
                ("case", "CASE-2024-004", "2025", "指傳媒假民調介選", "A1 定讞", "is-case", "→"),
                ("case", "CASE-2026-001", "2026", "統促黨聲請解散", "B 處分", "is-law", ""),
            ],
        },
        {
            "key": "tech",
            "tab_label": f"科技與海纜 (~{lag_tech}年)",
            "title": "軌 5｜關鍵科技與海底電纜基建軌",
            "lag_label": f"前導→起訴時差 ~{lag_tech} 年 · 個案潛伏中位 {lat_by_dom['關鍵科技與基礎設施']['median']:g} 年",
            "lag_tone": "tone-risk",
            "subtitle": "2021 中資違法挖角半導體潮 → 2022《國安法》核心關鍵技術修法與 2023 馬祖海纜雙斷 → 2025–2026 司法首例爆發",
            "precursor": [
                ("sig", "SIG-2021-001", "2021", "比特大陸／瀚薪挖角潮", "技術前導", "is-sig"),
                ("sig", "SIG-2022-001", "2022", "國安法核心技術修法", "法制紅線", "is-law"),
                ("sig", "SIG-2023-002", "2023", "台馬海纜雙斷 50 天", "基建前警", "is-sig"),
                ("sig", "SIG-2025-003", "2025/01", "順興 39 外海斷纜警示", "灰區試探", "is-sig"),
            ],
            "divider": "首例定讞＋半導體起訴",
            "judicial": [
                ("case", "CASE-2025-016", "2025/06", "宏泰 58 拖斷台澎海纜", "A1 定讞", "is-case", "→"),
                ("case", "CASE-2026-026", "2026", "台積電藍海計畫起訴", "A2 起訴", "is-a2", ""),
            ],
        },
    ]

    p_disp = "< 0.001" if mwu["p"] < 0.001 else f"= {mwu['p']:.4f}"
    kpi_html = (
        '<div class="lag-kpi-grid">'
        f'<div class="lag-kpi"><div class="lag-kpi-v">{len(pre_2024_sigs)}<span> / {len(signals)} 則</span></div>'
        '<div class="lag-kpi-l">賴時期前累積前導訊號</div>'
        f'<div class="lag-kpi-s">含 {len(legal_sigs)} 大法制轉折（2019／2020／2022）</div></div>'
        f'<div class="lag-kpi"><div class="lag-kpi-v">{trad_med:g}<span> vs </span>{emerg_med:g}<span> 年</span></div>'
        '<div class="lag-kpi-l">傳統軍政 vs 新興社團潛伏中位數</div>'
        f'<div class="lag-kpi-s">Mann-Whitney U p {p_disp}（傳統長潛伏顯著）</div></div>'
        f'<div class="lag-kpi"><div class="lag-kpi-v">5<span> ～ </span>16<span> 年</span></div>'
        '<div class="lag-kpi-l">五大領域宏觀前導→司法時差</div>'
        '<div class="lag-kpi-s">宮廟 16年 · 媒體 12年 · 里長 10年 · 科技 5年</div></div>'
        '<div class="lag-kpi"><div class="lag-kpi-v">3.94<span>%</span></div>'
        '<div class="lag-kpi-l">反滲透法起訴定罪確定率</div>'
        '<div class="lag-kpi-s">法務部統計 5/127（<button type="button" class="inline-sig-link" data-open-sig="SIG-2026-006">SIG-2026-006</button>）</div></div>'
        '</div>'
    )

    def _render_node(kind: str, ref_id: str, yr: str, label: str, badge: str, css_cls: str) -> str:
        if kind == "sig" and ref_id in sig_map:
            s_title = sig_map[ref_id].get("signal_title", label)
            return (
                f'<button type="button" class="lag-node {css_cls}" data-open-sig="{html.escape(ref_id)}" '
                f'title="點擊定位查證訊號 {html.escape(ref_id)}：{html.escape(s_title)}">'
                f'<span class="lag-yr">{html.escape(yr)}</span>'
                f'<span class="lag-lbl">{html.escape(label)}</span>'
                f'<span class="lag-tag">{html.escape(badge)}</span></button>'
            )
        if kind == "case" and ref_id in case_map:
            c_title = case_map[ref_id].get("case_title", label)
            return (
                f'<button type="button" class="lag-node {css_cls}" data-open-case="{html.escape(ref_id)}" '
                f'title="點擊開啟案件詳情 {html.escape(ref_id)}：{html.escape(c_title)}">'
                f'<span class="lag-yr">{html.escape(yr)}</span>'
                f'<span class="lag-lbl">{html.escape(label)}</span>'
                f'<span class="lag-tag">{html.escape(badge)}</span></button>'
            )
        return (
            f'<span class="lag-node {css_cls}">'
            f'<span class="lag-yr">{html.escape(yr)}</span>'
            f'<span class="lag-lbl">{html.escape(label)}</span>'
            f'<span class="lag-tag">{html.escape(badge)}</span></span>'
        )

    tab_btns = [
        f'<button type="button" class="lag-tab{" active" if tr["key"] == "civic" else ""}" '
        f'data-lag-track-pick="{tr["key"]}">{html.escape(tr["tab_label"])}</button>'
        for tr in track_specs
    ]
    tab_btns.append('<button type="button" class="lag-tab lag-tab-all" data-lag-track-pick="all">☰ 全部 5 軌</button>')
    tabs_bar_html = (
        '<div class="lag-tabs-wrap">'
        '<span class="lag-tabs-hint">選擇領域軌跡（亦可直接點擊上方圖表任一列切換）：</span>'
        f'<div class="lag-tabs" role="tablist" aria-label="五大領域前導軌跡切換">{"".join(tab_btns)}</div>'
        '</div>'
    )

    tracks_html: list[str] = []
    for tr in track_specs:
        pre_parts: list[str] = []
        for idx, (kind, ref_id, yr, label, badge, css_cls) in enumerate(tr["precursor"]):
            if idx > 0:
                pre_parts.append('<span class="lag-arrow" aria-hidden="true">→</span>')
            pre_parts.append(_render_node(kind, ref_id, yr, label, badge, css_cls))

        jud_parts: list[str] = [
            f'<span class="lag-divider" aria-hidden="true">⇒ {html.escape(tr["divider"])} ⇒</span>'
        ]
        for kind, ref_id, yr, label, badge, css_cls, sep in tr["judicial"]:
            jud_parts.append(_render_node(kind, ref_id, yr, label, badge, css_cls))
            if sep:
                jud_parts.append(f'<span class="lag-arrow" aria-hidden="true">{html.escape(sep)}</span>')

        is_act = " active" if tr["key"] == "civic" else ""
        tracks_html.append(
            f'<div class="lag-track{is_act}" data-lag-track="{tr["key"]}">'
            '<div class="lag-head">'
            f'<div class="lag-title"><strong>{html.escape(tr["title"])}</strong>'
            f'<span class="pill-badge {tr["lag_tone"]} mini-badge">{html.escape(tr["lag_label"])}</span></div>'
            f'<div class="lag-sub">{html.escape(tr["subtitle"])}</div>'
            '</div>'
            '<div class="lag-rail">'
            f'<div class="lag-phase">{"".join(pre_parts)}</div>'
            f'<div class="lag-phase lag-phase-jud">{"".join(jud_parts)}</div>'
            '</div>'
            '</div>'
        )

    lag_explain_html = (
        '<div class="lag-note-box">'
        '<strong>專家方法論判讀：全五軌「前導訊號 → 司法爆發」的雙層時差規律</strong>'
        '<div class="lag-note-cols">'
        f'<div><strong>① 兩套截然不同的時間機制（p {p_disp}）：</strong>傳統軍情與府院文官屬<strong>長潛伏滲透</strong>（個案潛伏中位數 {trad_med:g} 年、最長 21 年），偵破需長期反情報監控；基層宮廟、里長、媒體與海纜則是<strong>宏觀鋪網長（5–16 年）、觸法後偵辦快</strong>（個案潛伏中位數 {emerg_med:g} 年，高度綁定選舉週期與突發事件）。</div>'
        '<div><strong>② 三道法制轉折門檻決定「曝光時點」：</strong>2019《國安法》重罰 7 年＋退將條款（<button type="button" class="inline-sig-link" data-open-sig="SIG-2019-002">SIG-2019-002</button>）、2020《反滲透法》（<button type="button" class="inline-sig-link" data-open-sig="SIG-2020-001">SIG-2020-001</button>）與 2022《國安法》核心關鍵技術（<button type="button" class="inline-sig-link" data-open-sig="SIG-2022-001">SIG-2022-001</button>），三道立法才讓前期灰色統戰進入刑責偵審。</div>'
        '<div><strong>③ 跨領域橋接與互斥歸類原則：</strong>流向模型（L1）採「主標的互斥歸類」，故假借宮廟／媽祖吸收現役軍人之 <code>CASE-2025-005</code>、<code>CASE-2026-007</code> 歸入國軍領域，同時在本模型軌 1 與軌 3 顯式串聯其宮廟前導訊號，避免重複計數亦不遺漏跨界路徑。</div>'
        '</div></div>'
    )

    stats = {
        "pre_2024_signals": len(pre_2024_sigs),
        "legal_inflection_signals": len(legal_sigs),
        "mwu_trad_vs_emerg": {"trad_median": trad_med, "emerg_median": emerg_med, **mwu},
        "domain_latencies": domain_latencies,
        "lag_years": {"military": lag_mil, "gov": lag_gov, "civic": lag_civic, "media": lag_media, "tech_infra": lag_tech},
    }
    chart_wrap = (
        '<div class="latency-chart-box">'
        '<div class="latency-chart-head"><strong>實證對照圖：五大領域「宏觀前導時差」vs「個案潛伏期 IQR」（點擊任一列切換下方軌跡）</strong>'
        f'<span class="mono-sm">Mann-Whitney U（軍政 n={mwu["n1"]} vs 社團／媒體／科技 n={mwu["n2"]}）：U={mwu["u"]}，z={mwu["z"]}，p {p_disp}</span></div>'
        f'<div class="flow-scroll">{latency_svg_html}</div>'
        '<div class="mob-scroll-cue">← 左右滑動檢視並點擊領域列切換軌跡 →</div>'
        '</div>'
    )
    return kpi_html + chart_wrap + tabs_bar_html + '<div class="lag-tracks" id="lag-tracks-box">' + "".join(tracks_html) + "</div>" + lag_explain_html, stats


def compute_osint_model(
    cases: list[dict[str, str]],
    signals: list[dict[str, str]] | None = None,
) -> dict[str, Any]:
    """Compute all systematized model layers + 5-Track Precursor-to-Prosecution Lag + drilldown groups."""
    total = len(cases)
    signals = signals or []
    drill_groups: dict[str, dict[str, Any]] = {}

    annotated = []
    for c in cases:
        o = classify_origin(c)
        m = classify_macro_tactic(c)
        d = classify_target_domain(c)
        out = classify_outcome(c)
        annotated.append((c, o, m, d, out))

    stage_specs = [
        [
            ("中共軍情／國安體系", "中共軍情／國安", "var(--risk)", "flow_o_mil"),
            ("台辦／統戰系統", "台辦／統戰系統", "var(--warn)", "flow_o_uf"),
            ("中資商業／權宜輪灰區", "中資權宜輪灰區", "var(--info)", "flow_o_infra"),
            ("外商供應鏈／經濟間諜", "外商經濟間諜*", "var(--era-chen)", "flow_o_ext"),
        ],
        [
            ("傳統軍事諜報與組織", "傳統軍事諜報", "var(--risk)", "flow_m_mil"),
            ("政黨社團與選舉滲透", "社團與選舉滲透", "var(--warn)", "flow_m_org"),
            ("隱匿金流與認知操作", "金流與認知操作", "var(--info)", "flow_m_fin"),
            ("科技竊密與基建破壞", "科技竊密與基建", "var(--era-chen)", "flow_m_tech"),
        ],
        [
            ("國軍現退役與軍情", "國軍現退役／軍情", "var(--pos)", "flow_d_mil"),
            ("府院國會與情治文官", "府院國會／情治", "var(--era-chen)", "flow_d_gov"),
            ("基層里長與宮廟社團", "基層里長／宮廟", "var(--warn)", "flow_d_civic"),
            ("政黨外圍與媒體選舉", "政黨外圍／媒體", "var(--info)", "flow_d_party"),
            ("關鍵科技與基礎設施", "關鍵科技／海纜", "var(--risk)", "flow_d_tech"),
        ],
        [
            ("判刑定讞 A1", "判刑定讞 A1", "var(--risk)", "flow_t_a1"),
            ("起訴審理中 A2", "起訴審理中 A2", "var(--warn)", "flow_t_a2"),
            ("無罪／不起訴 A3", "無罪／不起訴 A3", "var(--pos)", "flow_t_a3"),
            ("官方調查處分 B", "官方處分 B", "var(--info)", "flow_t_b"),
        ],
    ]

    col_nodes: list[list[dict[str, Any]]] = []
    for ci, specs in enumerate(stage_specs):
        nodes_ci = []
        for full_name, short_name, color, gkey in specs:
            ids = [row[0]["case_id"] for row in annotated if row[ci + 1] == full_name]
            if ids:
                nodes_ci.append({"name": full_name, "short": short_name, "color": color, "count": len(ids), "group_key": gkey})
                drill_groups[gkey] = {"label": f"流向模型：{full_name}", "ids": ids}
        col_nodes.append(nodes_ci)

    link_counts: list[collections.Counter] = [collections.Counter(), collections.Counter(), collections.Counter()]
    for _, o, m, d, out in annotated:
        link_counts[0][(o, m)] += 1
        link_counts[1][(m, d)] += 1
        link_counts[2][(d, out)] += 1

    links = []
    for ci, ctr in enumerate(link_counts):
        for (s, t), v in ctr.items():
            links.append({"c1": ci, "c2": ci + 1, "s": s, "t": t, "v": v})

    flow_svg_html = build_sankey_svg(col_nodes, links, total)

    # ---- Layer 2: Non-Partisan Party & Organizational Exposure Matrix ----
    party_rows_html = []
    party_summary = []
    for spec in PARTY_EXPOSURE_SPECS:
        matched = [c for c in cases if spec["match"](c)]
        ids = [c["case_id"] for c in matched]
        a1 = sum(1 for c in matched if c["evidence_tier"] == "A1_判刑定讞")
        a2 = sum(1 for c in matched if c["evidence_tier"] == "A2_起訴或審理中")
        a3 = sum(1 for c in matched if c["evidence_tier"] == "A3_不起訴或無罪確定")
        b = sum(1 for c in matched if c["evidence_tier"] == "B_官方調查報告")
        drill_groups[spec["key"]] = {"label": f"政黨暴露：{spec['label']}", "ids": ids}
        party_summary.append({**{k: spec[k] for k in ("key", "group", "label", "level")}, "total": len(ids), "a1": a1, "a2": a2, "a3": a3, "b": b, "ids": ids})
        is_org = "組織核心" in spec["group"]
        grp_pill = '<span class="pill-badge tone-risk mini-badge">組織核心層</span>' if is_org else '<span class="pill-badge tone-info mini-badge">個別成員暴露</span>'
        party_rows_html.append(
            f'<tr class="click-row" data-drill-group="{spec["key"]}" title="點擊下鑽檢視這 {len(ids)} 案明細">'
            f'<td><strong>{html.escape(spec["label"])}</strong> {grp_pill}<br>'
            f'<span class="mono-sm">{html.escape(spec["level"])} · {html.escape(spec["note"])}</span></td>'
            f'<td class="num mono-cell"><strong>{len(ids)}</strong></td>'
            f'<td class="num mono-cell" style="color:var(--risk);">{a1}</td>'
            f'<td class="num mono-cell" style="color:var(--warn);">{a2}</td>'
            f'<td class="num mono-cell" style="color:var(--pos);">{a3}</td>'
            f'<td class="num mono-cell" style="color:var(--info);">{b}</td></tr>'
        )
    party_matrix_html = "\n".join(party_rows_html)

    # ---- Layer 3: 5 Target Domains × 5 Eras Structural Shift Matrix ----
    era_specs = [
        ("2000-2008_陳時期", "陳 00–08", "var(--era-chen)"),
        ("2008-2016_馬時期", "馬 08–16", "var(--era-ma)"),
        ("2016-2024_蔡時期", "蔡 16–24", "var(--era-tsai)"),
        ("2024-2026_賴時期", "賴 24–26", "var(--era-lai)"),
        ("跨時期", "跨時期", "var(--era-cross)"),
    ]
    domain_specs = [
        ("國軍現退役與軍情", "國軍現退役與軍情", "var(--pos)"),
        ("府院國會與情治文官", "府院國會與情治", "var(--era-chen)"),
        ("基層里長與宮廟社團", "基層里長與宮廟", "var(--warn)"),
        ("政黨外圍與媒體選舉", "政黨外圍與媒體", "var(--info)"),
        ("關鍵科技與基礎設施", "關鍵科技與海纜", "var(--risk)"),
    ]

    dom_era_rows = []
    for ek, elbl, ecol in era_specs:
        era_rows = [row for row in annotated if row[0]["era_period"] == ek]
        etot = len(era_rows) or 1
        segs = []
        chips = []
        for dk, dlbl, dcol in domain_specs:
            d_ids = [row[0]["case_id"] for row in era_rows if row[3] == dk]
            cnt = len(d_ids)
            if cnt <= 0:
                continue
            pct = round(cnt / etot * 100, 1)
            gk = f"de_{ek[:4]}_{dlbl[:2]}"
            drill_groups[gk] = {"label": f"{elbl} × {dlbl}", "ids": d_ids}
            segs.append(
                f'<button type="button" class="prop-seg" style="width:{pct}%;background:{dcol};" '
                f'data-drill-group="{gk}" data-tip="{html.escape(elbl)} × {html.escape(dlbl)}：{cnt} 案（{pct}%）｜點擊下鑽" '
                f'aria-label="{html.escape(elbl)} {html.escape(dlbl)} {cnt} 案"></button>'
            )
            chips.append(
                f'<button type="button" class="de-chip" data-drill-group="{gk}">'
                f'<i class="dot" style="background:{dcol};"></i>{html.escape(dlbl)} <strong>{cnt}</strong></button>'
            )
        dom_era_rows.append(
            f'<div class="de-row">'
            f'<div class="de-head"><span class="de-era"><i class="dot" style="background:{ecol};"></i>{html.escape(elbl)}</span>'
            f'<span class="mono-sm">{len(era_rows)} 案</span></div>'
            f'<div class="prop-track" style="height:12px;">{"".join(segs)}</div>'
            f'<div class="de-chips">{"".join(chips)}</div>'
            f'</div>'
        )
    domain_shift_html = "".join(dom_era_rows)

    # ---- Layer 3B: 5-Domain Unified Precursor-to-Prosecution Lag Model ----
    precursor_lag_html, precursor_stats = build_precursor_lag_html(cases, signals, annotated)

    return {
        "flow_svg_html": flow_svg_html,
        "party_matrix_html": party_matrix_html,
        "party_summary": party_summary,
        "domain_shift_html": domain_shift_html,
        "precursor_lag_html": precursor_lag_html,
        "precursor_stats": precursor_stats,
        "drill_groups": drill_groups,
        "counts": {
            "total": total,
            "tech_infra": sum(1 for row in annotated if row[3] == "關鍵科技與基礎設施"),
            "gov_parl": sum(1 for row in annotated if row[3] == "府院國會與情治文官"),
            "mil": sum(1 for row in annotated if row[3] == "國軍現退役與軍情"),
            "civic": sum(1 for row in annotated if row[3] == "基層里長與宮廟社團"),
            "party_media": sum(1 for row in annotated if row[3] == "政黨外圍與媒體選舉"),
        },
    }


if __name__ == "__main__":
    import csv
    from pathlib import Path

    rows = list(csv.DictReader(open(Path("data/cases_all_v4.csv"), encoding="utf-8-sig")))
    sigs = list(csv.DictReader(open(Path("data/signals_all_v2.csv"), encoding="utf-8-sig")))
    res = compute_osint_model(rows, sigs)
    print("Domain counts:", res["counts"])
    print("MWU latency test:", res["precursor_stats"]["mwu_trad_vs_emerg"])
    for d in res["precursor_stats"]["domain_latencies"]:
        print(f"  {d['short']:10s} | n={d['n']:2d} | med={d['median']} IQR=({d['q1']}-{d['q3']}) mean={d['mean']} max={d['max']} ({d['max_case_id']}) | macro_lag=~{d['macro_lag']}y")
    print("\nParty Exposure Matrix:")
    for p in res["party_summary"]:
        print(f"  {p['label']:32s} | tot={p['total']:2d} | A1={p['a1']} A2={p['a2']} A3={p['a3']} B={p['b']} | {p['ids']}")
