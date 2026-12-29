"""
TW-OSINT 2000–2026 四層系統化分析模型引擎（v7.1）
職責：
  1. Layer 1：端對端滲透流向架構（Origin -> Macro Tactic -> Target Domain -> Judicial Tier）＋互動式 SVG Sankey 流向圖。
  2. Layer 2：政黨與組織暴露度中立量化矩陣（嚴格區隔「促統外圍組織核心涉案」與「跨黨派主流政黨個別成員暴露」，杜絕生態謬誤）。
  3. Layer 3：五大目標領域 × 五時期結構位移矩陣（2000–2026 演化圖譜）＋前導統戰訊號 → 司法案爆發時差模型（Precursor-to-Prosecution Lag）。
  4. 所有模型節點與欄位皆回傳精準 case_ids 或 signal_id 清單，支援看板 1:1 可稽核下鑽。
"""
from __future__ import annotations

import collections
import html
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
def classify_target_domain(c: dict[str, str]) -> str:
    blob = f"{c.get('case_title','')} {c.get('summary_neutral','')} {c.get('tactic_tags','')}"
    tags = {t.strip() for t in (c.get("tactic_tags") or "").split(";") if t.strip()}
    if "核心技術竊密" in tags or "基礎設施破壞" in tags:
        return "關鍵科技與基礎設施"
    if any(k in blob for k in ("總統府", "國會助理", "立法院長", "外交部", "陸委會", "調查局", "國安局官員", "外交人員", "警大", "前立委", "無黨籍立委", "立委高金")):
        return "府院國會與情治文官"
    if any(k in blob for k in ("陸軍", "空軍", "海軍", "海巡", "憲兵", "軍情局", "中科院", "電展室", "資通電", "軍聞社", "軍備局", "退役軍官", "現役", "軍機", "軍購", "軍售", "飛彈", "戰機", "士官", "退將")):
        return "國軍現退役與軍情"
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
    "CASE-2026-005", "CASE-2026-015", "CASE-2026-016", "CASE-2026-017", "CASE-2026-020",
    "CASE-2026-021", "CASE-2026-023", "CASE-2026-025",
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
        "level": "黨代表／前助理／前官員／議員當選人個人",
        "note": "屬個別成員涉案（含張顯耀舊案不起訴 A3、新案審理中 A2），非黨中央組織代理",
        "match": lambda c: c["case_id"] in {
            "CASE-2014-002", "CASE-2019-003", "CASE-2022-003",
            "CASE-2025-012", "CASE-2026-005", "CASE-2026-015", "CASE-2026-021",
        },
    },
    {
        "key": "party_dpp",
        "group": "主流政黨（個別成員／幕僚／候選人暴露）",
        "label": "民進黨背景個人節點",
        "level": "前黨工／總統府與外交部幕僚／前立院助理",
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

    # Compute node rectangles per column
    pos: dict[tuple[int, str], dict[str, Any]] = {}
    for ci, nodes in enumerate(col_nodes):
        tot = sum(n["count"] for n in nodes) or 1
        avail = usable_h - gap * max(0, len(nodes) - 1)
        # Allocate proportional heights with a readable minimum (24px)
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

    # Sort links so ribbons minimize crossing
    out_totals: dict[tuple[int, str], int] = collections.Counter()
    in_totals: dict[tuple[int, str], int] = collections.Counter()
    for lk in links:
        out_totals[(lk["c1"], lk["s"])] += lk["v"]
        in_totals[(lk["c2"], lk["t"])] += lk["v"]

    node_order = {(ci, n["name"]): i for ci, nodes in enumerate(col_nodes) for i, n in enumerate(nodes)}
    sorted_links = sorted(links, key=lambda l: (l["c1"], node_order[(l["c1"], l["s"])], node_order[(l["c2"], l["t"])]))

    svg_parts: list[str] = []
    # Stage column headers
    for title, x in stage_titles:
        svg_parts.append(
            f'<text x="{x}" y="20" font-size="11" font-weight="700" fill="var(--muted)" '
            f'font-family="var(--font-mono)">{html.escape(title)}</text>'
        )

    # Ribbons (cubic Bezier bands)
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

    # Clickable stage nodes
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


def _year_of_date(s: str) -> int | None:
    s = (s or "").strip()
    if len(s) >= 4 and s[:4].isdigit():
        return int(s[:4])
    return None


def build_precursor_lag_html(
    cases: list[dict[str, str]],
    signals: list[dict[str, str]],
) -> tuple[str, dict[str, Any]]:
    """Build Precursor-to-Prosecution Lag Model (統戰前導訊號 → 司法案爆發時差模型)."""
    case_map = {c.get("case_id", ""): c for c in cases if c.get("case_id")}
    sig_map = {s.get("signal_id", ""): s for s in signals if s.get("signal_id")}

    # Dynamic era distribution of verified signals (pre-2022 precursor vs post-2022)
    pre_2022_sigs = [s for s in signals if (s.get("first_reported_date") or "") < "2022-01-01"]
    temple_pre = [s for s in pre_2022_sigs if s.get("domain_category") == "宮廟宗教"]
    chief_pre = [s for s in pre_2022_sigs if s.get("domain_category") == "里長基層"]

    def _compute_lag(start_sig_id: str, end_case_id: str, fallback: int) -> int:
        sy = _year_of_date(sig_map.get(start_sig_id, {}).get("first_reported_date", ""))
        ey = _year_of_date(case_map.get(end_case_id, {}).get("disclosure_date", ""))
        if sy and ey and ey >= sy:
            return ey - sy
        return fallback

    lag_temple = _compute_lag("SIG-2009-001", "CASE-2025-005", 16)
    lag_chief = _compute_lag("SIG-2015-003", "CASE-2025-013", 10)
    lag_tech = _compute_lag("SIG-2021-001", "CASE-2026-026", 5)

    track_specs = [
        {
            "title": "宮廟與民間信仰軌",
            "lag_label": f"前導 → 司法時差 約 {lag_temple} 年",
            "lag_tone": "tone-warn",
            "subtitle": "2009 進香交流平台化 → 2018 國宗局併入中央統戰部 → 2025–2026 轉入宮廟問事與媽祖交流吸收現役軍人定讞",
            "precursor": [
                ("sig", "SIG-2009-001", "2009", "海峽論壇媽祖週", "前導鋪網", "is-sig"),
                ("sig", "SIG-2014-001", "2014", "兩岸交流基地擴建", "祖廟據點", "is-sig"),
                ("sig", "SIG-2018-001", "2018", "宗教局併入統戰部", "機構整併", "is-law"),
                ("sig", "SIG-2021-002", "2021", "國防院／IORG 警示", "實證前警", "is-sig"),
            ],
            "divider": "觸及國安紅線",
            "judicial": [
                ("case", "CASE-2025-005", "2025", "蘆洲宮廟主委共諜案", "A1 定讞", "is-case", "→"),
                ("case", "CASE-2026-007", "2026", "丁小琥媽祖網 6 軍人案", "A1 定讞", "is-case", ""),
            ],
        },
        {
            "title": "村里長基層組織軌",
            "lag_label": f"前導 → 司法時差 約 {lag_chief} 年",
            "lag_tone": "tone-info",
            "subtitle": "2015 村里長論壇常態化 → 2017「一代一線」與里長總會草案 → 2020《反滲透法》施行後始進入檢調偵審分化",
            "precursor": [
                ("sig", "SIG-2015-003", "2015", "平潭／廈門社區論壇", "前導鋪網", "is-sig"),
                ("sig", "SIG-2016-001", "2016", "北市 133 里長赴滬招待", "爭議浮現", "is-sig"),
                ("sig", "SIG-2017-001", "2017", "一代一線／里長總會草案", "方針轉向", "is-sig"),
                ("sig", "SIG-2019-001", "2019", "台籍社區助理／里長開罰", "行政裁罰", "is-sig"),
                ("sig", "SIG-2020-001", "2020", "反滲透法正式施行", "法制紅線", "is-law"),
            ],
            "divider": "進入大選偵審",
            "judicial": [
                ("case", "CASE-2025-013", "2025", "文山 21 里長赴滬不起訴", "A3 不起訴", "is-a3", "↔"),
                ("case", "CASE-2026-004", "2026", "土城青山里長二審有罪", "A2 審理", "is-a2", ""),
            ],
        },
        {
            "title": "科技供應鏈與關鍵基建軌",
            "lag_label": f"前導 → 司法時差 約 {lag_tech} 年",
            "lag_tone": "tone-risk",
            "subtitle": "2021 中資違法挖角半導體人才潮 → 催生 2022《國安法》核心關鍵技術修法 → 2025–2026 海纜與台積電案爆發",
            "precursor": [
                ("sig", "SIG-2021-001", "2021", "比特大陸／瀚薪挖角潮", "前導挖角", "is-sig"),
                ("sig", "SIG-2025-003", "2025/01", "順興 39 外海斷纜警示", "灰區試探", "is-sig"),
            ],
            "divider": "國安／電信定罪",
            "judicial": [
                ("case", "CASE-2025-016", "2025/06", "宏泰 58 拖斷台澎海纜", "A1 定讞", "is-case", "→"),
                ("case", "CASE-2026-026", "2026", "台積電藍海計畫核心技術", "A2 起訴", "is-a2", ""),
            ],
        },
    ]

    # Top compact KPI strip
    kpi_html = (
        '<div class="lag-kpi-grid">'
        f'<div class="lag-kpi"><div class="lag-kpi-v">{len(pre_2022_sigs)}<span> 則</span></div>'
        f'<div class="lag-kpi-l">2003–2021 早期前導訊號</div>'
        f'<div class="lag-kpi-s">含宮廟 {len(temple_pre)} 則 · 里長 {len(chief_pre)} 則</div></div>'
        f'<div class="lag-kpi"><div class="lag-kpi-v">~{lag_temple}<span> 年</span></div>'
        '<div class="lag-kpi-l">宮廟信仰軌：前導→定讞時差</div>'
        '<div class="lag-kpi-s">2009 媽祖週 → 2025 蘆洲宮廟案</div></div>'
        f'<div class="lag-kpi"><div class="lag-kpi-v">~{lag_chief}<span> 年</span></div>'
        '<div class="lag-kpi-l">村里長軌：前導→偵審時差</div>'
        '<div class="lag-kpi-s">2015 平潭交流 → 2020 修法 → 2025</div></div>'
        f'<div class="lag-kpi"><div class="lag-kpi-v">~{lag_tech}<span> 年</span></div>'
        '<div class="lag-kpi-l">科技／基建軌：挖角→起訴時差</div>'
        '<div class="lag-kpi-s">2021 挖角潮 → 2022 修法 → 2026</div></div>'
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

        tracks_html.append(
            '<div class="lag-track">'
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
        '<strong>為何宮廟與里長案件集中在 2023–2026 才大量曝光？（三層結構性時差）</strong>'
        '<div class="lag-note-cols">'
        '<div><strong>① 鋪網期未觸刑責（2009–2019）：</strong>台辦與統戰部先以進香團、兩岸交流基地與村里長社區論壇建立長期聯絡網；在未涉金流對價或刺探軍機前，屬灰色統戰而非刑事犯罪。</div>'
        '<div><strong>② 法律工具箱補齊（2020／2022）：</strong>2020 年 1 月《反滲透法》施行、2022 年《國安法》新增經濟間諜與核心關鍵技術條文，檢調才具備偵辦境外資助介選與半導體竊密的法定構成要件。</div>'
        '<div><strong>③ 跨界紅線與司法高門檻：</strong>當宮廟／里長網絡轉用於吸收現役軍人或選舉動員時即進入檢調追訴；同時法務部統計反滲透法起訴定罪確定率僅 <strong>3.94%</strong>（'
        '<button type="button" class="inline-sig-link" data-open-sig="SIG-2026-006">SIG-2026-006</button>'
        '），顯示法院仍嚴格區分正常宗教／基層交流與違法滲透。</div>'
        '</div></div>'
    )

    stats = {
        "pre_2022_signals": len(pre_2022_sigs),
        "temple_precursor_signals": len(temple_pre),
        "chief_precursor_signals": len(chief_pre),
        "lag_years": {"temple": lag_temple, "chief": lag_chief, "tech_infra": lag_tech},
    }
    return kpi_html + '<div class="lag-tracks">' + "".join(tracks_html) + "</div>" + lag_explain_html, stats


def compute_osint_model(
    cases: list[dict[str, str]],
    signals: list[dict[str, str]] | None = None,
) -> dict[str, Any]:
    """Compute all systematized model layers + Precursor-to-Prosecution Lag + drilldown groups."""
    total = len(cases)
    signals = signals or []
    drill_groups: dict[str, dict[str, Any]] = {}

    # Annotate every case deterministically
    annotated = []
    for c in cases:
        o = classify_origin(c)
        m = classify_macro_tactic(c)
        d = classify_target_domain(c)
        out = classify_outcome(c)
        annotated.append((c, o, m, d, out))

    # Build 4-column node definitions with stable semantic ordering & colors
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

    # Links between adjacent stages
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

    # ---- Layer 3B: Precursor-to-Prosecution Lag Model ----
    precursor_lag_html, precursor_stats = build_precursor_lag_html(cases, signals)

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
    print("Precursor lag stats:", res["precursor_stats"])
    print("\nParty Exposure Matrix:")
    for p in res["party_summary"]:
        print(f"  {p['label']:32s} | tot={p['total']:2d} | A1={p['a1']} A2={p['a2']} A3={p['a3']} B={p['b']} | {p['ids']}")
