"""產品名稱、版本號與專案網址（主程式、安裝程式、打包腳本共用）。每次更版只改 VERSION。

改名時：改 NAME、EXE，把舊的加進 OLD_NAMES、OLD_EXES，再改 locales 的譯名、tools/portable_readme*.txt 與 README。
設定資料夾、解除安裝機碼、授權檔裡的產品代號維持 MeetingRecorder，更新時才接得上舊版。
"""
from edition import EDITION
from i18n import mark, tr

VERSION = "1.10"
NAME = mark("交付錄")
EXE = "HandoffClip"
TAGLINE = mark("會議錄音與問題單工具")
OLD_NAMES = ["會議錄音工具", "会议录音工具", "Meeting Recorder", "会議録音ツール"]      # v1.8 以前，用來清掉舊捷徑
OLD_EXES = ["MeetingRecorder"]
APP_NAME = f"{tr(NAME)} {EDITION}".strip()
GITHUB_URL = "https://github.com/chrixtal/meeting-recorder"
CHANGELOG_URL = GITHUB_URL + "/blob/main/CHANGELOG.md"
