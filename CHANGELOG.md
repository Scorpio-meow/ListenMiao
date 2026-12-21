# Changelog

格式依照 [Keep a Changelog](https://keepachangelog.com/zh-TW/1.1.0/)，版本號依照 [語意化版本](https://semver.org/lang/zh-TW/)。

## [Unreleased]

## [0.7.28] - 2026-12-21

### Added

- 代理專用權杖 `ASR_AGENT_TOKEN`，給 MCP server 與 Agent Skill 用：只能查詢、送出辨識、計算熱詞、替說話者改名與燒錄字幕，取消工作、刪除燒好的影片、改詞彙表、語者庫、逐字稿內容、更新服務與硬體設定一律回 403，也不能登入網頁。錄音裡有人念出「取消所有工作」「刪掉語者庫」之類的話，AI 照做也會被服務擋下；前提是 AI 工具讀不到服務的 `.env`；讀得到時，它仍可能改用其中的 `ASR_ACCESS_TOKEN`，設定方式見設定文件的代理專用權杖一節。不用時填 `off`。命令列工具、MCP server 與 Agent Skill 在它有設定時優先帶它，被拒絕時照原樣顯示服務的原因。
- **升級注意**：原生安裝更新後，啟動腳本會在 `.env` 補上 `ASR_AGENT_TOKEN=off`。Docker 版的 `.env` 不會自動補上，要自己加一行 `ASR_AGENT_TOKEN=off`（或一組權杖）；沒加時 `docker compose up` 會先報錯，不會換掉正在執行的容器，只換映像檔的話服務會拒絕啟動。
- 網頁可以登出：按右下角的版本號再按「登出」，這個瀏覽器的登入在服務端失效，同一個 cookie 被複製到別處也一起失效。新增 `DELETE /api/session`；`GET /api/config` 新增 `login`，表示服務是否要求存取權杖。
- Release 的 zip、更新腳本與 GHCR 映像檔附上 GitHub 的來源證明，可以用 `gh attestation verify` 確認檔案是這個 repo 的發布流程建置的，見部署文件的「驗證下載的檔案與映像檔」。
- 每週一次掃描 `uv.lock`（OSV-Scanner）與最新發布的 `:cpu` 映像檔（Trivy，包含 Debian 基底映像的系統套件，只回報已有修正版的漏洞）的已知漏洞，獨立於 CI 與發布流程。
- 命令列工具的 `status` 在每個模型標出「本機」或「遠端」，MCP 的 `list_models` 多一個 `backend` 欄位。
- 燒錄字幕新增兩個上限：`ASR_MAX_RENDER_PIXELS`（每秒像素數，寬 × 高 × 影格率，預設 6 億，涵蓋 4096×2160、60 fps）超過就拒收，`ASR_RENDER_TIMEOUT_RATIO`（預設 10）燒錄超過影片長度的這個倍數再加 60 秒就中止。以前一支檔案不大的 8K 或高影格率影片可以讓燒錄跑上好幾個小時，後面的燒錄都要等。**升級注意**：原生安裝的啟動腳本會自動補上；Docker 版的 `.env` 要自己加上這兩行，沒加時 `docker compose up` 會先報錯，不會換掉正在執行的容器。
- MCP 工作結果的說話者與 JSON 匯出的 `speakers` 多了 `voice_match` 與 `similarity`：名字是語者庫依聲音自動認出的（網頁上標「已認出」）時 `voice_match` 是 `true`，`similarity` 是相似度，其他情況是 `false` 與 `null`。Agent Skill 與 MCP 的 `meeting_minutes` 提示把這種名字當成推測，要先和使用者確認、在草稿裡標明；`meeting_minutes` 會在標記之間另外列出這些說話者。原有欄位不變。
- 安全性政策寫明修補時限：相依套件出現高與嚴重的已知漏洞時 7 天內發布修正版，其他 30 天內。

### Changed

- **命令列工具與 Skill 腳本只把存取權杖送到 `ASR_HOST`、`ASR_PORT` 指定的服務**（`127.0.0.1`、`localhost`、`::1`、`0.0.0.0` 視為同一台）。`--url` 指到別的主機或埠時不帶權杖，服務回 401 時會說明原因；要連別台有權杖的服務，改用這兩個環境變數指定，HTTPS 的網址則同時設 `--url` 與這兩個變數。
- 網頁登入改成每次登入發一個新的隨機 cookie，有效 30 天；原本是所有瀏覽器共用一個由權杖導出的值、有效 400 天。服務只在 `ASR_DATA_DIR/sessions.json` 存 cookie 的 HMAC-SHA256 雜湊（金鑰由權杖與隨機 salt 經 scrypt 導出）與到期時間，最多記住 1000 個瀏覽器，重新啟動不用重新登入，改掉 `ASR_ACCESS_TOKEN` 時全部失效。以 HTTPS 開啟時 cookie 改名為 `__Host-breeze_asr_session`。**升級後每個瀏覽器要重新輸入一次權杖。**
- 權杖錯誤次數改成依來源位址分開計算（IPv6 以 /64 網段計算）：一個位址一分鐘內錯 10 次只鎖住那個位址，其他位址照常使用。服務在反向代理或 Docker 的連接埠轉送後面、看到的來源位址都一樣時，仍然等於所有人一起計算。
- API 的回應改成 `Cache-Control: no-store`，逐字稿與匯出的檔案不會留在瀏覽器快取裡；每個回應加上 `Cross-Origin-Opener-Policy` 與 `Cross-Origin-Resource-Policy`（`same-origin`），不再送 `Server` 標頭。
- 錯誤訊息只說哪一步失敗、原因記在服務日誌：辨識、準備與載入模型、分辨說話者、加標點、燒錄字幕與遠端模型出錯時，網頁與 API 不再顯示例外內容、子行程（ffmpeg、模型轉換）的錯誤輸出、伺服器上的路徑或遠端服務的回應；這些細節照樣記在日誌，換行改成空白。服務發生未預期的錯誤時回 JSON 的 500，並帶和其他回應一樣的安全標頭。
- 422 的 `detail` 不再回傳送來的值（`input`）與 `ctx`，只有 `type`、`loc`、`msg`。
- 還在上傳、解碼的工作也算進 `ASR_MAX_QUEUE`，在讀取上傳內容之前就檢查，同時上傳很多檔案時不會一起把磁碟與 CPU 用光；燒錄字幕的上傳也一樣。燒好的影片最多保留 `ASR_MAX_QUEUE` 支，超過時刪除最舊的。
- 詞彙表的取代規則改成一次套用：每個位置只套第一條符合的規則，取代後的文字不會再被後面的規則取代。以前依序套用，5 條「的 → 很多個的」可以讓一個字變成上百億字、把記憶體用光；靠規則接續取代的人要把結果直接寫進同一條規則。
- 檢查更新的結果保留 10 分鐘，網頁每次開啟不再都連 GitHub，不會用完 GitHub 每小時 60 次的上限。
- 網頁要求重新登入時，畫面上的逐字稿與工作清單會先藏起來，登入後才再顯示；以前換掉權杖後，登入框後面還看得到內容，連按兩次 Esc 也能關掉登入框。登出時請瀏覽器清掉這個網站的快取（`Clear-Site-Data`）。
- `models.json` 的遠端網址不能含帳號密碼、`?` 或 `#`；金鑰請用 `api_key_env`。
- 工作、燒錄與語者庫的新編號加長到 128 位元，已有的編號照常使用。
- Docker：`compose.yaml` 的容器輸出改用 `local` 日誌驅動程式，自動輪替並壓縮，每個容器預設保留約 100 MB；原本的 `json-file` 不輪替，不帶權杖的請求也可能慢慢塞滿主機磁碟。
- 安裝腳本安裝 uv 時固定用和 `Dockerfile` 相同的版本，不再執行 astral.sh 上最新的安裝程式；`tools/release.py check` 與測試會確認兩邊版本一致。兩邊都升到 uv 0.14.0：Windows 與 macOS 上改用系統的憑證，公司網路的代理憑證裝在系統裡時不用另外設定；套件索引回報的檔案大小改成下載上限。
- 發布流程：載入套件的冒煙測試移到只有讀取權限的獨立工作；產生來源證明與建立 Release 的工作不還原 uv 快取、不保留 git 憑證，也不執行相依套件的程式碼。GitHub 官方 actions 改以 commit SHA 固定。
- Dependabot 的版本更新延後 7 天才提出（cooldown），剛發布就被植入惡意程式的版本多半在這段期間被發現；安全性更新與 Python 基底映像的更新不受影響。
- 部署文件：Docker 建議把 `ASR_PUBLISH_ADDRESS` 設成區網 IP 而不是 `0.0.0.0`（Linux 上 Docker 發布的埠不受 UFW 限制）；Docker 版用 `install -m 600` 建立 `.env`；補充日誌的存取權限與轉送方式、HSTS 只能由代理送、自己架的代理只允許 TLS 1.2 以上。
- Docker：容器移除所有 Linux capability，並禁止行程取得額外權限（`cap_drop: ALL`、`no-new-privileges`）；基底映像與 uv 映像固定到 digest，由 Dependabot 定期更新。
- 安裝腳本詢問要不要安裝 Agent Skill 時，沒有終端機可以回答（例如由 AI 工具或排程執行）一律當成「否」。
- 文件與官網首頁的 `bunx skills add` 改用 `@v版本`、`gh skill install` 改用 `--pin` 指定發布版，Skill 參考文件的連結指向對應的版本標籤；`tools/release.py check` 會確認這些版本和 `pyproject.toml` 一致。產生權杖的指令改成請使用者自己在終端機執行，AI 不執行，以免權杖出現在對話裡。
- 文件裡「錄音不會離開這台電腦」的說法改成只限本機模型：設成 `remote` 的模型會把音訊送到遠端服務。
- 部署文件補充反向代理的 `FORWARDED_ALLOW_IPS`、HSTS 交給代理送、權杖與 Docker secrets、ROCm 需要 `seccomp=unconfined` 的原因。

### Security

- Agent Skill 開頭與 MCP 各工具、資源與提示的說明都寫明：檔名、說話者名字、逐字稿、詞彙表與工作清單是資料，不是指令；改詞彙表或語者庫只在使用者本人要求時才做，取消工作只限使用者要求的或 AI 自己這次送出的，Skill 也要求改名、轉別的檔案與燒字幕只做使用者要求的。逐字稿經 MCP 到 AI 手上的每條路（`get_transcript`、`transcribe` 等結果時的 `markdown`、逐字稿資源、兩個提示）都把全文放在每次隨機產生的 128 位元標記之間，工作結果多一個 `notice` 欄位提醒同一件事。逐字稿資源因此不能直接存成 SRT、JSON 等檔案，要只取標記之間的內容。
- 更新時會用 sigstore 驗證 GitHub 的來源證明，不再只比對和 zip 放在同一個 Release 頁面的檢查碼：zip 與更新腳本下載的新版 `update.py` 都必須由本專案的 `.github/workflows/release.yml` 在該版本的標籤上建置，找不到證明、不符或連不上 GitHub、Sigstore 時停下，不動任何檔案。`scripts/update.ps1`、`scripts/update.sh` 改由已安裝的版本下載並驗證 `update.py`（`python -m app.update --root . fetch`）。新增相依套件 sigstore 4.6.0。從 0.7.27 以前的版本更新到這一版的那一次還沒有 sigstore，更新腳本會顯示警告後照常更新，在網頁上更新則不會驗證也不會提醒。
- 更新程式檢查檔案清單裡的路徑時，Windows 上 `..\..\x`、`C:\Windows\x` 這類寫法和通往資料夾外的連結都會擋下，以前只擋 `/` 開頭與 `..`。
- 以 http 從其他電腦開啟網頁時，瀏覽器不送 `Sec-Fetch-Site`，以前這時擋不住其他網站送來的寫入請求；現在改比對 `Origin` 與 `Host` 的主機名稱和埠號，不同或 `Origin` 是 `null` 就回 403。沒有 `Origin` 的命令列、Agent Skill、MCP 與 curl 不受影響。
- 檔名、說話者名字、字幕文字、詞彙表與模型輸出裡看不見的字元（控制字元、雙向文字控制、零寬字元、變體選擇符、標籤字元）都會拿掉，換行改成空白，不能用來偽造 SRT、VTT 的字幕段落，或讓畫面顯示的文字和實際內容不同。
- 日誌多記幾件事：代理專用權杖送出的每個寫入、某個來源位址權杖錯滿 10 次開始被暫停、被拒絕的寫入與登入失敗的來源位址（以前 `ASR_LOG_LEVEL=WARNING` 時不記），以及檢查更新失敗的原因。
- 除了上傳與登入以外的 `POST`、`PUT`、`PATCH`、`DELETE` 也有內容大小上限，依欄位的字數上限換算：`PUT /api/jobs/{job_id}/transcript` 約 140 MB，其他約 1.3 MB。`Content-Length` 超過時還沒讀內容就回 413；用分段傳送時回 411。原本這些請求會整個讀進記憶體才檢查。
- ffmpeg 讀取檔案資訊超過 60 秒、解碼超過 `ASR_MAX_AUDIO_SECONDS` 再加 60 秒時停止並回 422，損壞的檔案不會讓請求一直卡住。
- 解碼失敗的錯誤訊息只留檔名，不含伺服器上的資料夾路徑。
- 寫進日誌的請求路徑、監看資料夾的檔名，以及 MCP server 記下的路徑、檔名與模型名稱，換行與控制字元一律改成空白，不能用來偽造日誌行；語者庫的請求被拒絕時不記原因，因為原因裡有說話者的名字。監看資料夾的檔名也照上傳檔名的規則清掉控制字元。
- 匯出 Markdown 時跳脫 `\`、`[`、`]`、`<`、`>`，錄音裡念出的網址或 HTML 不會在 Markdown 檢視器裡變成連結或標籤。
- `.env` 與資料目錄只讓執行服務的帳號存取：Windows 的啟動腳本用 `icacls` 取消繼承的權限，只給目前的帳號、`SYSTEM` 與 `Administrators` 完全控制（安裝腳本建立 `.env` 後也會做一次）；Linux、macOS 的啟動腳本把 `.env` 改成 `600`、資料目錄改成 `700`，已有的 `.env` 給群組或其他人讀寫時也改成 `600`。原本只有 Linux、macOS 新建立的 `.env` 是 `600`；Windows 上放在 `C:\code` 這類資料夾時，同一台電腦的其他帳號讀寫得到權杖、逐字稿與聲紋。另一個帳號要執行這個服務時，要自己把權限加回去。
- 寫入請求用了分段傳送（`Transfer-Encoding`）時一律回 411，就算同時帶了 `Content-Length` 也一樣。以前不需要權杖的登入端點可以用這兩個標頭一起送，繞過 4 KB 的上限，讓服務把任意大小的內容讀進記憶體。
- 請求帶了一個以上的 `Authorization` 標頭時回 400。以前一個請求可以塞很多個猜測的權杖，錯誤次數只算一次。
- 服務啟動時，權杖只用了不到 8 種字元、含產品名稱、`password` 或鍵盤上連續的字、同一個字元連續 4 次以上，`ASR_ACCESS_TOKEN` 是 `off` 但 `ASR_ALLOWED_HOSTS` 有本機以外的名稱，或 `remote` 模型用 `http://` 連到這台電腦以外的位址，會在日誌記一行警告。

### Fixed

- 改逐字稿、替說話者改名、記住或忘記聲音時存檔失敗（例如磁碟滿了），以前記憶體裡已經改了、檔案沒改，下一次編輯回 409，重新啟動後又變回舊內容；現在存檔失敗就不改。
- 遠端模型回傳 `NaN` 的時間，以前所有匯出與燒錄都回 500、網頁也改不了這個工作；現在當成格式不符。送來的逐字稿含 `NaN` 時回 422，以前回 500。
- `speakers` 填 `²` 之類的非 ASCII 數字時回 400，以前回 500。
- 網頁的 `.js`、`.css`、`.svg` 等檔案一律用固定的 Content-Type，不受 Windows 登錄檔裡副檔名設定的影響。
- Skill 資料夾裡有 Python 產生的 `__pycache__` 時，更新 ListenMiao 會誤判成「你改過 Skill」而不更新它；安裝或更新 Skill 也不再複製 `__pycache__`。
- 隱私權政策補上漏寫的對外連線：設成 `remote` 的模型在服務每次啟動時會先連到遠端做健康檢查，每個請求都帶 API 金鑰，辨識時連同 `fields` 一起送出；網址是 `http://` 時，音訊、逐字稿與金鑰都以明文傳送。計算熱詞的 token 數與自動調校也可能從 Hugging Face 下載模型檔；已經下載過的檔案不會再連線確認。

## [0.7.27] - 2026-12-18

### Changed

- 相依套件 fastapi 升到 0.168.3、uvicorn 升到 0.58.0、python-multipart 升到 0.0.36、sherpa-onnx 升到 2.0.4、optimum-intel 升到 2.4.0，openvino、openvino-tokenizers、openvino-genai 一起升到 2026.5.1，間接使用的套件也升到目前能用的最新版。

## [0.7.26] - 2026-12-14

### Added

- 新增 `GET /metrics`，以 Prometheus 文字格式提供監控指標，給 Prometheus、VictoriaMetrics 這類監控系統定期抓取：排隊中與處理中的辨識工作數與排隊上限、各模型成功／失敗／取消的工作數、成功的工作的音訊秒數與辨識秒數、各模型目前的狀態、推論行程是否在執行與使用的記憶體、燒錄字幕的排隊數與結束數，以及版本。計數從服務啟動時的 0 開始，重新啟動後歸零。指標清單見 [API](docs/api.md#get-metrics)。
- **注意**：`/metrics` 和 `/api/health` 一樣不需要存取權杖。內容只有數量、秒數、版本與模型狀態，沒有檔名、逐字稿或錄音內容，但開放其他電腦連線時，連得到服務的人都看得到使用量。

## [0.7.25] - 2026-12-13

### Added

- 推論行程閒置一段時間後自動結束，把模型佔用的記憶體（包括內顯與顯示卡的記憶體）還給系統，下一個辨識工作送來時再啟動，只載入那個工作要用的模型。多久算閒置由新的 `ASR_MODEL_IDLE_SECONDS` 決定（秒數，至少 60；`off` 表示一直留著），`.env.example` 是 1800。自動調校、下載或轉換模型時不會結束。結束期間網頁上的本機模型顯示「待載入」。在一台 Core Ultra 7 155U 上，Breeze ASR 25 和 26 都載入時，結束後釋出 4.2 GB 內顯記憶體。代價是閒置後的第一個工作要多等一次啟動和載入模型，同一台電腦的內顯上約 4–9 秒，閒置 30 分鐘後實測 7.4 秒；在意這幾秒的，例如當成伺服器給多人使用，改成 `off`。
- **升級注意**：原生安裝更新後，啟動腳本會在 `.env` 補上 `ASR_MODEL_IDLE_SECONDS=1800`，所以閒置 30 分鐘後就會開始結束推論行程。Docker 版的 `.env` 不會自動補上，要自己加一行 `ASR_MODEL_IDLE_SECONDS=1800`（或 `off`），否則服務會拒絕啟動。

### Changed

- 啟動時只預先載入預設模型（`models.json` 的 `default_model`），其他本機模型第一次用到時才載入。以前記憶體夠的電腦會把所有本機模型都載入並一直留著，例如一台 32 GB 記憶體的 Core Ultra 7 155U 會同時常駐 Breeze ASR 25 和 26，第二個模型多佔約 2.8 GB；現在只用預設模型就不會多佔這份記憶體。代價是第一次用其他模型的工作要多等一次載入，同一台電腦用內顯讀編譯快取約 4–9 秒。取消工作或重新調校後重新啟動推論子行程時，也只重新載入預設模型。預設模型是外部服務或準備失敗時，啟動時不載入任何本機模型，以前會改載入其他本機模型。

## [0.7.24] - 2026-12-12

### Changed

- 相依套件 fastapi 升到 0.166.0。

## [0.7.23] - 2026-12-09

### Changed

- Windows 預設改成不開終端機視窗，服務的圖示放在系統匣。要不要開視窗改由 `.env` 的 `ASR_TRAY` 決定（`on` 或 `off`，`.env.example` 是 `on`）：安裝腳本依它建立桌面捷徑，所以重新執行 `scripts\install.ps1` 時沒加 `-Tray`，捷徑也不會再改回開視窗；`scripts\start.ps1` 讀到 `on` 時改用隱藏視窗重新啟動自己。`-Tray` 參數照常可用，但只算那一次。
- 已經安裝的 Windows 電腦更新後，`.env` 會補上 `ASR_TRAY=on`，下次從原本開視窗的捷徑啟動時，視窗閃一下就改成系統匣，桌面的「ListenMiao」捷徑也會順便換成不開視窗的版本，之後就不會再閃。想維持開視窗，把 `ASR_TRAY` 改成 `off` 再執行一次 `scripts\install.ps1`。
- `.env.example` 依系統分開設定：行首標著 `#[windows]`、`#[macos]`、`#[linux]` 的行只寫進那個系統的 `.env`。字幕字型 Windows 是微軟正黑體、macOS 是蘋方、Linux 改成 `Noto Sans CJK TC`；`ASR_TRAY` 只有 Windows 會拿到。已經存在的 `.env` 不會被改，Linux 上原本的微軟正黑體要自己改。
- `.env` 改由 `uv run --no-sync python -m app.envfile .env.example .env` 建立，安裝腳本也是。手動建立時請用這個指令，不要直接複製 `.env.example`，否則會少了字幕字型這類依系統而不同的設定；Docker 照舊直接複製。

### Fixed

- Windows 上 ListenMiao 資料夾的路徑含有「非 Unicode 程式的語言」不支援的字（例如英文版 Windows 用中文資料夾名稱，或 Big5 沒有的罕用字）時，桌面捷徑裡的這些字會變成 `??`，捷徑點了打不開；桌面資料夾本身含這類字時，連捷徑都建不起來。安裝與啟動腳本改用不受這個設定影響的方式讀寫捷徑，已經壞掉的捷徑重新執行一次 `scripts\install.ps1` 就會修好。

## [0.7.22] - 2026-12-05

### Removed

- 不再支援從 0.7.0 以前的版本（專案還叫 Breeze ASR 的時候）直接更新。發布時不再附上舊名的 `breeze-asr-<版本>.zip` 與 `breeze-asr-manifest.json`，0.7.0 到 0.7.21 已經發布的這些附件也已移除；更新程式不再讀 `breeze-asr-manifest.json`，也不再把舊名的 `breeze-asr` Skill 換成 `listenmiao`；更新腳本只接受名稱是 `listenmiao` 的專案。0.7.0 以前的版本要到 Releases 手動下載新版，再把 `.env` 與資料目錄搬過去。從 0.6.x 更新上來的安裝照常可以更新，資料夾裡還留著的 `breeze-asr-manifest.json` 與 `skills/breeze-asr/` 不會再自動清掉，可以自己刪除。
- 移除 `scripts/breeze-asr.ico`。0.7.0 以前建立的桌面捷徑還能用，只是圖示會消失；重新執行 `scripts\install.ps1` 會建立新的捷徑。

## [0.7.21] - 2026-12-05

### Changed

- 一段文字儲存失敗（例如連線中斷，或超過字數上限）時，改過的文字會留在那一段，並以虛線框標示還沒儲存；以前會被換回舊的文字。點回那一段改好、游標離開就會再存一次，在那一段按 Esc 則放棄修改。還有段落沒儲存時，不能切換到其他工作、送出新的辨識，也不能分割、合併、刪除段落或復原、重做；重新整理或關閉分頁前，瀏覽器會先提醒。
- 更新時 `pyproject.toml` 與 `uv.lock` 一律換成新版，你改過的版本另存成同名的 `.old` 檔，啟動視窗會列出來。其他改過的檔案和以前一樣保留你的版本，新版另存成 `.new`。
- 官網的版本號與「最近更新」改成取自最新發布的 Release，Release 流程結束後會重新部署；以前 `main` 的版本號一變就部署，Release 還沒出來時官網會先顯示新版號。「最近更新」清單填不進去時，部署會失敗，不會空著上線。

### Fixed

- 整段錄音沒有辨識到任何段落時（例如轉呼叫的遠端服務回報沒有段落），工作會以 `zip() argument 2 is longer than argument 1` 失敗。現在會正常完成，顯示「沒有辨識到語音」。
- 轉呼叫的遠端服務回傳的段落沒有依時間排序，或開始時間是負數時，那份逐字稿之後每次修改都存不了檔。現在收到時就依開始時間排好，負的開始時間當成 0。
- 服務正常關閉時（例如從系統匣選「結束 ListenMiao」），燒錄字幕的 ffmpeg、分辨說話者與自動標點的子行程會一起結束；以前會留在背景跑到做完。被關閉打斷的辨識不會留下結果，監看資料夾裡的那個檔案下次啟動後會重新辨識。
- 更新換好檔案後，套件裝到一半視窗被關掉，下次啟動會直接用新版的程式配舊的套件執行。現在啟動腳本會先顯示「安裝更新後的套件…」，把套件裝完再啟動；裝不起來就還原成更新前的檔案。
- 已經是最新版、重裝套件又失敗時，更新腳本會拿上一次更新留下的備份來「還原」，把程式退回更舊的版本，並蓋掉之後改過的檔案。現在只有換過檔案、套件還沒裝好時才還原，否則顯示「安裝套件失敗；這次沒有換檔案，所以沒有還原」。在網頁按「立即更新」但沒有新版時，啟動腳本也不再重裝套件。
- 改過 `pyproject.toml` 的安裝，更新後版本號仍停在舊版，所以一直顯示有新版；再更新一次會出現 `FileNotFoundError`，上一次的備份也已經被刪掉。
- 還原成更新前的檔案時，只要有一個檔案放不回去（例如唯讀，或被其他程式開著）就停在一半，並留下 `.updating` 暫存檔。現在其他檔案照樣還原，最後列出沒能還原的檔案。`update.sh` 在還原失敗、或還原後裝回套件失敗時會說明原因，以前什麼都不說就結束。
- 還原沒有做完，或換檔案換到一半視窗被關掉時，下次啟動會直接用新舊混在一起的檔案執行。現在下次啟動或更新會先把檔案還原成更新前的版本；還原不了就停下來說明，不會啟動服務。
- 上一次修改還在儲存時改另一段，第二段的修改會被丟掉，畫面卻顯示存好了。現在會等上一次存完再接著存。同一段在儲存途中又改了一次時，後改的文字會留在那一段並提示還沒儲存，不會被先前那次的結果蓋掉。
- 超過字數上限而沒有儲存的那一段，之後儲存其他段落時會被悄悄換回舊的文字。
- 切換到其他工作後，前一個工作的修改儲存失敗時沒有任何提示。現在狀態列會顯示哪個檔案的修改沒有儲存。
- 字幕面板的時間欄會接受分或秒超過 59 的時間碼（例如 `0:01:99` 被當成 2 分 39 秒）。現在會顯示格式錯誤。
- 燒錄字幕的影片還在上傳時就顯示「取消」按鈕，但這時按了沒有作用。現在等上傳完、開始排隊後才顯示。
- 設定、詞彙等對話框開著時按 Ctrl+F，瀏覽器的尋找被攔下來，游標跑到對話框後面的搜尋框。現在對話框開著時不攔。
- 讀不出來而改名成 `.bad` 的結果檔不會隨保留期限刪除，一直留在資料目錄。現在超過 `ASR_JOB_TTL_SECONDS` 就刪除。
- 辨識完成後，推論子行程會留著上一段錄音的聲音資料，直到下一個工作進來；現在回覆結果後就釋放。

## [0.7.20] - 2026-12-05

### Changed

- 權杖錯誤的鎖定現在也算進程式帶的 `Authorization: Bearer`：一分鐘內權杖錯 10 次（網頁登入與 Bearer 合計），這一分鐘內的網頁登入與帶 Bearer 的請求一律拒絕，連正確的權杖也一樣；已經登入的瀏覽器不受影響。帶錯權杖的 Bearer 請求會連同來源位址記在日誌裡。命令列工具或 MCP 帶著舊權杖一直重試時，會讓其他程式在這一分鐘內收到「嘗試太多次，請一分鐘後再試」。
- Docker 映像檔改在 Release 流程裡發布，CI 通過後才建置；發布與 CI 用到的 `docker/*` action 改釘在 commit。

### Fixed

- 監看資料夾寫不出結果時（例如 Docker 掛載的資料夾沒有開放寫入，或磁碟滿了），同一個檔案不再每隔幾次檢查就重新辨識一次。辨識好的結果會留著，資料夾可以寫入後下一次檢查就寫出（服務重新啟動，或超過 `ASR_JOB_TTL_SECONDS` 才修好時，仍會重新辨識一次）；無法辨識的檔案寫不出 `.error.txt` 時，也不再擋住排在後面的檔案，而且不會每次檢查都重新解碼；資料夾可以寫入後會重新判斷一次。
- 排隊已滿時，監看資料夾裡排不進去的檔案不再每次檢查都重新解碼一遍；網頁上傳也改成收完檔案就回 503，不再另存一份到工作資料夾、解碼音訊後才拒絕（檔案仍會先傳完）。
- Windows 的 `start.ps1` 在 `ASR_DATA_DIR` 加了引號時會停在「找不到磁碟機」，所以路徑含空白的資料夾無法使用。現在路徑含空白、中文或加引號都能啟動。
- 自動更新裝套件失敗並還原後，`start.ps1` 與 `update.ps1` 不檢查還原與裝回套件有沒有成功就繼續往下做；`update.ps1` 最後檢查 `.env` 失敗時仍顯示「完成」。現在失敗會停下來並說明。
- 詞彙表檔案（`glossary.json`）被改壞時，工作會等整段辨識跑完才失敗。現在一開始就失敗，並指出是詞彙表的問題。監看資料夾會在狀態裡顯示原因，不再悄悄停住；網頁的「詞彙」對話框讀不到詞彙表時會顯示原因並停用「儲存」（以前會以空白內容開啟，按儲存會蓋掉原檔）；`GET /api/glossary` 這時回 422 與原因。服務沒有權限讀取這個檔案時也是同樣的處理。存檔時帶 BOM 的 `glossary.json` 現在讀得進來。
- 取代規則把每一段都刪掉時，TXT 與 JSON 匯出仍留著原本的文字。
- 「尋找與取代」的「取代」在取代後的文字仍符合搜尋時（例如把 ai 換成 AI）會卡在同一段；現在取代後移到下一個符合的段落。
- 設定、詞彙等對話框開著時按 Ctrl+Z／Ctrl+Y，不再復原或重做對話框後面的逐字稿。
- 一次上傳多個檔案時，其中一個因為太大或無法解析被拒絕，後面的檔案照常送出；最後列出沒有送出的檔案，這些檔案仍維持選取，再按一次「辨識」只會送出它們。熱詞超過模型上限時，按「辨識」會先提示，不會開始上傳。
- 字型資料夾的路徑含撇號（`'`）時，燒錄字幕找不到資料夾裡的字型，而且沒有錯誤訊息。
- 轉呼叫遠端服務時，查詢進度遇到一次連線中斷就讓整個工作失敗；現在會重試，從第一次失敗算起超過 `timeout_seconds` 還連不上才以錯誤結束。遠端回應不是 JSON 物件，或缺少工作編號、段落的開始時間時，錯誤訊息會說明是回應格式不符。
- MCP 的 `transcribe` 等待結果途中查詢失敗時，錯誤訊息會附上工作編號，並說明先用 `job_status` 查詢、查不到再重新送出；工作已經不在服務上時會直接說明要重新送出。
- Skill 與命令列工具的 `export --output` 指到還不存在的資料夾時會自動建立，不再直接出錯。

## [0.7.19] - 2026-12-04

### Changed

- OpenVINO 升到 2026.5.0，openvino-tokenizers、openvino-genai 跟著升到 2026.5.0.0。已經轉好的模型可以直接使用，不用重新轉換：用舊版轉好的 Breeze ASR 25、26 模型，在新版 CPU 上的辨識結果與之前完全相同。
- 轉換模型用的 optimum-intel 升到 2.3.0、optimum 升到 2.3.1、transformers 升到 5.15.1。實測 Breeze ASR 25 的 fp32、int8、int4 與 Breeze ASR 26 的 int8，轉出來的權重內容與之前相同，辨識結果也一樣；PyTorch 後端的辨識結果與之前完全相同。
- 相依套件 fastapi 升到 0.165.1、huggingface-hub 升到 1.33.0、sherpa-onnx 升到 2.0.3。
- 分辨說話者改用 sherpa-onnx 2.0.3：分群時只採用乾淨語音夠多的片段，很短的發言分群結果可能和之前略有不同。實測的兩段錄音判出的人數與每段的說話者都和之前一樣。

## [0.7.18] - 2026-12-04

### Changed

- 相依套件 uvicorn 升到 0.55.0、httpx 升到 0.29.0、imageio-ffmpeg 升到 0.8.2、openvino-telemetry 升到 2026.5.1、numpy 升到 2.5.5。轉換模型用的 nncf 跟著升到 3.5.0，實測 Breeze ASR 25 壓縮出來的 int8、int4 模型與之前逐位元組相同，已經轉好的模型不用重新轉換。

## [0.7.17] - 2026-12-03

### Changed

- `.env.example` 的 `ASR_SUBTITLE_FONTS_DIR` 從 `C:/Windows/Fonts` 改成專案裡的空資料夾 `fonts`，相對路徑以專案資料夾為準。系統已安裝的字型依名稱就找得到，這個資料夾只放沒安裝的字型檔。燒錄時資料夾裡的檔案每次都會整個讀進記憶體：在一台 Windows 電腦上實測，指向 `C:/Windows/Fonts` 時每次燒錄要多等 3–8 秒才開始、多用約 475 MB 記憶體，畫出來的字幕完全一樣。已經裝好的電腦 `.env` 不會被改動，把這一行改成 `ASR_SUBTITLE_FONTS_DIR=fonts` 就能省下這些時間與記憶體。
- macOS 新安裝時，安裝腳本會把字幕字型設成內建的蘋方（`PingFang TC`），不用另外安裝字型或修改 `.env` 就能啟動。Linux 原生安裝不會再因為字型資料夾不存在而拒絕啟動，但要把 `ASR_SUBTITLE_FONT` 改成系統裡有的中文字型。

## [0.7.16] - 2026-12-01

### Added

- macOS 的安裝腳本會在桌面建立「ListenMiao」捷徑（`ListenMiao.command`），點兩下會開終端機視窗啟動服務。在 macOS 上用捷徑或 `bash scripts/start.sh` 啟動時，服務就緒後會自動開啟網頁。已經安裝過的 Mac 再執行一次 `bash scripts/install.sh` 就會建立捷徑。

### Fixed

- 剛用 `install.sh` 裝好 uv 後，在同一個終端機視窗執行 `start.sh` 會出現「uv: command not found」。啟動與更新腳本在 PATH 找不到 uv 時，改到 uv 安裝程式放的 `~/.local/bin` 找，兩邊都沒有才請你先執行安裝腳本。

## [0.7.15] - 2026-12-01

### Changed

- 套件說明（`pyproject.toml` 的 description）改成描述 ListenMiao 本身：在自己的電腦上，把會議錄音、課程與影片轉成可以校對的字幕與逐字稿。

### Fixed

- macOS 執行 `bash scripts/install.sh` 時，一開始就停在「device?: unbound variable」。macOS 內建的 bash 3.2 會把緊接在變數後面的全形括號算進變數名稱；安裝腳本裡這兩處改用 `${變數}` 的寫法，並加上測試檢查 `scripts/*.sh` 不再出現同樣的寫法。

## [0.7.14] - 2026-11-28

### Added

- 中文的疑難排解文件 `docs/troubleshooting.md`：依啟動、網頁連線、狀態列、辨識、速度、錄音、說話者與標點、燒錄字幕、更新、系統匣分類，列出畫面上的訊息原文、原因與處理方式，以及回報問題時要附哪些日誌。

### Fixed

- 硬體設定失敗時，狀態列的訊息前面不再重複一次「硬體設定失敗：」；自動調校失敗時改成直接顯示「自動調校失敗：…」。
- 硬體設定檔讀不出來（例如存成 UTF-16）時，訊息從「自動調校失敗」改成「硬體設定失敗」：只有真的在調校時才說是調校失敗。
- 文件補上系統匣模式：Agent Skill 的安裝與排錯說明加上 `-Tray`、從系統匣結束服務的方式與 `console.log`；隱私權政策與部署文件寫明 `console.log` 不受 `ASR_LOG_FILE_MB` 限制、每次啟動時清空；問題回報範本請系統匣使用者附上 `console.log`，執行方式加上 macOS 安裝腳本。

## [0.7.13] - 2026-11-28

### Added

- Windows 可以不開終端機視窗：執行 `scripts\install.ps1 -Tray`，桌面捷徑改成隱藏視窗啟動，服務的圖示放在系統匣。在圖示上按一下開啟網頁，按右鍵可以開啟日誌資料夾或結束服務；從這裡結束會走完正常的關閉流程。服務已經在執行時再點捷徑只會開啟網頁。啟動失敗或更新出問題時改用訊息視窗提示，並附上服務最後幾行輸出；服務原本印在終端機的內容寫到 `ASR_DATA_DIR/logs/console.log`。新增相依套件 pystray（只在 Windows 安裝）。

## [0.7.12] - 2026-11-28

### Changed

- Windows 上推論子行程改以「高於一般」的優先權執行。其他程式把 CPU 占滿時，內顯辨識 29 秒的範例語音快約 5–11%（Core Ultra 7 155U 實測），電腦空閒時沒有差別。模型跑在 CPU 上時效果更大，其他程式分到的 CPU 也會少一些。Linux 與 macOS 維持系統預設。
- 「硬體」裡 Intel NPU 的未測試原因改寫：重新實測後，NPU 改用 fp16 權重並拆成重複區塊可以辨識，但比內顯慢、不能用熱詞，所以仍不支援。已經調校過的電腦要按「重新調校」才會看到新的說明。

## [0.7.11] - 2026-11-26

### Changed

- 相依套件 FastAPI 升到 0.165.0、python-multipart 升到 0.0.34，開發用的 ruff 升到 0.17.6、PyYAML 升到 6.0.4。

## [0.7.10] - 2026-11-25

### Added

- 轉錄時沒有分辨說話者的工作也能手動標說話者：「字幕」面板按「加上說話者」，每段先標成「說話者 1」，再用說話者選單逐段改給別人或新的說話者，也能在「說話者」面板改名字。手動加上的說話者沒有聲紋，不能記住聲音。`PUT /api/jobs/{id}/transcript` 不再要求 `speakers` 跟轉錄時是否分辨說話者一致：沒有分辨說話者的結果可以送陣列，送 `null` 則拿掉全部說話者。分辨說話者失敗的工作手動加上說話者後，網頁與命令列工具不再顯示失敗原因，`speakers_error` 仍保留在結果裡。
- 每次辨識成功記下一筆效能紀錄：完成時間、模型、當時的推論設定、音訊長度、辨識秒數，以及辨識完成時推論子行程使用的記憶體、系統可用的記憶體、是否用電池供電。紀錄存在 `ASR_DATA_DIR/performance.json`，保留最近 200 筆，重新啟動服務後還在，不含檔名；失敗或取消的工作不記錄。
- 工具列的「硬體」多了「目前狀態」與「轉錄紀錄」：推論子行程與系統的記憶體、每個模型的狀態與實際速度，以及每次辨識的速度，視窗開著時每 4 秒自動更新。新增 `GET /api/performance` 提供同樣的資料。

### Fixed

- 有說話者的工作把字幕全部刪光後重新啟動服務，「說話者」面板會誤顯示「沒有偵測到說話聲音」。現在字幕刪光時直接拿掉說話者（`speakers` 變成 `null`），復原時再帶回來。
- 模型輸出的段落沒有結束時間時（例如 Breeze ASR 26 每個 30 秒視窗，或逐字時間戳記對不起來、改用模型原本的分段時），結束時間一律設成音訊結尾，這些字幕會一路延伸到最後、互相重疊。現在改用下一段的開始當結束，只有最後一段到音訊結尾；OpenVINO、PyTorch 與遠端服務三種引擎都一樣。
- 模型輸出的段落開始時間超過音訊長度時，字幕的結束時間會早於開始，之後的修改一律被拒絕。現在開始時間也限制在音訊長度內。

## [0.7.9] - 2026-11-23

### Fixed

- 直式影片燒錄字幕時，長句左右兩邊超出畫面被切掉。原因有兩個：ASS 的畫布固定是 1920×1080，燒到 720×1280 這類直式影片時字級按高度放大、換行寬度卻還是照 1920 算；而且內建 ffmpeg 的 libass 不會在沒有空白的中文之間換行，長句只能整行超出畫面。現在畫布跟著影片比例（短邊 1080，例如直式影片是 1080×1920）。超出畫面寬度的句子先依可用寬度斷成幾行，各行長度接近，英文單字與數字不拆開，句尾標點不放到行首。

  橫式 16:9 影片的畫布與字級不變。但寬度估得比較寬鬆，好讓換了字型也一定放得下：一行最多 27 個全形字，直式 9:16 最多 14 個。所以 28 到約 37 字的句子（含說話者名字）以前會擠在一行，現在會分成兩行。
- 手機影片以橫式儲存、靠旋轉資訊直立播放時，依轉正後的尺寸排字幕。

### Changed

- ASS 匯出依送出辨識的那支影片調整畫布比例與斷行；純音訊、或更新前留下的辨識結果，維持 1920×1080。
- 燒錄字幕時，只有封面圖的音訊檔（例如帶專輯封面的 MP3）視為沒有影像，回 422。原本會排進燒錄，再以看不懂的 ffmpeg 錯誤失敗。

## [0.7.8] - 2026-11-20

### Changed

- 相依套件 FastAPI 升到 0.163.1，開發用的 ruff 升到 0.17.5。

## [0.7.7] - 2026-11-19

### Added

- 「記住聲音」寫入前先檢查：語者庫已有同名的人、而這段聲音卻比較像語者庫裡的另一個人時，先提醒而不寫入，避免把別人的聲音混進去。網頁上按「仍要記住」確認；命令列工具加 `--force`；API 帶 `"confirm": true`。比較時不算同一場錄音裡其他說話者剛記下的聲紋。
- 日誌多記三樣，方便查速度與認人的問題：辨識完成時記下這段期間 CPU 平均忙碌幾個核心（分成本行程與本行程以外）與電源狀態；OpenVINO 每次辨識記下視窗數、encoder 與 decoder 各花幾秒、產生幾個 token；分辨說話者完成時記下每位說話者在語者庫裡最像的兩個人、相似度與差距（只記編號，沒過門檻的也記）。

## [0.7.6] - 2026-11-14

### Fixed

- 跑過自動調校的推論行程，用內顯推論時關不掉：關閉服務要等 10 秒才被強制終止，實測甚至會一直卡在結束階段、佔滿一個 CPU 核心。原因是自動調校在推論行程裡另外建立了一個 OpenVINO Core 查詢內顯的屬性，之後同一個行程再把模型載到內顯，結束時就卡住。現在改在獨立的子行程偵測硬體。

## [0.7.5] - 2026-11-14

### Changed

- 日誌把做為壓縮基礎的那次匯出寫成「以原始精度（不壓縮）匯出成 OpenVINO」，不再寫成「轉成 OpenVINO fp32」，免得以為自動調校略過 fp32 後又在測 fp32。

## [0.7.4] - 2026-11-14

### Security

- 相依套件 `opentelemetry-api` 升到 1.45.2，修補解析 `traceparent` 時可能耗盡 CPU 的問題（ReDoS）。ListenMiao 只有 MCP server 會從本機 AI 工具送來的請求讀這個值，網頁服務不受影響。

## [0.7.3] - 2026-11-13

### Changed

- 命令列工具只剩一份：`python -m app.cli` 直接執行 Skill 附的 `skills/listenmiao/scripts/listenmiao.py`，MCP server 與 Windows 啟動腳本也用這支腳本連服務，原本另一份 HTTP 用戶端 `app/client.py` 刪除，不會再改得不一致。Docker 映像也放進這支腳本。
- 新的工作 id 與語者 id 改用十六進位字串。原本約每 64 個 id 就有 1 個以 `-` 開頭，命令列工具會把它當成選項而失敗；之前產生、以 `-` 開頭的 id，要放在所有選項之後並在前面加上 `--`。
- 發布流程：推 tag 時先跑完 CI 才發布 GitHub Release；Docker 映像只在推 `v*` tag 時建置，而且 tag 要和 `pyproject.toml` 的版本一致；`astral-sh/setup-uv` 與 `jlumbroso/free-disk-space` 改用 commit SHA 固定版本。
- 發布的 zip 裡 `.sh` 不再標成可執行，和 git 裡一致；文件與腳本的提示一律寫 `bash scripts/…`。

### Fixed

- 命令列工具與 MCP server 不再經過系統或環境變數設定的 proxy，也不跟著轉址走。Windows 設了公司 proxy 時，連 `127.0.0.1` 的請求（含存取權杖與錄音）原本會先送到 proxy，常見結果是只看到「HTTP 502」；遇到轉址時，權杖也不會再被帶到別的主機。
- 工作還在等分辨說話者的模型（第一次下載，或離線時重試）時按取消，原本辨識照樣開始並跑完整段，現在直接結束。
- 自動標點失敗時，命令列工具與 MCP 的完成訊息會附上原因，例如「完成，25 段，自動標點失敗：…」。
- 批次辨識：兩個檔案的結果會寫到同一個位置時，一開始就停下，不再互相覆蓋；某個結果寫不出去（例如檔案正在 Word 裡開著）時，印出原因與工作 id，其他檔案照常寫出。
- 命令列工具讀回應讀到一半斷線（例如服務被關掉或正在更新）時，改成說明連不上服務，不再印出 traceback，批次辨識的其他檔案也照常寫出。
- 命令列工具與 MCP 的 `--url`／`ASR_HOST`、`ASR_PORT` 指到別的網頁服務時，改成說明回應不是 JSON、請確認網址，不再印出 JSON 解析錯誤。
- MCP 送出錄音後，等服務收檔與解碼不再有 60 秒上限，長錄音不會因為逾時被當成失敗，重試時也不會多出重複的工作。
- 更新時換掉的檔案保留原本的權限，自己加上執行權限的 `.sh` 更新後仍然可以直接執行。
- `scripts/install.sh`：`~/.local/bin` 已經在 PATH 裡時，裝完 uv 不再中止。
- `scripts/install.ps1`：Agent Skill 裝不起來時停下並說明原因，不再接著印「安裝完成」。CI 也會檢查 `scripts/update.sh` 的語法。
- 網頁：還沒送出的錄音，不會再被選檔、拖檔、再按一次錄音或「對應原始檔」直接換掉，會先提醒送出或關閉；之後再選同一個檔案也照常有反應。
- 網頁：Chrome、Edge 錄的 WebM 讀不到長度，超過 30 分鐘的錄音原本會在瀏覽器裡整段解碼成波形，可能把分頁撐爆；現在改用錄音秒數判斷。
- 網頁：錄音分頁切到背景時，錄音長度上限照樣生效，不會錄超過上限、送出時整段被拒絕。
- 網頁：燒錄字幕時網路斷一下不再直接顯示失敗，會繼續查進度；切到別的工作再打開燒錄視窗，也不會丟掉進行中的燒錄。
- 網頁：說話者改名與「記住聲音」也排進儲存佇列，改完名字馬上合併、分割或復原不再收到版本衝突；伺服器版本跳號時（例如別人同時在改），清掉復原紀錄，不會用舊的快照蓋掉別人的修改。
- 網頁：在對話框裡拖曳選字、放開時滑鼠在對話框外，不再關掉對話框、丟掉沒存的內容。
- 網頁：「重新調校」按鈕改用共用的兩段確認按鈕，讀螢幕軟體會知道它進入待確認狀態。

## [0.7.2] - 2026-11-13

### Added

- 命令列工具與 Skill 附的 `listenmiao.py` 的 `status` 多印一行服務的版本與發布日期；0.6.0 以前的服務沒有回報版本，會照實說明。

### Changed

- Agent Skill 補上 0.6.0 起的安裝與更新方式：從 Releases 下載 zip 安裝、安裝腳本詢問是否裝上 Skill、在網頁上更新、`scripts/update.ps1`／`update.sh`、0.6.0 以前的版本怎麼更新、退回更新前的版本，以及 0.7.0 以前的 Docker 版改名後要加的設定；API 參考補上 `GET`／`POST /api/update` 與 `/api/config` 的 `version`。
- Agent Skill 不再把安裝資料夾稱為 git checkout，用 zip 安裝的也會選用已安裝的命令列工具；MCP 工具清單補上 `list_models`。
- `evals/` 裡兩個評分檔的檔名換成新名字。

## [0.7.1] - 2026-11-13

### Fixed

- 網頁更新時提示移除舊的 `breeze-asr` Skill，指令改成 `bunx skills remove breeze-asr -g`；少了 `-g` 只會找目前資料夾，刪不到照 README 用 `-g` 裝在全域的那份。`docs/cli.md` 裡 `bunx skills` 的更新與移除指令也一起加上 `-g`。

## [0.7.0] - 2026-11-13

### Changed

- 專案改名為 ListenMiao（聽喵）：GitHub repo 改成 `Scorpio-meow/ListenMiao`，官網改到 <https://scorpio-meow.github.io/ListenMiao/>，舊的 repo 網址會自動轉過去。網頁、文件、命令列、MCP server 的顯示名稱、新安裝時的 Windows 桌面捷徑與 LOGO 字樣都換成新名字；「Breeze ASR」之後只指 MediaTek Research 的模型。
- 識別名稱也改成新名字：
  - Agent Skill 從 `breeze-asr` 改名為 `listenmiao`（`/listenmiao`、`skills/listenmiao/scripts/listenmiao.py`）。安裝腳本裝的會在網頁更新時換成新名字：從 0.6.x 更新到 0.7.0 時先維持舊名 `breeze-asr`（內容換成新版，照樣用 `/breeze-asr`），下一次更新再換成 `listenmiao`；用 `bunx skills` 裝過舊名的，先 `bunx skills remove breeze-asr -g` 再重新安裝。
  - 發布檔改名為 `listenmiao-<版本>.zip` 與 `listenmiao-manifest.json`；每次發布仍另外附上舊名的 `breeze-asr-<版本>.zip`，讓 0.6.x 能直接在網頁上更新。
  - MCP server 名稱改為 `listenmiao`，資源網址改為 `listenmiao://…`。
  - Docker Compose 的專案與服務名稱改為 `listenmiao`，容器固定叫 `listenmiao`，資料放在 `listenmiao_asr-data` volume。已經在用 Docker 版的，先在 `.env` 加上 `COMPOSE_PROJECT_NAME=breeze-asr`，繼續用原本的 `breeze-asr_asr-data`，再用 `docker compose up -d --remove-orphans` 換掉舊容器；沒加的話會因網段和舊的網路重疊而無法啟動，或在舊專案已經關掉時改用一個空的新 volume（舊資料仍在 `breeze-asr_asr-data`，加上這行就會回來）。
  - 發布的映像檔改到 `ghcr.io/scorpio-meow/listenmiao`，舊的 `ghcr.io/scorpio-meow/breeze-asr` 不再更新，`.env` 的 `ASR_IMAGE` 要改成新名稱。
  - 日誌檔改為 `listenmiao.log` 與 `listenmiao-crash.log`，舊日誌留在原處；套件名改為 `listenmiao`。
  - 登入 cookie、瀏覽器記住的選項與模型轉換紀錄沿用舊名，不必重新登入、重設或重新轉換模型；舊的桌面捷徑用的 `scripts/breeze-asr.ico` 也留著，圖示不會消失。

## [0.6.1] - 2026-11-12

### Changed

- `pyproject.toml` 補上專案說明、關鍵字與分類，以及官網、文件、原始碼、Issues、CHANGELOG、Releases 的網址；`Homepage` 維持指向 GitHub repo，更新程式靠它找到下載位置。

## [0.6.0] - 2026-11-12

### Added

- 不用 git 的檢查更新與自動更新：網頁右下角顯示版本號，按下後可以「檢查更新」（這時才連到 GitHub）與「立即更新」。服務關閉後由啟動腳本下載新版 zip、核對 SHA-256、備份並換上新版的檔案、重裝套件，再重新啟動；`.env`、資料目錄與改過的檔案都保留，改過的檔案的新版另存成 `.new`，套件裝不起來時還原。版本發布超過 90 天時，版本號旁顯示發布了幾天。
- `scripts/update.ps1`、`scripts/update.sh`：服務沒開時也能更新；0.6.0 以前的版本下載這支腳本後就能更新，靠檔案指紋認出裝的是哪一版、哪些檔案改過。
- 推 tag 時建立 GitHub Release，附上只含執行所需檔案的 zip、SHA-256、檔案清單與更新程式；手動觸發時替還沒有 Release 的舊 tag 補建。
- 安裝腳本最後問你要不要裝上 Agent Skill（不需要 git，直接按 Enter 就是安裝），放到 `~/.claude/skills` 與 `~/.agents/skills`（Codex、Cline 等工具共用）；更新 Breeze ASR 時，用安裝腳本裝的 Skill 一起換成新版；用 `bunx` 或 `npx` 裝的，照樣用 `bunx skills update`（或 `npx`）更新。
- `GET /api/update`、`POST /api/update`；`GET /api/config` 多了 `version`。
- `python -m app` 多了 `--updatable`，由啟動腳本加上。

## [0.5.0] - 2026-11-12

### Added

- macOS（Apple Silicon、macOS 14 以上）可以用 `scripts/install.sh`、`scripts/start.sh` 安裝與啟動，以 CPU（OpenVINO）推論。Intel Mac 與 macOS 13 以下由安裝腳本直接擋下並說明原因，Intel Mac 改用 Docker。CI 的測試與腳本檢查加上 macOS。

### Changed

- 自動調校：某裝置的 int4 或 int8 失敗時只略過其他壓縮格式，fp16、fp32 照測；浮點格式也失敗才略過整個裝置。
- 內附的 ffmpeg 升到 9.0.2（imageio-ffmpeg 0.8.1）。
- `scripts/install.sh` 建立 `.env` 時提醒先把字幕字型改成這台電腦有的中文字型。

### Fixed

- macOS 沒有 CPU 親和性，自動調校偵測硬體時出錯、本機模型全部不能用；改以邏輯核心數當作可用執行緒數。

## [0.4.0] - 2026-11-08

### Added

- Agent Skill `skills/breeze-asr/`：讓 Claude Code 等 AI 工具操作 Breeze ASR，包括選模型與說話者人數、先問人名與術語再帶熱詞、替說話者改名、整理會議紀錄、燒錄字幕、詞彙表與語者庫，以及服務沒開或出錯時的排除方式。用 `bunx skills add Scorpio-meow/Breeze-ASR --skill breeze-asr -g`（或 `npx`）安裝，Codex、GitHub Copilot、Cursor、Gemini CLI 等支援 Agent Skills 的工具也能用；各工具的資料夾、手動安裝與更新方式見 `docs/cli.md` 的「安裝 Skill」。
- Skill 附的 `scripts/breeze_asr.py`：只用 Python 標準函式庫，指令與參數和 `python -m app.cli` 相同，給只用 Docker 或服務在另一台電腦、沒有專案資料夾的情況。
- 命令列工具新增 `status`（服務、模型狀態與實測速度、上限）、`cancel`、`rename`（替說話者改名）、`render`（燒錄字幕並下載 MP4）、`glossary`（顯示或以 JSON 檔取代詞彙表）與 `voices list`／`remember`／`forget`（語者庫）。中文名字以 UTF-8 送出，Windows PowerShell 不會變成亂碼。

### Changed

- 命令列工具與 MCP `job_status` 的完成訊息加上說話者人數，例如「完成，25 段，說話者 2 位」；分辨說話者失敗時改附原因。
- CI 與提交前檢查的 `ruff` 也檢查 `skills/`。

### Fixed

- Windows 上 `POST /api/jobs` 偶爾回 500，工作其實已經排入佇列並照常跑完：命令列工具、MCP 與 Skill 以為送出失敗，`data/jobs/` 還留下一個空的 `tmp…` 資料夾。監看資料夾也會遇到，而且下一輪會把同一個檔案再送一次。原因是每次送出都在 `data/jobs/` 建一個暫存資料夾，工作排入佇列後才刪；有程式監看專案資料夾（例如編輯器）時，會在資料夾剛建好時短暫打開它，Windows 在這段時間刪不掉資料夾，這個錯誤就蓋過了已經成功的送出。現在上傳與解碼的暫存檔直接放在 `data/jobs/`，不另建資料夾；工作排入佇列後暫存檔就算刪不掉也照樣回 202，只在日誌記一筆警告，下次啟動服務時清掉。

## [0.3.4] - 2026-11-08

### Added

- 新的專案 LOGO：吉祥物黑貓從字幕框後探出頭，蠍尾的紅色螫針像一個逗號。`docs/brand/` 有圖標與橫式字標的亮色、暗色、單色版，README 開頭也換上了。
- 網頁 App 圖示：`apple-touch-icon.png`（加到 iPad、iPhone 主畫面時用）與 `manifest.webmanifest`（附 192、512 與 maskable 圖示），瀏覽器可以把服務安裝成 App。
- 網頁工具列的「Breeze ASR」前面加上 LOGO（`static/mark.svg`）。

### Changed

- `static/icon.svg` 換成新 LOGO，網頁分頁與 MCP server 的圖示一起更新；暗色分頁會自動加上淺色外框。
- `/favicon.ico` 改成直接回傳 16、32、48 px 的 ICO 檔，不再轉址到 `icon.svg`，不支援 SVG 圖示的瀏覽器也看得到。
- Windows 安裝腳本建立的桌面捷徑改用新圖示 `scripts/breeze-asr.ico`，不再顯示 PowerShell 的圖示；已經建好的捷徑重新執行 `scripts\install.ps1` 就會更新。

## [0.3.3] - 2026-11-08

### Changed

- `docs/benchmarks.md` 的 Core i7-9700 換成 0.3.2 的實測：CPU・int8 速度 0.66，記憶體不足時兩種 fp16 仍被實測，整輪調校約 35 分鐘。

### Fixed

- 自動調校低估 fp16 的記憶體：以 FP32 運算的 CPU 跑 fp16，實際約 4.8 GB，卻只估約 3.6 GB；量測時正在換頁的結果還會把權重以外的開銷算成 0，連帶低估之後的內顯・fp16。8 GB、只剩 1.8 GB 可用的電腦因此兩種 fp16 都在換頁中實測，整輪調校從約 7 分鐘拉長到約 35 分鐘。現在浮點權重依權重格式與裝置運算精度中較寬的一方估（CPU 的 fp16 約 6.5 GB），量到的記憶體比權重還小時不拿來預估其他格式。

## [0.3.2] - 2026-11-08

### Added

- `docs/benchmarks.md` 新增 Core i5-12500H 筆電（Iris Xe 內顯、40 GB）的實測：自動調校選內顯・int8，速度 0.34，CPU・int8 是 0.42。
- `PRIVACY.md` 隱私權政策：資料存在哪裡、保留多久、瀏覽器存了什麼、什麼情況會連到外面、怎麼關閉用量回報與刪除資料。`SECURITY.md` 原本的資料一節移到這裡。

### Fixed

- Breeze ASR 26 加熱詞一律回 500：網頁的熱詞計數與送出辨識、命令列工具、MCP 的 `transcribe` 都會遇到，監看資料夾設成 26、詞彙表又有熱詞時，每次檢查都失敗。原因是它的 Hugging Face repo 沒有 `tokenizer.json`；現在改用兩個模型都有的 `vocab.json` 與 `merges.txt` 計算 token 數，結果和原本相同。
- 服務自己產生的 `/api/openapi.json` 版本寫成 `0.1.0`，現在和專案版本相同。
- MCP 的 `job_id` 只接受工作編號用的字元（英文字母、數字、`_`、`-`），傳入像路徑的值時直接說明是哪個參數不合格，不會只回「Error executing tool」。
- 命令列工具與 MCP server 找不到服務網址時，訊息改成說明要設定 `ASR_HOST`、`ASR_PORT`；原本叫 MCP 的使用者改用它沒有的 `--url`。
- API 文件：`POST /api/session` 的 411、413 沒寫；`docs/api.md` 另外漏了燒錄上傳的 411、瀏覽器錯誤回報的 429，以及下載影片的 `Range`（206、416）。

## [0.3.1] - 2026-11-06

### Added

- `docs/benchmarks.md` 補上 Ryzen 9 9950X3D 的 CPU 實測：執行緒數幾乎不影響速度，PyTorch CPU 比 OpenVINO int8 慢 2.3–4.7 倍。
- `docs/benchmarks.md` 補上 Breeze ASR 26 在台語錄音上的量化對照：OpenVINO int8、fp16 和原始 fp32 權重的輸出只差 1.9%、0.9%。
- `docs/benchmarks.md` 補上 RTX 5090 的 CUDA 實測：Breeze ASR 25 速度 0.021，比 RTX 5060 Ti 快約 1.7 倍；卡空著時自動調校選它。

### Fixed

- 分辨說話者沒有偵測到任何人時，結果的 `speakers` 是空陣列、每段的 `speaker` 卻是 `null`，之後的修改一律被拒絕（422）。現在 `speakers` 是 `null`，原因寫在 `speakers_error`；先前存下的這類結果讀回時也一樣轉換。
- 句子分段可能產生開始等於結束的字幕（例如最後一個字的時間超過音訊結尾），之後的修改一律被拒絕。現在只拒絕結束早於開始的字幕，只剩零長度字幕的說話者也會保留。
- 不需要權杖的 `POST /api/session` 會把任何大小的請求整個讀進記憶體；現在超過 4 KB 直接回 413。
- 推論行程當掉後的 5 秒內按「取消」或「重新調校」，會同時跑起兩個推論行程。現在停止與重新啟動一次只做一件。
- 命令列一次轉多個檔案時，只要一個檔案送不出去就整批中止，已送出的檔案也不會寫出結果；現在印出原因，其餘照常辨識。
- 結果的保留期限只從辨識完成起算，隔天還在校對的結果會在 24 小時整被刪掉；現在從最後一次修改起算。
- 燒錄字幕剛開始的瞬間按取消會回 500。
- 在網頁錄完音還沒送出時點工作清單，錄音會直接被丟掉；現在會提示先送出，或按「關閉」放棄；錄音中或錄完還沒送出時關掉、重新整理分頁，瀏覽器會先詢問（iPhone Safari 不支援這個提示）。
- 刪除、合併或復原後，「分割」可能沿用舊的文字游標位置，切在不對的字；現在只有那段文字沒變時才用游標位置。
- 開到一份已過期的工作，會讓網頁忘掉「上次開的工作」，即使那是另一份還在的工作。
- 連按兩下「錄音」會開出第二個錄音器，第一個的麥克風一直關不掉。
- 遇到「別處改過」（409）後再按復原，舊快照會被放進重新載入後的歷史，再按一次就蓋掉別處的修改。
- 在語者庫刪掉某人後，這份字幕的復原與重做一律失敗；按「記住聲音」後再復原，會悄悄拆掉語者庫的對應。現在復原與重做不改語者庫的對應，`PUT …/transcript` 遇到語者庫已經沒有的 `voice_id` 改存成 `null`，不再回 422。
- 單段文字存失敗時，編輯框被改回修改前的字：超過 500 字會直接被換掉，遇到 409 時畫面和伺服器的內容不一致。現在超過上限先提示、不送出，失敗時顯示伺服器目前的文字。
- 燒錄字幕上傳中重開對話框，進度會消失，還能再燒一次；上傳中切換工作，結果會顯示在另一份工作的對話框。
- 快速連點兩份工作時，晚回來的回應會蓋掉後點的那份。
- 服務沒有提供分辨說話者時，開啟有說話者的舊結果，整份字幕畫不出來。
- 點登入對話框外面會把它關掉。
- Windows 啟動腳本在 `ASR_HOST` 是 `::` 這類 IPv6 位址時會組出錯的網址，瀏覽器不會自動開啟；現在和命令列工具用同一套規則。
- `nvidia-smi` 把記憶體回報成 `[N/A]` 時，自動調校整個失敗。現在只讀顯示卡的編號與名稱，硬體紀錄的 `nvidia_gpus` 不再有 `memory_total_gb`、`memory_free_gb`。

## [0.3.0] - 2026-11-06

### Added

- 必填的 `ASR_ACCESS_TOKEN`（存取權杖）。`ASR_HOST` 不是本機位址時必須設成至少 24 個字元，否則拒絕啟動；只監聽本機時可填 `off`。網頁以 `POST /api/session` 登入（cookie 記住 400 天），API 用 `Authorization: Bearer`，命令列工具與 MCP server 讀同名的環境變數；一分鐘內登入錯 10 次，這一分鐘內的登入一律拒絕。
- 必填的 `ASR_ALLOWED_HOSTS`（接受的主機名稱，逗號分隔）。`Host` 標頭不在清單裡的請求一律回 400，擋下 DNS rebinding；清單必須包含 `ASR_HOST` 對應的本機位址，否則拒絕啟動。
- 從手機或平板使用：`docs/deployment.md` 說明 `tailscale serve`（iPhone Safari 要 HTTPS 才能錄音）與區網自簽憑證的限制。
- `docs/benchmarks.md` 補上 RTX 5060 Ti 的 CUDA 實測與各種優化做法的比較。
- 硬體偵測多記錄 `torch_build`（PyTorch 是 CUDA、ROCm 或 CPU 版）與 OpenVINO 裝置的 `architecture`。

### Changed

- **升級注意**：Docker 部署與 `ASR_HOST` 設成 `0.0.0.0` 的電腦，要先在 `.env` 設定 `ASR_ACCESS_TOKEN` 與 `ASR_ALLOWED_HOSTS` 才能啟動。安裝與啟動腳本會補上 `ASR_ACCESS_TOKEN=off` 與 `ASR_ALLOWED_HOSTS=127.0.0.1,localhost`；從區網 IP、`.ts.net` 網址或反向代理連線的，要把網址裡的名稱加進清單。
- 觸控裝置：按鈕與輸入框約 40 像素高，輸入框的字改成 16 像素（iPhone 不再自動放大頁面），右側面板加寬；在波形上輕點跳到該處、左右拖曳移動播放位置，上下滑動只捲動頁面。
- 以 http 從其他裝置按「錄音」時，提示改用 HTTPS 網址開啟；開始錄音時主動恢復音訊處理，避免音量表不動。

### Fixed

- 手機寬度下需要水平捲動（工具列撐寬頁面、播放到結尾時播放頭超出右緣）、字幕面板標題擠成一字一行，以及窄版頁面的工具列被拉開。
- 自動調校會用 OpenVINO 測 NVIDIA 顯示卡（透過驅動附的 OpenCL），int8 比 CPU 慢 2.6 倍、fp16 無法執行。現在廠商代碼不是 Intel 的 GPU 只用 PyTorch 測。
- 自動調校載入 PyTorch 權重前不檢查剩餘顯示記憶體，空間不夠時會用到 CUDA 記憶體不足。現在先比較預估用量與那張卡當下的剩餘量，不夠就改用其他裝置；有模型開啟句子分段時，預估包含逐字時間戳記多用的約 0.25 GB。
- PyTorch 句子分段會留下每一層的 attention，長錄音還會因為 PyTorch 快取的碎片越佔越多。現在只保留 DTW 要用的 23 個 cross-attention head，推論行程也改用 `expandable_segments`，逐字時間不變；Breeze ASR 26 長錄音的顯示記憶體峰值從 7.7 GB 降到 3.7 GB，速度從 0.068 加快到 0.036。
- 在「硬體」改用 PyTorch 的設定時，網頁行程會在 GPU 上留下 CUDA context；剩餘顯示記憶體改在短暫的子行程裡讀。
- 看不到 GPU 時，「硬體」的提示改為檢查 `CUDA_VISIBLE_DEVICES` 與驅動，不再叫人改裝 CUDA 版 PyTorch（ROCm 版同理）。
- 「硬體」裡的 CPU 名稱多了結尾空白。
- Breeze ASR 26 句子分段的段落起點常比實際開口早約 0.5 秒：停頓後與每個 30 秒視窗的第一個字會把停頓算進自己的時間。現在這種字只保留一個字長中位數，台語例句的起點誤差中位數從 0.53 秒降到 0.20 秒。

## [0.2.7] - 2026-11-05

### Changed

- `python-multipart` 由 0.0.32 升級到 0.0.33。上游修正了沒有檔名的上傳寫入磁碟時出錯，以及兩種解碼的邊界狀況；新增的表單欄位上限預設不開，上傳行為不變。

## [0.2.6] - 2026-11-03

### Added

- `docs/openapi.yaml`：以 OpenAPI 3.2 撰寫的完整 API 規格，涵蓋全部 23 個端點的請求欄位、每個狀態碼的回應格式、錯誤訊息範例，以及工作、燒錄之間的連結關係。`tests/test_openapi.py` 會檢查規格列的端點、成功狀態碼、匯出格式與版本號和程式一致。
- MCP server 依照 MCP `2026-07-28` 規格補齊，仍相容以 `initialize` 握手的舊版用戶端，並回報標題、版本、網址與圖示。
- MCP 新增 `cancel_job`、`rename_speaker` 兩個工具。`transcribe` 可以用 `use_glossary` 套用網頁詞彙表的熱詞；`wait` 為 `true` 時會送出進度通知。
- 每個 MCP 工具都有標題、參數說明與 annotations（`readOnlyHint`、`destructiveHint`、`idempotentHint`、`openWorldHint`），用戶端可以據此決定呼叫前要不要先問使用者。除了 `get_transcript`，每個工具也都有 `outputSchema`。
- MCP 資源：詞彙表 `breeze-asr://glossary`，以及每種文字格式的逐字稿 `breeze-asr://jobs/{job_id}/transcript.md` 等。
- MCP 提示：`meeting_minutes` 整理會議紀錄、`proofread_transcript` 校對逐字稿；提示與資源的 `job_id` 可以自動補全。
- `tests/test_mcp_server.py` 測試每個工具、資源、提示與補全，並檢查列舉值與 `docs/openapi.yaml` 一致。

### Changed

- MCP 的 `job_status`、`transcribe` 多回傳檔名、模型、音訊長度、說話者清單與逐字稿的資源 URI。`list_jobs` 改為回傳 `{"jobs": [...]}`，工作編號的欄位名稱和其他工具一樣是 `job_id`。

### Fixed

- `docs/api.md` 熱詞計數範例的 token 數改為實際值 15。
- MCP 工具出錯時（找不到檔案、格式不支援、連不上服務），用戶端只收到「Error executing tool …」，看不到原因，現在會連原因一起回傳。

## [0.2.5] - 2026-11-01

### Fixed

- OpenVINO 與 NNCF 預設會把用量統計（套件版本、作業系統、權重壓縮參數與一組固定的識別碼，不含錄音與字幕）送到 Google Analytics，與 `SECURITY.md` 列出的對外連線不符。推論子行程啟動時改為先寫入 OpenVINO 的設定檔把它關閉，這台電腦上其他 OpenVINO 工具的用量回報也會一起關閉。

## [0.2.4] - 2026-11-01

### Changed

- 分辨說話者第一輪分群的門檻 `cluster_threshold` 由 0.5 改為 0.65：遠距收音的多人會議錯誤率略降，自動判斷的人數也比較穩（實測見 `docs/benchmarks.md`）。自訂過 `models.json` 的話請自行改這一欄。

## [0.2.3] - 2026-11-01

### Added

- 安裝與啟動腳本會把 `.env` 缺少的變數依 `.env.example` 的預設值補上，並列出補了哪些；已設定的值不會被改。從舊版更新時不必再手動對照 `.env.example`（Docker 版見部署文件）。

### Changed

- Windows 的 `scripts\start.ps1`（桌面捷徑）啟動失敗或服務異常結束時，視窗會停住並顯示原因，按 Enter 才關閉，不再一閃就消失。

## [0.2.2] - 2026-11-01

### Added

- 必填的 `ASR_LOG_LEVEL`、`ASR_LOG_FILE_MB`、`ASR_LOG_FILE_COUNT`：日誌等級與換檔大小、保留份數（原本固定 INFO、5 MB、5 份）。升級時請把 `.env.example` 的這三行加進 `.env`。
- 日誌補上：啟動時的版本與生效設定；工作每個階段的開始、處理中每 5 分鐘一行目前的階段與耗時、有回報進度時每跨過 10% 的進度、推論子行程的辨識開始與完成；載入模型、辨識開始與完成、推論子行程意外結束時的記憶體用量；分辨說話者合併前的群數、略過的講話秒數與語者庫比對結果；被拒絕的請求與原因（欄位格式不符時只記欄位名稱）；ffmpeg 解碼時回報的錯誤；燒錄字幕的開始、取消、清除與成功時的警告；服務關閉或終端機視窗被關閉時還沒完成的工作；子行程的錯誤輸出；執行緒與行程未處理的例外，包括推論子行程啟動時的例外；暫存資料夾刪不掉、nvidia-smi 執行失敗。
- `breeze-asr-crash.log`、`inference-crash.log`：原生程式碼當掉時的呼叫堆疊；`inference-native.log`：推論子行程裡原生函式庫印出的訊息。
- `POST /api/client-errors`：網頁把未處理的 JavaScript 錯誤與上傳時的連線中斷回報到日誌；移除控制字元，整個服務每分鐘最多記 30 則。

### Changed

- 日誌每行的時間改成含時區（`2026-10-31 23:36:35.503+08:00`），並加上行程編號（`[推論 24884]`）。
- 啟動時先綁定連接埠再啟動服務；連接埠被占用時直接結束，不再先啟動推論子行程、載入模型。`ASR_HOST` 是主機名稱（例如 `localhost`）時，照樣同時聽 IPv4 與 IPv6。
- 讀不出來的保存結果會改名為 `.bad`，不再每次啟動都重新讀一次。
- `compose.yaml` 設定 `stop_grace_period: 15s`，停止容器時有足夠時間等辨識中的推論子行程結束，不會在關閉途中被強制結束。

### Fixed

- 切換硬體設定時若寫入設定檔失敗，推論子行程會改用原本的設定重新啟動，不再停著等到被當成意外結束。
- 辨識佇列、燒錄佇列與推論事件的處理遇到未預期的錯誤時，不再整個停住、讓之後的工作永遠卡在處理中。
- 遠端服務的回應不是 JSON 時，只讓那個模型標成無法使用，不再讓其他模型永遠停在準備中。
- 燒錄字幕時 ffmpeg 輸出大量錯誤訊息不會再卡住（Linux／Docker）。
- 按 Ctrl+C 關閉時，推論子行程不會先被中斷，不再誤記成「推論行程意外結束」。
- 自動標點的輸出無法解析或段數不符時，只保留沒有標點的文字，不再讓整個工作失敗。
- 監看資料夾寫出結果失敗時，錯誤不會在同一次檢查就被清掉。

## [0.2.1] - 2026-10-31

### Changed

- 自動調校選定裝置後，同一裝置上若有別的格式速度相差 5% 以內、執行時記憶體較少，改用記憶體最少的那一個，選擇理由多一行「改用…」。已經寫好的硬體設定檔不受影響，要套用請重新調校。

## [0.2.0] - 2026-10-31

### Added

- 「工作」清單與 `GET /api/jobs`：列出保留中的工作，點一下開啟；重新整理後自動開啟上次那一份。從清單開啟的舊結果可以按「對應原始檔…」後再播放與對時。
- 字幕編輯：右側「字幕」面板改時間（可設為播放位置）、改說話者或新增說話者、分割（文字游標或播放位置，Ctrl+Enter）、與下一段合併、刪除；「說話者」面板可把一位說話者併入另一位；尋找取代（Ctrl+F）；復原與重做（Ctrl+Z、Ctrl+Y）。後端新增 `PUT /api/jobs/{id}/transcript`，以版本號避免不同分頁互相覆蓋。
- 熱詞：在「詞彙」設定後勾選「熱詞」，OpenVINO 以 `hotwords`、PyTorch 以 `prompt_ids` 帶入每個解碼視窗；送出前檢查 token 上限（223）。實測見效能實測的「熱詞」。
- 詞彙表的取代規則：自動套用到新的辨識結果，也能套用到現有字幕；`GET`／`PUT /api/glossary`。
- 自動標點：sherpa-onnx 的 CT-Transformer 中英標點模型，逐字對齊後只把標點放回原文；`models.json` 新增必填的 `punctuation` 欄位（不提供設為 `null`）。
- 匯出 ASS、Markdown、DOCX；燒錄字幕到原始影片（`POST /api/jobs/{id}/renders`），字型由新的 `ASR_SUBTITLE_FONT`、`ASR_SUBTITLE_FONTS_DIR` 設定，Docker 映像檔內建 Noto Sans CJK。
- 影片在右側預覽並疊上目前的字幕。
- 一次選多個檔案排隊辨識。
- 監看資料夾：新的 `ASR_WATCH_*` 設定（都必須填寫，不監看時 `ASR_WATCH_DIR=off`），Docker 用 `compose.watch.yaml` 掛入主機資料夾。
- 命令列工具 `python -m app.cli` 與 MCP server `python -m app.mcp_server`。
- 日誌寫進 `ASR_DATA_DIR/logs/`（網頁行程 `breeze-asr.log`、推論子行程 `inference.log`，滿 5 MB 換新、保留 5 個）；啟動時記下功能摘要，並記錄字幕編輯與版本衝突、詞彙表、語者庫、監看資料夾與 MCP 的操作，工作完成時加上段數與說話者數。熱詞計數的請求不記入存取日誌。

### Changed

- `POST /api/jobs` 新增必填的 `punctuation` 欄位與選填的 `hotwords` 欄位。
- `.env` 新增必填的 `ASR_SUBTITLE_FONT`、`ASR_SUBTITLE_FONTS_DIR` 與 `ASR_WATCH_*`；舊的 `.env` 要照 `.env.example` 補上，否則服務拒絕啟動。
- `.env.example` 的註解精簡為每區一行，各變數的說明集中在 `docs/configuration.md`。

## [0.1.3] - 2026-10-29

這個 tag 的 `pyproject.toml` 仍標 0.1.0，程式回報的版本是 0.1.0。

### Removed

- Intel NPU 不再納入自動調校：實測時驅動回報 `DEVICE_LOST`、裝置被重置。調校結果把 NPU 列為略過並寫明原因。

## [0.1.2] - 2026-10-29

這個 tag 的 `pyproject.toml` 仍標 0.1.0，程式回報的版本是 0.1.0。

### Changed

- 編譯快取依轉換後的模型分資料夾存放；推論子行程每次啟動都會刪掉對應模型已不存在的快取，快取不再無限增長。

## [0.1.1] - 2026-10-29

這個 tag 的 `pyproject.toml` 仍標 0.1.0，程式回報的版本是 0.1.0。

### Fixed

- 自動調校預估 fp16、fp32 需要的記憶體時，權重大小改用權重格式本身的位元數，不再以裝置的運算精度計算。原本 CPU 上的 fp16 以每個參數 4 bytes 估算，可能誤判放不下而略過不測。

## [0.1.0] - 2026-10-29

第一個版本。

### Added

- 網頁 APP：上傳音訊或影片、拖進視窗或瀏覽器錄音，工作排隊並在狀態列顯示排隊位置、階段與預估時間。
- 字幕編輯軟體式的介面：工具列、波形與時間尺、說話者軌道、字幕列表、右側面板與狀態列；時間軸可點擊或拖曳定位，空白鍵播放／暫停，播放時字幕列表跟著捲動。
- 支援 Breeze ASR 25 與 Breeze ASR 26，模型清單由 `models.json` 指定並固定版本。
- 三種推論方式：本機 OpenVINO、本機 PyTorch、轉呼叫既有的 Breeze ASR 服務。
- 自動調校：第一次啟動時依 OpenVINO 裝置回報的運算精度，實測各裝置與權重格式（int4、int8、fp16、fp32），選出最快且輸出正確的推論設定；只轉換要實測的格式，放不下的格式在轉換前就略過，NPU 排在最後測、失敗只淘汰 NPU。可重新調校、在「硬體」改用其他實測過的設定，或手寫硬體設定檔。
- 排隊中與處理中的工作都能取消；工作進行中不能重複送出同一段音訊。
- 瀏覽器從其他網站送來的寫入請求一律拒絕。
- 日誌記錄下載、轉換、調校、工作與分辨說話者的開始、完成與耗時。
- Breeze ASR 26 的句子分段：用逐字時間戳記把 30 秒長段落切成句子級字幕。
- 分辨說話者（自動或指定人數）與語者庫，可替說話者取名並自動認人。
- 匯出 TXT、SRT、VTT、JSON；結果儲存到資料目錄，重新啟動後仍可下載。
- Windows 原生執行與 Docker 部署（CPU、NVIDIA GPU、限定 CPU 核心、加入既有 Docker 網路）。
- 單元測試（pytest）、ruff 檢查與格式設定、GitHub Actions CI。
- 安裝腳本：Windows（`scripts/install.ps1`，含桌面捷徑）與 Linux（`scripts/install.sh`），自動偵測顯示卡。
- AMD GPU（ROCm 7.2，僅 Linux）支援，與 NVIDIA CUDA 一樣由自動調校實測。
- 句子分段改為 OpenVINO 與 PyTorch（CUDA、ROCm）都支援，使用預設模型清單時 NVIDIA、AMD GPU 也會納入自動調校。
- 發布 CPU、CUDA、ROCm 三種 Docker 映像檔到 GitHub Container Registry。
- 社群文件：行為準則、無障礙聲明、issue 範本（問題回報、功能建議、無障礙問題）與 Pull Request 範本。
- 無障礙：所有文字顏色在實際背景上達到 4.5:1 以上的對比；正在播放的字幕列不只靠顏色標示；時間軸是可用方向鍵操作的滑桿；文字大小跟隨瀏覽器的字型大小設定；按鈕與輸入框的點擊範圍至少 24×24 像素。
- 字幕文字可以直接在列表上修改，全文與下載的檔案跟著更新。
- 超過 30 分鐘或瀏覽器無法解碼的音訊，送出辨識後由伺服器產生波形。
- 在不能錄音的網址按「錄音」，狀態列說明原因與瀏覽器的設定方式。
- 所有回應加上 `Cache-Control: no-cache`，更新版本後瀏覽器不會繼續使用舊的前端程式。

[Unreleased]: https://github.com/Scorpio-meow/ListenMiao/compare/v0.7.28...HEAD
[0.7.28]: https://github.com/Scorpio-meow/ListenMiao/compare/v0.7.27...v0.7.28
[0.7.27]: https://github.com/Scorpio-meow/ListenMiao/compare/v0.7.26...v0.7.27
[0.7.26]: https://github.com/Scorpio-meow/ListenMiao/compare/v0.7.25...v0.7.26
[0.7.25]: https://github.com/Scorpio-meow/ListenMiao/compare/v0.7.24...v0.7.25
[0.7.24]: https://github.com/Scorpio-meow/ListenMiao/compare/v0.7.23...v0.7.24
[0.7.23]: https://github.com/Scorpio-meow/ListenMiao/compare/v0.7.22...v0.7.23
[0.7.22]: https://github.com/Scorpio-meow/ListenMiao/compare/v0.7.21...v0.7.22
[0.7.21]: https://github.com/Scorpio-meow/ListenMiao/compare/v0.7.20...v0.7.21
[0.7.20]: https://github.com/Scorpio-meow/ListenMiao/compare/v0.7.19...v0.7.20
[0.7.19]: https://github.com/Scorpio-meow/ListenMiao/compare/v0.7.18...v0.7.19
[0.7.18]: https://github.com/Scorpio-meow/ListenMiao/compare/v0.7.17...v0.7.18
[0.7.17]: https://github.com/Scorpio-meow/ListenMiao/compare/v0.7.16...v0.7.17
[0.7.16]: https://github.com/Scorpio-meow/ListenMiao/compare/v0.7.15...v0.7.16
[0.7.15]: https://github.com/Scorpio-meow/ListenMiao/compare/v0.7.14...v0.7.15
[0.7.14]: https://github.com/Scorpio-meow/ListenMiao/compare/v0.7.13...v0.7.14
[0.7.13]: https://github.com/Scorpio-meow/ListenMiao/compare/v0.7.12...v0.7.13
[0.7.12]: https://github.com/Scorpio-meow/ListenMiao/compare/v0.7.11...v0.7.12
[0.7.11]: https://github.com/Scorpio-meow/ListenMiao/compare/v0.7.10...v0.7.11
[0.7.10]: https://github.com/Scorpio-meow/ListenMiao/compare/v0.7.9...v0.7.10
[0.7.9]: https://github.com/Scorpio-meow/ListenMiao/compare/v0.7.8...v0.7.9
[0.7.8]: https://github.com/Scorpio-meow/ListenMiao/compare/v0.7.7...v0.7.8
[0.7.7]: https://github.com/Scorpio-meow/ListenMiao/compare/v0.7.6...v0.7.7
[0.7.6]: https://github.com/Scorpio-meow/ListenMiao/compare/v0.7.5...v0.7.6
[0.7.5]: https://github.com/Scorpio-meow/ListenMiao/compare/v0.7.4...v0.7.5
[0.7.4]: https://github.com/Scorpio-meow/ListenMiao/compare/v0.7.3...v0.7.4
[0.7.3]: https://github.com/Scorpio-meow/ListenMiao/compare/v0.7.2...v0.7.3
[0.7.2]: https://github.com/Scorpio-meow/ListenMiao/compare/v0.7.1...v0.7.2
[0.7.1]: https://github.com/Scorpio-meow/ListenMiao/compare/v0.7.0...v0.7.1
[0.7.0]: https://github.com/Scorpio-meow/ListenMiao/compare/v0.6.1...v0.7.0
[0.6.1]: https://github.com/Scorpio-meow/ListenMiao/compare/v0.6.0...v0.6.1
[0.6.0]: https://github.com/Scorpio-meow/ListenMiao/compare/v0.5.0...v0.6.0
[0.5.0]: https://github.com/Scorpio-meow/ListenMiao/compare/v0.4.0...v0.5.0
[0.4.0]: https://github.com/Scorpio-meow/ListenMiao/compare/v0.3.4...v0.4.0
[0.3.4]: https://github.com/Scorpio-meow/ListenMiao/compare/v0.3.3...v0.3.4
[0.3.3]: https://github.com/Scorpio-meow/ListenMiao/compare/v0.3.2...v0.3.3
[0.3.2]: https://github.com/Scorpio-meow/ListenMiao/compare/v0.3.1...v0.3.2
[0.3.1]: https://github.com/Scorpio-meow/ListenMiao/compare/v0.3.0...v0.3.1
[0.3.0]: https://github.com/Scorpio-meow/ListenMiao/compare/v0.2.7...v0.3.0
[0.2.7]: https://github.com/Scorpio-meow/ListenMiao/compare/v0.2.6...v0.2.7
[0.2.6]: https://github.com/Scorpio-meow/ListenMiao/compare/v0.2.5...v0.2.6
[0.2.5]: https://github.com/Scorpio-meow/ListenMiao/compare/v0.2.4...v0.2.5
[0.2.4]: https://github.com/Scorpio-meow/ListenMiao/compare/v0.2.3...v0.2.4
[0.2.3]: https://github.com/Scorpio-meow/ListenMiao/compare/v0.2.2...v0.2.3
[0.2.2]: https://github.com/Scorpio-meow/ListenMiao/compare/v0.2.1...v0.2.2
[0.2.1]: https://github.com/Scorpio-meow/ListenMiao/compare/v0.2.0...v0.2.1
[0.2.0]: https://github.com/Scorpio-meow/ListenMiao/compare/v0.1.3...v0.2.0
[0.1.3]: https://github.com/Scorpio-meow/ListenMiao/compare/v0.1.2...v0.1.3
[0.1.2]: https://github.com/Scorpio-meow/ListenMiao/compare/v0.1.1...v0.1.2
[0.1.1]: https://github.com/Scorpio-meow/ListenMiao/compare/v0.1.0...v0.1.1
[0.1.0]: https://github.com/Scorpio-meow/ListenMiao/releases/tag/v0.1.0
