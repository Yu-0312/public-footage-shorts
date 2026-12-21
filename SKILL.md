---
name: public-footage-shorts
description: Edit a vertical (9:16) short with bilingual 繁中/English subtitles from public-domain or openly licensed online footage (NASA etc.): find, license-check, download, cut, smooth transitions, music, export.
---

# 公開素材直式短片剪輯流程

用網路上可合法傳播的影片素材，剪出一支 45～70 秒、9:16、繁中＋英文雙語字幕的短片。所有剪接在一次 FFmpeg 編碼中完成，規格寫在一份 JSON（spec）裡，改片＝改 spec 重跑。

這個 Skill 的工具都在 `scripts/`：

| 檔案 | 用途 |
| --- | --- |
| `scripts/make_short.py` | spec → 成片（版型、溶接、交叉淡化、配樂、字幕、淡出），一次編碼；剪之前自動呼叫 prep_media |
| `scripts/prep_media.py` | 檢查並修正素材格式（HDR、10-bit、可變幀率、旋轉、沒音軌…），沒問題的檔不動 |
| `scripts/cut_energy.py` | 量人聲頻段音量，找不會切到字的剪點 |
| `scripts/contact_sheet.sh` | 做帶時間碼的縮圖牆，讓 Claude 看素材挑畫面 |
| `scripts/quality.py` | 規格、字幕閱讀時間／重疊、來源紀錄、實際影片的阻斷式驗收 |
| `scripts/verify_short.py` | 單獨複驗已輸出的影片，失敗回傳非零退出碼 |

`make_short.py` 是製片入口；`_render_short.py` 是內部渲染器，不可直接當交付入口。

範例 spec 在 `examples/`。

## 0. 一條片是怎麼生出來的（先看這個）

```
你說一句話（主題／順序／要不要配樂）
        │
        ▼  （模型，不是腳本）
① 決定主題與段落順序 → ② 找素材、核授權 → ③ 下載到 raw/ → ④ 看縮圖牆挑畫面
        │                                     每支素材都經過 prep_media 自動修正格式
        ▼
⑤ 把決定寫成 spec.json：幾段、哪個檔、從幾秒到幾秒、什麼版型、字幕、要不要配樂
        │
        ▼  （腳本 make_short.py，不判斷內容、不重排順序）
⑥ 規格預檢 → 暫存 FFmpeg 渲染 → 阻斷式驗收 → 通過後才交付 out/*.mp4
        │
        ▼  （模型）
⑦ 抽格看畫面、量響度、量剪點跳動 → 有問題就改 spec 重跑
```

- **①②④⑤⑦ 是模型的判斷**：腳本完全不會解讀你的文字，也不會自己挑畫面。寫進 spec 的段落順序就是成片順序。
- **⑤→⑥ 是腳本**：你只要改 spec 再跑一次，成片就跟著變；同一份 spec 重跑得到同樣的片。
- 所有時間碼都是「原始素材檔的時間」，不是段落內的秒數。
- 素材與輸出路徑維持相對「執行命令的目錄」，不是相對 spec 所在目錄。
- 每次製片使用獨立 `work_dir/builds/<build_id>/`，避免兩次製片的字幕、配樂或快取互相覆蓋。

## 1. 聲音規則：原聲優先，配樂只能自己生成

- **素材有原聲就用原聲**。只有素材真的沒音軌（或使用者明說要靜音）才寫 `silent`。不准把有音軌的段落寫成 `silent` 來「統一風格」，那等於把聲音歸零。
- **要配樂，就自己生成一段真的能聽的配樂**：用合成器／樣本檔做出來的和弦、撥弦、鼓點都算，頻率、包絡、節奏由你決定；也可以呼叫可用的音訊生成模型，把結果存成 `music.wav`（立體聲、48kHz）再放進 spec。**不能**用一段雜訊、單音正弦波、或沉默假裝是配樂。
- 沒有生成配樂，就不要有配樂：spec 不寫 `music`，腳本會**只輸出原聲**（輕微自動增益後做響度正規化，接進播放器不會太小聲），不會加入任何聲音，也不會把原聲歸零。
- 使用者要「無音樂版」時，直接不寫 `music`，輸出就是純原聲。
- **全片都沒有原聲、又沒寫 `music` → 腳本會直接報錯**（避免默默輸出一支說不出話的片）。要嘛換有聲音的素材，要嘛自己生成配樂寫進 `music.file`。
- 素材明明有音軌卻被標 `silent` 時，腳本會逐一列出是哪幾段——看到這個警告就回去改，不要放著不管。
- 交付時說清楚：哪些段落有原聲、配樂是你生成的哪一種（和弦墊、撥弦、節奏），以及哪些段因為素材無聲而只有你生成的配樂。

`music` 的三種寫法（`scripts/make_short.py` 已照這個行為實作）：
```json
"music": {"file": "music.wav", "bed": 0.3}   // 你生成的配樂檔，會沿時間軸自動補長／裁短並做淡出曲線
"music": {"bed": 0.3}                        // 用內建合成器做的和弦墊＋撥弦（真的要配樂、又拿不到檔案時）
// 完全不寫 music                              // 只有原聲；不加入任何聲音，也不做側鏈壓縮
```
- `file` 要立體聲、48kHz（腳本會轉）；檔比片短會補靜音、比片長會裁掉，配樂長度永遠不會改變成片長度。檔案不存在，或峰值低於 −60 dB 被判定為無聲時會直接停下並說明——不要拿沉默充當配樂。
- 配樂只會套在配樂軌上；原聲走另一條路，不會被配樂曲線影響。

## 2. 先講清楚的事
- 只用可以公開傳播的素材。每支素材都要記下：來源網址、製作單位、授權條件。
- 預設影片用途是「非商業、教育／分享」。使用者若要拿去做廣告、業配、商品，先停下來告訴他限制。
- 每支成片最後都要有署名卡：素材來源＋「AI（Claude）剪輯，非原單位官方製作」。

## 3. 找素材與確認授權

首選 NASA（影像大多不受美國著作權保護，有官方字幕）：
- 搜尋：`https://images-api.nasa.gov/search?media_type=video&q=<關鍵字>`
- 各解析度：`https://images-api.nasa.gov/asset/<nasa_id>`（~orig / ~large / ~medium / ~mobile .mp4）
- 官方字幕：`https://images-api.nasa.gov/captions/<nasa_id>` → 回傳 SRT 位置。有它就不用 Whisper，時間碼也更準。
- 檔案：`https://images-assets.nasa.gov/video/<id>/<id>~medium.mp4`（id 要 URL encode）

NASA 規則（https://www.nasa.gov/nasa-brand-center/images-and-media/）：
- 註明來源（NASA，或描述裡寫的署名，例如 NASA/JPL-Caltech；Webb 影像是 NASA, ESA, CSA, STScI）。
- 不可暗示 NASA 背書；NASA 徽章與標準字不是公有領域：標題不要寫成像官方出品（例如不要用「NASA ○○」當片頭），不要用片尾的 NASA 徽章卡。
- 現任太空人／員工的姓名、肖像不可用於商業產品或廣告。
- AI 產出要標示，不可說「NASA 審核過」。
- 描述或畫面標註其他著作權人（如 ©某機構）的素材不要用。

其他可用來源：維基共享資源（逐檔看授權）、Pexels／Pixabay（看各站授權）、Blender 開放電影（CC BY，標作者）。不要搬 YouTube 上別人的影片。

維基共享資源一定要帶 User-Agent，不帶會被 403：

```bash
UA='public-footage-shorts/1.0 (contact: you@example.com)'
# 搜尋：授權、作者一起拿，才知道能不能用
curl -s -A "$UA" "https://commons.wikimedia.org/w/api.php?action=query&format=json&generator=search&gsrsearch=filetype:video%20<關鍵字>&gsrnamespace=6&gsrlimit=20&prop=imageinfo&iiprop=url|size|extmetadata&iiextmetadatafilter=License|Artist|ImageDescription"
# 下載原檔（url 欄位就是）
curl -L -A "$UA" -o raw/<name>.webm "<imageinfo.url>"
```

只用 License 是 public domain / CC0 / CC BY / CC BY-SA 的；`LicenseShortName` 與 `Artist`（作者）抄進素材清單。很多 .webm 是無聲檔，先確認有沒有音軌再決定用它當「有原聲」的片段。

Pexels、Pixabay 不需要 API key 也能在網頁上找，但下載連結要從頁面取得；授權以各站授權頁為準（Pexels 免費可修改、不強制標示，但不可暗示背書）。

**搜尋標題不可信**：標題寫「Firefly Takeoff」的可能是飛機、「Glowing Fireflies」可能是燒瓶實驗。一律先用第 6 步的縮圖牆看過畫面再決定。

## 4. 下載
- 本機 Claude Code：直接 `curl -L -o raw/<name>.mp4 <url>`。
- 若 shell 連不到素材網站：用使用者的瀏覽器下載（在頁面內 fetch 成 blob → `<a download>` 點擊），存到「下載項目」，再搬進 `raw/`。下載前跟使用者確認檔名、來源、大小。連續下載可能被瀏覽器擋，失敗兩次就停下來請使用者檢查瀏覽器的下載提示。
- ~medium 通常是 1080 或 1280 寬，夠做直式版面；~mobile 可能只有 320×180，太糊就不要用。
- 原檔放 `raw/` 永不修改。

## 5. 素材格式：丟進 raw/ 就好，不用手動轉檔
任何來源的影片都一樣處理，包含使用者用手機拍的。`make_short.py` 剪之前會對每支素材跑 `prep_media.py`：

| 偵測到 | 自動處理 |
| --- | --- |
| HDR（HDR10/PQ、HLG、Dolby Vision；iPhone 預設） | 色調映射成 SDR BT.709（mobius，參考白 203 nits），不會灰白褪色 |
| 10-bit／12-bit、4:2:2 | 轉 8-bit yuv420p |
| 可變幀率（手機常見） | 轉固定 30fps；在播放器上讀到的時間點照樣對得上 |
| 旋轉資訊（直拍） | 把旋轉套用到畫面，直的就是直的 |
| 交錯掃描 | 去交錯 |
| 沒有音軌 | 補一條靜音立體聲 |
| 寬或高是奇數 | 改成偶數 |

- 沒有任何問題的檔直接使用、不重新編碼；轉好的檔放 `work/media/`，原檔沒變就沿用。
- 想先看報告：`python3 scripts/prep_media.py raw/* --check`。執行時把它印出的每一行轉述給使用者（例如「IMG_0412.MOV：HDR→SDR、可變幀率→30fps、套用旋轉、補靜音音軌」）。
- 縮圖牆、`crop` 座標都量「播放器看到的畫面」（已轉正、已轉好的檔）；`rotate` 版型只給沒有旋轉資訊、在播放器裡也橫躺的畫面，手機直拍不要用。
- ffprobe 讀不了的檔（損毀、非影片）會直接報錯並指出檔名，請使用者重新匯出。

## 6. 看素材、挑片段
- 先跑 `python3 scripts/prep_media.py raw/*`，再對它回傳的檔做縮圖牆：`scripts/contact_sheet.sh <檔案> 5`，Claude 看圖挑畫面。
- 用 ffprobe 查解析度、長度、有沒有聲音（volumedetect 平均 -91dB = 無聲）；沒有音軌的素材只能當 B-roll，不要當「有原聲」的片段。
- 畫中畫版面（一個畫面裡有好幾格）：抽全解析度單格，量出要的那一格座標，用 `crop` 版型。
- 側裝鏡頭（畫面橫躺）：裁掉黑邊後轉 90 度，用 `rotate` 版型。
- 挑 4～6 段有話的片段（每段 6～12 秒），搭 1～2 段無聲 B-roll 當開場。

## 7. 找剪點（不吃字）
字幕時間碼只是大概；底下有配樂時 silencedetect 會失效。用 `scripts/cut_energy.py raw/talk.mp4 9.45 29.75 42.05` 量每個預計剪點前後的人聲頻段音量，剪在最近的低谷。

- 每段頭尾各留 0.2～0.7 秒沒人說話的「手把」。兩句只隔 0.1 秒的地方不要切，換一句。
- 同一支素材連續、只是換版面：下一段 in = 上一段 out − fade，交疊的是同一段聲音，不會重音。
- 字幕若有明顯聽打錯誤（例如 sands 應為 signs），英文照正確內容寫。

## 8. 寫 spec、預覽、輸出
spec 格式見 `examples/` 與 `docs/QUALITY.md`。

- **`sources` 是必要欄位**：每個素材檔都有 `file`、`url`、`credit`、`license`；這是可追溯紀錄，程式不會替你判斷授權是否有效。來源署名必須出現在最後的 CREDIT 字卡。
- 最後一段是 `card`；CREDIT 字卡要在結尾卡內持續至少 1.8 秒（結尾卡更短時，至少涵蓋整張卡）。
- 雙語字幕每句至少 0.6 秒；繁中不超過 12 字／秒，英文不超過 25 字元／秒；過長或重疊就改斷句與剪接，不能直接繞過檢查。這些是可設定的製作預設，並非留存率研究的結論。
- 特殊需求可用 `quality` 記錄數值覆寫，**必須附 `why`**，會連同規格存進製作紀錄。

- 版型 kind：box（16:9 置中＋模糊放大背景）、silent（box 但靜音）、crop（裁畫中畫的一格，fg_top 控制位置）、rotate（側裝鏡頭轉直）、card（深色結尾卡）。
- **原音**：除了 silent 或寫了 `mute: true`，所有版型都保留素材原音。素材本身沒音軌時，終端會印出「這段只有配樂」，交付時要說明。環境音（浪聲、風聲、街聲）比人聲小很多，容易被配樂蓋掉：想要它清楚，把該段 `volume` 調到 1.2～1.5，不要只靠配樂變小。
- **subs 的 in/out 是原始素材檔的時間軸**（跟該段的 in/out 同一條軸），不是段落內秒數。超出範圍或 in ≥ out 會直接報錯停下，不會默默吞掉。
- 字卡 mv：TITLE／KICK 從**畫面頂端**算，CREDIT 從**畫面底部**算。
- 時間寫法："S<i>+x" 第 i 段開始、"E<i>-x" 第 i 段結束、"END-x" 片尾。
- 畫面很高時（crop、rotate）調 layout 把字幕移到畫面下方，避免蓋到。
- 先 `python3 scripts/make_short.py spec.json --preview 3,20,40` 看最滿的幾格（存在 `work/`），再正式輸出 `python3 scripts/make_short.py spec.json`。

## 9. 讓剪點不明顯（腳本已內建，調參數時記得原則）
1. 留手把（第 4 步）。
2. 畫面溶接：同段落 0.25～0.4 秒；大段落轉換 0.6 秒 fadeblack；最後一段接結尾卡 0.8～1.0 秒。
3. 聲音交叉淡化長度＝畫面溶接長度（xfade 與 acrossfade 同 duration），否則每過一個剪點就多一點不同步。
4. 全片一條連續配樂：開場、結尾大聲，中段 bed 0.2～0.3；sidechaincompress（ratio 3、release 900）讓人聲自動壓低它，不要用重壓縮以免「抽氣」。配樂只用乾淨的和弦與撥弦，不加噪音底、不刻意失諧。
5. 標題常駐跨過剪點當視覺錨點。
6. 結尾不要硬停：溶接到結尾卡 → 畫面最後 1.2 秒淡出黑、聲音最後 2.5 秒淡出、配樂最後一個和弦回到主和弦延長。
7. 文字一律用固定座標（\an8\pos），否則字幕引擎會在轉場時把重疊的字推開。

## 10. 驗收（用數字，不靠感覺）
`make_short.py` 會自動先檢查規格，再驗收實際渲染。任一硬性檢查失敗就退出 1，候選片留在 build 工作目錄，**不會覆蓋指定的正式成片**。指定路徑如已有舊版合格片會保留，務必用最新紀錄的 `output_sha256` 確認要交付的版本。

會阻擋交付的項目：素材／來源紀錄缺失、來源時間越界、字幕停留不足／讀速過快／預估行數過多／重疊、缺結尾署名、1080×1920／30fps／yuv420p 不符、成片長度偏差、影音軌長度偏差、缺音軌／無可聽音訊、響度與真峰值不符、完整解碼失敗、製片期間素材內容改變。

每次嘗試留下：`spec.json`、`preflight.json`、`renderer.log`、`verification.json`（渲染後）或 `failure.json`。`work_dir/build_log.jsonl` 與 `BUILD_LOG.md` 記錄開始、通過、失敗、耗時、規格與輸入雜湊、交付檔雜湊。預覽記為 `preview`，不當成合格成片。

單獨複驗：
```bash
python3 scripts/verify_short.py spec.json out/video.mp4 --report work/recheck.json
```

自動驗收通過後仍要人工看畫面、聽聲音；估算文字空間不等於實際字型邊界，人臉遮擋、敘事品質、翻譯真實性與剪點語意仍需看素材確認。

- 抽 4～6 格（開場、最滿的字幕、每種版型、結尾卡）看字有沒有蓋到臉、被推開、看不清。
- 響度：`ffmpeg -i out.mp4 -af ebur128 -f null -` → Integrated 約 -14 LUFS。
- 每個剪點前後 ±0.3 秒、相鄰 50ms 的最大音量跳動：硬切常見 10～18 dB，處理後應在 3～5 dB；若仍高，看是不是原片的自然停頓。
- 最後 3 秒音量要平順下降；blackdetect 確認中間沒有意外黑畫面。
- 交付時附上素材清單：每支素材的 nasa_id／網址、署名、授權條件、用途限制。
- **blackdetect 會誤報**：深色海面、夜空、暗場都常被判成黑畫面，它只當提示，一定要抽格確認；中間用 `fadeblack` 轉場時，那幾秒被報成黑畫面是正常的。

需要：ffmpeg（含 libass）、Python 3＋numpy、Noto Sans CJK TC 字型。

- 字型先確認：`fc-list :lang=zh-Hant | head`。沒有 Noto Sans CJK TC 時 libass 會用 fallback，字可能變方塊或大小不對；macOS 用 `brew install --cask font-noto-sans-cjk-tc`，或把 Noto Sans TC 的 .otf 放進 `~/Library/Fonts`。
- 素材是人聲以外的聲音（環境音、音樂、沒人講話）時，`cut_energy.py` 量的 300–3000 Hz 人聲頻段沒有意義——直接跳過，改用縮圖牆＋抽格決定剪點。
