# wheel-it

> English: [README.md](README.md)

[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)

**先找輪子，再動手造。** 這裡只放一個 skill：`wheel` —— 動手前查三軸 prior-art（官方文件／社群共識／成熟開源輪子），出一張輪子卡裁決，並在需要時從閉源產物反推它用了什麼。

編碼行為紀律（動手前紀律、研究優先、停損、驗收、派工）已獨立到 [royalskynet/ether-code](https://github.com/royalskynet/ether-code)，`coding-hermes` 的 Layer 2 指向本 repo 的 `wheel`。

**技能類型：** 純文檔紀律，無第三方 runtime 依賴；附一個只用標準庫的登記簿 CLI 與可選 Devin hook。

## 安裝

### Devin CLI／Devin Cloud

```bash
devin plugins install royalskynet/wheel-it
```

本 repo 附 `.devin-plugin/plugin.json`、一段精簡的 always-on `AGENTS.md` 與一個小型 `PreToolUse` 閘。Devin 會把 skill 載成 `/wheel:wheel`，提醒 agent 在動手建造前先跑，並在 session 內第一個新程式檔、依賴安裝或計畫定案前擋一次，要求先跑 wheel 查證；擋過一次後本次 session 就不再卡。手動打 `/wheel…` 也會被視為已跑過。設 `WHEEL_DEVIN_GATE=0` 可關掉這個 hook。**裝完開新 session** 生效。Devin plugin hook 是 best-effort 且 fail open，所以這個閘是提醒，不是資安邊界。

### skills.sh／Hermes

```bash
npx skills add https://github.com/royalskynet/wheel-it --skill wheel
```

安裝到 `~/.hermes/skills/wheel/`。**開新 session** 才會進索引生效。

## `/wheel` 預設做三件事

| # | 做什麼 | 何時 |
|---|---|---|
| 1. 決策 | 官方文檔＋社群共識＋成熟輪子一起收，支持「做／不做／用誰」的 7 級裁決 | 每次 |
| 2. 輪子 | 成熟方案與開源輪子的清單、採用量、授權、維護狀況，供膠水或採用 | 每次（Quick 只跑這一軸） |
| 3. 逆向 | 目標是閉源產物（Electron／APK／binary／私有 registry 包）時，從產物反推依賴與設計 | 情境需要或使用者要求，不是每次 |

逆向只到「事實與清單」：列 asar／包成員、`otool -L`、`codesign -dv`、strings、sourcemap。不整份反編譯、不碰 DRM。全量 rea（Ghidra／IDA 深層反編譯）不在本 skill 範圍。

## `/wheel fix <症狀或錯誤原文>`

用 wheel 輔助修復：到社群找同樣問題與現成修法、輪子。先驗錯誤到底出自哪個元件，用錯誤原文逐字查上游 issue 與未合 PR，對版本（上游修了沒、有沒有 workaround），最後才找 patch／wrapper 類輪子。修法採用前先用最小重現實測，輪子卡多一行「修法來源」URL。它不取代你自己的除錯流程，重現、根因、驗收仍由你做。步驟見 [skills/wheel/references/fix.md](skills/wheel/references/fix.md)。

## 功能

- **重述問題**：先問「不做會怎樣」，能刪就裁決成 `不做`；真問題是別的 → `換題`。
- **定深度**：Quick／Standard／Full／Full＋逆向，不是每次都全跑。
- **三軸＋閉源軸**：`wheel_community.py` 一次查 GitHub issues／PRs／Discussions、HN、Stack Overflow、Reddit 做社群共識並留收據，需要社群查證的裁決沒收據登記不放行；`gh search repos`／npm／pip／brew 找輪子；deps.dev＋下載量判龍頭；閉源軸用只讀工具。
- **評分**：活躍度、授權、成本、可逆性、採用量、社群抱怨；stars 只排序不計分。
- **7 級裁決**：不做／換題／設定／採用／改用／借鏡／自造，自造是最後一格。
- **不對稱閘**：自造或帶警示才要第二意見。
- **輪子卡**：≤12 行，plan 的「輪子：」行就是卡片首行。
- **登記簿**：每張卡記一行，`review_by` 依領域變化速度（30／90／180 天）過期。

## 登記簿

```bash
python3 skills/wheel/scripts/wheel_registry.py find "<關鍵字>" "<英文說法>"   # 第 0 步
python3 skills/wheel/scripts/wheel_registry.py add [--quick] "設定｜借鏡" "<問題>" "<首選>" 90
python3 skills/wheel/scripts/wheel_registry.py audit
python3 skills/wheel/scripts/wheel_registry.py check
python3 skills/wheel/scripts/wheel_registry.py force status
python3 skills/wheel/scripts/wheel_registry.py force on <manual|auto> "<原因>"
python3 skills/wheel/scripts/wheel_registry.py force off
python3 skills/wheel/scripts/wheel_registry.py force mode <force|pause>
python3 skills/wheel/scripts/wheel_registry.py force trip "<失敗指紋>"
```

五欄 TSV：date、verdict、problem、choice、review_by；檔案在 `~/.wheel/registry.tsv`（可用 `WHEEL_REGISTRY` 覆寫）。force 狀態在 `~/.wheel/force.json`（`WHEEL_FORCE`），社群收據在 `~/.wheel/ledger.jsonl`（`WHEEL_LEDGER`）。純標準庫、無網路。需要社群查證的 `add` 要有新鮮且未用過的收據，除非是 `--quick` 或豁免的免查證裁決；一張收據只放行一張卡。腳本不在時 skill 有 `grep`／`printf` 的等價寫法，`scripts/test_skill.py` 會直接執行那段原文驗證兩邊一致。

## 社群查詢

```bash
python3 skills/wheel/scripts/wheel_community.py [--repo owner/name] [--limit N] \
  "<錯誤原文或問題>" ["<通用說法>" "<英文說法>" ...]
```

一次查 GitHub issues／PRs／Discussions、Hacker News、Stack Overflow、Reddit，最多四組說法，並寫入 `wheel_registry.py add` 會讀的收據。`ok` 與 `no-results` 代表來源有回應；限流、被擋、連不上、略過都是降級，不能當成「社群沒人提」。Reddit 官方匿名搜尋沒回應時會改查 pullpush 公開存檔，並標示 `via pullpush`。

## 測試

```bash
python3 skills/wheel/scripts/test_wheel_registry.py   # 137 項／27 案：登記簿 CLI 行為
python3 skills/wheel/scripts/test_wheel_community.py  # 35 項：outcome、parser、pullpush、收據
python3 skills/wheel/scripts/test_skill.py            # 38 項：SKILL.md 與 CLI 契約、fallback 可跑
python3 skills/wheel/scripts/test_devin_plugin.py      # 15 項：Devin plugin manifest、hook 接線、rule、文件
python3 skills/wheel/scripts/test_devin_gate.py        # 66 項：閘門判定、逃生閥、fail-open
python3 -m pytest skills/wheel/scripts/test_wheel_harness.py -q   # pytest bridge：5 個 runner 測試
```

## 觸發條件

**觸發：** 要自造、選型、「該用哪個／有沒有現成／最好的做法／最新版是多少」、新增依賴或子系統、寫超過膠水量的新程式、同一解法連敗 2 次。

**不觸發：** typo、純改既有程式、概念解釋、已有未過期輪子卡的續做。

## 血緣

`wheel` 的概念取自 deja-vu（裁決＋不對稱閘）與 dont-reinvent（授權／維護檢查），由 `coding-hermes` 的 Layer 2 於 v2.4.0 抽出成獨立 skill。沿革與各版差異見 [HISTORY.md](HISTORY.md)。

## License

MIT。Copyright (c) 2026 royalskynet。
