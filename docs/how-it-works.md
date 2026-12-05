# 運作方式

[README](../README.md) · [部署](deployment.md) · [設定](configuration.md) · **運作方式** · [API](api.md) · [命令列、MCP 與 Skill](cli.md) · [效能實測](benchmarks.md) · [疑難排解](troubleshooting.md)

服務內部怎麼分工、每個功能背後的作法與取捨。

**本頁**：[架構](#架構) · [工作經過的階段](#工作經過的階段) · [推論方式](#推論方式) · [自動調校](#自動調校) · [編譯快取](#編譯快取) · [句子分段](#句子分段) · [分辨說話者](#分辨說話者) · [熱詞](#熱詞) · [詞彙表與取代規則](#詞彙表與取代規則) · [自動標點](#自動標點) · [編輯與復原](#編輯與復原) · [找回結果與原始檔](#找回結果與原始檔) · [燒錄字幕](#燒錄字幕)

## 架構

```mermaid
flowchart TD
    browser["瀏覽器"] -->|HTTP| web["網頁行程<br/>FastAPI：上傳、ffmpeg 解碼、工作佇列、字幕編輯、匯出、詞彙表、語者庫、監看資料夾"]
    web -->|multiprocessing 佇列| infer["推論子行程<br/>自動調校、下載與轉換模型<br/>OpenVINO／PyTorch 推論或轉呼叫遠端服務"]
    web -->|每個要分辨說話者的工作<br/>與辨識同時執行| diar["分辨說話者子行程<br/>python -m app.diarize<br/>sherpa-onnx、CPU"]
    web -->|要加標點的工作<br/>辨識完成後| punct["自動標點子行程<br/>python -m app.punctuate<br/>sherpa-onnx、CPU"]
    web -->|燒錄字幕| ffmpeg["ffmpeg 子行程<br/>libass、libx264"]
    folder["監看資料夾"] -->|新的錄音| web
    cli["命令列工具、MCP server"] -->|HTTP| web
    infer -->|每個候選裝置一個| bench["調校實測子行程<br/>python -m app.benchmark"]
```

圖的文字說明：

- 瀏覽器透過 HTTP 連到網頁行程。網頁行程用 FastAPI 處理上傳、用 ffmpeg 解碼音訊，並負責工作佇列、字幕編輯、匯出、詞彙表、語者庫與監看資料夾。
- 網頁行程透過 multiprocessing 佇列把工作交給推論子行程。推論子行程負責自動調校、下載與轉換模型，再用 OpenVINO 或 PyTorch 推論，或轉呼叫遠端服務；自動調校時為每個候選裝置各啟動一個調校實測子行程。
- 要分辨說話者的工作，另外啟動分辨說話者子行程，和辨識同時執行，只用 CPU。要加標點的工作，辨識完成後啟動自動標點子行程；燒錄字幕時啟動 ffmpeg。
- 監看資料夾的新檔案由網頁行程送進同一個工作佇列；命令列工具與 MCP server 是另外的程式，透過 HTTP 呼叫執行中的服務。

| 路徑 | 內容 |
| --- | --- |
| `app/__main__.py`、`app/logsetup.py`、`app/tray.py` | 啟動服務；日誌（見[部署](deployment.md#日誌)）；Windows 的系統匣圖示（見[部署](deployment.md#windows-安裝腳本)） |
| `app/main.py` | FastAPI 路由與服務組裝 |
| `app/config.py`、`app/catalog.py` | `.env` 設定與 `models.json` 的讀取與檢查 |
| `app/jobs.py`、`app/transcript.py` | 工作佇列、結果儲存與過期清理、字幕編輯與版本號；逐字稿資料結構 |
| `app/inference.py`、`app/engine.py`、`app/preparation.py` | 推論子行程；模型的下載、轉換、載入與卸載；編譯快取的清理 |
| `app/telemetry.py` | 推論子行程啟動時關閉 OpenVINO 與 NNCF 的用量回報 |
| `app/backend_openvino.py`、`app/backend_torch.py`、`app/backend_remote.py` | 三種推論方式 |
| `app/tune.py`、`app/benchmark.py`、`app/hardware.py`、`app/performance.py` | 自動調校、單一裝置實測、硬體設定檔；轉錄效能紀錄 |
| `app/segmentation.py` | 句子分段 |
| `app/diarize.py`、`app/speakers.py`、`app/voices.py` | 分辨說話者、對到字幕、語者庫 |
| `app/audio.py`、`app/exports.py` | ffmpeg 解碼與讀取影片資訊；TXT／SRT／VTT／ASS／Markdown／DOCX／JSON 匯出 |
| `app/hotwords.py`、`app/glossary.py` | 熱詞的 token 計數與上限；詞彙表（熱詞與取代規則） |
| `app/punctuate.py`、`app/punctuation.py` | 自動標點子行程與把標點放回原文的對齊；標點模型的下載與呼叫 |
| `app/renders.py` | 燒錄字幕的佇列與 ffmpeg 呼叫 |
| `app/watch.py` | [監看資料夾](deployment.md#監看資料夾) |
| `app/files.py` | 先寫暫存檔再改名的寫檔函式，辨識結果、詞彙表、語者庫、效能紀錄、硬體設定檔與監看資料夾的輸出共用 |
| `app/cli.py`、`app/mcp_server.py` | 命令列工具（執行 `skills/listenmiao/scripts/listenmiao.py`，MCP server 也用它的 HTTP 用戶端）；MCP server |
| `static/` | 前端（純 HTML／CSS／JavaScript，不需建置） |

- OpenVINO 把模型編譯到內顯時會鎖住 Python GIL，所以推論放在子行程，網頁在這段期間仍能即時回應。
- 推論子行程因驅動程式錯誤或記憶體不足而結束時，網頁行程 5 秒後自動重新啟動它。已經開始辨識的工作以錯誤結束，避免會讓它當掉的檔案反覆重跑；還沒開始處理的工作在重新啟動後自動重送一次。
- 啟動時先下載、轉換所有本機模型，全部準備好才預先載入預設模型，避免轉換時和已載入的模型搶記憶體；準備期間送出的工作在需要時才載入模型。
- 取消處理中的工作會結束推論子行程（連同正在轉換模型的子行程）再重新啟動，已載入的模型要重新載入。

## 工作經過的階段

```mermaid
flowchart LR
    queued["排隊<br/>queued"] --> model["準備、載入模型<br/>preparing、loading"]
    model --> asr["辨識<br/>transcribing"]
    asr --> glossary["套用取代規則"]
    glossary --> punct["加標點<br/>punctuating"]
    punct --> diarizing["等分辨說話者完成<br/>diarizing"]
    diarizing --> done["完成<br/>succeeded"]
    queued -. 要分辨說話者時 .-> diar["分辨說話者子行程"]
    diar -. 和辨識同時進行 .-> diarizing
```

圖的文字說明：工作排隊後，需要時先準備、載入模型，再辨識；辨識完套用詞彙表的取代規則，勾選標點時加標點，最後等分辨說話者的結果並對到字幕。要分辨說話者的工作在開始處理時就另外啟動分辨說話者子行程，和辨識同時進行。沒勾選標點或不分辨說話者時，跳過對應的階段。括號裡的英文是 [`GET /api/jobs/{id}`](api.md#get-apijobsid) 回傳的 `status` 與 `stage`；任何階段都可能以 `failed`（失敗）或 `cancelled`（取消）結束。

## 推論方式

| 方式 | 適用硬體 | 說明 |
| --- | --- | --- |
| 本機 OpenVINO | Intel／AMD CPU、Intel 內顯 | 權重先轉成 OpenVINO IR，再用 [OpenVINO GenAI](https://github.com/openvinotoolkit/openvino.genai) 的 `WhisperPipeline` 推論；不回報進度，狀態列改顯示預估時間（依自動調校實測與先前工作的平均速度） |
| 本機 PyTorch | NVIDIA GPU（CUDA）、AMD GPU（ROCm，僅 Linux） | 沿用官方 `run.py` 的 transformers pipeline，顯示實際進度；ROCm 版 PyTorch 沿用同一套 `cuda` 介面 |
| 遠端 | 不佔本服務資源 | 轉呼叫既有的 Breeze ASR 服務（`/v1/transcribe/jobs` 介面），進度沿用它回報的 `progress` |

- 本機模型用哪個引擎、裝置與權重格式由[自動調校](#自動調校)決定。
- Windows 上推論子行程以「高於一般」的優先權執行：其他程式把 CPU 占滿時辨識比較不受影響，空閒時沒有差別；模型跑在 CPU 上時，這些程式分到的 CPU 會少一些（[實測](benchmarks.md#core-ultra-7-155u32-gb)）。Linux 與 macOS 調高優先權需要管理員權限，維持系統預設。
- 長音檔沿用 Whisper 原生的逐段（sequential）長音訊解碼，與官方 [`run.py`](https://github.com/mtkresearch/Breeze-ASR-25/blob/main/run.py) 用 `chunk_length_s=0` 的建議一致。

## 自動調校

第一次啟動時（`ASR_HARDWARE_PROFILE` 指向的檔案還不存在），推論子行程先為這台電腦挑出最快的設定，進度顯示在狀態列；期間送出的工作等調校完成後自動開始。

```mermaid
flowchart TD
    detect["偵測硬體<br/>CPU、Intel 內顯、NVIDIA、AMD"] --> list["列出裝置 × 權重格式<br/>int4、int8、fp16、fp32"]
    list --> bench["用 29 秒範例語音<br/>逐一實測速度與錯誤率"]
    bench --> grade["淘汰錯誤率過高的格式"]
    grade --> fastest["先選最快的設定"]
    fastest --> cpu{"最快的是 CPU，<br/>GPU 只慢 15% 以內？"}
    cpu -->|是| gpu["改用 GPU<br/>把 CPU 留給其他工作"]
    cpu -->|否| mem
    gpu --> mem{"同一裝置上有速度差 5% 以內、<br/>更省記憶體的格式？"}
    mem -->|是| lean["改用最省記憶體的格式"]
    mem -->|否| save
    lean --> save["寫出硬體設定檔<br/>之後啟動直接沿用"]
```

圖的文字說明：先偵測硬體，列出每個裝置可以測的權重格式，用內附的 29 秒範例語音逐一實測速度與錯誤率，淘汰錯誤率過高的格式後先選最快的。最快的是 CPU、而 GPU 只慢 15% 以內時改用 GPU，把 CPU 留給其他工作；同一裝置上若有速度差 5% 以內、更省記憶體的格式，再改用最省記憶體的那一個。最後寫出硬體設定檔，之後啟動直接沿用。

1. **偵測硬體**：CPU、記憶體、OpenVINO 看得到的裝置，以及安裝的 PyTorch 是 CUDA、ROCm 還是 CPU 版、看得到哪些 GPU。每個 OpenVINO 裝置記錄它回報的運算精度、內顯或獨顯、廠商代碼與可用的 GPU 記憶體。偵測時不在 GPU 上建立 CUDA context，不佔顯示記憶體。
2. **讀模型**：從預設模型的 safetensors 檔頭取得原始精度與參數量，不看 `config.json`（Breeze ASR 25 的 `config.json` 寫 float32，實際是 bf16；Breeze ASR 26 是 fp32；兩者都是 1,543,304,960 個參數）。
3. **列出組合**：每個 OpenVINO 裝置（NPU 與非 Intel 的 GPU 除外）× int4、int8、fp16、fp32；每張 PyTorch 看得到的 GPU 測 fp16。
   - NVIDIA 驅動附的 OpenCL（Docker 的 NVIDIA Container Toolkit 也會放進容器）會讓 OpenVINO 把 NVIDIA 卡也列成 `GPU`。但 OpenVINO 只支援 Intel 顯示卡，在 NVIDIA 卡上比 CPU 慢、還佔顯示記憶體，fp16 無法執行（見[效能實測](benchmarks.md#ryzen-9-9950x3d-128-gb--rtx-5090-32-gb--rtx-5060-ti-16-gb)），所以廠商代碼不是 Intel（`0x8086`）的 GPU 不交給 OpenVINO。
   - 裝置以它回報的最窄浮點精度運算（CPU 多半是 FP32，內顯是 FP16，有 AMX 的 CPU 是 BF16）。比運算精度寬的浮點格式不測，例如 GPU 的 fp32；比原始權重寬的也不測，例如 Breeze ASR 25 的 fp32 只會保留原本的 bf16。
4. **實測**：先 CPU（取得錯誤率基準），再 GPU 與 PyTorch；同一裝置由小到大（int4 → int8 → fp16 → fp32）。每項用內附的 29 秒範例語音（`app/assets/tune-sample.ogg`）暖機一次、量兩次取較快的一次，並比對參考逐字稿算字元錯誤率。每項在獨立的子行程裡測，出錯、當掉或超過 15 分鐘只淘汰那一項。
5. **略過**：每項開始前依序檢查，任一成立就略過並寫明原因：
   - 錯誤率：錯誤率主要由權重格式決定。在 CPU 上超過 15%，或比最準的設定高出超過 1 個百分點的格式，不再拿到其他裝置測。
   - 裝置故障：某裝置還沒有任何格式成功前，實測的項目就當掉或逾時，該裝置其餘格式不再測。失敗的是 int4、int8 時只略過其他壓縮格式，fp16、fp32 照測：壓縮格式失敗不一定是裝置壞了，OpenVINO 在 Arm 的 CPU（例如 Apple Silicon）上對量化模型的支援和 x86 不同。壞掉的裝置最多耗兩次逾時。
   - 記憶體（OpenVINO 只檢查 fp16、fp32）：預估 = 參數量 × 權重格式與裝置運算精度兩者中較寬的大小 ＋ 已實測項目中最小的「私有記憶體 − 權重大小」。以 FP32 運算的 CPU 跑 fp16 時依 fp32 大小估：實測用量介於 fp16 與 fp32 之間，以格式本身估會低估約 1 GB、在記憶體吃緊的電腦上一路換頁；寧可高估，因為 CPU 上的 fp16 從沒比 int8 快。開銷則以權重格式本身的大小計算；量到的私有記憶體比權重還小（正在換頁）時不採用。上限是當下的系統可用記憶體；內顯再以裝置回報的 GPU 記憶體為上限，獨顯直接用 GPU 記憶體。int8、int4 一律實測、不檢查：它們是最小的格式，也是錯誤率的比較基準，不能因為記憶體暫時吃緊而讓整輪調校沒有結果。
   - 顯示記憶體（PyTorch）：預估 = 參數量 × 2 bytes（fp16）＋ 執行開銷。執行開銷平常算 1 GB；有任何本機模型開啟[句子分段](#句子分段)時算 1.25 GB，因為逐字時間戳記要改用 eager attention。推論行程設定 `PYTORCH_ALLOC_CONF=expandable_segments:True`，長錄音不會因為 PyTorch 快取的碎片多佔顯示記憶體；要自訂配置器時設 `PYTORCH_CUDA_ALLOC_CONF`，它優先於 `PYTORCH_ALLOC_CONF`。上限是那張卡當下的剩餘顯示記憶體，在另一個短暫的子行程裡讀，推論子行程不會因此在 GPU 上留下 CUDA context。預估超過剩餘量就略過、不載入權重，改用其他裝置。實測數字見[效能實測](benchmarks.md#顯示記憶體與-cuda-優化)。
6. **轉換**：只轉換真的要實測的格式。OpenVINO 從 PyTorch 以原始精度匯出一次（最花時間、最吃記憶體的一步），其他格式再從它壓縮權重，壓縮設定與 `optimum-cli --weight-format` 的預設相同；已經轉好的格式直接沿用。
7. **選擇**：依上圖的規則選定設定；速度相差 5% 以內時比的是執行時的記憶體（實例見[效能實測](benchmarks.md#core-ultra-7-155u32-gb)）。
8. **常駐模型數**：依量到的單一模型私有記憶體與目前可用記憶體（最多用一半；PyTorch 為可用顯示記憶體的 80%）決定同時常駐幾個模型。顯示記憶體同樣在短暫的子行程裡讀，所以在「硬體」改用 PyTorch 的設定時，網頁行程也不會載入 PyTorch 或佔用顯示記憶體。
9. **寫出設定檔**：刪掉沒選上的格式，只留選中的那一份；寫出硬體設定檔，之後啟動直接讀它、不再調校。被刪掉格式的編譯快取，在推論子行程這次啟動時一併清掉（見[編譯快取](#編譯快取)）。

| 裝置 | 處理方式 |
| --- | --- |
| Intel／AMD CPU | 測 OpenVINO 各格式；CPU 上 OpenVINO 比 PyTorch 快（[實測](benchmarks.md#ryzen-9-9950x3d-128-gb--rtx-5090-32-gb--rtx-5060-ti-16-gb)），PyTorch CPU 不測 |
| Intel 內顯／獨顯 | 測 OpenVINO int4、int8、fp16 中在 CPU 上錯誤率合格的格式 |
| Intel NPU | 不支援，在「硬體」列為未測試，原因見[不支援或未實測的硬體](deployment.md#不支援或未實測的硬體) |
| NVIDIA GPU | 測 PyTorch fp16；沒裝 CUDA 版 PyTorch 時列為未測試並說明原因（安裝見[部署](deployment.md#gpu-支援)）。已是 CUDA 版卻看不到卡時，提示檢查 `CUDA_VISIBLE_DEVICES` 是否把它排除、驅動是否太舊，不會叫你重裝 |
| AMD GPU | 測 PyTorch fp16；須在 Linux 安裝 ROCm 版 PyTorch，偵測到 `rocm-smi` 或 `amd-smi` 但沒裝時列為未測試並說明原因。ROCm 實機尚未實測 |

工具列的「硬體」顯示偵測到的硬體、各裝置實測結果、選擇理由與未測試的裝置。實測表裡跑得起來的項目都有「改用」，按兩次確認就切換過去，推論子行程會重新啟動；也可以「重新調校」。有工作在排隊或處理中時，這兩個操作都不能用。手寫硬體設定檔見[設定](configuration.md#硬體設定檔)。

「硬體」也顯示實際使用時的效能，視窗開著時每 4 秒更新一次：

- **目前狀態**：推論子行程使用的記憶體、系統可用的記憶體，以及每個模型的狀態與實際速度。
- **轉錄紀錄**：每次辨識成功記一筆，包含完成時間、模型、當時的推論設定、音訊長度、辨識秒數、速度（辨識秒數 ÷ 音訊秒數），以及辨識完成時推論子行程使用的記憶體、系統可用的記憶體、是否用電池供電。只算辨識本身，不含分辨說話者與自動標點；失敗或取消的工作不記錄。

紀錄存在 `ASR_DATA_DIR/performance.json`，保留最近 200 筆，不含檔名；也能用 [`GET /api/performance`](api.md#get-apiperformance) 讀取。模型全部轉呼叫外部服務時工具列沒有「硬體」，紀錄只能從這個端點讀取。

## 編譯快取

OpenVINO 第一次把模型編譯到某個裝置時會存下結果，之後載入直接讀快取，內顯從約 30 秒縮短到約 6 秒。

- 每個轉換後的模型有自己的快取資料夾 `data/openvino-cache/<轉換後的模型資料夾名稱>`（例如 `MediaTek-Research--Breeze-ASR-25--cffe7ccb404d--int8`），同一個模型在各裝置上的編譯結果都放在這裡。
- 推論子行程每次啟動（包括重新調校與改用其他設定之後）都會刪掉對應模型已不存在的快取資料夾，並在日誌記下刪了幾項、釋出多少空間。
- 模型還在，它的快取資料夾就不會被清。切換 `sentence_segments` 或改用其他裝置後，舊的編譯結果會留在裡面；要清的話，在服務停止時刪掉那個資料夾，下次載入會重新編譯。

## 句子分段

Breeze ASR 26 幾乎不輸出段內時間戳記，Whisper 的長音訊解碼只能每 30 秒切一段，而且每段都沒有結束時間。沒有結束時間的段落以下一段的開始當結束（最後一段到音訊結尾），所以不開句子分段時，字幕會是好幾段約 30 秒的長段落。`models.json` 的 [`sentence_segments`](configuration.md#local) 填了物件的模型改用以下流程：

1. **逐字時間戳記**：兩種引擎都依 `generation_config.json` 的 `alignment_heads`，以 DTW 對齊 cross-attention 算出時間。
   - OpenVINO：開啟 GenAI 的 `word_timestamps`，每個字一筆時間；沿用已轉換好的模型，不需要重新匯出。
   - PyTorch（CUDA、ROCm）：transformers pipeline 的 `return_timestamps="word"`。中文以空白分隔的整個片語為一筆，所以依字數把片語的時間平均分給每個中文字與英文單字。
2. **切段**：在句末與子句標點，以及中文字之間的空白（這個模型用空白標示停頓）切段；英文單字前後的空白要真的有停頓才切；30 秒視窗的交界若有停頓也切開。
3. **修正開始時間**：停頓後的第一個字常把整段停頓算成自己的時間，讓字幕提早好幾秒出現；每個 30 秒視窗的第一個字也會從視窗開頭算起。這種字的結束時間仍準（實測中位數在開口後 0.1–0.2 秒），所以比字長中位數的 2 倍還長時，只保留一個字長中位數，把開始時間往後移。Whisper 官方 `timing.py` 保留的是中位數的 2 倍，在台語例句上會讓段落起點的中位數提早約 0.5 秒。
4. **合併與拆開**：短於 `min_seconds` 的片段併入相鄰段落（優先併向停頓較短的一側），超過 `max_seconds` 的段落再從最接近中間的分隔處切開。

- 逐字結果與辨識文字對不起來時，該次改用模型原本的分段，並在日誌留下警告。
- 逐字時間戳記只影響分段，不影響辨識文字。
- 開關 `sentence_segments` 會讓解碼器重新編譯一次（內顯約 30 秒、CPU 約 35 秒），編譯快取多約 1 GB；舊的編譯結果不會自動刪除，清法見[編譯快取](#編譯快取)。
- 想要最快速度、不在意段落長度時，把 `sentence_segments` 改回 `null`。切段準確度與速度代價見[效能實測](benchmarks.md#句子分段)。

## 分辨說話者

在工具列的「說話者」選「自動」或指定人數，結果會標出每段是誰說的，下載的檔案也帶名字（VTT 用 `<v 名字>` 標記，JSON 多 `speaker`、`speaker_name` 與 `speakers` 欄位）。失敗時（例如模型下載不到）不影響字幕，「說話者」面板會說明原因。

1. **分段**：用 [sherpa-onnx](https://github.com/k2-fsa/sherpa-onnx) 跑 [pyannote segmentation 3.0](https://huggingface.co/pyannote/segmentation-3.0) 找出每一小段時間有誰在說話，再用 [3D-Speaker](https://github.com/modelscope/3D-Speaker) 的 ERes2Net 聲紋模型分群。
2. **對到字幕**：每個字幕段落歸給說話時間重疊最多的人，完全沒重疊的短句歸給時間上最近的人；說話者依第一次開口的順序編號為「說話者 1、2…」。同一段裡換人說話時，標的是說得比較多的那位。
3. **認人**：在「說話者」面板替說話者取名後按「記住聲音」，聲紋就存進語者庫（手動新增的說話者沒有聲紋，不會出現這個按鈕）。之後與語者庫裡某人的相似度達到 `match_threshold` 就自動填上名字，一個人只會對到一位說話者。同一個名字可以記好幾次，在不同場合（麥克風、距離）各記一次會更準。語者庫已有這個名字、而這段聲音卻比較像語者庫裡的另一個人時，會先提醒而不寫入，確定是本人再按一次「仍要記住」；比較時不算同一場錄音裡其他說話者剛記下的聲紋。

### 分群與合併

- **分塊**：錄音切成每塊 10 分鐘，各塊用 sherpa-onnx 分段分群。sherpa-onnx 把所有片段的聲紋放在一起算兩兩距離，記憶體隨長度平方成長；分塊後時間與記憶體都只隨長度線性增加。
- **跨塊合併**：塊內的第一輪分群切得很細。每群取最長的幾段（合計至多 30 秒）重算聲紋，再反覆合併最像的兩組，直到最像的一對低於 `merge_threshold`。「多像」用**平均連結**計算：兩組成員兩兩聲紋相似度的加權平均，而不是兩組平均聲紋的相似度。兩人來回對話時，常有一群混到兩個人、聲紋落在兩人中間；用平均聲紋比較，這種群會讓兩人的組一步步靠近、串成同一人，平均連結不會。
- **零碎群**：說話總長不到「`min_speaker_factor` × √(全部說話秒數)」的群（附和、雜音、聲紋取樣太短的片段）併入聲紋最像的群。門檻隨錄音長度增加：57 秒約 4 秒、5 分鐘約 10 秒、1 小時約 40 秒、3 小時約 70 秒。
- **指定人數**：流程相同，但過程中至少保留指定的群數，最後還多的話再一路合併最像的兩組。

### 認人的依據

一個人的聲紋不是一個平均向量，而是組成他的多段聲紋（每人最多 32 段；語者庫裡每人最多保留 128 段）。比對同樣用平均連結，`match_threshold` 和 `merge_threshold` 是同一個尺度。

同一個房間、同一支麥克風收音時，不同人的平均聲紋相似度可能高達 0.89，同一人在不同時段卻可能只有 0.73，用平均聲紋分不開。改用平均連結後，不同人最高 0.65，同一人的主要部分在 0.72 以上；少數零碎的同一人只有 0.4–0.5，會認不出來（只是沒填名字，不會填錯）。

### 語者庫與隱私

- 聲紋屬於個人生物特徵，只存在 `ASR_DATA_DIR/voices/`，不會送到任何外部服務（見[隱私權政策](../PRIVACY.md#存在這台電腦的資料)）；在工具列的「語者庫」可刪除任何人。
- 每個聲紋模型各自一個檔案（檔名含模型與版本）。換了聲紋模型，語者庫會是空的；舊檔案保留，換回原模型就能再用。
- 辨識結果另外儲存各說話者的聲紋（給「記住聲音」用，不會回傳給瀏覽器），和結果一起在 `ASR_JOB_TTL_SECONDS` 到期時刪除。

## 熱詞

Breeze ASR 是 Whisper 架構，可以把一段文字當成「前一段的逐字稿」放在 `<|startofprev|>` 後面，引導模型用指定的寫法。網頁勾選「熱詞」時會帶上「詞彙」裡的熱詞：

- OpenVINO 用 `WhisperPipeline` 的 `hotwords`，每個 30 秒視窗都帶；不用只影響第一個視窗的 `initial_prompt`。
- PyTorch 用 transformers 的 `prompt_ids`，不開 `condition_on_prev_tokens`，同樣每段都帶。
- 熱詞最多佔模型解碼長度的一半減一（Breeze ASR 是 223 個 token），超過就在送出時擋下：太長會讓一個視窗可輸出的字數不夠，結果被截掉。100 個 token 左右幾乎不影響速度，再長就變慢。
- 轉呼叫遠端服務的模型不支援。

寫成句子比單純列出詞彙有效。熱詞只能修正清單裡的詞，而且被寫成同音常見字的人名多半修不回來，這種用[取代規則](#詞彙表與取代規則)處理。實測數字見[效能實測](benchmarks.md#熱詞)。

## 詞彙表與取代規則

詞彙表存在 `ASR_DATA_DIR/glossary.json`，網頁、命令列工具與監看資料夾共用。取代規則在每個新結果完成時依序套用（在加標點之前，讓標點模型看到正確的詞）；已有的結果在「尋找取代」按「套用詞彙表」，可以復原。

## 自動標點

Breeze ASR 的輸出沒有標點。勾選「標點」時，辨識完成後用 [sherpa-onnx](https://github.com/k2-fsa/sherpa-onnx) 跑 FunASR 的 CT-Transformer 中英標點模型：

1. 把所有字幕段落以空白連起來交給模型，讓它看到上下文。
2. 模型會順便刪掉中英文之間的空白，所以不直接用它的輸出，而是逐字對齊原文，只把它加的標點放回去；落在段落交界的標點歸前一段，原文已有的半形標點換成模型選的全形標點。
3. 對不起來（模型改了字）時保留原本沒有標點的文字，資訊面板顯示「標點：失敗」，滑鼠移到上面可以看原因。

在 CPU 上執行，1 萬字約 2 秒；模型的下載與設定見[設定](configuration.md#punctuation)。

## 編輯與復原

網頁的修改都送到伺服器儲存，下載的檔案與重新整理後看到的都是修改後的版本：

- 文字直接在字幕列表上改；時間、說話者、分割、合併、刪除在右側「字幕」面板。對應原始檔後可以用「設為播放位置」對時；分割以文字游標（或播放位置）為分界，Ctrl+Enter 也能分割。
- 「說話者」面板可以把一位說話者併入另一位；「字幕」面板可以把某段改給別人或新的說話者。轉錄時沒有分辨說話者的工作，在「字幕」面板按「加上說話者」，每段先標成「說話者 1」，再逐段改給別人；手動加上的說話者沒有聲紋，不能記住聲音。
- 在「說話者」面板改名字送 `PATCH …/speakers/{speaker_id}`；其他修改都把整份字幕連同版本號送出（`PUT /api/jobs/{id}/transcript`），版本號不符就拒絕，避免兩個分頁互相覆蓋。
- 復原、重做（Ctrl+Z、Ctrl+Y）是在瀏覽器記住修改前的整份字幕再送一次，最多 100 步，換工作或重新整理後就清空。

## 找回結果與原始檔

完成的結果儲存在 `ASR_DATA_DIR/results`，網頁右側的「工作」列出所有保留中的工作，重新整理後自動開啟上次看的那一份。上傳的音訊辨識完就刪除，所以從清單開啟的舊結果只有文字；要播放、看波形、對時或燒錄字幕時，按「對應原始檔…」再選一次原始檔（長度要相差 2 秒以內）。同一個分頁送出的檔案會記在瀏覽器裡，切換工作時自動對應。

影片檔會在右側顯示預覽，播放時把目前的字幕疊在畫面上。

## 燒錄字幕

「匯出」的「燒錄字幕…」把目前已儲存的字幕燒進原始影片：用內建 ffmpeg 的 libass 依 ASS 匯出的樣式畫字幕（字型由 `ASR_SUBTITLE_FONT` 決定，見[部署](deployment.md#字幕字型)），影像重新編碼成 H.264、聲音轉成 AAC，輸出 MP4。燒好的影片放在 `ASR_DATA_DIR/renders`，保存與刪除的時機見[隱私權政策](../PRIVACY.md#存在這台電腦的資料)。

字幕的大小與位置跟著影片的比例走，直式、橫式、方形都放得進畫面：

- **畫布**：ASS 的畫布（`PlayResX`、`PlayResY`）短邊固定 1080、長邊照影片比例，例如 720×1280 的直式影片是 1080×1920，橫式 1920×1080 不變。字級、外框與邊界都以這個畫布計算，所以字的大小相對於影片短邊一致。影片尺寸是畫面實際顯示的尺寸，手機影片帶旋轉資訊時會先轉正；封面圖不算影像。
- **尺寸從哪裡來**：燒錄時用這次上傳的影片；匯出 ASS 時用送出辨識時那個檔案的尺寸，記在辨識結果裡。純音訊、或更新前留下的結果沒有尺寸，用 1920×1080。
- **斷行**：內建 ffmpeg 的 libass 不會在沒有空白的中文之間換行，長句會整行超出畫面。所以匯出時先依可用寬度（畫布寬度扣掉左右邊界）斷好行。
  - 估算時全形字算一個字級寬、半形字算一半，比常見字型的實際字寬寬鬆，換了字型也放得下。
  - 一行最多：16:9 橫式 27 個全形字，9:16 直式 14 個。
  - 行數不變的前提下，讓各行長度接近。
  - 英文單字與數字不拆開；句尾標點不放到行首，開頭的括號不留在行尾。

---

[← 設定](configuration.md) · [API →](api.md)
