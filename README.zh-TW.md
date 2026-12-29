# Review Relay Local｜離線多模型審查交接工具

當 Dot、Codex、Claude 或任何不同開發協作者分批審查同一個 PR 時，常發生同一份程式被重做、原作者與審查者混淆、基底已更新卻引用舊證據，或中斷的任務沒有交接。Review Relay Local 是一個從零開發、完全獨立的 Python 標準庫 CLI，讓操作者維護單一本機 JSON 紀錄。

**v0.1.0 原型。** 已於 Linux / Python 3.12 測試；原生 Windows/macOS 尚未實測。無額外套件、API、網路、資料庫服務或 AI 呼叫。

## 立即試用

解壓縮、開啟終端機並切到此資料夾：

    python3 examples/demo.py
    python3 -m unittest discover -s tests -v

Windows 若已安裝 Python，可用 `py -3` 替代 `python3`。範例完全用虛構資料、暫存目錄，跑完只清除範例自己的暫存檔。

## 功能

- 以任務ID、repo標籤、PR、分支及完整head/base/merge-base SHA核對審查範圍。
- 同一PR只有一個任務；相同head/base重複登記或結果不重複增加輪次。
- Author與reviewer不同、一次只有一個有效claim；新head/base若舊claim未安全釋放，拒絕更新。
- 用checkpoint記錄交接位置，release後可重新領取；阻擋狀態須明確授權才解除。
- 最多三輪完成審查（PASS、CONDITIONAL PASS、FAIL）；中斷、checkpoint、空佇列不計入。
- 單一本機JSON搭配鎖及原子替換、可選revision核對；遇損毀或衝突停止，不覆蓋資料。

## 實際流程

init：建立本機紀錄；observe：以已驗 Git metadata 與授權參考登記；claim：指定審查者領取；checkpoint：保存證據參考；record：寫入結果；status：查閱；release / unblock：人工安全交接。詳細命令見英文 README。無需將任何遊戲、企業或私人程式搬進本工具。

**重要：**本工具不會啟動 AI，不會證明模型正在執行、身分真實或 quota 使用，也不會自動連 GitHub、合併或部署。資料由操作者手動填寫，僅格式核對；不可將不受信任文字當指令。只用單機、可信目錄、業務或敏感資料不要放進 ledger。共享硬碟/雲端同步無分散式鎖保障；遇異常鎖先確認原作業真的停了，再由人處理。既有真實任務系統並未被修改或替換。

以 MIT 授權發布，詳見 [LICENSE](LICENSE)。
