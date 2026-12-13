# boxcount

用手機拍 DS 的 PC 箱子畫面，自動數出箱子裡有哪些寶可夢、各幾隻，並跟地區圖鑑、全國圖鑑對照，列出還缺哪些。

不用讀存檔，也不用改機：只要能拍照就能用。

目前支援：

| 遊戲 | `--game` | 狀態 |
|---|---|---|
| 黑2／白2 | `b2w2` | 已用 15 箱實拍驗證（450 格，99%） |
| 黑／白 | `bw` | 設定檔已有，待實拍驗證 |

## 能做／不能做

- ✅ 每格的種類（含有外觀差異的型態，例如未知圖騰、四季鹿、公母外觀不同的種類）、蛋
- ✅ 每種數量、地區圖鑑與全國圖鑑的有／缺清單、HTML 報表
- ❌ 異色、性別（外觀相同的種類）、性格、個體值：箱子圖示看不出來
- ⚠️ 算的是「箱子裡實際有的」，不是遊戲內圖鑑的「見過／捕獲」數字

## 安裝

```bash
python3 -m venv .venv
.venv/bin/pip install -e '.[heic]'      # heic：直接讀 iPhone 的 HEIC 照片
```

## 準備素材（不隨程式發佈）

1. **參考圖示**：第五世代箱子圖示（veekun 的 Pokémon icons 圖示包裡的 `icons/old/`，含 `female/`）。
   放好後複製 `boxcount.example.toml` 成 `boxcount.toml`，把路徑改成你的。
2. **名稱與圖鑑資料**：`boxcount data`（從 PokeAPI 下載，產生 `data/species.csv`、`data/dex.csv`）。

## 使用流程

```bash
boxcount init saves/white2 --game b2w2 --name 白2   # 建立存檔資料夾
# 把照片放進 saves/white2/photos/
boxcount calibrate saves/white2     # 第一次用這個遊戲才需要：建立 UI 範本、量格子（約 1～2 分鐘）
boxcount run saves/white2           # 辨識
boxcount review saves/white2        # 在瀏覽器逐格確認、修正，按「儲存」
boxcount summarize saves/white2     # 統計＋報表 → saves/white2/out/report.html
```

`calibrate` 結束後請打開 `calibration/<遊戲>/grid_check.png`，確認每個黃色十字都在圖示中央。

### 拍照建議

- 只拍下螢幕也可以，上下螢幕一起拍也可以（程式會挑下面那個）
- 正面拍、整個螢幕入鏡、避免反光；不用很正，程式會校正透視
- 校正用的照片：不同箱子 5 張以上，箱子越滿越好
- 自動找不到螢幕時，可在 `photos/corners.json` 手動指定四角：
  `{"IMG_0001.jpg": [[左上x, 左上y], [右上x, 右上y], [右下x, 右下y], [左下x, 左下y]]}`

### 確認頁

點格子開面板：Enter＝程式對、1／2／3＝選候選、輸入中／日／英文名或編號搜尋、0＝空格、?＝不確定。
黃框是程式沒把握的格子；「只看待確認」可以只顯示這些。存下來的 `labels.csv` 會：

- 讓 `summarize` 改用你確認的答案
- 當作標準答案，用 `boxcount evaluate <資料夾>` 算正確率

## 資料夾

```
boxcount.toml            工作區設定（圖示路徑）
icons/                   參考圖示（自備）
data/                    名稱、圖鑑（boxcount data）
calibration/<遊戲>/      UI 範本、格子座標（boxcount calibrate）
saves/<名稱>/            一片卡帶一個
  save.json              {"game": "b2w2", "name": "白2"}
  photos/                照片
  labels.csv             確認頁存的答案
  overrides.csv          手寫修正（可選）：photo,row,col,correct
  out/                   cells.csv、report.html、除錯圖…
```

## 運作方式

1. **找螢幕**：Canny／Otsu 找輪廓 → 凸包近似四邊形 → 挑 4:3、位置在下面的那個 → 透視校正成 256×192 的 4 倍
2. **精細對位**：用每箱都一樣的 UI（按鈕、外框）做 ECC homography，對齊到 UI 範本
3. **比對**：每格跟所有參考圖示做帶遮罩的 `TM_CCOEFF_NORMED`，前 12 名再用每通道 gain/offset 擬合後的殘差重排
4. **空格判斷**：格子中央有多少「周圍壁紙沒有的顏色」＋比對分數相對同箱空格的 z 分數
5. **校正（calibrate）**：所有照片對齊後取中位數當 UI 範本；格子座標用「每個位置最像某個圖示的程度」窮舉原點與間距，並用「照片之間變化大小」壓低固定 UI 區域

## 開發

```bash
boxcount synth /tmp/synth -n 6 && boxcount run /tmp/synth --no-register && boxcount evaluate /tmp/synth
```

合成照片不需要任何實拍資料，用來檢查程式邏輯；正確率請以實拍、且沒拿來調過參數的照片為準。

新增遊戲：在 `boxcount/games/` 加一個設定檔（圖示組、地區圖鑑、對位要排除的區域、格子預設值），再用實拍照片跑 `calibrate`。

名稱與圖鑑資料來自 [PokeAPI](https://github.com/PokeAPI/pokeapi)。Pokémon 相關名稱與圖像之權利屬於其權利人；本專案不包含任何遊戲圖像。
