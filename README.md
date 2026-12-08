# public-footage-shorts

一個 Claude Skill：用網路上可以合法傳播的影片素材（以 NASA 為主），讓 Claude 剪出 9:16 直式、繁中＋英文雙語字幕的短片。

流程包含找素材與確認授權、下載、看縮圖挑畫面、找不會切到字的剪點、溶接與聲音交叉淡化、連續配樂與自動閃避、雙語字幕、結尾淡出，以及用數字驗收。

## 安裝

**Claude Code**：把整個資料夾放到 `~/.claude/skills/public-footage-shorts/`（個人）或專案的 `.claude/skills/public-footage-shorts/`。

```bash
git clone https://github.com/Yu-0312/public-footage-shorts.git ~/.claude/skills/public-footage-shorts
```

**Claude 網頁版／桌面版**：把資料夾壓成 zip，在 Skill 設定頁上傳。

需要：`ffmpeg`（含 libass）、Python 3＋`numpy`、Noto Sans CJK TC 字型。

## 用法

對 Claude 說：「用 public-footage-shorts，拿 NASA 的毅力號登陸火星素材剪一支 60 秒短片」。

也可以手動跑：

```bash
mkdir raw                                 # 放素材
scripts/contact_sheet.sh raw/clip.mp4 5   # 看素材
python3 scripts/cut_energy.py raw/clip.mp4 24.6 44.75   # 找剪點
python3 scripts/make_short.py examples/perseverance.json --preview 3,30   # 預覽幾格
python3 scripts/make_short.py examples/perseverance.json                  # 輸出到 out/
```

## 範例

`examples/` 裡有兩份實際用過的 spec。素材沒有放在這個 repo 裡，請依 `examples/SOURCES.md` 自行從 NASA 下載到 `raw/`。

兩支成片放在 [Release · demos-v1](https://github.com/Yu-0312/public-footage-shorts/releases/tag/demos-v1)，1080×1920、30 fps，點連結即可下載觀看（影片不進 repo，clone 保持輕量）。

| 縮圖 | spec | 成片 | 長度 |
| --- | --- | --- | --- |
| <img src="examples/artemis_ii.jpg" width="180"> | `examples/artemis_ii.json` | [Artemis II：月亮對你來說是什麼](https://github.com/Yu-0312/public-footage-shorts/releases/download/demos-v1/artemis-ii-moon-9x16.mp4) | 66 秒 |
| <img src="examples/perseverance.jpg" width="180"> | `examples/perseverance.json` | [毅力號登陸火星](https://github.com/Yu-0312/public-footage-shorts/releases/download/demos-v1/perseverance-mars-landing-9x16.mp4) | 62 秒 |

影片縮圖就是成片截圖；片尾的署名卡與「AI（Claude）剪輯」標示都留在影片裡。

## 素材授權提醒

NASA 影像一般不受美國著作權保護，但：要註明來源；不能暗示 NASA 背書；NASA 徽章不是公有領域；現任太空人的肖像不能用於商業廣告；AI 產出要標示。詳見 [NASA 媒體使用規範](https://www.nasa.gov/nasa-brand-center/images-and-media/)。用這個 Skill 做出的影片，預設只適合非商業的教育與分享用途。

這個 repo 不含任何 NASA 素材影片檔（成片放在 Release，`examples/` 的縮圖是成片截圖）。
