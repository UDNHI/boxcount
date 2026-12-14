# boxcount

用手機拍 DS 的 PC 箱子畫面，自動數出箱子裡有哪些寶可夢、各幾隻，並跟地區圖鑑、全國圖鑑對照，列出還缺哪些。

不用讀存檔，也不用改機：只要能拍照就能用。

目前支援：

| 遊戲 | `--game` | 狀態 |
|---|---|---|
| 黑2／白2 | `b2w2` | 已用 15 箱實拍驗證（450 格，99.6%） |
| 黑／白 | `bw` | 已用 6 箱實拍驗證（180 格，99%） |

## 能做／不能做

- ✅ 每格的種類（含有外觀差異的型態，例如未知圖騰、四季鹿、公母外觀不同的種類）、蛋
- ✅ 每種數量、地區圖鑑與全國圖鑑的有／缺清單、可搜尋的報表（含每隻在哪一箱）
- ❌ 異色、性別（外觀相同的種類）、性格、個體值：箱子圖示看不出來
- ⚠️ 算的是「箱子裡實際有的」，不是遊戲內圖鑑的「見過／捕獲」數字

## 下載（Mac）

1. 到 Releases 頁面下載 `boxcount-<版本>-mac-arm64.dmg`（Apple 晶片的 Mac；Intel Mac 請從原始碼安裝）
2. 打開 dmg，把 boxcount 拖進「應用程式」
3. **第一次打開**：App 沒有付費簽章，macOS 會說「無法驗證開發者」而擋下來。
   到「系統設定 → 隱私權與安全性」，往下捲到「安全性」，按 boxcount 旁邊的「仍要打開」（Open Anyway）。
   只有第一次需要。
4. 所有操作都在 App 的視窗裡；關掉視窗就結束。

資料存在家目錄的 `boxcount` 資料夾（視窗右上角的「打開資料夾」）。遇到問題時，那裡的 `boxcount.log` 記錄了程式的訊息。

Windows 版還沒有：請從原始碼安裝。

## 從原始碼安裝（Windows、Intel Mac、開發者）

```bash
python3 -m venv .venv
.venv/bin/pip install -e '.[heic]'      # heic：直接讀 iPhone 的 HEIC 照片
.venv/bin/boxcount                       # 用瀏覽器打開介面
```

## 使用

以下都在 App 視窗（或瀏覽器）裡點：

1. **第一次使用：準備參考圖示**：按「選擇圖示資料夾…」，選你下載的圖示包資料夾（見下方「參考圖示」），程式會自己找出第五世代那一組並複製一份。寶可夢的名稱與圖鑑資料已經內置，不用另外下載；整個程式不會連網。
2. **新增卡帶**：取個名字（例如「白2」）、選遊戲。
3. **放照片**：拖進視窗，或點一下選檔案。拍壞或放錯的照片按縮圖下的「移除」：照片移到垃圾桶，這張的結果一起拿掉，其他照片不用重跑。
4. **開始辨識**：第一次用某個遊戲時會先自動校正（約 1～2 分鐘），之後同遊戲的卡帶就直接辨識。
5. **逐格確認**：對照遊戲畫面修正錯的格子，按「儲存」。改正的答案會直接用在報表上。
6. **看報表**：圖鑑（有／缺／重複，點一下看牠在哪一箱）、箱子（每箱的辨識結果，可搜尋名字或編號）、統計（各世代進度、重複最多、型態明細）。同樣的資料也有 CSV 在卡帶的 `out/` 資料夾，給 Excel／Numbers 用。

資料存在工作區資料夾：App 一律用 `~/boxcount`（可用環境變數 `BOXCOUNT_WORKSPACE` 改）；
指令列在有 `boxcount.toml` 的資料夾（或它的子資料夾）執行就用那裡，否則用 `~/boxcount`，也可以用 `boxcount --workspace <資料夾>` 指定。

### 參考圖示

第五世代的箱子圖示（32×32、透明背景 PNG）。圖像屬於遊戲權利人，本專案不附。
開發時用的是 veekun（veekun.com）下載區的 Pokémon icons 圖示包；整包解壓縮後直接選最外層資料夾即可。
其他來源也可以，只要裡面有一個資料夾長這樣：

```
1.png … 649.png              全國編號（必要）
201-b.png、585-autumn.png …   外觀不同的型態：<編號>-<型態>.png
egg.png                      蛋（建議）
female/521.png …             公母外觀不同的母的版本（建議）
```

在 3DS 上玩 DS 遊戲時，畫面預設會被放大而變模糊；開啟遊戲時按住 START 或 SELECT 可以用原始解析度顯示（未實測）。

### 拍照建議

- 只拍下螢幕也可以，上下螢幕一起拍也可以（程式會挑下面那個）
- 正面拍、整個螢幕入鏡、避免反光；不用很正，程式會校正透視
- 校正用的照片：不同箱子 5 張以上，箱子越滿越好
- 程式沒對準螢幕的照片會在卡帶頁標紅框：點「手動對位」，把四個黃點拖到下螢幕發亮畫面的四個角，
  存檔後只會重跑那一張。差一點沒關係，程式會再自動微調。
  （指令列用法：在存檔資料夾的 `corners.json` 寫
  `{"IMG_0001.jpg": [[左上x, 左上y], [右上x, 右上y], [右下x, 右下y], [左下x, 左下y]]}`，座標是原照片像素）

### 逐格確認

點格子開面板：Enter＝程式對、1／2／3＝選候選、輸入中／日／英文名或編號搜尋、0＝空格、?＝不確定。
黃框是程式沒把握的格子；「只看待確認」可以只顯示這些。確認過的格子會：

- 讓報表改用你確認的答案
- 當作標準答案，卡帶頁會顯示「程式在你確認過的格子中答對幾格」

## 指令列（進階／開發用）

網頁做的事都有對應指令，資料夾也是同一份：

```bash
boxcount init saves/white2 --game b2w2 --name 白2   # 建立卡帶資料夾，照片放進 saves/white2/photos/
boxcount calibrate saves/white2                    # 校正（每個遊戲一次）
boxcount run saves/white2                          # 辨識
boxcount review saves/white2                       # 逐格確認
boxcount summarize saves/white2                    # 報表 → saves/white2/out/report.html
boxcount evaluate saves/white2                     # 正確率細節（錯在哪幾格）
```

指令列使用時，圖示路徑寫在 `boxcount.toml`（範本：`boxcount.example.toml`）。

## 資料夾

```
boxcount.toml            工作區設定（圖示路徑）
icons/                   參考圖示（自備；網頁上傳的放在 icons/gen5/）
calibration/<遊戲>/      UI 範本、格子座標（boxcount calibrate）
saves/<名稱>/            一片卡帶一個
  save.json              {"game": "b2w2", "name": "白2"}
  photos/                照片
  labels.csv             確認頁存的答案
  overrides.csv          手寫修正（可選）：photo,row,col,correct
  out/                   cells.csv、report.html、除錯圖…
```

## 運作方式

1. **找螢幕**：已校正的遊戲用 UI 範本的 SIFT 特徵在原照片裡找螢幕；找不到再用 Canny／Otsu 輪廓 → 凸包近似四邊形 → 挑 4:3、位置在下面的那個。
   透視校正成 256×192 的 4 倍。都失敗的照片在網頁上標紅框，可以手動拖四個角
2. **精細對位**：用每箱都一樣的 UI（按鈕、外框）做 ECC homography，對齊到 UI 範本
3. **比對**：每格跟所有參考圖示做帶遮罩的 `TM_CCOEFF_NORMED`，前 12 名再用每通道 gain/offset 擬合後的殘差重排
4. **空格判斷**：格子中央有多少「周圍壁紙沒有的顏色」＋比對分數相對同箱空格的 z 分數
5. **校正（calibrate）**：所有照片對齊後取中位數當 UI 範本；格子座標用「每個位置最像某個圖示的程度」窮舉原點與間距，並用「照片之間變化大小」壓低固定 UI 區域

## 開發

```bash
boxcount synth /tmp/synth -n 6 && boxcount run /tmp/synth --no-register && boxcount evaluate /tmp/synth
```

合成照片不需要任何實拍資料，用來檢查程式邏輯；正確率請以實拍、且沒拿來調過參數的照片為準。

打包 Mac App（需要有 tkinter 的 Python 3.11+）：

```bash
PYTHON=python3 packaging/build_mac.sh     # → dist/boxcount.app、dist/boxcount-<版本>-mac-<架構>.dmg
```

新增遊戲：在 `boxcount/games/` 加一個設定檔（圖示組、地區圖鑑、對位要排除的區域、格子預設值），再用實拍照片跑 `calibrate`。
新的地區圖鑑或語言要重新產生內置的名稱資料：`boxcount data`（從 PokeAPI 下載原始表格到 `build/pokeapi-raw/`，整理後寫進 `boxcount/pokeapi/`）。

名稱與圖鑑資料來自 [PokeAPI](https://github.com/PokeAPI/pokeapi)，以 BSD-3-Clause 授權內置在 `boxcount/pokeapi/`（授權全文見該資料夾的 `NOTICE.txt`）。Pokémon 相關名稱與圖像之權利屬於其權利人；本專案不包含任何遊戲圖像。

## 授權

程式碼以 [MIT 授權](LICENSE) 釋出：可以自由使用、修改、再發布，只要保留原本的著作權聲明。這個授權只涵蓋本專案的程式碼；`boxcount/pokeapi/` 的資料依 PokeAPI 的 BSD-3-Clause 授權，遊戲圖示、名稱等仍屬其權利人。
