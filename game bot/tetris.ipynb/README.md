# Tetris Bot

以 Python、PyAutoGUI 和畫面取樣操作 [play.tetris.com](https://play.tetris.com)。Bot 會在棋盤中找出相對於已落地盤面的四格活動方塊，試算合法旋轉與欄位，再以消行、洞數、總高度及表面崎嶇度選擇 Hard Drop 位置。

## 安裝

在 Windows PowerShell 開啟此資料夾後，使用專案 Conda 環境安裝：

```powershell
conda activate iem_python
python -m pip install -r requirements.txt
```

## 校正螢幕座標

1. 開啟 `play.tetris.com`，讓遊戲棋盤完整顯示，並開始一局新遊戲。
2. 執行：

   ```powershell
   python calibrate.py
   ```

3. 執行 `calibrate.py` 後，程式不會建立視窗或切換焦點。請自行切回瀏覽器、按 `RESUME`，再依序將滑鼠移至 10×20 棋盤左上內緣、右下內緣，以及右側 NEXT 區左上、右下，按 `F2` 取樣。每次按下後需放開，才可取下一點；按 `Esc` 取消。
4. 四點完成後會自動寫入 `config.json`；座標會以 `(x, y)` 格式列印並存入 `coordinates_xy`，同時更新程式使用的棋盤邊界與 `next_region`。背景 RGB 優先沿用原設定，沒有舊設定時則由棋盤格心最常見的顏色估算。若畫面縮放或視窗位置改變，請重新校正。

也可開啟 `tetris.ipynb`，依序執行校正、辨識預覽與自動遊玩的儲存格。

## 啟動

1. 確認棋盤是新局、瀏覽器遊戲視窗標題含有 `Tetris`，且校正座標正確。Bot 啟動時會從 VS Code 自動切回遊戲視窗並確認焦點；若找不到或無法聚焦會停止，不會把按鍵送給 VS Code。若標題沒有 `Tetris`，可在啟動 VS Code 前設定 `TETRIS_WINDOW_TITLE` 為瀏覽器視窗標題的一段文字。
2. 執行：

   ```powershell
   python tetris_bot.py
   ```

3. 切回遊戲視窗後倒數 5 秒開始 120 秒計時及操作。消行後會額外等待約 0.45 秒；若暫時辨識不到新方塊，會每 0.08 秒重試，最多等 2.7 秒才判定可能 Game Over。若遊戲仍顯示暫停提示，先在倒數期間手動恢復遊戲。終端機會顯示經過時間、剩餘秒數、移動決策與估計消行數。
4. 按 `q` 或 `Esc` 可隨時停止；也可將滑鼠移到螢幕左上角觸發 PyAutoGUI failsafe。到 120 秒時不會再送出按鍵。

停止時會將畫面存成 `final_screen.png`；該畫面遊戲顯示的分數即為最終分數。Bot 會從每張實際截圖找出未連到底部堆疊的四格方塊，並以底部連通的方塊重建盤面狀態，避免累積預測誤差；辨識候選期間每 0.08 秒重試，連續 2.7 秒找不到候選才停止。此 Bot 以固定格心取樣及標準方向旋轉估算位置，建議先在低風險的新局確認校正與辨識效果。
