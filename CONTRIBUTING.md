# 參與交付錄的開發

歡迎回報問題、改進程式與文件，或加上新的介面語言。（[English version below](#contributing-to-handoffclip)）

## 開始之前

- 發現問題或有想法，先開 Issue。改動比較大時，請先在 Issue 討論，免得做完才發現方向不合。
- **不要附上真實會議的錄音、逐字稿、畫面或客戶資料**，請用自己做的測試內容。

## 送出修改

1. 照 [README](README.md#自行建置) 準備開發環境，從 `main` 開一個分支。
2. 畫面文字與註解用繁體中文，畫面文字要用 `tr("…")` 包起來。加新語言只需要多一個翻譯檔，做法見 README 的「介面語言」。
3. 送出前執行 `tools\run_tests.py`，並補上這次修改的測試。
4. 開 Pull Request，勾選「我同意貢獻條款」。**沒有勾選的 Pull Request 不會合併。**

## 貢獻條款

版本 1.0（2026-12-24）

這份條款讓專案可以同時提供免費的開源版（Community）和收費版（Business）。你的著作權仍然是你的。

**用語**

- 「專案」：交付錄 HandoffClip，也就是這個版本庫，以及以它為基礎的版本。
- 「維護者」：GitHub 帳號 `chrixtal` 的持有人，以及日後承接本專案權利的個人或公司。
- 「貢獻」：你主動提交、供專案採用的任何內容，包括程式、文件、翻譯、圖片與測試。你貼在 Issue 或留言裡、供專案使用的程式片段也算。

**1. 著作權仍屬於你**
這份條款是授權，不是轉讓。你可以把自己的貢獻用在其他地方。

**2. 你給所有人的授權**
你的貢獻以 [AGPL-3.0-or-later](LICENSE) 提供給所有人，和專案相同。

**3. 你另外給維護者的授權**
你授予維護者全球、永久、不可撤回、非專屬、免權利金的著作權授權，可以重製、改作、編輯、散布、公開傳輸、公開展示你的貢獻，並可以轉授權，或把這項授權隨專案移轉。維護者可以用任何條款提供包含你貢獻的版本，**包括收費、不公開原始碼的版本（例如交付錄 Business）**，不需要另外徵求同意或付費。

**4. 維護者的承諾**
已收進 Community 並發布的貢獻，會繼續以 AGPL-3.0-or-later 或其他經 OSI 認可的開源授權提供，不會收回。

**5. 專利**
如果你的貢獻本身，或它和專案結合後，一定會用到你有權授權的專利，你授予維護者與所有使用專案的人全球、永久、不可撤回、非專屬、免權利金的使用權，僅限於使用、製作、散布專案所需的範圍。

**6. 著作人格權**
在上述授權範圍內，你同意不對維護者和取得授權的人行使著作人格權，例如要求在畫面上標示姓名，或反對後續修改。維護者會保留版本紀錄裡的作者資訊。

**7. 你的保證**

- 貢獻是你自己的創作，或你有權依這份條款提供。
- 如果和你的工作或接案有關，你已經取得雇主或客戶同意。
- 包含別人的程式、素材或模型時，你已在 Pull Request 註明來源與授權。
- 有用 AI 工具產生的部分，你已經檢查過，並在 Pull Request 註明。
- 貢獻裡沒有真實的個人資料、客戶資料或營業秘密。

日後發現以上任何一項不正確，請儘快通知維護者。

**8. 沒有其他義務**
貢獻依現況提供，除了第 7 條，你不負擔任何保證責任，也沒有義務提供支援。維護者可以決定是否採用、修改或移除貢獻，雙方都不因此產生報酬。

**9. 條款更新**
條款日後可能修改，新版只適用於修改後提交的貢獻。

**10. 準據法與語言**
這份條款以中華民國（臺灣）法律為準據法。中文版與英文版不一致時，以中文版為準。

**怎麼算同意**
在 Pull Request 勾選「我同意貢獻條款」就代表同意，適用於該次與之後提交的貢獻。代表公司或團體提交時，勾選的人要有權代表它同意。

---

# Contributing to HandoffClip

Bug reports, code, documentation and new interface languages are welcome.

- Open an issue first, especially for larger changes.
- **Never attach real meeting recordings, transcripts, screenshots or customer data.** Use test content you made yourself.
- Set up the project as described in the [README](README.md), work on a branch from `main`, run `tools\run_tests.py`, and add tests for your change.
- Open a pull request and tick "I agree to the Contribution Terms". **Pull requests without it are not merged.**

## Contribution Terms

Version 1.0 (2026-12-24). This is a translation. The Chinese version above prevails.

These terms allow the project to offer both a free open-source edition (Community) and a paid edition (Business). You keep your copyright.

**Definitions.** "Project" means 交付錄 HandoffClip, i.e. this repository and editions based on it. "Maintainer" means the holder of the GitHub account `chrixtal` and any person or company that later takes over the rights in the Project. "Contribution" means anything you intentionally submit for use in the Project, including code, documentation, translations, images and tests, and code snippets you post in issues or comments for that purpose.

1. **You keep your copyright.** These terms are a license, not an assignment. You may use your Contribution elsewhere.
2. **License to everyone.** Your Contribution is provided to everyone under [AGPL-3.0-or-later](LICENSE), the same as the Project.
3. **Additional license to the Maintainer.** You grant the Maintainer a worldwide, perpetual, irrevocable, non-exclusive, royalty-free copyright license to reproduce, modify, compile, distribute, publicly transmit and publicly display your Contribution, with the right to sublicense, and to transfer this license together with the Project. The Maintainer may offer versions that include your Contribution under any terms, **including paid, closed-source versions such as HandoffClip Business**, without further consent or payment.
4. **The Maintainer's commitment.** Contributions that have been accepted into and released with Community will remain available under AGPL-3.0-or-later or another OSI-approved open-source license.
5. **Patents.** If your Contribution, alone or combined with the Project, necessarily uses a patent that you have the right to license, you grant the Maintainer and everyone who uses the Project a worldwide, perpetual, irrevocable, non-exclusive, royalty-free license to it, limited to what is needed to use, make and distribute the Project.
6. **Moral rights.** Within the scope of these licenses, you agree not to assert moral rights against the Maintainer or its licensees, for example by requiring your name to be shown in the interface or by objecting to later changes. The Maintainer will keep the author information in the version history.
7. **Your assurances.** The Contribution is your own work, or you have the right to provide it under these terms. If it relates to your employment or client work, you have the employer's or client's consent. You have stated in the pull request the source and license of any third-party code, material or models. You have reviewed any part generated with AI tools and said so in the pull request. The Contribution contains no real personal data, customer data or trade secrets. If you later learn that any of this is incorrect, please tell the Maintainer promptly.
8. **No other obligations.** Contributions are provided as is. Apart from section 7 you give no warranty and have no duty to provide support. The Maintainer may decide whether to use, change or remove a Contribution. No payment is due from either side.
9. **Changes.** These terms may be revised. A new version applies only to Contributions submitted after the change.
10. **Governing law and language.** These terms are governed by the laws of the Republic of China (Taiwan). If the versions differ, the Chinese version prevails.

**How to agree.** Ticking "I agree to the Contribution Terms" in a pull request means that you agree, for that Contribution and for later ones. If you submit on behalf of a company or group, you must be authorized to agree for it.
