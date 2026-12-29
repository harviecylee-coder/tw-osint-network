# 共編與勘誤指南（Contributing to 溯線 Traceline TW）

非常感謝你點進這份檔案！**《溯線 Traceline TW》** 是一份由個人興趣發起、完全開源的台灣 2000–2026 境外滲透公開實證共編圖譜。無論你會不會寫程式，只要你重視證據與公共透明，都能成為這份作品的共同作者。

---

## 一、三種最輕鬆的參與方式

### 方式 1｜不用會寫程式：30 秒開 Issue 勘誤或補案（最推薦！）
- **發現事實誤差、審級改判、或有司法院公開字號要補上**：
  👉 直接填寫 **[勘誤／補字號表單](https://github.com/harviecylee-coder/tw-osint-network/issues/new?template=correction.yml)**
- **有我們漏掉的司法案件、前導統戰訊號、或明確人際／金流關係鏈**：
  👉 直接填寫 **[推薦新案／前導訊號表單](https://github.com/harviecylee-coder/tw-osint-network/issues/new?template=new_case.yml)**

### 方式 2｜直接編輯 CSV 提交 Pull Request（適合熟 GitHub 者）
你可以直接修改 `data/` 底下的結構化 CSV 檔案，發起 PR：
- `data/cases_all_v4.csv`：案件主檔
- `data/sources_all_v4.csv`：一手司法或主流媒體來源
- `data/entities_seed_v1.csv` & `data/edges_seed_v1.csv`：核實實體與有向人際／金流關係鏈
- `data/signals_all_v2.csv`：前導統戰與法制轉折訊號

### 方式 3｜強化統計模型、爬蟲或前端視覺設計
歡迎針對以下檔案提出改善建議或 PR：
- `osint_model.py`：統計檢定、潛伏期模型、網絡分析
- `build_report.py`：HTML/CSS/JS 視覺呈現與互動體驗
- `osint_daily_pipeline.py` / `wayback_backfill.py`：關鍵字與自動化收錄管線

---

## 二、所有貢獻者共同遵守的 5 條紅線

為了確保《溯線》維持最高公信力與抗黨派攻擊的學術品質，所有資料新增或修改都必須遵守：

1. **嚴守無罪推定**：
   - `A1_判刑定讞`：須有明確終審定讞來源（最高法院駁回上訴或未上訴確定）。
   - `A2_起訴或審理中`：檢方起訴、一／二審尚未確定或撤銷發回更審案件，摘要文字一律使用「檢方指控／一審判處／審理中」，**不可寫成已定罪**。
   - `A3_不起訴或無罪確定`：必須忠實收錄並保留，作為舉證門檻對照，不可因結果無罪而刪除。
   - `B_官方調查報告`：主管機關正式處分、聲請解散（如憲法法庭）或官方調查報告。
2. **每項事實主張都必須附可驗證的公開 URL**：
   - 優先序：**司法院裁判書系統（FJUD）／檢調或法院新聞稿／政府公報** ＞ **主流新聞社一手報導（中央社、聯合、自由、中時、公視、報導者等）**。
   - 不收錄未經查證的匿名論壇貼文、社群臆測或無法核實之傳聞。
3. **非黨派中立與反生態謬誤**：
   - 不以情緒性或立場性詞彙評斷任何政黨；嚴格區分「個別成員涉案」與「組織核心系統性涉案」。
   - 對於商業間諜／外商營業秘密案件，須明確標示其與情治機關指揮案件之法理差異。
4. **不收錄非公開機密與過度揭露個資**：
   - 僅收錄已公開見報或已公開裁判書所載之姓名與案情；若官方判決採去識別化處理，請遵循官方寫法。
5. **跨表層級一致**：
   - 新增或更新案件的 `evidence_tier` 時，請同步確認 `data/sources_all_v4.csv` 內同 `case_id` 之對應紀錄一致。

---

## 三、核心資料表欄位速查

### `data/cases_all_v4.csv`
| 欄位 | 說明與格式 |
| :--- | :--- |
| `case_id` | 唯一編號，如 `CASE-2026-028` |
| `case_title` | 中性簡明案名 |
| `era_period` | `2000-2008_陳時期` / `2008-2016_馬時期` / `2016-2024_蔡時期` / `2024-2026_賴時期` / `跨時期` |
| `incident_start_year` | 實證最早始發年份（四位西元年，如 `2019`） |
| `disclosure_date` | 首次公開揭露或最新重大司法節點日期（`YYYY-MM-DD`） |
| `evidence_tier` | `A1_判刑定讞` / `A2_起訴或審理中` / `A3_不起訴或無罪確定` / `B_官方調查報告` |
| `docket_no` | 司法院官方案號（若已公開，如 `最高法院114年度台上字第6571號`；未公開可留空） |
| `legal_statutes` | 適用法條，以分號 `;` 分隔（如 `國家安全法;反滲透法`） |
| `tactic_tags` | 手法標籤，以分號 `;` 分隔（如 `發展組織;情報蒐集;介選金流;社團滲透`） |
| `judicial_outcome` | 精簡審級與刑度／結果摘要 |
| `summary_neutral` | 客觀中性案情摘要 |

### `data/edges_seed_v1.csv`（人際與金流關係鏈）
- 每條有向邊須指定 `case_id`、`source_entity_id`、`relation_type`、`target_entity_id`、`rel_start_year`、`rel_end_year`、`evidence_quote`（摘自判決書或新聞原文的具體佐證句）與 `confidence`。

---

## 四、提交 PR 前的本地自我檢查

在發起 Pull Request 前，請執行以下 2 行指令確認看板可無誤建置且資料指紋正確計算：

```bash
python3 build_report.py
python3 generate_ai_insights.py --dry-run
```

> 註：PR 合併進 `main` 後，若異動了 `data/` CSV 檔案，GitHub Actions 會自動重新呼叫 AI 動態推理引擎並同步重建線上 GitHub Pages，無需手動設定 API Key。

再次感謝你的熱心與專業，讓台灣的公開實證資料能越來越透明、經得起時間檢驗！
