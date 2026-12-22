# 人體姿勢相似搜尋課堂範例

## 上傳示範

登入 PoseRank 後，選擇 submission.zip 上傳。這個 ZIP 最上層只有 query.py 和 features.csv。老師可在「示範上傳」看到平時結果，學生從「評測首頁」提交。範例沒有圖形介面。

## 在自己的電腦執行

在這個資料夾開啟 PowerShell。使用 Python 3.12 和 uv，先從課程網站取得學生版圖片，解壓縮到自己的電腦。請勿再散布課程圖片。若已在課程專案的 Baseline 資料夾內，可直接執行以下指令。

```powershell
uv run --python 3.12 preprocessing.py
```

如果只下載了範例包，請先在這個資料夾執行以下指令建立環境，再把路徑換成自己電腦的圖片資料夾。模型檔須與兩個程式放在一起。

```powershell
uv init --bare --python 3.12
uv add --python 3.12 mediapipe==1.0.1 numpy==2.5.3 pillow==12.3.0
uv run --python 3.12 preprocessing.py "D:\student\images"
uv run --python 3.12 query.py "D:\query.jpg"
```

preprocessing.py 會讀取指定資料夾下的 JPG，以 33 個點的 x、y 座標建立 features.csv。未偵測到人體的照片仍保留檔名，座標留白。重新執行會覆寫 features.csv 和 submission.zip。

query.py 讀取一張查詢圖片，取 66 個座標值，計算歐氏距離並列出最接近的 45 個檔名。查詢圖片偵測不到人體時回傳空串列。這個版本沒有另外判斷圖庫是否有相同姿勢。

修改 query.py 後，記得把新版本與 features.csv 重新打包。別把整個教材包、模型或圖片傳到評測網站。若改變特徵格式，請重新執行前處理。

