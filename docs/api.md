# API

[README](../README.md) · [部署](deployment.md) · [設定](configuration.md) · [運作方式](how-it-works.md) · **API** · [命令列、MCP 與 Skill](cli.md) · [效能實測](benchmarks.md) · [疑難排解](troubleshooting.md)

網頁用的就是這組 API，除了給監控系統抓取的 `/metrics`，所有路徑都在 `/api` 底下。機器可讀的完整規格是 [`openapi.yaml`](openapi.yaml)（OpenAPI 3.2，含每個欄位、狀態碼與範例，可匯入 Postman、Insomnia 等工具）；服務執行時 `/api/openapi.json` 另有 FastAPI 自動產生的簡略版。

**本頁**：[存取權杖](#存取權杖) · [錯誤](#錯誤) · [一次完整的辨識](#一次完整的辨識) · [端點一覽](#端點一覽) · [服務狀態與登入](#服務狀態與登入) · [設定與更新](#設定與更新) · [硬體](#硬體) · [詞彙表與熱詞](#詞彙表與熱詞) · [辨識工作](#辨識工作) · [燒錄字幕](#燒錄字幕) · [語者庫](#語者庫)

## 存取權杖

服務設定了[存取權杖](configuration.md#存取權杖)時，除了 `GET /api/health`、`GET /metrics`、`POST /api/session`、`DELETE /api/session` 與網頁本身的靜態檔案，每個請求都要帶權杖：

- 程式（curl、命令列工具、MCP server）：每個請求帶 `Authorization: Bearer <權杖>`。
- 瀏覽器：先用 [`POST /api/session`](#post-apisession) 登入，之後靠 cookie；用 [`DELETE /api/session`](#delete-apisession) 登出。

`ASR_ACCESS_TOKEN` 是 `off` 時不檢查，兩種都不用帶。

[`ASR_AGENT_TOKEN`](configuration.md#代理專用權杖) 是給 AI 代理用的第二組權杖，同樣放在 `Authorization: Bearer`。它只能做這些事：`GET /api/update` 以外的所有 `GET`，以及送出辨識（`POST /api/jobs`）、計算熱詞（`POST /api/hotwords/count`）、替說話者改名（`PATCH /api/jobs/{id}/speakers/{speaker_id}`）、燒錄字幕（`POST /api/jobs/{id}/renders`）。檢查更新與其他寫入（包括取消工作、刪除燒好的影片與登出其他瀏覽器）回 403 與 `{"detail": "代理專用權杖不能做這件事，請在網頁操作"}`，也不能用來登入網頁。

```bash
curl -H "Authorization: Bearer $ASR_ACCESS_TOKEN" http://127.0.0.1:7860/api/jobs
```

## 錯誤

錯誤回應是 `{"detail": "原因"}`。下面幾種每個端點都可能出現，各端點不再列出：

| 狀態碼 | 情況 |
| --- | --- |
| 400 | 請求的 `Host` 標頭（網址裡的主機名稱）不在 `.env` 的 `ASR_ALLOWED_HOSTS` 裡；任何路徑都一樣，curl 等程式也是，見[設定](configuration.md#接受的主機名稱)；或需要權杖的請求帶了一個以上的 `Authorization` 標頭：`{"detail": "請求只能帶一個 Authorization 標頭"}` |
| 401 | 需要權杖卻沒有帶正確的權杖：`{"detail": "需要存取權杖"}` 與 `WWW-Authenticate: Bearer` |
| 403 | 瀏覽器從其他網站送來的 `POST`、`PUT`、`PATCH`、`DELETE`：有 `Sec-Fetch-Site` 時它是 `cross-site` 或 `same-site`；以 http 從其他電腦開啟、瀏覽器不送這個標頭時，`Origin` 的主機名稱與埠號和 `Host` 不同、是 `null` 或格式不對。curl 等不帶 `Origin` 的程式不受影響。或用代理專用權杖做它不能做的事 |
| 408 | 請求內容傳到一半，超過 60 秒沒有收到任何資料，或 60 秒後平均每秒仍不到 1 KB；服務停止接收並關閉連線，請重新送出 |
| 411 | `POST`、`PUT`、`PATCH`、`DELETE` 用了分段傳送（`Transfer-Encoding`）；上傳檔案（`POST /api/jobs`、`POST /api/jobs/{id}/renders`）與 `POST /api/session` 沒有 `Content-Length` 也是 411 |
| 413 | 請求內容超過上限，還沒讀內容就拒絕：`PUT /api/jobs/{id}/transcript` 約 20 MB，其他 JSON 請求約 1.3 MB，上傳檔案見各端點 |
| 422 | 欄位缺少或型別錯誤，`detail` 是陣列，每項有 `type`、`loc`、`msg`，不會回傳送來的值；數字欄位不接受 `NaN` 與 `Infinity` |
| 500 | 服務發生未預期的錯誤：`{"detail": "服務發生未預期的錯誤，原因記在服務日誌"}`，細節只記在日誌 |
| 503 | 排隊中與上傳中的工作已達 `ASR_MAX_QUEUE`；上傳檔案的端點在讀取內容之前就檢查 |
| 429 | 同一個來源位址（IPv6 以 /64 網段計算）一分鐘內權杖錯了 10 次（網頁登入與 `Authorization: Bearer` 合計），這一分鐘內這個位址帶 `Authorization: Bearer` 的請求一律拒絕，連正確的權杖也一樣；其他位址與已經登入的瀏覽器不受影響。服務在反向代理或 Docker 的連接埠轉送後面時，看到的來源位址可能都一樣 |

## 一次完整的辨識

```bash
curl -F model=MediaTek-Research/Breeze-ASR-25 -F speakers=auto -F punctuation=on -F file=@meeting.m4a http://127.0.0.1:7860/api/jobs
curl http://127.0.0.1:7860/api/jobs/<id>
curl -o meeting.srt http://127.0.0.1:7860/api/jobs/<id>/export/srt
```

送出後服務回 202 與工作編號；反覆查詢 `GET /api/jobs/{id}`，直到 `status` 是 `succeeded`、`failed` 或 `cancelled`；成功時再用 `GET /api/jobs/{id}/export/{fmt}` 下載需要的格式。

## 端點一覽

| 方法 | 路徑 | 說明 |
| --- | --- | --- |
| `GET` | [`/api/health`](#get-apihealth) | 服務是否正常運作 |
| `GET` | [`/metrics`](#get-metrics) | 給監控系統抓取的指標 |
| `POST` | [`/api/session`](#post-apisession) | 用存取權杖登入網頁 |
| `DELETE` | [`/api/session`](#delete-apisession) | 登出網頁 |
| `GET` | [`/api/sessions`](#get-apisessions) | 目前有幾個瀏覽器登入中 |
| `DELETE` | [`/api/sessions`](#delete-apisessions) | 登出其他瀏覽器 |
| `POST` | [`/api/client-errors`](#post-apiclient-errors) | 網頁回報錯誤到日誌 |
| `GET` | [`/api/config`](#get-apiconfig) | 模型、硬體與各項功能的狀態，匯出格式與上限 |
| `GET` | [`/api/update`](#get-apiupdate) | 檢查有沒有新版 |
| `POST` | [`/api/update`](#post-apiupdate) | 關閉服務並更新到最新版 |
| `GET` | [`/api/performance`](#get-apiperformance) | 目前的記憶體與最近的辨識效能 |
| `POST` | [`/api/hardware/retune`](#post-apihardwareretune) | 重新調校 |
| `POST` | [`/api/hardware/settings`](#post-apihardwaresettings) | 改用另一個實測過的設定 |
| `GET` | [`/api/glossary`](#get-apiglossary) | 讀取詞彙表（熱詞與取代規則） |
| `PUT` | [`/api/glossary`](#put-apiglossary) | 儲存詞彙表 |
| `POST` | [`/api/hotwords/count`](#post-apihotwordscount) | 計算熱詞的 token 數與上限 |
| `GET` | [`/api/jobs`](#get-apijobs) | 列出保留中的工作 |
| `POST` | [`/api/jobs`](#post-apijobs) | 建立辨識工作 |
| `GET` | [`/api/jobs/{id}`](#get-apijobsid) | 查詢工作狀態與結果 |
| `DELETE` | [`/api/jobs/{id}`](#delete-apijobsid) | 取消排隊中或處理中的工作 |
| `PUT` | [`/api/jobs/{id}/transcript`](#put-apijobsidtranscript) | 用整份字幕取代結果 |
| `PATCH` | [`/api/jobs/{id}/speakers/{speaker_id}`](#patch-apijobsidspeakersspeaker_id) | 替說話者改名 |
| `PATCH` | [`/api/jobs/{id}/segments/{index}`](#patch-apijobsidsegmentsindex) | 修改一段字幕的文字 |
| `GET` | [`/api/jobs/{id}/export/{fmt}`](#get-apijobsidexportfmt) | 下載結果 |
| `POST` | [`/api/jobs/{id}/renders`](#post-apijobsidrenders) | 把字幕燒進原始影片 |
| `GET` | [`/api/renders/{id}`](#get-apirendersid) | 查詢燒錄進度 |
| `DELETE` | [`/api/renders/{id}`](#delete-apirendersid) | 取消燒錄 |
| `GET` | [`/api/renders/{id}/file`](#get-apirendersidfile) | 下載燒好字幕的影片 |
| `GET` | [`/api/voices`](#get-apivoices) | 語者庫清單 |
| `POST` | [`/api/voices`](#post-apivoices) | 記住說話者的聲音 |
| `DELETE` | [`/api/voices/{id}`](#delete-apivoicesid) | 從語者庫刪除 |

## 服務狀態與登入

### GET /api/health

**回應：** 200 `{"status": "ok"}`

### GET /metrics

給 Prometheus、VictoriaMetrics 這類監控系統定期抓取。不需要權杖：內容只有數量、秒數、版本與模型狀態，沒有檔名、逐字稿或錄音內容；但服務[開放其他電腦連線](deployment.md#讓其他電腦連線)時，連得到的人都看得到使用量。

監控系統抓取時用的主機名稱也要列在 `ASR_ALLOWED_HOSTS`，沒列入會回 400（見[設定](configuration.md#接受的主機名稱)）。例如 Prometheus 和 ListenMiao 在同一個 Docker 網路、用 `listenmiao:7860` 抓時，要把 `listenmiao` 加進去。

**回應：** 200，Prometheus 文字格式（`text/plain; version=0.0.4`）。`_total` 結尾的是計數，從服務啟動時的 0 開始累加，重新啟動後歸零；每個模型的計數一開始就列出。

| 指標 | 標籤 | 意義 |
| --- | --- | --- |
| `listenmiao_info` | `version` | 版本，值固定是 1 |
| `listenmiao_jobs` | `status`：`queued`、`running` | 排隊中與處理中的辨識工作數 |
| `listenmiao_job_queue_limit` | | 排隊上限（`ASR_MAX_QUEUE`） |
| `listenmiao_jobs_finished_total` | `model`、`status`：`succeeded`、`failed`、`cancelled` | 結束的辨識工作數 |
| `listenmiao_audio_seconds_total` | `model` | 成功的工作的音訊秒數 |
| `listenmiao_processing_seconds_total` | `model` | 成功的工作的辨識秒數，同 `GET /api/performance` 的 `processing_seconds`：只算辨識，不含分辨說話者與自動標點；除以音訊秒數就是每秒音訊要辨識幾秒 |
| `listenmiao_model_state` | `model`、`state` | 模型目前的狀態，放在 `state` 標籤，值固定是 1；狀態同 [`GET /api/config`](#get-apiconfig) 的 `models[].state` |
| `listenmiao_inference_running` | | 推論行程在執行是 1；還沒啟動或[閒置後結束](configuration.md#env)是 0 |
| `listenmiao_inference_memory_bytes` | | 推論行程使用的系統記憶體，不含顯示卡記憶體，顯示卡記憶體要另外用顯示卡的監控工具抓；推論行程沒有在執行時不列出 |
| `listenmiao_renders` | `status`：`queued`、`running` | 排隊中與處理中的燒錄字幕工作數 |
| `listenmiao_renders_finished_total` | `status`：`succeeded`、`failed`、`cancelled` | 結束的燒錄字幕工作數 |

### POST /api/session

**請求：** JSON `{"token": "<ASR_ACCESS_TOKEN 的值>"}`，權杖前後的空白與換行會先去掉。

**回應：**
- 204：設定登入 cookie，`HttpOnly`、`SameSite=Strict`、保留 30 天。網頁以 HTTP 開啟時叫 `breeze_asr_session`；以 HTTPS 開啟時叫 `__Host-breeze_asr_session` 並加上 `Secure`。每次登入都是新的隨機值，不是權杖本身，同一個瀏覽器原本的登入同時失效；服務只在 `ASR_DATA_DIR/sessions.json` 存它的雜湊與到期時間，重新啟動後仍然有效，改掉 `ASR_ACCESS_TOKEN` 後全部失效。
- 401：權杖不正確
- 403：輸入的是 `ASR_AGENT_TOKEN`，代理專用權杖不能登入網頁
- 404：服務沒有設定存取權杖（`ASR_ACCESS_TOKEN=off`）
- 411：請求缺少 `Content-Length` 或用了分段傳送
- 413：請求超過 4 KB；這個端點不需要權杖，所以還沒讀內容就拒絕
- 429：同一個來源位址一分鐘內權杖錯了 10 次（網頁登入與 `Authorization: Bearer` 合計），這一分鐘內這個位址的登入一律拒絕，連正確的權杖也一樣

### DELETE /api/session

讓這個瀏覽器的登入 cookie 在服務端失效並清掉 cookie；同一個 cookie 被複製到別處也一起失效。不需要權杖。

**回應：**
- 204：已登出；沒有登入時也一樣
- 404：服務沒有設定存取權杖（`ASR_ACCESS_TOKEN=off`）

### GET /api/sessions

**回應：**
- 200：`{"count": 2}`，目前登入中的瀏覽器數，包含送出這個請求的瀏覽器；服務不記錄是哪些裝置
- 404：服務沒有設定存取權杖（`ASR_ACCESS_TOKEN=off`）

### DELETE /api/sessions

讓送出這個請求的瀏覽器以外的登入全部在服務端失效。用 `Authorization: Bearer` 呼叫而沒有帶登入 cookie 時，所有瀏覽器都會登出。代理專用權杖不能用。

**回應：**
- 200：`{"count": 1}`，剩下幾個瀏覽器登入中
- 404：服務沒有設定存取權杖（`ASR_ACCESS_TOKEN=off`）

### POST /api/client-errors

網頁遇到未處理的 JavaScript 錯誤或上傳時連線中斷，用這個端點寫進 `listenmiao.log`；同一則錯誤每次開啟網頁只回報一次，最多 20 則。

**請求：** JSON `{"kind": "error", "message": "x is not defined", "source": "app.js:10:5"}`，三個欄位都必填。換行會併成一行，每欄只記前 1000 個字。

**回應：** 204；整個服務一分鐘超過 30 則時回 429（沒有內容），這則不會記錄。

## 設定與更新

### GET /api/config

**回應：** 200

| 欄位 | 說明 |
| --- | --- |
| `default_model` | 預設模型的 id |
| `models` | 每個模型的 `id`、`name`、`tagline`、`description`、`backend`（`local`／`remote`）、`hotwords`（是否支援熱詞）、`state`、`error`、`seconds_per_audio_second`。`state` 是 `waiting`、`downloading`、`converting`、`prepared`、`loading`、`ready`、`failed` |
| `hardware` | 調校狀態（`state`：`starting`、`tuning`、`ready`、`failed`、`not_needed`）、使用中的設定與實測紀錄 |
| `speakers` | 分辨說話者模型的狀態、`max_speakers`、`max_name_length`；沒有提供這個功能時是 `null` |
| `punctuation` | 標點模型的狀態（`state`：`downloading`、`ready`、`failed`）；沒有提供這個功能時是 `null` |
| `watch` | 監看資料夾的設定與狀態（`directory`、`model`、`speakers`、`punctuation`、`formats`、處理中的 `active`、已完成的 `processed`、`error`）；沒有監看時是 `null` |
| `formats` | 可匯出的格式 |
| `login` | 服務是否要求存取權杖（`ASR_ACCESS_TOKEN` 不是 `off`）；網頁依此決定要不要顯示「登出」 |
| `max_upload_mb`、`max_audio_seconds` | 上傳上限 |
| `max_text_length`、`max_hotwords_length` | 一段字幕、熱詞的字數上限 |
| `version` | `current`：服務的版本；`released`：CHANGELOG 記載的發布日期，找不到時是 `null` |

### GET /api/update

服務這時才連到 GitHub 查詢最新的正式版，平常不會連線。代理專用權杖不能用，回 403。

**回應：**
- 200：`current`、`latest`、`newer`（最新版是否比較新）、`published`、`url`（Release 頁面）、`how`（不能從網頁更新時的原因與做法：用 git 取得、Docker、不是由啟動腳本啟動；可以更新時是 `null`）
- 502：連不上 GitHub，或 GitHub 回應錯誤

### POST /api/update

記下更新要求後關閉服務，由啟動腳本下載新版、核對 SHA-256、換上新版的檔案並重裝套件，再重新啟動。過程與保留哪些檔案見[更新版本](deployment.md#更新版本)。

**回應：**
- 202：`{"restarting": true}`，服務隨即關閉
- 409：不能從網頁更新（原因同 `GET /api/update` 的 `how`），或還有辨識、燒錄工作在進行

## 硬體

### GET /api/performance

每次辨識成功都會記下一筆效能紀錄，存在 `ASR_DATA_DIR/performance.json`，保留最近 200 筆，重新啟動服務後還在。失敗或取消的工作不記錄；紀錄不含檔名與工作編號。

**回應：**
- 200：
  - `memory`：讀取當下的 `inference_bytes`（推論子行程使用的記憶體，子行程沒在執行時是 `null`，包括閒置超過 `ASR_MODEL_IDLE_SECONDS` 而結束的時候）、`available_bytes`、`total_bytes`（系統可用與全部的記憶體）
  - `runs`：辨識紀錄，最新的在前。每筆有 `finished_at`（Unix 秒）、`model`、`settings`（當時的推論設定，例如 `OpenVINO・GPU・int8`）、`audio_seconds`、`processing_seconds`（只算辨識，不含分辨說話者與自動標點）、`process_memory_bytes`、`available_memory_bytes`（辨識完成時推論子行程使用的、系統還能使用的記憶體）、`on_battery`（沒有電池或讀不到時是 `null`）。轉呼叫外部服務的模型，`settings` 與 `process_memory_bytes` 是 `null`

### POST /api/hardware/retune

重新偵測硬體，把預設模型重新轉成要實測的權重格式並實測（Core i7-9700 上約 7–9 分鐘，Core Ultra 7 155U 上約 7 分鐘），期間無法辨識。調校的做法見[運作方式](how-it-works.md#自動調校)。

**回應：**
- 202：新的調校狀態
- 409：還有工作在排隊或處理中，或正在調校中

### POST /api/hardware/settings

**請求：** JSON `{"label": "Intel(R) UHD Graphics 630 (iGPU)（OpenVINO GPU・int8）"}`，`label` 取自 `GET /api/config` 的 `hardware.tuning.candidates[].label`。

只能選實測時跑得起來的項目（錯誤率不合格的也可以選）。服務會依該項目量到的記憶體重新決定常駐模型數，寫回硬體設定檔，再重新啟動推論子行程；該格式已被調校清掉時，第一次使用會重新轉換。

**回應：**
- 202：新的硬體狀態
- 409：還有工作在排隊或處理中，或推論設定還沒就緒
- 422：設定檔沒有實測紀錄、找不到這個設定，或它實測時無法執行

## 詞彙表與熱詞

### GET /api/glossary

**回應：** 200 `{"hotwords": "…", "replacements": [{"find": "嗯，", "replace": ""}]}`，還沒存過時兩者都是空的。`glossary.json` 被手動改壞或服務讀不到時回 422，`detail` 說明原因。

### PUT /api/glossary

整份取代詞彙表，JSON 格式同上。

- 熱詞最多 1000 字。
- 取代規則最多 500 條；`find` 不可空白，`find` 與 `replace` 各最多 100 字；`replace` 可以是空字串（刪掉那段文字）；兩者相同的規則會略過。
- 連續空白與換行會合併成一個空格。

取代規則會自動套用到之後完成的辨識結果（在加標點之前）：每個位置只套清單裡第一條符合的規則，取代後的文字不會再被其他規則取代。已有的結果不受影響。

**回應：**
- 200：儲存後的詞彙表
- 422：格式不對

### POST /api/hotwords/count

**請求：** JSON `{"model": "MediaTek-Research/Breeze-ASR-25", "text": "與會者有王小明、陳美玲。"}`

**回應：**
- 200：`{"tokens": 15, "limit": 223}`。`tokens` 是熱詞的 token 數，`limit` 是這個模型能接受的上限（`max_target_positions` 的一半減一）
- 400：不支援的模型
- 422：這個模型轉呼叫外部服務，不支援熱詞

## 辨識工作

### GET /api/jobs

**回應：** 200 `{"jobs": [...]}`，最新的在前。每筆有 `id`、`model`、`filename`、`audio_seconds`、`status`、`stage`、`created_at`、`finished_at`，以及完成後的段數 `segments`（還沒完成是 `null`）。

### POST /api/jobs

**請求：** `multipart/form-data`

| 欄位 | 必填 | 說明 |
| --- | --- | --- |
| `model` | 是 | `models.json` 裡的模型 id |
| `speakers` | 是 | `off`（不分辨）、`auto`（自動判斷人數）或 2–`max_speakers` 的人數 |
| `punctuation` | 是 | `on` 或 `off`：辨識後自動加標點 |
| `hotwords` | 否 | 熱詞，例如「與會者有王小明、陳美玲，會中提到 Kubernetes。」；不給或空字串表示不用。最多 1000 字，且不可超過模型的 token 上限 |
| `file` | 是 | 音訊或影片檔。服務依內容判斷格式，只接受 WAV、W64、MP3、FLAC、Ogg（含 Opus）、Matroska／WebM、MP4／MOV／M4A、AAC、AMR、ASF（WMA、WMV）、AIFF、CAF、AVI、FLV、MPEG-PS、MPEG-TS、AC-3、E-AC-3、WavPack、APE，其他格式（例如播放清單）回 422 |

**回應：**
- 202：工作狀態（格式同 [`GET /api/jobs/{id}`](#get-apijobsid)），另多一個 `waveform`：整段音訊等分成 4000 格、每格的峰值（0–1），瀏覽器無法自行解碼時網頁用它畫波形
- 400：不支援的模型，`speakers`、`punctuation` 不合法，這個服務沒有提供要求的功能，或表單超過 4 個文字欄位、1 個檔案或單一文字欄位 64 KB
- 411：請求缺少 `Content-Length` 或用了分段傳送
- 413：檔案超過 `ASR_MAX_UPLOAD_MB`
- 422：無法解碼、音訊超過 `ASR_MAX_AUDIO_SECONDS`、熱詞太長，或轉呼叫外部服務的模型給了熱詞
- 503：排隊的工作已達 `ASR_MAX_QUEUE`

### GET /api/jobs/{id}

**回應：** 200，或 404（找不到或已過期）

| 欄位 | 說明 |
| --- | --- |
| `id`、`model`、`filename`、`audio_seconds` | 工作的基本資料 |
| `status` | `queued`、`running`、`succeeded`、`failed`、`cancelled` |
| `stage` | 處理中的階段：`preparing`、`loading`、`transcribing`、`punctuating`、`diarizing` |
| `speakers_mode` | 建立時的 `speakers` |
| `punctuation`、`hotwords` | 建立時是否自動加標點、使用的熱詞 |
| `created_at`、`finished_at` | Unix 時間 |
| `error` | 失敗原因 |
| `queue_position`、`jobs_ahead` | 只在排隊中出現 |
| `stage_elapsed_seconds` | 辨識或分辨說話者階段已經過的秒數 |
| `progress`、`estimated_seconds` | 辨識進度（0–1，OpenVINO 不提供）與預估總秒數（依自動調校實測與先前工作的平均速度），無法得知時為 `null` |
| `speakers_progress` | 分辨說話者的進度（0–1） |
| `result` | 完成後才有，見下表 |

`result` 的欄位：

| 欄位 | 說明 |
| --- | --- |
| `revision` | 結果的版本號，每次修改加一；[`PUT /api/jobs/{id}/transcript`](#put-apijobsidtranscript) 要帶上目前的值 |
| `text` | 完整文字 |
| `segments` | 每段的 `start`、`end`、`text`、`speaker`（說話者編號，例如 `S1`） |
| `speakers` | 每位說話者的 `id`、`name`、`seconds`、`voice_id`、`similarity` |
| `voiceprint_speakers` | 有聲紋、可以「記住聲音」的說話者編號，包括已被合併掉的（復原時會用到）；手動新增的說話者不在裡面 |
| `speakers_error` | 分辨說話者失敗的原因，字幕照常產生 |
| `punctuation_error` | 自動標點失敗的原因，字幕保留沒有標點的版本 |
| `audio_seconds`、`processing_seconds` | 音訊長度、處理花的秒數 |

不分辨說話者時，`speakers` 與每段的 `speaker` 是 `null`；分辨失敗或沒有偵測到說話聲音時也是，原因在 `speakers_error`。之後手動加上說話者（[`PUT …/transcript`](#put-apijobsidtranscript)），`speakers` 就變成陣列，`speakers_error` 仍保留轉錄時的原因。

### DELETE /api/jobs/{id}

排隊中的工作立即取消。處理中的工作會結束推論子行程再重新啟動，狀態稍後變成 `cancelled`。

**回應：**
- 200：工作狀態
- 404：找不到工作
- 409：工作已經結束

### PUT /api/jobs/{id}/transcript

網頁的改文字、改時間、分割、合併、刪除、改說話者、合併說話者、尋找取代與復原都送這個請求；只有「說話者」面板改名字用 [`PATCH …/speakers/{speaker_id}`](#patch-apijobsidspeakersspeaker_id)。

**請求：** JSON

```json
{
  "revision": 3,
  "segments": [{ "start": 0.0, "end": 4.24, "text": "那顯然這樣子的 attention 是有問題的", "speaker": "S1" }],
  "speakers": [{ "id": "S1", "name": "王小明", "voice_id": null, "similarity": null }]
}
```

- `revision` 必須等於目前結果的版本號，避免覆蓋在別的分頁做的修改。
- 最多 20000 段，依開始時間排序；每段的結束時間不可早於開始時間，而且在音訊長度內；時間取到百分之一秒。每段文字的規則同 [`PATCH …/segments/{index}`](#patch-apijobsidsegmentsindex)。
- `speakers` 是 `null` 時，每段的 `speaker` 也都是 `null`；`speakers` 是陣列時，每段的 `speaker` 必須在裡面。沒有分辨說話者的結果也可以送陣列，手動加上說話者；送 `null` 則拿掉全部說話者。
- 說話者 `id` 是 S 加數字，可以新增（例如把幾段改給新的說話者 `S5`）。新增的人沒有聲紋，不能「記住聲音」；新的編號不要用 `voiceprint_speakers` 裡的編號，否則會沿用那位說話者原本的聲紋。
- 沒有任何字幕的說話者會被移除（合併說話者就是把字幕都改給另一人），字幕全部刪光時 `speakers` 變成 `null`；每人的時間 `seconds` 依字幕重新計算。
- `voice_id` 是語者庫裡的人或 `null`；語者庫裡已經沒有的人（例如剛刪除）存成 `null`，復原刪除前的版本時不會失敗。

**回應：**
- 200：更新後的工作狀態
- 404：找不到工作
- 409：`revision` 不符
- 422：內容不合法；`segments` 與 `speakers` 各自只回報第一個格式錯誤

### PATCH /api/jobs/{id}/speakers/{speaker_id}

改名不會延長結果的保留時間；修改字幕才會從那時重新起算。

**請求：** JSON `{"name": "王小明"}`

**回應：**
- 200：更新後的工作狀態
- 404：找不到工作或說話者
- 422：名字空白或超過 40 字

### PATCH /api/jobs/{id}/segments/{index}

修改第 `index` 段（從 0 起算）的文字。連續空白與換行會合併成一個空格；時間不能改，要改時間、分割或合併用 [`PUT /api/jobs/{id}/transcript`](#put-apijobsidtranscript)。結果的 `text` 與之後下載的檔案都會用修改後的文字。

**請求：** JSON `{"text": "修正後的字幕"}`

**回應：**
- 200：更新後的工作狀態
- 404：找不到工作或這一段
- 422：空白或超過 500 字

### GET /api/jobs/{id}/export/{fmt}

以附件下載，檔名沿用上傳的檔名。`fmt` 是下列其中一種：

| 格式 | 內容 |
| --- | --- |
| `txt` | 純文字，同一人連續說的話併成一段 |
| `srt`、`vtt` | 字幕；說話者以「名字：」或 VTT 的 `<v 名字>` 標示 |
| `ass` | 字幕，字型取自 `ASR_SUBTITLE_FONT`，說話者名字放在 `Name` 欄位與文字前；畫布短邊 1080、比例跟送出辨識的影片相同（純音訊用 1920×1080），超出畫面寬度的句子事先斷成幾行（見[燒錄字幕](how-it-works.md#燒錄字幕)） |
| `md` | 逐字稿：檔名、長度、說話者清單，內文是 `[時:分:秒] **說話者**：…`，同一人連續的話併成一段、每段最長約 2 分鐘 |
| `docx` | Word 逐字稿，內容同 `md` |
| `json` | 每段的起訖秒數、文字、說話者；說話者清單 `speakers` 每人有 `id`、`name`、`seconds`、`voice_match`（名字是語者庫依聲音自動認出的時候是 `true`）與 `similarity`（這種情況的相似度 0–1，其他情況是 `null`） |

**回應：**
- 200：檔案內容
- 404：找不到工作，或不支援的格式
- 409：工作還沒有辨識結果

## 燒錄字幕

### POST /api/jobs/{id}/renders

把目前已儲存的字幕燒進影片畫面。輸出是 H.264／AAC 的 MP4，字幕樣式同 ASS 匯出，畫布與斷行依這次上傳的影片尺寸計算；一次燒一支，其他排隊。

**請求：** `multipart/form-data`，欄位 `file` 是這份字幕的原始影片，長度必須和辨識時的音訊相差 2 秒以內。

**回應：**
- 202：燒錄狀態 `{"id", "job_id", "status", "progress", "error", "filename", "created_at", "finished_at"}`
- 404：找不到工作
- 409：工作還沒有辨識結果
- 411：請求缺少 `Content-Length` 或用了分段傳送
- 413：檔案超過 `ASR_MAX_UPLOAD_MB`
- 422：檔案沒有影像（只有封面圖的音訊檔也算）、讀不到長度、長度不符，讀不到影格，或每秒像素數（寬 × 高 × 實際讀到的平均影格率，低於 24 時以 24 計算）超過 `ASR_MAX_RENDER_PIXELS`
- 503：排隊中與上傳中的燒錄工作已達 `ASR_MAX_QUEUE`

燒錄超過影片長度的 `ASR_RENDER_TIMEOUT_RATIO` 倍（再加 60 秒）還沒完成時中止，狀態變成 `failed`。燒好的影片最多保留 `ASR_MAX_QUEUE` 支，超過時刪除最舊的。

### GET /api/renders/{id}

燒好的影片和辨識結果一樣保留 `ASR_JOB_TTL_SECONDS`；服務重新啟動時會清掉。

**回應：**
- 200：燒錄狀態（欄位同上），`status` 是 `queued`、`running`、`cancelling`、`succeeded`、`failed`、`cancelled`，`progress` 是 0–1
- 404：找不到或已過期

### DELETE /api/renders/{id}

**回應：**
- 200：燒錄狀態
- 404：找不到
- 409：已經結束

### GET /api/renders/{id}/file

**回應：**
- 200：MP4 檔（附件），檔名是「原檔名-字幕.mp4」
- 206：帶 `Range` 標頭（例如 `bytes=0-1048575`）時只回傳那一段，播放器可以直接拖曳
- 404：找不到或已過期
- 409：還沒完成
- 416：`Range` 超出檔案大小

## 語者庫

### GET /api/voices

**回應：**
- 200：`{"voices": [...]}`，每筆有 `id`、`name`、`samples`、`outdated`、`created_at`、`updated_at`，不含聲紋本身
- 404：沒有提供分辨說話者

### POST /api/voices

把某個結果裡的說話者以目前的名字記進語者庫，同名的人會累加聲紋。

語者庫已有同名的人、而這段聲音卻比較像語者庫裡的另一個人時，先回 409 而不寫入，避免把別人的聲音混進去；確定是本人就帶 `"confirm": true` 再送一次。比較時不算同一場錄音裡其他說話者記下的聲紋。

**請求：** JSON `{"job_id": "…", "speaker_id": "S1"}`；可加 `"confirm": true`，沒帶就是 `false`

**回應：**
- 201：`{"voice": {"id", "name", "samples"}, "job": 更新後的工作狀態}`
- 404：找不到工作或說話者，或這位說話者沒有聲紋（手動新增的說話者，見 `voiceprint_speakers`）
- 409：這段聲音比較像語者庫裡的另一個人，`detail` 寫明是誰與兩邊的相似度；沒有寫入
- 422：說話者還是預設名字，請先取名

### DELETE /api/voices/{id}

**回應：**
- 200：刪除後的清單 `{"voices": [...]}`
- 404：語者庫裡沒有這個人

---

[← 運作方式](how-it-works.md) · [命令列、MCP 與 Skill →](cli.md)
