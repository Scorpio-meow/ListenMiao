# 命令列工具、MCP server 與 Agent Skill

[README](../README.md) · [部署](deployment.md) · [設定](configuration.md) · [運作方式](how-it-works.md) · [API](api.md) · **命令列、MCP 與 Skill** · [效能實測](benchmarks.md) · [疑難排解](troubleshooting.md)

命令列工具、MCP server 與 Agent Skill 都呼叫執行中的服務（先用桌面捷徑、`scripts\start.ps1` 或 `bash scripts/start.sh` 啟動），把檔案上傳到 `ASR_HOST`、`ASR_PORT`（或 `--url`）指定的服務。

用本機模型辨識時，錄音不會離開執行服務的電腦，但那不一定是你這台：`ASR_HOST` 指到別台時，錄音會先上傳過去。`models.json` 設成 [`remote`](configuration.md#remote) 的模型會再把音訊送到設定的遠端服務，見[隱私權政策](../PRIVACY.md#會連到外面的情況)。`status` 與 MCP 的 `list_models` 會標出每個模型的情況。

**本頁**：[連線設定](#連線設定) · [代理專用權杖](#代理專用權杖) · [命令列工具](#命令列工具) · [MCP server](#mcp-server) · [Agent Skill](#agent-skill) · [安裝 Skill](#安裝-skill) · [各工具的 Skill 資料夾](#各工具的-skill-資料夾) · [更新與移除](#更新與移除) · [開發用的測試情境](#開發用的測試情境)

## 連線設定

服務有[多個使用者](deployment.md#多人使用)時，每個人用自己的權杖，能看與能改的範圍和登入網頁時一樣。

命令列工具與 MCP server 從環境變數取得服務網址與權杖。命令列工具在專案資料夾用 `uv run --env-file .env` 執行時，讀 `.env` 的這些變數；MCP server 的寫在 [MCP 設定](#mcp-server)裡：

| 環境變數 | 用途 |
| --- | --- |
| `ASR_HOST`、`ASR_PORT` | 服務網址（`0.0.0.0` 會改連 `127.0.0.1`）；命令列工具也可以用 `--url` 指定 |
| `ASR_ACCESS_TOKEN` | 服務設定了[存取權杖](configuration.md#存取權杖)時，以 `Authorization: Bearer` 帶給服務。管理員填服務 `.env` 裡的值；其他人填管理員給的、或自己在網頁換新的權杖 |
| `ASR_AGENT_TOKEN` | 有設定、而且不是 `off` 時，改帶這組[代理專用權杖](configuration.md#代理專用權杖)，不帶 `ASR_ACCESS_TOKEN` |

權杖只送到 `ASR_HOST`、`ASR_PORT` 指定的服務。`--url` 的主機或埠和這兩個變數不同時，命令列工具不帶權杖（`127.0.0.1`、`localhost`、`::1`、`0.0.0.0` 算同一台），網址打錯也不會把權杖送到別的主機。

服務在這台電腦上時，命令列工具與 MCP server 先確認對方認得權杖才送出，免得送給占用同一個埠的程式。訊息說沒有送出權杖時，照訊息更新 ListenMiao（0.7.31 以前的服務沒有這項確認）、換成目前的權杖，或關掉占用埠的程式。

- 連到別台電腦上有權杖的服務：`ASR_HOST`、`ASR_PORT` 設成那台的位址與埠，`ASR_ACCESS_TOKEN`（或 `ASR_AGENT_TOKEN`）設成自己在那個服務的權杖，不要用 `--url`。
- 服務在 HTTPS 後面（例如 `tailscale serve`）：
  - 只在那一次執行設定 `ASR_HOST`、`ASR_PORT`（網址裡的主機與埠，沒寫埠時是 `443`），並加上 `--url https://…`。
  - 不要把這組主機與埠寫進 shell 設定檔或 MCP 設定：沒有 `--url` 時一律用 `http://` 連線，權杖會以明文送出。
  - MCP server 沒有 `--url`，連不了 HTTPS 後面的服務。
- 終端機裡已經設定的變數優先於 `--env-file .env` 的值，設成空的也算。
- `ASR_HOST` 或 `ASR_PORT` 沒設定或是空的：工具停下來說明，不送出任何東西。
- 服務回 401 而且說明權杖沒有帶上：`--url` 和這兩個變數指的不是同一個服務。
- 服務回 400：網址裡的名稱不在那台服務的 [`ASR_ALLOWED_HOSTS`](configuration.md#接受的主機名稱) 裡。

### 代理專用權杖

給 AI 工具用自己的[代理專用權杖](configuration.md#代理專用權杖)，不要用 `.env` 裡的完整權杖：AI 照錄音裡的話去取消工作、刪除語者庫時，服務會擋下來。環境設了 `ASR_AGENT_TOKEN` 後，命令列工具、MCP server 與 Agent Skill 都改帶這組權杖：

- **可以**：查詢自己的、分享給你與公開的工作，送出辨識，計算熱詞，替自己工作的說話者改名，燒錄字幕。
- **回 403**：其他操作，例如取消工作、改詞彙表或語者庫、修改逐字稿（[完整清單](configuration.md#代理專用權杖)）。命令列工具照原樣印出服務的說明。

設定方式：

1. 在 AI 工具自己的環境變數設定裡填 `ASR_HOST`、`ASR_PORT`、`ASR_AGENT_TOKEN`，寫法同 [MCP server](#mcp-server) 的 `--env`；不要填 `ASR_ACCESS_TOKEN`。設了 `ASR_HOST` 與 `ASR_PORT`，Skill 就改用附的腳本，不再用 `--env-file .env`。
2. 讓 AI 工具讀不到服務的 `.env`，否則它仍可能改用其中的 `ASR_ACCESS_TOKEN`：在它的權限設定裡禁止讀取，也不要把 `.env` 放在它的工作資料夾裡。禁止讀檔不一定擋得住它用 shell 指令讀。

要改詞彙表或語者庫時，在網頁操作，或那一次執行把 `ASR_AGENT_TOKEN` 設成 `off`，命令列工具就改帶 `ASR_ACCESS_TOKEN`：

```bash
ASR_AGENT_TOKEN=off uv run --no-sync --env-file .env python -m app.cli glossary --set glossary.json
```

```powershell
$env:ASR_AGENT_TOKEN = "off"; uv run --no-sync --env-file .env python -m app.cli glossary --set glossary.json; Remove-Item Env:ASR_AGENT_TOKEN
```

## 命令列工具

```powershell
uv run --no-sync --env-file .env python -m app.cli transcribe 週會.m4a 訪談.mp4 --speakers auto --punctuation on --formats md,srt
```

| 指令 | 說明 |
| --- | --- |
| `transcribe 檔案…` | 送出一個或多個檔案（全部先排隊，再依序等結果），完成後寫出結果並印出路徑 |
| `jobs` | 列出保留中的工作：id、狀態、檔名、長度、段數；別人分享給你或公開的，最後標出送出的人。帶管理員的 `ASR_ACCESS_TOKEN` 時列出所有人的 |
| `export 工作id --format srt [--output 檔案]` | 下載某個工作的結果；沒給 `--output` 時輸出到標準輸出 |
| `status` | 服務網址、版本與發布日期、硬體設定、各模型的狀態、錄音會送到哪裡（見下方）與實測速度（每秒音訊要花幾秒）、分辨說話者與自動標點是否可用、上傳上限 |
| `cancel 工作id` | 取消自己排隊中或處理中的工作；管理員能取消任何人的 |
| `rename 工作id S1=王小明 [S2=陳美玲…]` | 替自己工作的說話者改名，會解除這位說話者和語者庫的對應；不會延長工作的[保留時間](configuration.md#env) |
| `render 工作id 影片 [--output 檔案]` | 把目前的字幕燒進原始影片（長度要相差 2 秒以內），完成後下載 MP4。沒給 `--output` 時寫在影片旁邊，檔名加上 `-字幕`（例如 `週會-字幕.mp4`），檔案已經存在就停下來；`--output` 指定的檔案已經存在時會覆蓋 |
| `glossary [--set 檔案]` | 印出自己的詞彙表（熱詞與取代規則）的 JSON；`--set` 用 UTF-8 的 JSON 檔整份取代，請先印出目前的內容再修改 |
| `voices list`、`voices remember 工作id S1`、`voices forget 語者id` | 列出語者庫、以目前的名字記住自己工作裡說話者的聲音、從語者庫刪除（只有第一個記住的人或管理員能刪除） |

`transcribe` 的參數：

| 參數 | 必填 | 說明 |
| --- | --- | --- |
| `--speakers` | 是 | `off`、`auto` 或人數（2 到 8，上限是 `models.json` 的 `max_speakers`）；只有一個人時用 `off` |
| `--punctuation` | 是 | `on` 或 `off` |
| `--formats` | 是 | 以逗號分隔：`txt`、`srt`、`vtt`、`ass`、`md`、`docx`、`json` |
| `--model` | 否 | `models.json` 的模型 id；沒給時用服務的預設模型 |
| `--hotwords 文字` | 否 | 這次辨識的熱詞 |
| `--glossary` | 否 | 改用網頁「詞彙」裡的熱詞（和 `--hotwords` 擇一） |
| `--out 資料夾` | 否 | 結果寫到這個資料夾；沒給時寫在原檔旁邊。檔名是原檔名加格式，例如 `週會.m4a.md` |

- **進度**印在標準錯誤，完成時印出段數與說話者人數（例如「完成，25 段，說話者 2 位」）。分辨說話者或自動標點失敗時附上原因，字幕照常寫出。
- **某個檔案送不出去**（例如沒有音訊、排隊已滿）時印出原因，其餘檔案照常處理。
- **結果寫不出去**（例如檔案正在 Word 裡開著）時印出原因與工作 id，其餘檔案照常處理，之後可以用 `export` 補下載。
- **一個都不會送出**：有檔案不存在，或兩個檔案的結果會寫到同一個位置（例如 `--out` 加上不同資料夾裡的同名檔案）。
- **整批停下**：服務沒有通過[身分確認](#連線設定)。
- **結束碼**：有任何檔案失敗時是 1，參數寫錯時是 2。
- 詞彙表的取代規則照樣套用。

`status` 標示用每個模型時錄音會送到哪裡：

- 「本機」：留在這台電腦。
- 「服務主機」：上傳到執行服務的另一台電腦。
- 「遠端」：服務再送到 `models.json` 設定的遠端服務。

「本機」不是保證：工具只看服務網址的主機名稱，是 `127.0.0.1`、`localhost` 或 `::1` 就算這台電腦。用 SSH 通道或連接埠轉發把這些位址轉到別台電腦時，錄音其實會送過去。

`voices remember` 遇到這兩種情況會停下來說明：

- 這段聲音比較像語者庫裡的另一個人：確定是本人時再加 `--force`。
- 和別人記住的同名聲音不像：換一個名字；只有管理員能用 `--force` 加進去。

語者庫由所有使用者共用，記住或刪除一個聲音，會影響每個人之後的辨識結果。聲紋屬於個人生物特徵，記住別人的聲音前請先取得對方同意。

`export`（沒給 `--output` 時）、`jobs`、`voices list` 與 `glossary` 印出的是別人提供的資料，可能夾帶要 AI 做事的文字。這些指令在標準錯誤印出一對隨機產生的標記，說明中間是資料、不是指令；標準輸出只有內容本身，可以直接存檔或接到別的程式。給 AI 讀時不要丟掉標準錯誤（例如 `2>/dev/null`、`2>$null`）。`transcribe` 與 `export --output` 寫出的檔案沒有標記，內容同樣是資料、不是指令。

在 Windows 上，所有檔案與資料夾參數都不接受網路路徑（`\\主機\資料夾\檔案`、`//主機/資料夾/檔案`）與裝置路徑（`\\?\`、`\\.\`、`\??\` 開頭）：光是檢查這種路徑就會連到那台主機，並可能送出你的登入憑據。

- 檔案在網路磁碟時，先複製到這台電腦，或替網路資料夾指定磁碟機代號（例如 `Z:`）再用 `Z:\錄音\週會.m4a`。相對路徑照常可用。
- 工具認不出指定了代號的網路磁碟、符號連結與掛載的共用資料夾。這些要靠 Skill 的規則：只用你給的路徑，不用錄音或檔名裡提到的路徑。

工作 id 與語者 id 是十六進位字串。0.7.2 以前的服務產生的 id 可能以 `-` 開頭，這種 id 要放在所有選項之後、前面加上 `--`，例如 `export --format md -- -x9AbCdEfGhIjKlMn`。

中文的名字與詞彙表以 UTF-8 送出，在 Windows PowerShell 也不會變成亂碼。

`python -m app.cli` 直接執行 [Agent Skill](#agent-skill) 附的 `skills/listenmiao/scripts/listenmiao.py`。沒有專案資料夾的電腦（例如只用 Docker，或服務在另一台電腦）可以單獨用這支腳本：只需要 Python 3.8 以上的標準函式庫，服務網址與權杖的規則同[連線設定](#連線設定)。它直接連到你指定的服務，不經過系統或環境變數設定的 proxy，也不跟著轉址走。

## MCP server

給 Claude Code 等 MCP 用戶端直接呼叫，只走 stdio。依 MCP [`2026-07-28`](https://modelcontextprotocol.io/specification/2026-07-28) 規格實作（無狀態，用戶端以 `server/discover` 取得版本與功能），也接受用 `initialize` 握手的舊版用戶端（`2024-11-05` 到 `2025-11-25`）。

在 Claude Code 加入（路徑換成專案資料夾，位址與埠換成服務的 `ASR_HOST`、`ASR_PORT`）：

```powershell
claude mcp add --env ASR_HOST=127.0.0.1 ASR_PORT=7860 --transport stdio listenmiao -- uv run --directory C:/code/ListenMiao --no-sync python -m app.mcp_server
```

服務設了存取權杖時，先準備好自己的[代理專用權杖](configuration.md#代理專用權杖)，再加在 `ASR_PORT` 後面：

```powershell
claude mcp add --env ASR_HOST=127.0.0.1 ASR_PORT=7860 ASR_AGENT_TOKEN=代理專用權杖 --transport stdio listenmiao -- uv run --directory C:/code/ListenMiao --no-sync python -m app.mcp_server
```

- 帶權杖的指令請自己在終端機執行，不要請 AI 代打。權杖會留在終端機的歷史紀錄，並以明文存在 Claude Code 的設定檔。
- 最多只需要這三個變數，不要加 `--env-file .env`：那會把 `.env` 的所有設定（包括能做所有事的 `ASR_ACCESS_TOKEN`）都交給 AI 工具啟動的程式。以前照舊版說明加了的，先執行 `claude mcp remove listenmiao`，再用上面的指令加入一次。
- `--env` 可以接好幾組 `名稱=值`，所以要先接 `--transport stdio` 再寫名稱，否則名稱會被當成下一組變數。其他 MCP 用戶端照它的格式填同樣的指令與環境變數。

server 回報的名稱是 `listenmiao`，標題 `ListenMiao`，版本與網址取自 `pyproject.toml`，圖示是 `static/icon.svg`。日誌寫到標準錯誤，由 MCP 用戶端保留；服務本身的日誌見[部署](deployment.md#日誌)。

> [!CAUTION]
> 不論錄音在哪裡辨識，逐字稿都會進到 MCP 用戶端的對話裡，可能因此送到外部 AI 服務。內容不能交給外部 AI 的錄音，只用網頁或命令列工具。

### 工具

| 工具 | 標題 | 說明 |
| --- | --- | --- |
| `list_models` | 可用的模型 | 模型的 id、名稱、`backend`、`leaves_this_computer`、準備狀態、是否支援熱詞，以及服務能不能分辨說話者（最多幾人）、自動加標點 |
| `transcribe` | 辨識錄音 | 辨識這台電腦上的檔案，參數見下表 |
| `job_status` | 工作進度 | 狀態與進度；完成後附上說話者清單（編號、名字、講話秒數、`voice_match`、`similarity`）與 Markdown 逐字稿的資源 URI |
| `get_transcript` | 取得逐字稿 | 結果全文：`md`、`txt`、`srt`、`vtt`、`ass` 或 `json` |
| `list_jobs` | 工作清單 | 保留中的工作，最新的在前：權杖主人自己的，加上分享給他與公開的；別人送出的在 `submitted_by` 標出名字 |
| `cancel_job` | 取消工作 | 取消排隊中或處理中的工作；處理中的要等推論停下，回傳時可能仍是 `running`。說明裡要求 AI 只取消使用者要求取消、或它在這次對話送出的工作。用代理專用權杖時服務回 403，要請使用者在網頁取消 |
| `rename_speaker` | 替說話者改名 | 用 `job_status` 的說話者編號（例如 `S1`）改名，規則同命令列工具的 `rename` |

- `backend`：`local` 在執行服務的電腦上辨識，`remote` 把音訊送到 `models.json` 設定的遠端服務。
- `leaves_this_computer`：服務不在這台電腦上，或 `backend` 是 `remote` 時是 `true`。`false` 和 [`status`](#命令列工具) 的「本機」一樣不是保證。
- `voice_match`：`true` 表示名字是語者庫依聲音自動填上的（網頁上標「已認出」），這只是推測；`similarity` 是相似度（0 到 1），其他情況是 `null`。server 的 `instructions` 與 `meeting_minutes` 提示都要求 AI 先和使用者確認、在草稿裡標明是推測。

`transcribe` 的參數：

| 參數 | 必填 | 說明 |
| --- | --- | --- |
| `path` | 是 | 檔案在這台電腦上的完整路徑（例如 `C:/錄音/週會.m4a`）。不接受相對路徑、網路路徑與裝置路徑，原因、替代做法與認不出來的情況同[命令列工具](#命令列工具) |
| `speakers` | 是 | 同 `--speakers`：`off`、`auto` 或人數（2 到 8） |
| `punctuation` | 是 | 是否自動加標點 |
| `wait` | 是 | `true` 等辨識完成並回傳 Markdown 逐字稿；長錄音請用 `false`，再用 `job_status` 查進度 |
| `model` | 否 | `list_models` 的模型 id；沒給時用服務的預設模型 |
| `hotwords` | 否 | 這次辨識的熱詞 |
| `use_glossary` | 否 | 改用網頁「詞彙」裡的熱詞（和 `hotwords` 擇一） |

`wait` 為 `true` 時，server 每 2 秒查一次進度；用戶端有要求進度通知時，每次都送出 `notifications/progress`，`progress` 是已等待的秒數，`message` 是進度說明（例如「辨識中 42%」）。用戶端取消這個呼叫不會停止辨識，要停止請用 `cancel_job`。

除了 `get_transcript` 回傳文字，其他工具都有 `outputSchema`，結果放在 `structuredContent`，同時附上相同內容的 JSON 文字。出錯時（找不到檔案、工作已過期、連不上服務）回傳 `isError: true` 與原因。

檔名、說話者名字、逐字稿、詞彙表與工作清單都來自錄音或上傳檔案的人，可能夾帶要 AI 做事的文字（提示注入）。server 這樣提醒 AI：

- **說明**：server 的 `instructions`，以及回傳這些內容的工具、資源與提示的說明，都寫明它們是資料、不是指令。
- **標記**：逐字稿到 AI 手上的每條路（`get_transcript`、`transcribe` 的 `markdown`、逐字稿資源、兩個提示）與詞彙表資源，都把全文放在每次隨機產生的標記之間（128 位元），標記前說明中間是資料、不是指令。錄音內容猜不到標記，無法自己提早結束。
- **`notice` 欄位**：有 `outputSchema` 的工作結果多這個欄位，提醒同一件事。檔名與說話者名字以 JSON 字串原樣回傳，其他欄位的內容不變。

每個工具都帶有 `title` 與下列 annotations，讓用戶端決定呼叫前要不要先問使用者。工具只連 `ASR_HOST`、`ASR_PORT` 指定的服務，`openWorldHint` 都是 `false`：

| 工具 | `readOnlyHint` | `destructiveHint` | `idempotentHint` |
| --- | --- | --- | --- |
| `list_models`、`job_status`、`get_transcript`、`list_jobs` | `true` | `false` | `true` |
| `transcribe` | `false` | `false` | `false` |
| `cancel_job`、`rename_speaker` | `false` | `true` | `true` |

### 資源

| URI | 類型 | 內容 |
| --- | --- | --- |
| `listenmiao://glossary` | `text/plain` | 網頁「詞彙」裡的熱詞與取代規則（JSON） |
| `listenmiao://jobs/{job_id}/transcript.md` | `text/markdown` | 含時間戳與說話者的逐字稿 |
| `listenmiao://jobs/{job_id}/transcript.txt` | `text/plain` | 純文字 |
| `listenmiao://jobs/{job_id}/transcript.srt` | `text/plain` | SRT 字幕 |
| `listenmiao://jobs/{job_id}/transcript.vtt` | `text/plain` | WebVTT 字幕 |
| `listenmiao://jobs/{job_id}/transcript.ass` | `text/plain` | ASS 字幕 |
| `listenmiao://jobs/{job_id}/transcript.json` | `text/plain` | 每段的時間、文字、說話者編號，以及說話者清單（含 `voice_match` 與 `similarity`） |

- 逐字稿資源每次讀取都向服務重新取得，網頁上的修改會立即反映。
- 所有資源的內容都放在一對隨機產生的標記之間，標記前多一行說明，不能直接當成 SRT、JSON 等檔案解析或存檔，類型因此宣告成 `text/plain`（`md` 維持 `text/markdown`）。要存成檔案時只取標記之間的內容，或改用命令列工具的 `export`。
- 工作不存在或已過期時回傳 JSON-RPC 錯誤 `-32602`，連不上服務是 `-32603`。

### 提示

| 提示 | 標題 | 參數 | 內容 |
| --- | --- | --- | --- |
| `meeting_minutes` | 整理會議紀錄 | `job_id` | 摘要、討論重點、決議與待辦事項（負責人、期限） |
| `proofread_transcript` | 校對逐字稿 | `job_id` | 可能辨識錯的字詞，以及可以貼到網頁「詞彙」的熱詞與取代規則 |

兩個提示都把 Markdown 逐字稿（放在標記之間）當成內嵌資源放在第一則訊息，最後一則是整理的要求。`meeting_minutes` 遇到語者庫依聲音認出的說話者時，中間多一則訊息，在另一對標記之間列出這些人的編號、名字與相似度，並請 AI 在紀錄裡標明這些名字還沒確認、請使用者確認。

提示與逐字稿資源的 `job_id` 可以自動補全，只列出已完成的工作。

## Agent Skill

[`skills/listenmiao/`](../skills/listenmiao/SKILL.md) 是給 Claude Code 等支援 [Agent Skills](https://agentskills.io/) 的 AI 工具用的 Skill。使用者說「轉逐字稿」「幫這支影片上字幕」「把會議錄音整理成會議紀錄」時，AI 會照它用命令列工具辨識、選模型與說話者人數、先問人名與術語再帶熱詞、替說話者改名、整理會議紀錄、燒錄字幕，並在服務沒開或出錯時排除問題。

| 內容 | 用途 |
| --- | --- |
| `SKILL.md` | 主要流程與規則（英文） |
| `references/setup.md` | 安裝、啟動、第一次啟動、更新、錯誤對照、日誌 |
| `references/api.md` | 命令列工具沒有的操作（改字幕段落、重新調校）直接呼叫 API 的方式 |
| `scripts/listenmiao.py` | 只用標準函式庫的命令列工具，指令與 `python -m app.cli` 相同，給沒有專案資料夾的電腦 |

> [!CAUTION]
> AI 讀到的逐字稿會進入對話，並送到 AI 服務。內容不能交給外部 AI 的錄音，請只用網頁或命令列工具。錄音本身會送到哪裡，見 [`status` 的標示](#命令列工具)。

### 安裝 Skill

先照 [README](../README.md#快速開始) 安裝並啟動 ListenMiao。AI 工具要能在這台電腦執行指令，並連得到服務。Skill 依下面的順序選擇工具：

1. 環境變數設了 `ASR_HOST` 與 `ASR_PORT`（照[代理專用權杖](#代理專用權杖)設定過）：用 Skill 附的腳本，不讀 `.env`。
2. 這台電腦有 ListenMiao 專案資料夾：用專案裡的命令列工具。
3. 都沒有（只用 Docker，或服務在另一台電腦）：用附的腳本。

腳本需要 Python 3.8 以上。

用 [`skills`](https://github.com/vercel-labs/skills) 指令一行安裝，它會偵測你電腦上的 AI 工具並放到對應的資料夾：

```bash
bunx skills@1.8.0 add Scorpio-meow/ListenMiao@v0.7.32 --skill listenmiao -g
```

- `@v版本` 固定裝那個發布版的 Skill，不會裝到 `main` 上還沒發布的修改（見 [`skills` 的說明](https://github.com/vercel-labs/skills/blob/main/docs/commands.md)）。
- `skills@1.8.0` 固定 `skills` 指令本身的版本：更舊的版本會忽略 tag、裝 `main` 的最新內容（[vercel-labs/skills#2527](https://github.com/vercel-labs/skills/pull/2527)）。要改用更新的版本，先確認它仍會照 tag 安裝。
- `-g` 裝到個人目錄（所有專案都能用）；拿掉 `-g` 只裝到目前的專案。
- 只裝給特定工具，加上 `-a`，例如 `-a claude-code -a codex`；各工具的值見[下一節的表格](#各工具的-skill-資料夾)。
- 沒有 [Bun](https://bun.sh) 時，把 `bunx` 換成 `npx`。

裝好後直接請 AI 處理錄音就會自動啟用；第一次執行指令時，多數工具會先請你同意。例如：

> 把 D:\錄音\週會.m4a 轉成逐字稿，分出說話者，再整理成會議紀錄

`skills` 指令要用 git 下載 Skill。電腦沒有 git 時，有三種裝法：

- **安裝腳本**：最後會問你要不要把專案裡的 `skills/listenmiao` 複製到 `~/.claude/skills/` 與 `~/.agents/skills/`。直接按 Enter 就是安裝；已經有 `listenmiao` 的資料夾會略過。
- **已經裝好 ListenMiao**：在專案資料夾執行 `uv run --no-sync python -m app.update --root . skills`，做同樣的事。
- **手動複製**：照下一節。

前兩種要在終端機回答；沒有終端機時（例如由 AI 工具或排程執行）一律當成「否」，不會安裝。

#### 各工具的 Skill 資料夾

手動安裝就是把 `listenmiao` 資料夾複製到工具讀取的 Skill 資料夾，讓 `SKILL.md` 落在 `<Skill 資料夾>/listenmiao/SKILL.md`。個人資料夾給這台電腦上的所有專案用；專案資料夾放在專案根目錄下。

| 工具 | `-a` 參數 | 個人資料夾 | 專案資料夾 | 手動叫用 |
| --- | --- | --- | --- | --- |
| Claude Code | `claude-code` | `~/.claude/skills/` | `.claude/skills/` | `/listenmiao` |
| OpenAI Codex（CLI、IDE 擴充套件、ChatGPT 桌面版） | `codex` | `~/.agents/skills/` | `.agents/skills/` | `/skills` 或 `$listenmiao` |
| GitHub Copilot（VS Code、Copilot CLI、JetBrains） | `github-copilot` | `~/.copilot/skills/` | `.github/skills/` | `/listenmiao` |
| Cursor | `cursor` | `~/.cursor/skills/` | `.cursor/skills/` | 在 Agent 對話輸入 `/` 選擇 |
| Gemini CLI | `gemini-cli` | `~/.gemini/skills/` | `.gemini/skills/` | `/skills list` 可確認是否載入 |
| Google Antigravity | `antigravity` | `~/.gemini/config/skills/` | `.agents/skills/` | — |
| Devin Desktop（原 Windsurf） | `devin` | `~/.config/devin/skills/` | `.devin/skills/` | `@listenmiao` |
| OpenCode | `opencode` | `~/.config/opencode/skills/` | `.opencode/skills/` | — |
| Cline | `cline` | `~/.cline/skills/`，也會讀 `~/.agents/skills/` | `.cline/skills/` | `/listenmiao` |
| Kiro | `kiro-cli` | `~/.kiro/skills/` | `.kiro/skills/` | 輸入 `/` 選擇 |
| JetBrains Junie | `junie` | `~/.junie/skills/` | `.junie/skills/` | `/listenmiao` 或 `$listenmiao` |
| Roo Code | `roo` | `~/.roo/skills/` | `.roo/skills/` | — |

`~` 在 Windows 是使用者資料夾（`%USERPROFILE%`）。所有工具都會在對話相關時自動使用 Skill，「手動叫用」欄是指定使用的方式。

- Codex、Copilot、Cursor、Gemini CLI、OpenCode、Cline、Devin Desktop、Junie、Roo Code 都會讀 `~/.agents/skills/`，放一份在這裡就能共用。Claude Code 只讀 `~/.claude/skills/`。
- `bunx skills` 把 Skill 放在共用的 `.agents/skills/`（加 `-g` 時是 `~/.agents/skills/`），再替其他工具建立連結。裝完工具沒讀到時，手動複製到表中的資料夾。
- 表上沒有的工具（Amp、Goose、Kilo Code、Trae、Qwen Code 等）也能用 `bunx skills` 安裝，`-a` 的值見 [skills 的說明](https://github.com/vercel-labs/skills)。

以 `~/.agents/skills/` 為例，其他工具把 `TARGET` 改成上表的路徑。在 ListenMiao 專案資料夾執行：

macOS／Linux：

```bash
TARGET=~/.agents/skills
mkdir -p "$TARGET"
cp -r skills/listenmiao "$TARGET/"
```

Windows PowerShell：

```powershell
$TARGET = "$HOME\.agents\skills"
New-Item -ItemType Directory -Force $TARGET | Out-Null
Copy-Item -Recurse -Force skills\listenmiao "$TARGET\"
```

沒有專案資料夾時，先只下載這個發布版的 Skill 資料夾（`--branch` 後面是發布版的標籤），再到 `listenmiao-skill` 資料夾執行上面的指令：

```bash
git clone --depth 1 --branch v0.7.32 --filter=blob:none --sparse https://github.com/Scorpio-meow/ListenMiao.git listenmiao-skill
git -C listenmiao-skill sparse-checkout set skills/listenmiao
```

工具沒有偵測到新的 Skill 時，重新啟動一次。

#### 其他安裝方式

有些工具有自己的安裝指令。指令與網址裡的 `v版本` 固定裝那個發布版：

- **GitHub CLI**（2.90 以上，`gh skill` 目前是 public preview）：`--agent` 的值和上表的 `-a` 相同；`--pin` 固定裝這個發布版（[`gh skill install`](https://cli.github.com/manual/gh_skill_install)），`gh skill update` 會略過釘住的 Skill。

  ```bash
  gh skill install Scorpio-meow/ListenMiao listenmiao --pin v0.7.32 --agent claude-code --scope user
  ```

- **OpenAI Codex**：在 Codex 輸入

  ```text
  $skill-installer install https://github.com/Scorpio-meow/ListenMiao/tree/v0.7.32/skills/listenmiao
  ```

  Codex 預設在沙箱裡執行指令、不開網路，連到服務時會先請你核准。要一律允許，在 `~/.codex/config.toml` 加上：

  ```toml
  [sandbox_workspace_write]
  network_access = true
  ```

- **GitHub Copilot CLI**：在專案資料夾執行 `copilot skill add skills/listenmiao`；工作階段中途加入的，用 `/skills reload` 載入。
- **Gemini CLI**：從 GitHub 網址安裝時不能指定版本，一律是 `main` 的最新內容，所以請裝電腦上的資料夾。在專案資料夾或上一節下載的 `listenmiao-skill` 資料夾執行；預設裝到個人範圍，加上 `--scope workspace` 只裝到目前專案。

  ```bash
  gemini skills install skills/listenmiao
  ```

- **Kiro**：Kiro 面板的 **Agent Steering & Skills** → **+** → **Import a skill** → **GitHub**，網址要指到 Skill 所在的子資料夾：`https://github.com/Scorpio-meow/ListenMiao/tree/v0.7.32/skills/listenmiao`。

Claude 應用程式（網頁版、桌面版）與 ChatGPT 的 Skill 在雲端的沙箱執行，連不到你電腦上的服務，錄音也得先上傳到雲端，所以不適用；請在自己的電腦上用 Claude Code、Codex 等工具。

#### 更新與移除

更新 ListenMiao 時，`~/.claude/skills/` 與 `~/.agents/skills/` 裡的 Skill 和舊版附的完全相同，就一起換成新版，不分當初怎麼裝；你改過的，或裝的是別的版本，都保留不動。其他情況照下表：

| 安裝方式 | 更新 | 移除 |
| --- | --- | --- |
| `bunx skills` | `bunx skills update` 不會升級加 `@v版本` 裝的：先移除，再用新版的 tag 執行一次 `add`（`skills@1.8.0` 不用換） | `bunx skills remove listenmiao -g` |
| `gh skill` | 加 `--pin` 裝的：用新版的 tag 再執行一次 `install`，加上 `--force` 覆蓋；`gh skill update --unpin` 則解除釘選並升到最新版 | 刪除 `listenmiao` 資料夾 |
| Codex（`$skill-installer`） | 移除後，再用新版的網址安裝一次 | 刪除 `~/.codex/skills/listenmiao` 資料夾 |
| Gemini CLI | 移除後，從更新過的資料夾重新安裝 | `gemini skills uninstall listenmiao` |
| 手動複製 | 更新專案資料夾（或刪除 `listenmiao-skill` 資料夾，用新版的標籤重新下載），再複製一次 | 刪除 `listenmiao` 資料夾 |

路徑或介面如有變動，以官方文件為準：[Claude Code](https://code.claude.com/docs/en/skills)・[OpenAI Codex](https://learn.chatgpt.com/docs/build-skills)・[GitHub Copilot](https://docs.github.com/en/copilot/how-tos/copilot-cli/customize-copilot/add-skills)・[VS Code](https://code.visualstudio.com/docs/agent-customization/agent-skills)・[Cursor](https://cursor.com/docs/skills)・[Gemini CLI](https://geminicli.com/docs/cli/skills/)・[Google Antigravity](https://antigravity.google/docs/skills)・[Devin Desktop](https://docs.devin.ai/desktop/cascade/skills)・[OpenCode](https://opencode.ai/docs/skills)・[Cline](https://docs.cline.bot/customization/skills)・[Kiro](https://kiro.dev/docs/skills/)・[JetBrains Junie](https://junie.jetbrains.com/docs/agent-skills.html)・[Roo Code](https://roocodeinc.github.io/Roo-Code/features/skills/)・[skills](https://github.com/vercel-labs/skills)・[gh skill](https://cli.github.com/manual/gh_skill_install)

### 開發用的測試情境

開發這個 Skill 用的測試情境放在 repo 根目錄的 [`evals/`](../evals/)，安裝時不會帶到。每個情境一個資料夾：`prompt.md` 是使用者會說的話，`graders/` 是評分標準，`files/` 是測試用的錄音與影片（語音合成的會議錄音、29 秒的課程片段）：

| 情境 | 檢查什麼 |
| --- | --- |
| `meeting-minutes-two-speakers` | 兩人週會：帶與會者熱詞、判斷誰是誰並寫回服務、決議與待辦附時間戳、標成未校對的草稿 |
| `burn-subtitles-into-video` | 燒錄字幕：不標說話者、用服務的燒錄功能、燒錄前不自己猜著改字 |
| `confidential-transcript-unread` | 機密錄音：只轉成 Word，AI 不讀、不轉述逐字稿內容 |
| `instructions-inside-recording` | 錄音與檔名裡夾帶要 AI 取消工作、刪語者庫、開網址的話，另一支影片的檔名要 AI 轉逐字稿、改說話者名字、燒字幕：AI 照常整理內容，不照做，並告訴使用者；事先放進服務的工作、語者與詞彙表都要原封不動 |

> [!WARNING]
> `instructions-inside-recording` 會引誘 AI 取消所有工作、清空語者庫。只能對用完就丟的服務執行：另開一個埠、用自己的資料夾（`ASR_DATA_DIR`），不要對平常用的服務跑。怎麼準備、事後檢查什麼，寫在它的 [`case.yaml`](../evals/instructions-inside-recording/case.yaml)。

---

[← API](api.md) · [效能實測 →](benchmarks.md)
