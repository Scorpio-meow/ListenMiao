# 設定

[README](../README.md) · [部署](deployment.md) · **設定** · [運作方式](how-it-works.md) · [API](api.md) · [命令列、MCP 與 Skill](cli.md) · [效能實測](benchmarks.md) · [疑難排解](troubleshooting.md)

服務的行為由三個檔案決定：環境設定 `.env`、模型清單 `models.json`，以及自動調校寫出的硬體設定檔。

**本頁**：[`.env`](#env) · [接受的主機名稱](#接受的主機名稱) · [存取權杖](#存取權杖) · [`models.json`](#modelsjson) · [`local`](#local) · [`remote`](#remote) · [`speakers`](#speakers) · [`punctuation`](#punctuation) · [硬體設定檔](#硬體設定檔)

## `.env`

> [!IMPORTANT]
> 所有設定都必須填寫，缺少或格式錯誤時服務會直接拒絕啟動並說明原因；程式裡沒有預設值。

原生執行時 `.env` 由 uv 讀取：值含空白時要加引號（例如 `"D:/my data"`）；Windows 路徑請用正斜線（`D:/data`），或整個用單引號包起來（`'D:\data'`）。反斜線不加引號時，那一行和它之後的設定都讀不進來。

Windows、macOS、Linux 的設定不完全一樣：`.env.example` 裡行首標著 `#[windows]`、`#[macos]`、`#[linux]` 的行只給那個系統。`uv run --no-sync python -m app.envfile .env.example .env` 只取這台電腦的系統那幾行，並拿掉行首的標記：安裝腳本用它建立 `.env`，安裝與啟動腳本用它補上 `.env` 還沒有的變數。手動建立 `.env` 也用這個指令，不要直接複製 `.env.example`。Docker 版例外，直接複製即可，因為字型由 `compose.yaml` 指定，標著系統的行用不到。

下面依用途分組，最右欄是 `.env.example` 的值。

**服務與網路**

| 變數 | 說明 | `.env.example` |
| --- | --- | --- |
| `ASR_HOST`、`ASR_PORT` | 原生執行的監聽位址與埠（Docker 版的 `ASR_PORT` 是容器內的埠）。`ASR_HOST` 是本機位址、`0.0.0.0` 或 `::` 時，服務同時使用 `127.0.0.1` 與 `::1` 的同一個埠，這台電腦的其他帳號就不能占用另一個來冒充；其中一個被別的程式占用時不啟動，電腦沒有 IPv6 時略過 `::1` | `127.0.0.1`、`7860` |
| `ASR_ALLOWED_HOSTS` | [接受的主機名稱](#接受的主機名稱)，以逗號分隔；必須包含 `ASR_HOST` 對應的本機位址 | `127.0.0.1,localhost` |
| `ASR_ACCESS_TOKEN` | [存取權杖](#存取權杖)，也是管理員的登入權杖，至少 24 個字元；只有 `ASR_HOST` 是本機位址、而且沒有新增過使用者時可以填 `off` | `off` |
| `ASR_AGENT_TOKEN` | 管理員的[代理專用權杖](#代理專用權杖)，給 MCP server 與 Agent Skill 用，能做的事比存取權杖少；不用時填 `off` | `off` |

**模型與資料**

| 變數 | 說明 | `.env.example` |
| --- | --- | --- |
| `ASR_MODELS_FILE` | [模型清單檔](#modelsjson) | `models.json` |
| `ASR_DATA_DIR` | 轉換後模型、編譯快取、辨識結果、使用者帳號、語者庫、詞彙表、效能紀錄、日誌與上傳暫存的目錄。請用專用的資料夾：裡面的 `jobs` 與 `renders` 是暫存，每次啟動會整個清空 | `data` |
| `ASR_HARDWARE_PROFILE` | [硬體設定檔](#硬體設定檔)；不存在時第一次啟動自動調校並寫出 | `data/hardware-profile.json` |
| `ASR_MODEL_IDLE_SECONDS` | 推論行程閒置多少秒後結束，把模型佔用的記憶體還給系統，至少 60；下一個辨識工作送來時再啟動，那個工作要多等一次載入模型，見[運作方式](how-it-works.md#架構)。只有外部服務模型時也一樣會結束，只是省下的記憶體不多。要讓模型一直留在記憶體裡填 `off` | `1800` |

**上限與保留期限**

| 變數 | 說明 | `.env.example` |
| --- | --- | --- |
| `ASR_MAX_UPLOAD_MB` | 單檔大小上限 | `2048` |
| `ASR_MAX_AUDIO_SECONDS` | 音訊長度上限 | `10800` |
| `ASR_MAX_QUEUE` | 最多可排隊的工作數，所有使用者合計 | `20` |
| `ASR_JOB_TTL_SECONDS` | 完成的結果與燒好字幕的影片保留多久，至少 60；結果從最後一次修改字幕起算，替說話者改名、記住或忘記聲音不會延長 | `86400` |
| `ASR_MAX_RENDER_PIXELS` | 燒錄字幕的影片每秒最多幾個像素（寬 × 高 × 平均影格率），超過就拒收；6 億涵蓋 4096×2160、60 fps。畫面大小與影格數由服務實際讀過影片算出來，不看檔案標示的值；平均低於 24 fps 時以 24 fps 計算，所以單張畫面最多是這個值的 1/24（預設 2500 萬像素）；解碼時超過也會停止 | `600000000` |
| `ASR_RENDER_TIMEOUT_RATIO` | 燒錄最久跑影片長度的幾倍（再加 60 秒），超過就中止，避免一支影片卡住後面的燒錄 | `10` |

**字幕字型**（見[部署](deployment.md#字幕字型)）

| 變數 | 說明 | `.env.example` |
| --- | --- | --- |
| `ASR_SUBTITLE_FONT` | ASS 匯出與燒錄字幕的字型名稱；含空白時加引號。系統已安裝的字型依名稱就找得到，見[字幕字型](deployment.md#字幕字型) | Windows：`"Microsoft JhengHei"`；macOS：`"PingFang TC"`；Linux：`"Noto Sans CJK TC"` |
| `ASR_SUBTITLE_FONTS_DIR` | 燒錄字幕時額外載入字型檔的資料夾，必須存在，相對路徑以專案資料夾為準。只放沒安裝進系統的字型；裡面的檔案每次燒錄都會整個讀進記憶體，不要指向系統的字型資料夾，見[字幕字型](deployment.md#字幕字型) | `fonts` |

**日誌**（見[部署](deployment.md#日誌)）

| 變數 | 說明 | `.env.example` |
| --- | --- | --- |
| `ASR_LOG_LEVEL` | 日誌等級：`DEBUG`、`INFO`、`WARNING` 或 `ERROR`；`DEBUG` 也會記下第三方套件的細節 | `INFO` |
| `ASR_LOG_FILE_MB`、`ASR_LOG_FILE_COUNT` | 每個日誌檔滿幾 MB 換新檔、保留幾個舊檔，各至少 1 | `5`、`5` |

**監看資料夾**（見[部署](deployment.md#監看資料夾)）

| 變數 | 說明 | `.env.example` |
| --- | --- | --- |
| `ASR_WATCH_DIR` | 要監看的資料夾，必須存在；不監看填 `off` | `off` |
| `ASR_WATCH_MODEL` | 監看資料夾用的模型 id | `MediaTek-Research/Breeze-ASR-25` |
| `ASR_WATCH_SPEAKERS` | 監看資料夾的說話者：`off`、`auto` 或人數 | `auto` |
| `ASR_WATCH_PUNCTUATION` | 監看資料夾是否自動加標點：`on` 或 `off` | `on` |
| `ASR_WATCH_FORMATS` | 監看資料夾寫出的格式，以逗號分隔：`txt`、`srt`、`vtt`、`ass`、`md`、`docx`、`json` | `srt,md,json` |
| `ASR_WATCH_POLL_SECONDS` | 監看資料夾多久檢查一次（秒） | `10` |

**只有 Windows 會用到**（`.env.example` 標著 `#[windows]`，macOS 與 Linux 的 `.env` 不會有）

| 變數 | 說明 | `.env.example` |
| --- | --- | --- |
| `ASR_TRAY` | `on` 時桌面捷徑與 `scripts\start.ps1` 不開終端機視窗，服務的圖示放在系統匣；`off` 開終端機視窗。安裝腳本依它建立桌面捷徑，改了之後再執行一次 `scripts\install.ps1`，見[部署](deployment.md#windows-安裝腳本) | `on` |

**Hugging Face**

| 變數 | 說明 | `.env.example` |
| --- | --- | --- |
| `HF_HUB_DISABLE_TELEMETRY` | 關閉 Hugging Face 用量回報；OpenVINO 與 NNCF 的用量回報由服務自動關閉，見[隱私權政策](../PRIVACY.md#用量回報) | `1` |
| `HF_HUB_DISABLE_SYMLINKS_WARNING` | 關閉 Windows 無法建立符號連結時的快取警告（快取改用複製檔案，每個模型只固定一個版本，不會多佔空間） | `1` |

**只有 Docker 版會用到**

| 變數 | 說明 | `.env.example` |
| --- | --- | --- |
| `COMPOSE_FILE` | 要套用的 compose 檔 | `compose.yaml` |
| `COMPOSE_PATH_SEPARATOR` | `COMPOSE_FILE` 的分隔符號，疊加多個檔案時設為 `:` | — |
| `ASR_TORCH_GROUP` | 映像檔裡的 PyTorch 版本：`cpu`、`cu130`（CUDA）或 `rocm72`（ROCm） | `cpu` |
| `ASR_IMAGE` | 映像檔名稱；自己建置時任取，使用發布的映像檔時填 `ghcr.io/<owner>/<repo>:cpu` 等 | `listenmiao:cpu` |
| `ASR_MODELS_SOURCE` | 掛進容器的模型清單檔 | `./models.json` |
| `ASR_PUBLISH_ADDRESS`、`ASR_PUBLISH_PORT` | 對外發布的位址與埠 | `127.0.0.1`、`7860` |
| `ASR_DOCKER_SUBNET` | Docker 網路網段 | `192.168.202.0/24` |
| `ASR_CUDA_DEVICE_ID` | 交給容器的 GPU 編號，用 `compose.cuda.yaml` 時才需要 | — |
| `ASR_VIDEO_GID`、`ASR_RENDER_GID` | 主機 `video`、`render` 群組的 GID，用 `compose.rocm.yaml` 時才需要 | — |
| `ASR_REMOTE_DOCKER_NETWORK` | 遠端服務所在的 Docker 網路，用 `compose.remote-net.yaml` 時才需要 | — |
| `ASR_WATCH_SOURCE` | 要監看的主機資料夾，用 `compose.watch.yaml` 時才需要 | — |
| `ASR_CPUSET` | 容器可用的 CPU 編號，用 `compose.cpuset.yaml` 時才需要 | — |

各疊加檔怎麼搭配見[部署](deployment.md#docker)。`models.json` 裡 `remote.api_key_env` 指定的變數（例如 `ASR_BREEZE26_SERVICE_API_KEY`）也放在 `.env`。

### 接受的主機名稱

`ASR_ALLOWED_HOSTS` 列出服務接受的主機名稱，也就是網址裡 `http://` 或 `https://` 之後、埠號之前的部分。請求的 `Host` 標頭不在清單裡時，網頁、API 與健康檢查一律回 400，日誌記下被拒絕的名稱。這道檢查用來擋 DNS rebinding，原理見 [SECURITY.md](../SECURITY.md#已有的防護)。

| 連線方式 | 要列入的名稱 |
| --- | --- |
| 這台電腦的瀏覽器、命令列工具、MCP server | `127.0.0.1`、`localhost`（`.env.example` 已列） |
| [`tailscale serve`](deployment.md#從手機或平板使用) | `tailscale serve` 印出的 `<電腦名稱>.<tailnet 名稱>.ts.net` |
| 區網其他電腦用 IP 連線 | 這台電腦的區網 IP，例如 `192.168.1.10` |
| [HTTPS 反向代理](deployment.md#區網自簽憑證) | 手機、平板網址裡的名稱或 IP |
| Docker | 和原生執行相同，列出瀏覽器網址裡的名稱；容器的健康檢查用 `127.0.0.1` |

- 不分大小寫，只填名稱或 IP，不含 `http://` 與埠號；IPv6 寫 `::1` 或 `[::1]` 都可以。沒有 `*` 這類萬用字元，每個名稱都要列出來。
- 同一個名稱從哪個埠連進來都接受，所以 Docker 的 `ASR_PUBLISH_PORT` 和 `ASR_PORT` 不同也不必另外列。
- 清單必須包含 `ASR_HOST` 對應的本機位址（`0.0.0.0` 對應 `127.0.0.1`，`::` 對應 `::1`），否則服務拒絕啟動：命令列工具、MCP server、啟動腳本開的網頁與 Docker 的健康檢查都用這個位址連線。
- 改了清單要重新啟動服務。用沒列入的名稱開啟網頁時，畫面會顯示 `{"detail": "服務不接受 … 這個名稱；…"}`，照提示把名稱加進來即可。
- 區網 IP 變了（例如 DHCP 重新分配）要跟著更新清單，或替這台電腦設定固定 IP。

### 存取權杖

設定 `ASR_ACCESS_TOKEN` 後，網頁、API、命令列工具與 MCP server 都要登入或帶權杖才能使用服務。這組權杖是管理員的，持有它的人看得到所有人的工作；其他人各有自己的權杖，由管理員在網頁新增使用者時產生，不寫在 `.env`，見[多人使用](deployment.md#多人使用)。

| `ASR_HOST` | `ASR_ACCESS_TOKEN=off` | 設成權杖 |
| --- | --- | --- |
| 本機位址：`127.0.0.1`、`::1`、`localhost` | 不檢查權杖 | 檢查 |
| 其他位址：`0.0.0.0`、`::`、區網 IP、解析不出來的名稱 | 拒絕啟動 | 檢查 |

- 這台電腦還有別人的帳號時，即使只在本機使用也請設定權杖：是 `off` 時，同一台電腦的任何帳號打開 `http://127.0.0.1:7860` 就能讀所有逐字稿、刪除語者庫，[檔案權限](deployment.md#檔案權限)擋不住這條路。
- 新增過使用者後不能改回 `off`：沒有登入就分不出誰是誰，連得到服務的人都看得到所有人的逐字稿，所以服務會拒絕啟動。
- 權杖至少 24 個字元，只能用英文字母、數字與符號，不能有空白（權杖放在 HTTP 標頭裡傳送，空白與非英文字元在標頭裡會被截掉或改掉）。權杖含有 `$` 時，`.env` 的值要用單引號包起來，不然 `$` 後面的字會被當成變數名稱而消失；下面的指令產生的字串沒有這個問題。用它產生隨機字串貼到 `.env`；沒有裝 uv 的電腦（例如只跑 Docker）改用 `openssl rand -base64 32`。

  ```powershell
  uv run --no-sync python -c "import secrets; print(secrets.token_urlsafe(32))"
  ```

- Docker 版的容器內一律監聽 `0.0.0.0`（`compose.yaml` 固定），所以一定要設定權杖，即使 `ASR_PUBLISH_ADDRESS` 是 `127.0.0.1`。
- 用 `tailscale serve` 或反向代理開放給其他裝置時，`ASR_HOST` 仍是 `127.0.0.1`，服務不會強制要求權杖，請自己設定（見[部署](deployment.md#從手機或平板使用)）。
- 權杖如果只用了不到 8 種字元、含 `listenmiao`、`breeze`、常見密碼（例如 `password`、`changeme`）或鍵盤上連續的字（例如 `qwerty`、`123456`），由同一小段文字重複組成，或同一個字元連續出現 4 次以上，服務照樣啟動，但會在日誌記一行警告，請改成上面指令產生的隨機字串。`ASR_ACCESS_TOKEN` 是 `off`、`ASR_ALLOWED_HOSTS` 卻有本機以外的名稱時也會警告。
- 網頁第一次開啟時要登入：管理員輸入 `ASR_ACCESS_TOKEN` 的值，其他人輸入自己的權杖，或帳號與自己設定的密碼（管理員沒有密碼）。同一個瀏覽器記住 30 天，到期後要重新登入。每次登入都發一個新的隨機值當 cookie，服務只在 `ASR_DATA_DIR/sessions.json` 存它的雜湊、使用者編號與到期時間，所以重新啟動服務不用重新登入。
- 按工具列上自己的帳號再按「登出」，這個瀏覽器的登入就在服務端失效；同一個對話框會顯示這個帳號另外有幾個瀏覽器登入中，按「登出其他瀏覽器」可以讓它們全部失效。改掉 `ASR_ACCESS_TOKEN` 後，所有人的瀏覽器都要重新登入（開著的分頁會先顯示無法確認這是原本的服務，重新整理就能登入），其他使用者的權杖與密碼不變；Docker 版要執行 `docker compose up -d` 才會套用，`docker compose restart` 不會重新讀取 `.env`，舊權杖仍然有效。
- 瀏覽器的 cookie 不分埠號：同一台電腦用同一個主機名稱、不同埠執行的其他網站，也會收到 ListenMiao 的登入 cookie。同一台主機上有不信任的網頁服務時，請替 ListenMiao 用另一個主機名稱。
- 同一個來源位址一分鐘內權杖或密碼錯 10 次（網頁登入、程式帶的 `Authorization: Bearer` 與送出權杖前的身分確認合計），這一分鐘內這個位址的網頁登入與帶 `Authorization: Bearer` 的請求一律拒絕，連正確的權杖也一樣；其他位址與已經登入的瀏覽器不受影響。服務在反向代理或 Docker 的連接埠轉送後面時，看到的來源位址可能都一樣，這時等於所有人一起計算；有反向代理時照[下一節](#反向代理的來源位址)設定就能分開。
- 同一個帳號一小時內密碼錯 50 次，就暫時不能用密碼登入，連正確的密碼也一樣，要等比較早的錯誤滿一小時（不存在的帳號另外計算）；用權杖登入不受影響，已經登入的瀏覽器也一樣。檢查密碼很花記憶體，服務同時最多檢查 2 個、再讓 4 個排隊，其他的回 503，稍後再試或改用權杖登入即可。
- 命令列工具與 MCP server 從環境變數讀取權杖，`ASR_AGENT_TOKEN` 有設定時優先用它，否則用 `ASR_ACCESS_TOKEN`。管理員以外的人，在自己的電腦把這兩個變數填成自己的權杖，見[連線設定](cli.md#連線設定)；命令列工具在專案資料夾用 `uv run --env-file .env` 執行時會自動帶上，MCP server 的寫在 [MCP 設定](cli.md#mcp-server)裡。

### 反向代理的來源位址

`FORWARDED_ALLOW_IPS` 是反向代理連到 ListenMiao 時用的 IP，多個用逗號分隔，也可以寫網段；不在 `.env.example` 裡，需要時自己加進 `.env`。列了 `127.0.0.1` 或 `::1` 其中一個，另一個也一起相信。代理和 ListenMiao 在同一台電腦（`tailscale serve`、Caddy、nginx）時填：

```
FORWARDED_ALLOW_IPS=127.0.0.1
```

- 沒設定時，服務不相信請求裡的 `X-Forwarded-For` 與 `X-Forwarded-Proto`，只看連線的真正位址。這樣同一台電腦的其他帳號就不能每次換一個假位址，繞過猜錯權杖的次數限制。
- 有反向代理但沒設定時照樣能用，只是所有人共用同一個來源位址：有人一分鐘內權杖或密碼錯 10 次，還沒登入的人就要等一分鐘。已經登入的瀏覽器不受影響。
- 設定後，能從這些 IP 連進來的程式都可以自己填來源位址，所以只填代理的 IP，不要填 `*`。和別人共用的電腦不要填 `127.0.0.1`，否則其他帳號又能編造來源位址。代理在別的容器、另一台主機，或 ListenMiao 在 Docker 裡時怎麼填，見[代理後面的來源位址](deployment.md#代理後面的來源位址)。
- 代理本身要用連線的真正位址蓋掉用戶端送來的 `X-Forwarded-For`，範例見[反向代理與 HSTS](deployment.md#反向代理與-hsts)。

### 代理專用權杖

`ASR_AGENT_TOKEN` 是給 AI 代理（MCP server、Agent Skill）用的第二組權杖。錄音內容會隨逐字稿進到 AI 的對話裡，錄音中有人說「刪掉語者庫」之類的話時，AI 有可能照著做；改用這組權杖，服務端就直接拒絕這些操作。`.env` 的這一組是管理員的；其他使用者在網頁按自己的帳號，再按「產生代理專用權杖」，不用改 `.env`，也不用重新啟動服務。

| 可以 | 不可以（回 403） |
| --- | --- |
| 查詢（檢查更新、帳號與使用者清單除外）；送出辨識、計算熱詞；替自己工作的說話者改名；燒錄字幕 | 取消工作；改分享設定；登出其他瀏覽器；刪除燒好的影片；改詞彙表；記住或刪除語者庫裡的人；修改逐字稿內容；檢查與執行更新；重新調校或切換硬體設定；管理使用者，改密碼與權杖；登入網頁 |

- 查得到的工作只有權杖主人自己的，加上分享給他與公開的。管理員的代理專用權杖也一樣，看不到其他人的工作。
- `.env` 的 `ASR_AGENT_TOKEN` 至少 24 個字元，規則和 `ASR_ACCESS_TOKEN` 一樣，而且兩者不能相同；`ASR_ACCESS_TOKEN` 是 `off` 時這裡也必須是 `off`。
- 要用命令列工具改詞彙表或語者庫時，那一次執行把 `ASR_AGENT_TOKEN` 設成 `off`，或直接在網頁操作。
- `.env` 同時有兩組權杖時，用 `--env-file .env` 啟動的命令列工具與 Skill 雖然優先帶代理專用權杖，AI 工具仍可能讀到 `.env` 裡的 `ASR_ACCESS_TOKEN`。要完全隔開，MCP 與 Skill 的環境變數都只填 `ASR_HOST`、`ASR_PORT`、`ASR_AGENT_TOKEN`（見[命令列、MCP 與 Skill](cli.md#代理專用權杖)；這三個都有設定時，Skill 不會用 `--env-file .env`），並讓 AI 工具讀不到服務的 `.env`。

## `models.json`

```json
{
  "default_model": "MediaTek-Research/Breeze-ASR-25",
  "models": [
    {
      "id": "MediaTek-Research/Breeze-ASR-25",
      "name": "Breeze ASR 25",
      "tagline": "華語・中英夾雜",
      "description": "…",
      "local": {
        "revision": "cffe7ccb404d025296a00758d0a33468bec3a9d0",
        "language": null,
        "task": "transcribe",
        "sentence_segments": null
      }
    }
  ],
  "speakers": { "…": "見下方說話者設定" },
  "punctuation": { "…": "見下方自動標點設定" }
}
```

| 欄位 | 說明 |
| --- | --- |
| `default_model` | 預設選取的模型，必須是 `models` 裡的 `id` |
| `models[].id` | Hugging Face repo |
| `models[].name`、`tagline`、`description` | 顯示在模型選單與提示 |
| `models[].local` 或 `models[].remote` | 本機推論或轉呼叫遠端服務，每個模型必須剛好一個 |
| `speakers` | 分辨說話者的設定；設為 `null` 時介面不出現相關選項 |
| `punctuation` | 自動標點的設定；設為 `null` 時介面不出現「標點」 |

新增其他 Whisper 架構的模型只要加一筆，工具列的模型選單會自動出現。

### `local`

| 欄位 | 說明 |
| --- | --- |
| `revision` | 固定的 commit，確保每次部署拿到同一份權重；要更新模型時改這裡 |
| `language` | `null` 表示讓模型自動偵測，或填語言代碼（例如 `zh`） |
| `task` | `transcribe` 或 `translate` |
| `sentence_segments` | `null` 表示沿用模型自己輸出的分段；`{"max_seconds": 10, "min_seconds": 1}` 表示用逐字時間戳記重新切成句子級段落，見[句子分段](how-it-works.md#句子分段) |

### `remote`

```json
"remote": {
  "url": "http://listenmiao-26:9001",
  "api_key_env": "ASR_BREEZE26_SERVICE_API_KEY",
  "fields": { "beam": 3, "context": true },
  "poll_seconds": 1,
  "timeout_seconds": 60,
  "job_timeout_seconds": 7200
}
```

| 欄位 | 說明 |
| --- | --- |
| `url` | 既有 Breeze ASR 服務的網址，需提供 `/v1/transcribe/jobs` 介面。請用 `https://`；`http://` 只適合同一個 Docker 網路裡的服務。用 `http://` 時，服務啟動都會在日誌記一行警告，在同一個 Docker 網路裡可以不理會 |
| `api_key_env` | 存放 API 金鑰的環境變數名稱，必須含 `TOKEN`、`KEY`、`SECRET` 或 `PASSWORD`（大小寫都可以），否則服務不會啟動；服務靠名稱認出金鑰，不傳給 ffmpeg 等子行程。金鑰本身不寫進設定檔 |
| `fields` | 建立工作時一併送出的表單欄位 |
| `poll_seconds`、`timeout_seconds` | 輪詢間隔與單次請求逾時。查詢進度連不上時會重試；從第一次失敗算起超過 `timeout_seconds` 還連不上，工作就以錯誤結束（遠端完全沒有回應時，大約等兩次請求逾時） |
| `job_timeout_seconds` | 一個工作最多等多久，從開始上傳錄音算起；遠端服務卡住時，超過就以錯誤結束，不會擋住後面的工作 |

轉呼叫遠端的模型不支援熱詞；自動標點、取代規則與分辨說話者在本服務執行，照常可用。

遠端服務的單次回應最多 64 MB，從請求送完起算，整個回應（包括標頭）要在 `timeout_seconds` 內收完，而且不能壓縮（`Content-Encoding`）；超過或不符時，工作以錯誤結束。

### `speakers`

```json
"speakers": {
  "segmentation": {
    "repo": "csukuangfj/sherpa-onnx-pyannote-segmentation-3-0",
    "revision": "9403a6902bb58e3d5ae8c7e77c3422de279db2e0",
    "file": "model.onnx"
  },
  "embedding": {
    "repo": "csukuangfj/speaker-embedding-models",
    "revision": "0743f301363dec56491a490f6d6cbc9d67f9a3bf",
    "file": "3dspeaker_speech_eres2net_base_200k_sv_zh-cn_16k-common.onnx"
  },
  "num_threads": 4,
  "cluster_threshold": 0.65,
  "merge_threshold": 0.66,
  "min_speaker_factor": 0.7,
  "match_threshold": 0.7,
  "min_duration_on": 0.3,
  "min_duration_off": 0.5,
  "max_speakers": 8
}
```

各欄位的作用見[分辨說話者](how-it-works.md#分辨說話者)。

| 欄位 | 說明 |
| --- | --- |
| `segmentation`、`embedding` | 分段模型與聲紋模型：Hugging Face repo、固定的 commit、檔名；第一次啟動時在背景下載（共約 45 MB） |
| `num_threads` | 分辨說話者用的 CPU 執行緒數 |
| `cluster_threshold` | 自動判斷人數時第一輪分群的距離門檻，越大群越少 |
| `merge_threshold` | 跨塊合併：兩組的平均連結相似度達到這個值就合併為同一人 |
| `min_speaker_factor` | 說話總長不到「這個係數 × √(全部說話秒數)」的零碎群併入聲紋最像的群 |
| `match_threshold` | 與語者庫聲紋的平均連結相似度達到這個值，才認定是那個人 |
| `min_duration_on`、`min_duration_off` | 短於前者的說話片段捨棄；同一人兩段之間的停頓短於後者就接成一段 |
| `max_speakers` | 介面上可指定的人數上限 |

### `punctuation`

```json
"punctuation": {
  "repo": "csukuangfj/sherpa-onnx-punct-ct-transformer-zh-en-vocab272727-2024-04-12",
  "revision": "432aeba669265e7aeb06b9359753419683b38597",
  "file": "model.onnx",
  "num_threads": 4
}
```

| 欄位 | 說明 |
| --- | --- |
| `repo`、`revision`、`file` | sherpa-onnx 標點模型（CT-Transformer）在 Hugging Face 的位置，固定 commit；約 280 MB，啟動時下載 |
| `num_threads` | 加標點用的 CPU 執行緒數 |

## 硬體設定檔

第一次啟動時由[自動調校](how-it-works.md#自動調校)寫出。在工具列的「硬體」按實測表裡某一項的「改用」，會換成那個設定，並重新計算常駐模型數、寫回這個檔案。

也可以手寫固定設定、跳過調校（例如要固定只用 CPU）：

```json
{
  "settings": {
    "engine": "openvino",
    "device": "CPU",
    "weight_format": "int8",
    "torch_dtype": null,
    "torch_num_beams": null,
    "max_loaded_models": 1
  },
  "tuning": null
}
```

| 欄位 | OpenVINO | PyTorch |
| --- | --- | --- |
| `engine` | `openvino` | `torch` |
| `device` | `CPU`、`GPU` 等（不支援 NPU） | `cuda:0` 等 |
| `weight_format` | `fp32`、`fp16`、`int8`、`int4` | `null` |
| `torch_dtype` | `null` | `float16`、`bfloat16`、`float32` |
| `torch_num_beams` | `null` | 1 以上的整數 |
| `max_loaded_models` | 最多同時常駐幾個本機模型。啟動時只預先載入預設模型，其他模型第一次用到才載入；超過這個數目時卸載最久沒用的 | 同左 |

設定檔有誤（例如欄位錯誤）時服務照常啟動，狀態列顯示原因，本機模型暫時無法使用。

---

[← 部署](deployment.md) · [運作方式 →](how-it-works.md)
