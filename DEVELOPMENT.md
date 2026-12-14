# boxcount 開發者說明

**繁體中文** | [English](DEVELOPMENT.en.md)

一般使用者請看 [README](README.md)。這份是給想從原始碼執行、用指令列、或修改程式的人。

## 從原始碼安裝（Windows、Intel Mac）

需要 Python 3.11 以上。

```bash
python3 -m venv .venv
.venv/bin/pip install -e '.[heic]'      # heic：直接讀 iPhone 的 HEIC 照片
.venv/bin/boxcount                       # 用瀏覽器打開介面
```

## 工作區

資料存在工作區資料夾：App 一律用 `~/Documents/boxcount`（可用環境變數 `BOXCOUNT_WORKSPACE` 改；舊版建的 `~/boxcount` 已有資料、`~/Documents/boxcount` 還不存在時沿用舊的）；
指令列在有 `boxcount.toml` 的資料夾（或它的子資料夾）執行就用那裡，否則用上面的預設資料夾，也可以用 `boxcount --workspace <資料夾>` 指定。

```
boxcount.toml            工作區設定（圖示路徑、語言）
boxcount.log             App 的訊息紀錄
icons/                   參考圖示（自備；App 裡選的會複製到 icons/gen5/）
calibration/<遊戲>/      UI 範本、格子座標（boxcount calibrate）
saves/<名稱>/            一片卡帶一個
  save.json              {"game": "b2w2", "name": "白2"}
  photos/                照片
  corners.json           手動對位的四角座標（可選）
  labels.csv             確認頁存的答案
  overrides.csv          手寫修正（可選）：photo,row,col,correct
  out/                   cells.csv、report.html、除錯圖…
```

## 指令列

App 做的事都有對應指令，資料夾也是同一份：

```bash
boxcount games                                     # 支援的遊戲與代號（b2w2、bw）
boxcount init saves/white2 --game b2w2 --name 白2   # 建立卡帶資料夾，照片放進 saves/white2/photos/
boxcount calibrate saves/white2                    # 校正（每個遊戲一次）
boxcount run saves/white2                          # 辨識
boxcount review saves/white2                       # 逐格確認
boxcount summarize saves/white2                    # 報表 → saves/white2/out/report.html
boxcount evaluate saves/white2                     # 正確率細節（錯在哪幾格）
```

- 圖示路徑寫在 `boxcount.toml`（範本：`boxcount.example.toml`）。
- 訊息跟著 App 裡選的語言（沒選過就跟系統語言）；`--help` 說明目前只有中文。
- 手動對位：在存檔資料夾的 `corners.json` 寫
  `{"IMG_0001.jpg": [[左上x, 左上y], [右上x, 右上y], [右下x, 右下y], [左下x, 左下y]]}`，座標是原照片像素。

## 參考圖示的格式

App 會在選的資料夾裡自己找第五世代那一組；不是 veekun 圖示包也可以，只要裡面有一個資料夾長這樣（32×32、透明背景 PNG）：

```
1.png … 649.png              全國編號（必要）
201-b.png、585-autumn.png …   外觀不同的型態：<編號>-<型態>.png
egg.png                      蛋（建議）
female/521.png …             公母外觀不同的母的版本（建議）
```

## 運作方式

1. **找螢幕**：已校正的遊戲用 UI 範本的 SIFT 特徵在原照片裡找螢幕；找不到再用 Canny／Otsu 輪廓 → 凸包近似四邊形 → 挑 4:3、位置在下面的那個。
   透視校正成 256×192 的 4 倍。都失敗的照片在 App 裡標紅框，可以手動拖四個角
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

- **新增遊戲**：在 `boxcount/games/` 加一個設定檔（圖示組、地區圖鑑、對位要排除的區域、格子預設值），再用實拍照片跑 `calibrate`。
- **名稱與圖鑑資料**：新的地區圖鑑要重新產生內置資料：`boxcount data`（從 PokeAPI 下載原始表格到 `build/pokeapi-raw/`，整理後寫進 `boxcount/pokeapi/`）。資料來自 [PokeAPI](https://github.com/PokeAPI/pokeapi)，BSD-3-Clause 授權（全文見 `boxcount/pokeapi/NOTICE.txt`）。
- **翻譯**：介面文字在 `boxcount/locales/`（一個語言一個 JSON，`{名稱}` 由程式填入，`_one` 結尾的是數量為 1 時用的版本）。缺的字會退回繁體中文。歡迎修正翻譯或加新語言。
