# TW-OSINT v5 一次搞定上傳清單（之後全自動）

你只要做完這 **1 次**，之後每天 06:20 GitHub Actions 會自動：
1. 抓 Google News RSS 新新聞與司法院 7 日前裁判異動
2. 用 Gemini API 核實引文並寫入 `data/pending_review.jsonl`
3. 執行 `build_report.py` 自動重算 **IQR／Fisher p 值**並重建 `taiwan_osint_report_v5.html` 與 `index.html`

## 上傳對照（3 個動作）
1. 把本壓縮包裡的 `data/` 三個 CSV 上傳進 Repo 的 `data/` 資料夾。
2. 把 `build_report.py`、`taiwan_osint_report_v5.html`、`index.html` 上傳到 Repo 根目錄。
3. 打開 `osint_daily_workflow_v2.yml` 全選複製，貼上覆蓋 GitHub 上的 `.github/workflows/osint_daily.yml`。

完成後就不用再手動記日期或改網頁；若之後啟用 GitHub Pages（Settings → Pages → `main` / `/ (root)`），每天早上直接開網址即可看最新看板。
