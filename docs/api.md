# API

[README](../README.md) · [部署](deployment.md) · [設定](configuration.md) · [運作方式](how-it-works.md) · **API** · [命令列、MCP 與 Skill](cli.md) · [效能實測](benchmarks.md) · [疑難排解](troubleshooting.md)

網頁用的就是這組 API。除了給監控系統抓取的 `/metrics`，所有路徑都在 `/api` 底下。完整規格是 [`openapi.yaml`](openapi.yaml)（OpenAPI 3.2，可匯入 Postman、Insomnia 等工具），含每個欄位、狀態碼與範例；服務執行時 `/api/openapi.json` 有 FastAPI 自動產生的簡略版。

**本頁**：[存取權杖](#存取權杖) · [帳號與權限](#帳號與權限) · [錯誤](#錯誤) · [一次完整的辨識](#一次完整的辨識) · [端點一覽](#端點一覽) · [服務狀態與登入](#服務狀態與登入) · [帳號與使用者](#帳號與使用者) · [設定與更新](#設定與更新) · [硬體](#硬體) · [詞彙表與熱詞](#詞彙表與熱詞) · [辨識工作](#辨識工作) · [燒錄字幕](#燒錄字幕) · [語者庫](#語者庫)

## 存取權杖

服務設定了[存取權杖](configuration.md#存取權杖)時，除了 `GET /api/health`、`GET /metrics`、`POST /api/service-proof`、`POST /api/session`、`DELETE /api/session` 與網頁的靜態檔案，每個請求都要帶權杖：

- 程式（curl、命令列工具、MCP server）：帶 `Authorization: Bearer <權杖>`。管理員用 `ASR_ACCESS_TOKEN`，其他使用者用自己的個人權杖。
- 瀏覽器：用 [`POST /api/session`](#post-apisession) 登入後靠 cookie，用 [`DELETE /api/session`](#delete-apisession) 登出。

同時帶了有效的登入 cookie 與 `Authorization` 時，以 cookie 的帳號為準。`ASR_ACCESS_TOKEN` 是 `off` 時，兩種都不用帶。

[代理專用權杖](configuration.md#代理專用權杖)是給 AI 代理用的第二組權杖，同樣放在 `Authorization: Bearer`。管理員的是 `.env` 的 `ASR_AGENT_TOKEN`，其他使用者用 [`POST /api/account/agent-token`](#post-apiaccountagent-token) 自己產生。它只能做這些事：

- `GET /api/update`、`GET /api/account`、`GET /api/users` 以外的所有 `GET`
- 送出辨識（`POST /api/jobs`）
- 計算熱詞（`POST /api/hotwords/count`）
- 替說話者改名（`PATCH /api/jobs/{id}/speakers/{speaker_id}`）
- 燒錄字幕（`POST /api/jobs/{id}/renders`）

其他請求（包括取消工作、取消燒錄、分享與登出其他瀏覽器）回 403 與 `{"detail": "代理專用權杖不能做這件事，請在網頁操作"}`，也不能用來登入網頁。

```bash
curl -H "Authorization: Bearer $ASR_ACCESS_TOKEN" http://127.0.0.1:7860/api/jobs
```

服務沒開時，這台電腦上其他帳號的程式可以占用同一個埠，收走你送出的權杖。自己寫程式時，先用 [`POST /api/service-proof`](#post-apiservice-proof) 確認對方認得你的權杖，再送出權杖；網頁、命令列工具、MCP server 與 Skill 的腳本都會先確認。

## 帳號與權限

持有 `ASR_ACCESS_TOKEN` 的人是唯一的管理員，`id` 是 `admin`、名稱是「管理員」，沒有密碼。其他使用者由管理員新增，見[多人使用](deployment.md#多人使用)。`ASR_ACCESS_TOKEN` 是 `off` 時沒有帳號，每個請求都是管理員；登入與[帳號與使用者](#帳號與使用者)的端點都回 404。

誰能對一個工作做什麼：

| 帳號 | 查看、匯出、燒錄字幕 | 取消 | 改字幕、替說話者改名、記住聲音、改分享設定 |
| --- | --- | --- | --- |
| 送出工作的人 | 可以 | 可以 | 可以 |
| 管理員 | 可以 | 可以 | 403 |
| 工作公開或分享給他的人 | 可以 | 403 | 403 |
| 其他人 | 404 | 404 | 404 |

- 看不到的工作和不存在的一樣回 404；看得到但不能改時回 403 與 `{"detail": "只有送出這個工作的人能修改它"}`。
- 代理專用權杖只看得到所屬帳號送出的、公開的與分享給這個帳號的工作；管理員的 `ASR_AGENT_TOKEN` 也不能看到所有工作。
- 燒錄工作只有送出燒錄的人與管理員能查詢、下載與取消。其他人回 404，即使看得到字幕來源的工作。
- 詞彙表每個帳號各有一份。語者庫由所有使用者共用，只有第一個記住那個聲音的人與管理員能刪除。
- 只有管理員能做：檢查更新與更新，重新調校，改用其他硬體設定，新增、重設與刪除使用者。`GET /api/performance` 只有管理員與 `ASR_AGENT_TOKEN` 能讀。其他人回 403 與 `{"detail": "只有管理員能做這件事"}`。

靠 cookie 登入的請求可以帶標頭 `X-ListenMiao-User`，值是畫面上這個帳號的 `id`（[`GET /api/config`](#get-apiconfig) 的 `user.id`），避免還開著的舊分頁用新的帳號做事。這個瀏覽器改用別的帳號登入後，服務回 401 與 `{"detail": "這個瀏覽器已經改用別的帳號登入，請重新登入"}`。沒有帶這個標頭，或用 `Authorization: Bearer` 時不檢查。

## 錯誤

錯誤回應是 `{"detail": "原因"}`。下面幾種每個端點都可能出現，各端點不再列出：

| 狀態碼 | 情況 |
| --- | --- |
| 400 | 路徑裡有控制字元（例如 `%0A`）。`Host` 標頭的主機名稱不在 `.env` 的 `ASR_ALLOWED_HOSTS` 裡：任何路徑都一樣，curl 等程式也是，見[設定](configuration.md#接受的主機名稱)。需要權杖的請求帶了一個以上的 `Authorization` 標頭：`{"detail": "請求只能帶一個 Authorization 標頭"}` |
| 401 | 沒有登入，或沒有帶正確的權杖：`{"detail": "需要存取權杖"}` 與 `WWW-Authenticate: Bearer`。登入的帳號和 [`X-ListenMiao-User`](#帳號與權限) 不同。請求內容傳完之前登出、換了權杖、被重設或帳號被刪除：`{"detail": "登入或權杖已經失效，請重新登入"}` |
| 403 | 來自其他網站的寫入（見下方）、代理專用權杖不能做的事，或帳號沒有[權限](#帳號與權限) |
| 408 | 請求內容傳得太慢（見下方），服務停止接收並關閉連線，請重新送出 |
| 411 | `POST`、`PUT`、`PATCH`、`DELETE` 用了分段傳送（`Transfer-Encoding`）；或 `POST /api/jobs`、`POST /api/jobs/{id}/renders`、`POST /api/session`、`POST /api/service-proof` 沒有帶 `Content-Length` |
| 413 | 請求內容超過上限，還沒讀內容就拒絕：`PUT /api/jobs/{id}/transcript` 約 20 MB，`POST /api/session` 與 `POST /api/service-proof` 4 KB，其他 JSON 請求約 1.3 MB；上傳檔案見各端點 |
| 422 | 欄位缺少或型別錯誤：`detail` 是陣列，每項有 `type`、`loc`、`msg`，不會回傳送來的值；數字欄位不接受 `NaN` 與 `Infinity` |
| 429 | 同一個來源位址一分鐘內權杖或密碼錯了 10 次（見下方） |
| 500 | 未預期的錯誤：`{"detail": "服務發生未預期的錯誤，原因記在服務日誌"}` |
| 503 | 同一個帳號同時送出的請求太多（見下方） |

403：瀏覽器從其他網站送來的 `POST`、`PUT`、`PATCH`、`DELETE` 會被拒絕。

- 有 `Sec-Fetch-Site` 標頭時，它是 `cross-site` 或 `same-site`。
- 瀏覽器以 http 從其他電腦開啟時不送這個標頭，改看 `Origin`：主機名稱與埠號和 `Host` 不同、是 `null` 或格式不對。
- curl 等不帶 `Origin` 的程式不受影響。

408：下面任何一種情況。

- 超過 60 秒沒有收到任何資料。
- 60 秒後平均每秒仍不到 1 KB。
- 超過總時限：一般請求 10 分鐘；上傳檔案依 `Content-Length` 以每秒 32 KB 計算，最少 10 分鐘、最多 6 小時。

429：網頁登入、`Authorization: Bearer`、`POST /api/service-proof` 與 `/api/account` 底下的 `current`，錯誤次數合計。

- 這一分鐘內，這個位址的這四種請求一律拒絕，連正確的權杖與密碼也一樣。
- 其他位址不受影響，已經登入的瀏覽器做其他事也不受影響。
- IPv6 以 /64 網段計算；用 127.0.0.1、::1 這類本機位址連進來的都算同一個。
- 服務在反向代理或 Docker 的連接埠轉送後面時，看到的來源位址可能都一樣。

503：同一個帳號同時最多處理下面三類請求，每類再讓 8 個排隊，更多的回 `{"detail": "這個帳號同時送出的請求太多，請等前面的處理完再試"}`。這類回應超過 60 秒沒有被收走時會中斷。

- 4 個上傳（`ASR_MAX_QUEUE` 不到 8 時是它的一半，至少 1 個）
- 1 個 `PUT /api/jobs/{id}/transcript`
- 4 個會讀寫整份逐字稿或語者庫清單的其他請求（查詢、修改與匯出工作、語者庫）

## 一次完整的辨識

```bash
curl -F model=MediaTek-Research/Breeze-ASR-25 -F speakers=auto -F punctuation=on -F file=@meeting.m4a http://127.0.0.1:7860/api/jobs
curl http://127.0.0.1:7860/api/jobs/<id>
curl -o meeting.srt http://127.0.0.1:7860/api/jobs/<id>/export/srt
```

送出後服務回 202 與工作編號。反覆查詢 `GET /api/jobs/{id}`，直到 `status` 是 `succeeded`、`failed` 或 `cancelled`；成功時用 `GET /api/jobs/{id}/export/{fmt}` 下載需要的格式。

## 端點一覽

| 方法 | 路徑 | 說明 |
| --- | --- | --- |
| `GET` | [`/api/health`](#get-apihealth) | 服務是否正常運作 |
| `GET` | [`/metrics`](#get-metrics) | 給監控系統抓取的指標 |
| `POST` | [`/api/service-proof`](#post-apiservice-proof) | 送出權杖之前，確認這個服務認得它 |
| `POST` | [`/api/session`](#post-apisession) | 用權杖或帳號與密碼登入網頁 |
| `DELETE` | [`/api/session`](#delete-apisession) | 登出網頁 |
| `GET` | [`/api/sessions`](#get-apisessions) | 自己的帳號目前有幾個瀏覽器登入中 |
| `DELETE` | [`/api/sessions`](#delete-apisessions) | 登出其他瀏覽器 |
| `POST` | [`/api/client-errors`](#post-apiclient-errors) | 網頁回報錯誤到日誌 |
| `GET` | [`/api/account`](#get-apiaccount) | 自己的帳號 |
| `PUT` | [`/api/account/password`](#put-apiaccountpassword) | 設定或更改自己的密碼 |
| `POST` | [`/api/account/token`](#post-apiaccounttoken) | 換新自己的權杖 |
| `POST` | [`/api/account/agent-token`](#post-apiaccountagent-token) | 產生自己的代理專用權杖 |
| `DELETE` | [`/api/account/agent-token`](#delete-apiaccountagent-token) | 停用自己的代理專用權杖 |
| `GET` | [`/api/users`](#get-apiusers) | 使用者清單 |
| `POST` | [`/api/users`](#post-apiusers) | 新增使用者（管理員） |
| `POST` | [`/api/users/{id}/reset`](#post-apiusersidreset) | 重設使用者的登入（管理員） |
| `DELETE` | [`/api/users/{id}`](#delete-apiusersid) | 刪除使用者（管理員） |
| `GET` | [`/api/config`](#get-apiconfig) | 模型、硬體與各項功能的狀態，匯出格式與上限 |
| `GET` | [`/api/update`](#get-apiupdate) | 檢查有沒有新版（管理員） |
| `POST` | [`/api/update`](#post-apiupdate) | 關閉服務並更新到最新版（管理員） |
| `GET` | [`/api/performance`](#get-apiperformance) | 目前的記憶體與最近的辨識效能（管理員） |
| `POST` | [`/api/hardware/retune`](#post-apihardwareretune) | 重新調校（管理員） |
| `POST` | [`/api/hardware/settings`](#post-apihardwaresettings) | 改用另一個實測過的設定（管理員） |
| `GET` | [`/api/glossary`](#get-apiglossary) | 讀取自己的詞彙表（熱詞與取代規則） |
| `PUT` | [`/api/glossary`](#put-apiglossary) | 儲存自己的詞彙表 |
| `POST` | [`/api/hotwords/count`](#post-apihotwordscount) | 計算熱詞的 token 數與上限 |
| `GET` | [`/api/jobs`](#get-apijobs) | 列出看得到的工作 |
| `POST` | [`/api/jobs`](#post-apijobs) | 建立辨識工作 |
| `GET` | [`/api/jobs/{id}`](#get-apijobsid) | 查詢工作狀態與結果 |
| `DELETE` | [`/api/jobs/{id}`](#delete-apijobsid) | 取消排隊中或處理中的工作 |
| `PUT` | [`/api/jobs/{id}/sharing`](#put-apijobsidsharing) | 設定誰看得到這個工作 |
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

給 Prometheus、VictoriaMetrics 這類監控系統定期抓取，不需要權杖。內容只有數量、秒數、版本、模型狀態，以及處理中的工作的階段、進度與音訊長度，沒有檔名、使用者、逐字稿或錄音內容；但服務[開放其他電腦連線](deployment.md#讓其他電腦連線)時，連得到的人都看得到使用量。

監控系統抓取時用的主機名稱也要列在 `ASR_ALLOWED_HOSTS`，否則回 400（見[設定](configuration.md#接受的主機名稱)）。例如 Prometheus 和 ListenMiao 在同一個 Docker 網路、用 `listenmiao:7860` 抓時，要把 `listenmiao` 加進去。

**回應：** 200，Prometheus 文字格式（`text/plain; version=0.0.4`）。`_total` 結尾的是計數，從服務啟動時的 0 開始累加，重新啟動後歸零；每個模型的計數一開始就列出。

| 指標 | 標籤 | 意義 |
| --- | --- | --- |
| `listenmiao_info` | `version` | 版本，值固定是 1 |
| `listenmiao_jobs` | `status`：`queued`、`running` | 排隊中與處理中的辨識工作數 |
| `listenmiao_job_queue_limit` | | 排隊上限（`ASR_MAX_QUEUE`） |
| `listenmiao_jobs_started_total` | | 離開佇列、開始處理的辨識工作數 |
| `listenmiao_job_wait_seconds_total` | | 開始處理的工作排隊等了幾秒；除以 `listenmiao_jobs_started_total` 就是平均等待 |
| `listenmiao_running_job_stage` | `stage` | 處理中的工作在哪個階段，值固定是 1；沒有工作在處理時，`listenmiao_running_job_` 開頭的都不列出 |
| `listenmiao_running_job_seconds` | | 處理中的工作從離開佇列到現在的秒數 |
| `listenmiao_running_job_stage_seconds` | | 處理中的工作在目前階段的秒數 |
| `listenmiao_running_job_audio_seconds` | | 處理中的工作的音訊秒數 |
| `listenmiao_running_job_progress_ratio` | `part`：`transcription`、`speakers` | 辨識與分辨說話者的進度，0 到 1；沒有回報進度的部分不列出，用 OpenVINO 辨識時沒有 `transcription` |
| `listenmiao_jobs_finished_total` | `model`、`status`：`succeeded`、`failed`、`cancelled` | 結束的辨識工作數 |
| `listenmiao_audio_seconds_total` | `model` | 成功的工作的音訊秒數 |
| `listenmiao_processing_seconds_total` | `model` | 成功的工作的辨識秒數，不含分辨說話者與自動標點；除以音訊秒數就是每秒音訊要辨識幾秒 |
| `listenmiao_job_seconds_total` | `model` | 成功的工作從離開佇列到完成的秒數，含載入模型、自動標點與等待分辨說話者 |
| `listenmiao_job_stages_total` | `stage`：`starting`、`preparing`、`loading`、`transcribing`、`punctuating`、`diarizing` | 成功的工作經過各階段的次數；`loading` 是有工作等模型載入的次數 |
| `listenmiao_job_stage_seconds_total` | `stage` | 成功的工作在各階段的秒數，加起來等於 `listenmiao_job_seconds_total`。`starting` 是開始處理到第一個階段之前，含重新啟動閒置後結束的推論行程；分辨說話者和辨識同時開始，`diarizing` 只算其他階段做完後還要等的時間 |
| `listenmiao_model_state` | `model`、`state` | 模型目前的狀態，值固定是 1；`state` 同 [`GET /api/config`](#get-apiconfig) 的 `models[].state` |
| `listenmiao_inference_running` | | 推論行程在執行是 1；還沒啟動或[閒置後結束](configuration.md#env)是 0 |
| `listenmiao_inference_memory_bytes` | | 推論行程使用的系統記憶體，沒有在執行時不列出；不含顯示卡記憶體，要另外用顯示卡的監控工具抓 |
| `listenmiao_renders` | `status`：`queued`、`running` | 排隊中與處理中的燒錄字幕工作數 |
| `listenmiao_renders_finished_total` | `status`：`succeeded`、`failed`、`cancelled` | 結束的燒錄字幕工作數 |

### POST /api/service-proof

送出權杖之前，先確認這個埠上的程式是自己的 ListenMiao。這個請求不需要權杖，也不會把權杖送出去：

1. `secret` 是權杖去掉前後空白後的 SHA-256，寫成小寫十六進位字串。
2. `key` 是以 `secret` 為金鑰，對文字 `listenmiao-proof-key` 算的 HMAC-SHA256；`nonce` 是每次重新產生的隨機字串。兩個一起送出。
3. 自己以 `secret` 為金鑰，對文字 `listenmiao-proof-answer:<nonce>` 算 HMAC-SHA256，和回應的 `proof` 相同，才送出權杖。

網頁沒有權杖可以算，改用 [`GET /api/config`](#get-apiconfig) 給的 `service`（還沒登入時在 401 的回應裡）：原樣送出 `key` 與 `nonce`，回應的 `proof` 和拿到的相同就是同一個服務。回應另外帶 `next`，是下一次要用的 `nonce` 與 `proof`；沒有收到正確的回應時，才再用同一組。

不認得的 `key` 也算[輸錯一次權杖](#錯誤)；網頁用的 `key`（`page:` 開頭）不計入，也不受限制。拿到 `key` 的假服務可以離線猜權杖，所以權杖要用隨機產生的字串。

**請求：** JSON `{"key": "<十六進位>", "nonce": "<隨機字串>"}`

**回應：**
- 200：`{"proof": "<十六進位>"}`
- 404：不認得這組權杖，或 `ASR_ACCESS_TOKEN` 是 `off`
- 503：服務正在關閉

### POST /api/session

**請求：** JSON，兩種擇一，不能同時給：

- `{"token": "<權杖>"}`：管理員用 `ASR_ACCESS_TOKEN` 的值，其他人用自己的個人權杖。前後的空白與換行會先去掉。
- `{"name": "<帳號>", "password": "<密碼>"}`：用 [`PUT /api/account/password`](#put-apiaccountpassword) 設定過密碼的使用者；管理員沒有密碼。帳號不分大小寫；密碼分大小寫，前後的空白也算，全形與半形英數視為相同。

**回應：**
- 204：設定登入 cookie
  - 屬性是 `HttpOnly`、`SameSite=Strict`，保留 30 天。
  - 網頁以 HTTP 開啟時叫 `breeze_asr_session`；以 HTTPS 開啟時叫 `__Host-breeze_asr_session` 並加上 `Secure`。
  - 服務看得出是 HTTPS 的請求（`Origin` 是 `https://`，或 [`FORWARDED_ALLOW_IPS`](configuration.md#反向代理的來源位址) 列出的代理說是 HTTPS）只認 `__Host-` 開頭的名稱。
  - 同名的 cookie 帶了兩個不同的值時，兩個都不採用。
  - 每次登入都是新的隨機值，不是權杖本身；同一個瀏覽器原本的登入同時失效。
  - 服務只在 `ASR_DATA_DIR/sessions.json` 存它的雜湊、使用者編號與到期時間。重新啟動後仍然有效，改掉 `ASR_ACCESS_TOKEN` 後全部失效。
- 401：權杖不正確，或帳號或密碼不正確（帳號不存在、還沒設定密碼也是同一則訊息）
- 403：輸入的是代理專用權杖
- 404：`ASR_ACCESS_TOKEN` 是 `off`
- 422：不是上面兩種其中之一
- 429：同一個來源位址[錯太多次](#錯誤)；或同一個帳號一小時內密碼錯了 50 次（不分來源位址），暫時只能用權杖登入。不存在的帳號另外計算，不會影響真正的帳號
- 503：服務同時最多檢查 2 個密碼、再讓 4 個排隊，排隊滿了或排了 10 秒還沒輪到。請稍後再試，或改用權杖登入

### DELETE /api/session

讓這個瀏覽器的登入 cookie 在服務端失效並清掉 cookie；同一個 cookie 被複製到別處也一起失效。

**回應：**
- 204：已登出；沒有登入時也一樣
- 404：`ASR_ACCESS_TOKEN` 是 `off`

### GET /api/sessions

**回應：**
- 200：`{"count": 2}`，自己的帳號登入中的瀏覽器數，包含送出這個請求的瀏覽器；服務不記錄是哪些裝置
- 404：`ASR_ACCESS_TOKEN` 是 `off`

### DELETE /api/sessions

讓自己的帳號在其他瀏覽器的登入全部在服務端失效，別人的登入不受影響。代理專用權杖不能用。

- 送出請求的瀏覽器會換發新的登入 cookie，原本的 cookie 被複製到別處也一起失效。
- 用 `Authorization: Bearer` 呼叫而沒有帶登入 cookie 時，自己的所有瀏覽器都會登出。

**回應：**
- 200：`{"count": 1}`，剩下幾個瀏覽器登入中
- 404：`ASR_ACCESS_TOKEN` 是 `off`

### POST /api/client-errors

網頁遇到未處理的 JavaScript 錯誤或上傳時連線中斷，用這個端點寫進 `listenmiao.log`。同一則錯誤每次開啟網頁只回報一次，最多 20 則。

**請求：** JSON `{"kind": "error", "message": "x is not defined", "source": "app.js:10:5"}`，三個欄位都必填。換行會併成一行，每欄只記前 1000 個字。

**回應：** 204；整個服務一分鐘超過 30 則時回 429（沒有內容），這則不會記錄。

## 帳號與使用者

這一節的端點都不能用代理專用權杖（403）；`ASR_ACCESS_TOKEN` 是 `off` 時都回 404。

使用者有 `id`（16 個十六進位字元）與 `name`（登入用的帳號），存在 `ASR_DATA_DIR/users.json`。權杖只存 SHA-256 雜湊、密碼只存 scrypt 雜湊，所以新的權杖只在產生它的那個回應裡出現一次。

需要 `current` 的請求要填目前的密碼或個人權杖，確認是本人：

- 403：填錯，`{"detail": "目前的密碼或權杖不正確"}`，也計入[錯誤次數](#錯誤)。
- 429：錯太多次。只有這個帳號的密碼錯太多次時，填正確的權杖仍然可以用。
- 503：密碼檢查太忙，同[登入](#post-apisession)。
- 409：沒有寫入。送出請求的是管理員，權杖在 `.env` 設定；或確認之後、寫入之前，密碼或權杖被別的請求改掉（例如管理員按了重設）。

### GET /api/account

**回應：** 200

| 欄位 | 說明 |
| --- | --- |
| `id`、`name` | 自己的使用者編號與帳號；管理員是 `admin` 與「管理員」 |
| `admin` | 是否是管理員 |
| `has_password` | 是否設定了密碼；管理員一律是 `false` |
| `has_agent_token` | 是否有代理專用權杖；管理員是有沒有設定 `ASR_AGENT_TOKEN` |

### PUT /api/account/password

設定後可以用帳號與密碼登入網頁。這個帳號在其他瀏覽器的登入全部失效，送出請求的瀏覽器換發新的登入 cookie。

- 第一次設定密碼：個人權杖與代理專用權杖都不變。
- 更改原有的密碼：代理專用權杖失效。`current` 填舊密碼時，個人權杖也換成新的；填權杖時，個人權杖不變。

**請求：** JSON `{"current": "<目前的密碼或權杖>", "password": "<新密碼>"}`

**回應：**
- 200：`{"token": null, "shared_jobs": 0}`
  - `token` 是換新的個人權杖，只出現這一次；沒有換時是 `null`。
  - `shared_jobs` 是自己還公開或分享給別人的工作數。改密碼不會取消分享，帳號被別人用過時請檢查。
- 403、409、429、503：見本節開頭
- 422：密碼不到 12 個字元、超過 128 個字元、包含自己的帳號（帳號不到 3 個字時不檢查），或很容易被猜到（規則同[存取權杖](configuration.md#存取權杖)的警告）
- 500：存不進磁碟，密碼與權杖都沒有變，但這個帳號在其他瀏覽器的登入已經失效；送出請求的瀏覽器一樣換發新的登入 cookie

### POST /api/account/token

產生新的個人權杖。原本的權杖與代理專用權杖立即失效，這個帳號在其他瀏覽器的登入也全部失效，送出請求的瀏覽器換發新的登入 cookie。`current` 填權杖時，原本的密碼也會移除，要用密碼登入請重新設定；填密碼時，密碼不變。

**請求：** JSON `{"current": "<目前的密碼或權杖>"}`

**回應：**
- 200：`{"token": "<新的權杖>", "password_removed": true, "shared_jobs": 0}`，權杖有 43 個字元；`password_removed` 是原本的密碼有沒有移除，`shared_jobs` 同 [`PUT /api/account/password`](#put-apiaccountpassword)
- 403、409、429、500、503：同 [`PUT /api/account/password`](#put-apiaccountpassword)

### POST /api/account/agent-token

產生自己的代理專用權杖，能做的事見[存取權杖](#存取權杖)。每個帳號只有一組，原本的立即失效；個人權杖、密碼與瀏覽器的登入不變。

**請求：** 同 [`POST /api/account/token`](#post-apiaccounttoken)

**回應：**
- 200：`{"token": "<新的權杖>"}`，43 個字元
- 403、409、429、503：見本節開頭

### DELETE /api/account/agent-token

停用自己的代理專用權杖，不用填 `current`。

**回應：**
- 204：已停用；沒有代理專用權杖時也一樣
- 409：送出請求的是管理員，請改 `.env` 的 `ASR_AGENT_TOKEN`

### GET /api/users

**回應：** 200 `{"users": [...]}`，管理員以外的使用者，依新增的先後排列。每筆有 `id` 與 `name`；管理員還看得到 `created_at`（Unix 秒）、`has_password`、`has_agent_token`。每位登入的使用者都能讀，用來選[分享](#put-apijobsidsharing)的對象。

### POST /api/users

只有管理員能用。

**請求：** JSON `{"name": "陳美玲"}`。帳號最多 32 個字，全形英數會轉成半形，連續空白合併成一個空格；不能和別人相同（不分大小寫），也不能是 `admin` 或「管理員」。

**回應：**
- 201：`{"user": {"id", "name", "created_at", "has_password", "has_agent_token"}, "token": "<這個人的權杖>"}`，請把權杖交給對方
- 422：帳號空白、太長或已經有人用，或已達 200 位使用者

### POST /api/users/{id}/reset

只有管理員能用，給忘記密碼或弄丟權杖的人，不用帶內容。原本的權杖、密碼與代理專用權杖都失效，這個人的所有瀏覽器都要重新登入；工作、詞彙表與分享設定不變。

**回應：**
- 200：格式同 [`POST /api/users`](#post-apiusers)，`token` 是新的權杖；另外有 `shared_jobs`，是這個人還公開或分享給別人的工作數
- 404：找不到這位使用者

### DELETE /api/users/{id}

只有管理員能用，無法復原。

- 立即失效：這個人的權杖與登入。
- 一起刪除：工作（處理中的會先取消）、逐字稿、燒好的影片與詞彙表。
- 留下：他記住的聲音留在共用的語者庫，之後只有管理員能刪除。

**回應：**
- 200：刪除後的清單，格式同 [`GET /api/users`](#get-apiusers)。有兩種檔案刪不掉時也回 200：
  - 燒好的影片（例如正在下載）：服務在背景重試到刪除為止。
  - 處理中工作的錄音：只記在日誌，下次啟動服務時刪除。
- 404：找不到這位使用者
- 500：登入紀錄、排隊中工作的錄音、逐字稿或詞彙表刪不掉；使用者還留在清單裡，可以再刪一次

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
| `watch` | 監看資料夾的設定與狀態（`directory`、`model`、`speakers`、`punctuation`、`formats`、處理中的 `active`、已完成的 `processed`、`error`）；沒有監看，或不是管理員與 `ASR_AGENT_TOKEN` 送出的請求時是 `null` |
| `formats` | 可匯出的格式 |
| `login` | 服務是否要求存取權杖 |
| `service` | 網頁送出權杖、密碼或登入 cookie 之前[確認服務](#post-apiservice-proof)用的 `key`、`nonce`、`proof`；沒有登入時，401 的回應也有這一項。不要求存取權杖，或請求用的是代理專用權杖時是 `null` |
| `user` | 送出請求的帳號：`id`、`name`、`admin`（能不能做管理員的事）。用 `ASR_AGENT_TOKEN` 時 `id` 是 `admin`，但 `admin` 是 `false` |
| `sharing` | 除了自己與管理員，還有沒有其他使用者 |
| `max_upload_mb`、`max_audio_seconds` | 上傳上限 |
| `max_text_length`、`max_hotwords_length` | 一段字幕、熱詞的字數上限 |
| `version` | `current`：服務的版本；`released`：CHANGELOG 記載的發布日期，找不到時是 `null` |

### GET /api/update

呼叫時才連到 GitHub 查詢最新的正式版，平常不會連線。查到的結果沿用 10 分鐘，失敗的沿用 60 秒。只有管理員能用。

**回應：**
- 200：`current`、`latest`、`newer`（最新版是否比較新）、`published`、`url`（Release 頁面）、`how`（不能從網頁更新時的原因與做法：用 git 取得、Docker、不是由啟動腳本啟動；可以更新時是 `null`）
- 502：連不上 GitHub、GitHub 回應錯誤，或另一個檢查還在進行

### POST /api/update

記下更新要求後關閉服務，由啟動腳本下載新版、核對 SHA-256、換上新版的檔案並重裝套件，再重新啟動。過程與保留哪些檔案見[更新版本](deployment.md#更新版本)。只有管理員能用。

**回應：**
- 202：`{"restarting": true}`，服務隨即關閉
- 409：不能從網頁更新（原因同 `GET /api/update` 的 `how`），或還有上傳、辨識、燒錄在進行

## 硬體

### GET /api/performance

每次辨識成功都會記下一筆效能紀錄，存在 `ASR_DATA_DIR/performance.json`，保留最近 200 筆，重新啟動服務後還在。辨識完成前失敗或取消的工作不記錄；紀錄不含檔名與工作編號。只有管理員與 `ASR_AGENT_TOKEN` 能讀。

**回應：**
- 200：
  - `memory`：讀取當下的記憶體。
    - `inference_bytes`：推論子行程使用的；子行程沒在執行（包括閒置超過 `ASR_MODEL_IDLE_SECONDS` 而結束）時是 `null`
    - `available_bytes`、`total_bytes`：系統可用與全部的
  - `runs`：辨識紀錄，最新的在前。轉呼叫外部服務的模型，`settings` 與 `process_memory_bytes` 是 `null`。
    - `finished_at`：Unix 秒
    - `model`、`settings`：模型與當時的推論設定，例如 `OpenVINO・GPU・int8`
    - `audio_seconds`、`processing_seconds`：音訊與辨識的秒數，不含分辨說話者與自動標點
    - `process_memory_bytes`、`available_memory_bytes`：辨識完成時推論子行程使用的、系統還能使用的記憶體
    - `on_battery`：是否用電池；沒有電池或讀不到時是 `null`

### POST /api/hardware/retune

重新偵測硬體，把預設模型轉成要實測的權重格式並實測（Core i7-9700 上約 7–9 分鐘，Core Ultra 7 155U 上約 7 分鐘），期間無法辨識。做法見[運作方式](how-it-works.md#自動調校)。只有管理員能用。

**回應：**
- 202：新的調校狀態
- 409：還有工作在排隊或處理中，或正在調校中

### POST /api/hardware/settings

**請求：** JSON `{"label": "Intel(R) UHD Graphics 630 (iGPU)（OpenVINO GPU・int8）"}`，`label` 取自 `GET /api/config` 的 `hardware.tuning.candidates[].label`。

只有管理員能用。只能選實測時跑得起來的項目，錯誤率不合格的也可以選。服務依該項目量到的記憶體重新決定常駐模型數，寫回硬體設定檔，再重新啟動推論子行程；該格式已被調校清掉時，第一次使用會重新轉換。

**回應：**
- 202：新的硬體狀態
- 409：還有工作在排隊或處理中，或推論設定還沒就緒
- 422：設定檔沒有實測紀錄、找不到這個設定，或它實測時無法執行

## 詞彙表與熱詞

### GET /api/glossary

讀取自己的詞彙表。管理員的存在 `ASR_DATA_DIR/glossary.json`，其他使用者的存在 `ASR_DATA_DIR/glossaries/<使用者編號>.json`。

**回應：** 200 `{"hotwords": "…", "replacements": [{"find": "嗯，", "replace": ""}]}`，還沒存過時兩者都是空的。檔案被手動改壞或服務讀不到時回 422，`detail` 說明原因。

### PUT /api/glossary

整份取代自己的詞彙表，JSON 格式同上。

- 熱詞最多 1000 字。
- 取代規則最多 500 條；`find` 不可空白，`find` 與 `replace` 各最多 100 字；`replace` 可以是空字串（刪掉那段文字）；兩者相同的規則會略過。
- 連續空白與換行會合併成一個空格。

取代規則會自動套用到這個帳號之後完成的辨識結果（在加標點之前），已有的結果不受影響。每個位置只套清單裡第一條符合的規則，取代後的文字不會再被其他規則取代。監看資料夾的工作用管理員的詞彙表。

**回應：**
- 200：儲存後的詞彙表
- 422：格式不對

### POST /api/hotwords/count

**請求：** JSON `{"model": "MediaTek-Research/Breeze-ASR-25", "text": "與會者有王小明、陳美玲。"}`

**回應：**
- 200：`{"tokens": 15, "limit": 223}`。`tokens` 是熱詞的 token 數，`limit` 是這個模型能接受的上限（`max_target_positions` 的一半減一）
- 400：不支援的模型
- 422：熱詞超過 1000 字，或這個模型轉呼叫外部服務，不支援熱詞

## 辨識工作

### GET /api/jobs

**回應：** 200 `{"jobs": [...]}`，[看得到的工作](#帳號與權限)，最新的在前。

每筆有 `id`、`model`、`filename`、`audio_seconds`、`status`、`stage`、`created_at`、`finished_at`，以及：

- `segments`：完成後的段數，還沒完成是 `null`
- `owner`：送出的人（`id`、`name`）；`mine`：是不是自己的工作
- `shared`：是不是公開或分享給別人；別人的工作只有管理員看得到，其他人一律是 `false`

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
- 202：工作狀態，格式同 [`GET /api/jobs/{id}`](#get-apijobsid)。另多一個 `waveform`：整段音訊等分成 4000 格、每格的峰值（0–1），供網頁在瀏覽器無法解碼時畫波形
- 400：不支援的模型，`speakers`、`punctuation` 不合法，這個服務沒有提供要求的功能，或表單超過 4 個文字欄位、1 個檔案或單一文字欄位 64 KB
- 413：檔案超過 `ASR_MAX_UPLOAD_MB`
- 422：無法解碼、音訊超過 `ASR_MAX_AUDIO_SECONDS`、熱詞太長，或轉呼叫外部服務的模型給了熱詞
- 503：排隊中與上傳中的工作已達 `ASR_MAX_QUEUE`（所有使用者合計），讀取內容之前就檢查；或等解碼等了 15 分鐘還沒輪到

### GET /api/jobs/{id}

**回應：** 200，或 404（找不到、看不到或已過期）

| 欄位 | 說明 |
| --- | --- |
| `id`、`model`、`filename`、`audio_seconds` | 工作的基本資料 |
| `status` | `queued`、`running`、`succeeded`、`failed`、`cancelled` |
| `stage` | 處理中的階段：`preparing`、`loading`、`transcribing`、`punctuating`、`diarizing` |
| `speakers_mode` | 建立時的 `speakers` |
| `punctuation` | 建立時是否自動加標點 |
| `hotwords` | 使用的熱詞，空字串表示沒有用；只有送出工作的人與管理員看得到，其他人看到的是 `null` |
| `owner`、`mine` | 送出工作的人（`id`、`name`）、是不是自己的工作；`mine` 是 `false` 時不能修改 |
| `sharing` | 分享設定：`public`（是否公開給所有使用者）與 `users`（指定的人，每位有 `id`、`name`）；誰看得到同 `hotwords` |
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

不分辨說話者時，`speakers` 與每段的 `speaker` 是 `null`；分辨失敗或沒有偵測到說話聲音時也是，原因在 `speakers_error`。之後手動加上說話者（[`PUT …/transcript`](#put-apijobsidtranscript)），`speakers` 就變成陣列，`speakers_error` 仍保留。

### DELETE /api/jobs/{id}

送出工作的人與管理員能取消。

- 排隊中：立即取消。
- 正在辨識：結束推論子行程再重新啟動，狀態稍後變成 `cancelled`。
- 自動標點或分辨說話者階段：只結束那個子行程，狀態稍後變成 `cancelled`。

**回應：**
- 200：工作狀態
- 404：找不到工作
- 409：工作已經結束

### PUT /api/jobs/{id}/sharing

整份取代分享設定，只有送出工作的人能用。排隊中、處理中與已結束的工作都能設定；不會改變 `revision`，也不會延長保留時間。

**請求：** JSON `{"public": false, "users": ["a17f3c5e9b20d864"]}`，兩個欄位都必填

- `public` 是 `true` 時，這個服務的所有使用者登入後都看得到。
- `users` 是分享對象的編號，取自 [`GET /api/users`](#get-apiusers)，`public` 是 `true` 時也會照樣存起來。自己的編號會略過；不能放管理員，他本來就看得到。

**回應：**
- 200：更新後的工作狀態
- 404：找不到工作
- 422：有不存在的使用者，或超過 200 人

### PUT /api/jobs/{id}/transcript

用整份字幕取代結果，只有送出工作的人能用。網頁的改文字、改時間、分割、合併、刪除、改說話者、合併說話者、尋找取代與復原都送這個請求；只有「說話者」面板改名字用 [`PATCH …/speakers/{speaker_id}`](#patch-apijobsidspeakersspeaker_id)。

**請求：** JSON

```json
{
  "revision": 3,
  "segments": [{ "start": 0.0, "end": 4.24, "text": "那顯然這樣子的 attention 是有問題的", "speaker": "S1" }],
  "speakers": [{ "id": "S1", "name": "王小明", "voice_id": null, "similarity": null }]
}
```

- `revision` 必須等於目前結果的版本號，避免覆蓋別的分頁做的修改。
- `segments` 最多 20000 段，依開始時間排序。每段的結束時間不可早於開始時間，而且在音訊長度內；時間取到百分之一秒。文字的規則同 [`PATCH …/segments/{index}`](#patch-apijobsidsegmentsindex)。
- `speakers` 是 `null` 時，每段的 `speaker` 也都是 `null`；是陣列時，每段的 `speaker` 必須在裡面。沒有分辨說話者的結果也可以送陣列，手動加上說話者；送 `null` 則拿掉全部說話者。
- 說話者最多 200 位，`id` 是 S 加數字，可以新增（例如把幾段改給新的說話者 `S5`）。
  - 新增的人沒有聲紋，不能「記住聲音」。
  - 新的編號不要用 `voiceprint_speakers` 裡的編號，否則會沿用那位說話者原本的聲紋。
- 沒有任何字幕的說話者會被移除（合併說話者就是把字幕都改給另一人），字幕全部刪光時 `speakers` 變成 `null`。每人的時間 `seconds` 依字幕重新計算。
- `voice_id` 是語者庫裡的人或 `null`。語者庫已經沒有這個人（例如剛刪除），或 `name` 和語者庫裡的名字不同時，`voice_id` 與 `similarity` 都存成 `null`，所以復原刪除前的版本時不會失敗。

**回應：**
- 200：更新後的工作狀態
- 404：找不到工作，或還沒有辨識結果
- 409：`revision` 不符
- 422：內容不合法；`segments` 與 `speakers` 各自只回報第一個格式錯誤

### PATCH /api/jobs/{id}/speakers/{speaker_id}

只有送出工作的人能用。改名不會延長結果的保留時間；修改字幕才會從那時重新起算。

**請求：** JSON `{"name": "王小明"}`

**回應：**
- 200：更新後的工作狀態
- 404：找不到工作或說話者，或還沒有辨識結果
- 422：名字空白或超過 40 字

### PATCH /api/jobs/{id}/segments/{index}

修改第 `index` 段（從 0 起算）的文字，只有送出工作的人能用。連續空白與換行會合併成一個空格。結果的 `text` 與之後匯出的檔案一起更新。要改時間、分割或合併用 [`PUT /api/jobs/{id}/transcript`](#put-apijobsidtranscript)。

**請求：** JSON `{"text": "修正後的字幕"}`

**回應：**
- 200：更新後的工作狀態
- 404：找不到工作或這一段，或還沒有辨識結果
- 422：空白或超過 500 字

### GET /api/jobs/{id}/export/{fmt}

以附件下載，檔名沿用上傳的檔名。`fmt` 是下列其中一種：

| 格式 | 內容 |
| --- | --- |
| `txt` | 純文字；有說話者時，同一人連續說的話併成一段，前面加「名字：」 |
| `srt`、`vtt` | 字幕；說話者以「名字：」或 VTT 的 `<v 名字>` 標示 |
| `ass` | 字幕，字型取自 `ASR_SUBTITLE_FONT`，說話者名字放在 `Name` 欄位與文字前。畫布短邊 1080、比例跟送出辨識的影片相同（純音訊用 1920×1080），超出畫面寬度的句子事先斷成幾行（見[燒錄字幕](how-it-works.md#燒錄字幕)） |
| `md` | 逐字稿：檔名、長度、說話者清單，內文是 `[時:分:秒] **說話者**：…`，同一人連續的話併成一段、每段最長約 2 分鐘 |
| `docx` | Word 逐字稿，內容同 `md`，但說話者清單沒有各人的說話時間 |
| `json` | 每段的起訖秒數、文字、說話者。說話者清單 `speakers` 每人有 `id`、`name`、`seconds`、`voice_match`（名字是不是語者庫依聲音自動認出的）與 `similarity`（自動認出時的相似度 0–1，其他情況是 `null`） |

**回應：**
- 200：檔案內容
- 404：找不到工作，或不支援的格式
- 409：工作還沒有辨識結果
- 503：同時匯出的工作太多。服務一次產生 2 份、每個帳號 1 份，再讓 8 份排隊，所有使用者合計；同一個帳號連同排隊最多 4 份

## 燒錄字幕

### POST /api/jobs/{id}/renders

把目前已儲存的字幕燒進影片畫面，輸出 H.264／AAC 的 MP4。字幕樣式同 ASS 匯出，畫布與斷行依這次上傳的影片尺寸計算。一次燒一支，其他排隊。燒錄工作屬於送出燒錄的人。

**請求：** `multipart/form-data`，欄位 `file` 是這份字幕的原始影片，長度必須和辨識時的音訊相差 2 秒以內。

**回應：**
- 202：燒錄狀態 `{"id", "job_id", "status", "progress", "error", "filename", "created_at", "finished_at"}`
- 400：表單的上限同 [`POST /api/jobs`](#post-apijobs)
- 404：找不到工作
- 409：工作還沒有辨識結果
- 413：檔案超過 `ASR_MAX_UPLOAD_MB`
- 422：影片不能用：
  - 沒有影像（只有封面圖的音訊檔也算）
  - 讀不到長度，或長度不符
  - 讀不到影格
  - 每秒像素數超過 `ASR_MAX_RENDER_PIXELS`：寬 × 高 × 實際讀到的平均影格率，低於 24 時以 24 計算
- 503：排隊中與上傳中的燒錄工作已達 `ASR_MAX_QUEUE`（所有使用者合計）、資料目錄所在的磁碟剩不到 2 GB，或等解碼等了 15 分鐘還沒輪到

下面任何一種情況會中止燒錄，狀態變成 `failed`，沒燒完的影片立刻刪除：

- 超過影片長度的 `ASR_RENDER_TIMEOUT_RATIO` 倍再加 60 秒還沒完成
- 輸出超過 `ASR_MAX_UPLOAD_MB` 的 4 倍
- 磁碟剩不到 2 GB

燒好的影片所有使用者合計最多保留 `ASR_MAX_QUEUE` 支，超過時刪除影片最多的那位使用者最舊的一支。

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
- 200：`{"voices": [...]}`，每筆有 `id`、`name`、`samples`、`outdated`、`created_at`、`updated_at`、`owner`（第一個記住這個聲音的人，有 `id`、`name`）與 `removable`（自己能不能刪除它），不含聲紋本身
- 404：沒有提供分辨說話者

### POST /api/voices

把某個結果裡的說話者以目前的名字記進語者庫，同名的人會累加聲紋。只有送出工作的人能記住裡面的聲音。第一個記住這個名字的人是 `owner`，別人之後累加聲紋時不會改變。

語者庫已有同名的人時，下面兩種情況會先回 409、不寫入，避免把別人的聲音混進去：

- 比較像另一個人：這段聲音更像語者庫裡的另一個人。確定是本人就帶 `"confirm": true` 再送一次。比較時不算同一場錄音裡其他說話者記下的聲紋。
- 和別人記住的同名聲音不像：相似度不到 `match_threshold`，可能是同名的另一個人，請換一個名字。第一個記住這個名字的人不受限制；管理員能用 `"confirm": true` 加進去，其他人帶了仍然回 409。

能帶 `"confirm": true` 再送一次的 409 多了 `"confirmable": true`，其他 409 沒有這個欄位；再送仍可能因為其他原因回 409。

**請求：** JSON `{"job_id": "…", "speaker_id": "S1"}`；可加 `"confirm": true`，沒帶就是 `false`

**回應：**
- 201：`{"voice": {"id", "name", "samples"}, "job": 更新後的工作狀態}`
- 404：找不到工作或說話者，還沒有辨識結果，這位說話者沒有聲紋（手動新增的說話者，見 `voiceprint_speakers`），或這份結果的聲紋是別的聲紋模型產生的
- 409：都沒有寫入：
  - 上面兩種情況，`detail` 寫明是誰與相似度
  - 語者庫滿了：每個人記住的最多 200 位、所有人合計 1000 位；聲音樣本每個人最多 8192 個、所有人合計 40960 個
  - 這個聲音已經存滿 256 個樣本，而且都是別人記住的
- 422：說話者還是預設名字，請先取名

### DELETE /api/voices/{id}

只有第一個記住這個聲音的人（`owner`）與管理員能用。

**回應：**
- 200：刪除後的清單 `{"voices": [...]}`
- 404：語者庫裡沒有這個人

---

[← 運作方式](how-it-works.md) · [命令列、MCP 與 Skill →](cli.md)
