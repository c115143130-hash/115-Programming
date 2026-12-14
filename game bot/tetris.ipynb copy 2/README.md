# Tetris Bot

以 Python、PyAutoGUI 和畫面取樣操作 [play.tetris.com](https://play.tetris.com)。Bot 從底部連通堆疊分離活動方塊，預設使用單顆 El-Tetris 評估，以洞、blockades、高度、崎嶇度與消行獎勵選擇 Hard Drop 位置；可在程式中開啟 NEXT 前瞻。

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

3. 切回遊戲視窗後倒數 5 秒開始 120 秒計時及操作。PyAutoGUI 每個動作暫停 0.04 秒，Hard Drop 以 Space 按下 0.03 秒後放開；之後無消行至少等 0.15 秒、消行至少等 0.5 秒，並以 0.02 秒間隔確認落地盤面更新後才辨識下一顆。每步會輸出方塊、目標旋轉/欄位及預估消行數。
4. 按 `q` 或 `Esc` 可隨時停止；也可將滑鼠移到螢幕左上角觸發 PyAutoGUI failsafe。到 120 秒時不會再送出按鍵。

停止時會將畫面存成 `final_screen.png`；該畫面遊戲顯示的分數即為最終分數。Bot 會以底部連通方塊重建盤面狀態，避免累積預測誤差；候選辨識每 0.02 秒重試，連續 2.7 秒找不到候選才停止。此 Bot 以固定格心取樣及標準方向旋轉估算位置，建議先在低風險的新局確認校正與辨識效果。
