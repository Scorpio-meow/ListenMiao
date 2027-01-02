# 隱私權政策

最後更新：2027-01-02

ListenMiao is self-hosted, open-source software. The developer runs no servers and collects no data: audio, transcripts, the glossary and voiceprints stay in the data directory of the computer that runs the service. Data leaves that computer only when it downloads models from Hugging Face, when you let other devices connect, when you configure a remote Breeze ASR inference service, or when an AI tool you connect through the MCP server or the Agent Skill (such as Claude) receives transcripts. It contacts GitHub, and Sigstore to verify the files, only when you check for or apply an update. If you add user accounts, their names and hashed credentials are kept in the same directory; the administrator, and anyone who can read that directory, can see every transcript. OpenVINO, NNCF and Hugging Face telemetry is turned off.

ListenMiao 是在你自己電腦上執行的開源軟體，與 MediaTek 無關。開發者不經營任何伺服器，也不收集、接收或看到你的錄音、逐字稿與使用情形。不用向開發者註冊，沒有分析追蹤，沒有廣告。

**本頁**：[資料流向](#資料流向) · [資料分級](#資料分級) · [誰看得到資料](#誰看得到資料) · [存在這台電腦的資料](#存在這台電腦的資料) · [瀏覽器裡的資料](#瀏覽器裡的資料) · [會連到外面的情況](#會連到外面的情況) · [用量回報](#用量回報) · [刪除資料](#刪除資料) · [說話者的同意](#說話者的同意) · [政策變更與聯絡](#政策變更與聯絡)

## 資料流向

```mermaid
flowchart LR
    subgraph local["這台電腦"]
        direction TB
        browser["瀏覽器"] <--> service["ListenMiao 服務"]
        folder["監看資料夾"] --> service
        service <--> data[("資料目錄<br/>結果、使用者帳號、詞彙表、語者庫、日誌")]
    end
    subgraph outside["這台電腦以外"]
        direction TB
        phone["手機、平板或其他電腦<br/>要登入或帶權杖"]
        hf["Hugging Face"]
        remote["既有的 Breeze ASR 服務"]
        mcp["AI 工具<br/>例如 Claude"]
    end
    phone <-.->|只有開放其他裝置連線時| service
    hf -->|只在下載模型時| service
    service -.->|只有設成 remote 的模型| remote
    service -.->|只有使用 MCP server 或 Agent Skill 時| mcp
```

圖的文字說明：瀏覽器、監看資料夾、ListenMiao 服務與資料目錄都在這台電腦上，用本機模型時錄音與結果不會離開這台電腦。設成 remote 的模型會把音訊送到遠端服務；使用 MCP server 或 Agent Skill 時，逐字稿會進到 AI 工具的對話。所有對外連線見[會連到外面的情況](#會連到外面的情況)。

## 資料分級

| 等級 | 資料 | 怎麼保護 |
| --- | --- | --- |
| 機密 | 存取權杖、代理專用權杖、使用者的權杖與密碼、遠端模型的 API 金鑰、網頁的登入 cookie | 管理員的權杖與金鑰只放在 `.env` 與環境變數，`.env` 只有執行服務的帳號與這台電腦的系統管理員能讀寫；其他使用者的權杖與密碼、瀏覽器裡的 cookie，服務都只存雜湊；都不寫進日誌 |
| 敏感個資 | 錄音、逐字稿、說話者名字與聲紋、燒好字幕的影片 | 存在資料目錄（上傳中的檔案先放在系統的暫存資料夾），原生安裝只有執行服務的帳號與這台電腦的系統管理員讀得到檔案；結果與影片到期自動刪除；不寫進日誌 |
| 內部 | 上傳的檔名、使用者的帳號名稱、詞彙表、日誌、登入紀錄、效能紀錄 | 只存在資料目錄（Docker 版的日誌另外由 Docker 保存一份）；檔名可能含個資，日誌依大小輪替 |
| 公開 | 程式、模型檔、介面選項 | 不需特別保護 |

> [!IMPORTANT]
> 檔案權限只擋得住直接讀檔案。`ASR_ACCESS_TOKEN` 預設是 `off`，同一台電腦的其他帳號打開 `http://127.0.0.1:7860` 就能讀到所有逐字稿、刪除語者庫。電腦有別人的帳號時，請設定[存取權杖](docs/configuration.md#存取權杖)。

## 誰看得到資料

設了存取權杖後，每個人登入自己的帳號（見[多人使用](docs/deployment.md#多人使用)），沒登入的人看不到下面任何一項。管理員是持有 `ASR_ACCESS_TOKEN` 的人。

| 資料 | 誰看得到 |
| --- | --- |
| 逐字稿、檔名、說話者名字 | 送出的人、他分享的對象與管理員；公開的工作則是所有使用者 |
| 送出時帶的熱詞 | 送出的人與管理員 |
| 燒好字幕的影片 | 按下燒錄的人與管理員 |
| 詞彙表 | 只有自己 |
| 語者庫的名字、是誰先記住的 | 所有使用者；記住的聲音也會在其他人的錄音裡自動認出。聲紋不會傳給瀏覽器 |
| 帳號名稱 | 所有使用者，用來選分享的對象 |
| 權杖與密碼 | 密碼只有本人知道。新增或重設使用者時產生的權杖，管理員也看得到；本人用它確認、按「換新權杖」後，原本的權杖、密碼與代理專用權杖都失效，新的只有自己有 |
| 資料目錄裡的所有檔案 | 執行服務的帳號與這台電腦的系統管理員，不用登入服務；Docker 版還有能使用 Docker 的人 |

## 存在這台電腦的資料

下表的資料都放在 `ASR_DATA_DIR`（預設是專案資料夾裡的 `data`；Docker 版是 `asr-data` volume）。Docker 版的終端機輸出和日誌內容相同，由 Docker 另外保存。

| 資料 | 內容 | 保留多久 |
| --- | --- | --- |
| 上傳的音訊 | 先放在系統的暫存資料夾（1 MB 以下只在記憶體裡），再移到資料目錄解碼成 16 kHz 單聲道 | 原檔解碼完就刪除，解碼後的音訊辨識完就刪除；服務重新啟動時也會清掉資料目錄裡的 |
| 辨識結果（`results/`） | 逐字稿、時間、說話者名字、各說話者的聲紋、上傳的檔名、熱詞、送出者與分享對象的編號 | 從完成或最後一次修改字幕起算 `ASR_JOB_TTL_SECONDS`（預設 1 天）後刪除；替說話者改名、記住或忘記聲音不會延長。每個人超過 1000 筆或合計 512 MB 時提早刪除 |
| 燒錄字幕（`renders/`） | 燒好字幕的影片與它的字幕檔 | 上傳的影片燒完就刪除；燒好的影片與字幕檔保留 `ASR_JOB_TTL_SECONDS`，服務重新啟動時也會刪除。所有使用者合計超過 `ASR_MAX_QUEUE` 支時提早刪除 |
| 使用者（`users.json`） | 新增過使用者才有：帳號名稱、編號、新增時間，權杖與代理專用權杖的 SHA-256 雜湊、密碼的 scrypt 雜湊；不含權杖與密碼本身 | 直到管理員刪除那個使用者 |
| 詞彙表（`glossary.json`；其他使用者的在 `glossaries/`） | 熱詞與取代規則，每人一份 | 直到你修改；刪除使用者時一起刪除 |
| 語者庫（`voices/`） | 使用者按「記住聲音」的人的名字與聲紋、記下的次數與時間，以及第一個記住的使用者與每個聲音樣本是誰記的（使用者編號） | 直到在「語者庫」刪除；刪除使用者時不會跟著刪除 |
| 效能紀錄（`performance.json`） | 每次辨識的完成時間、模型、推論設定、音訊長度、辨識秒數、記憶體用量、是否用電池供電；不含檔名、逐字稿與工作編號 | 只留最近 200 筆，舊的自動移除 |
| 登入紀錄（`sessions.json`） | 設了存取權杖才有：每次網頁登入的 cookie 雜湊、使用者編號與到期時間，以及用來認出 `ASR_ACCESS_TOKEN` 換過的核對值；不含權杖、cookie 本身、來源位址或瀏覽器資訊 | 30 天後到期；登出、改密碼、換權杖、重設或刪除使用者時移除；換掉 `ASR_ACCESS_TOKEN` 後，下次啟動就不再採用 |
| 日誌（`logs/`） | 見下方 | 依 `ASR_LOG_FILE_MB`、`ASR_LOG_FILE_COUNT` 輪替，舊檔自動覆蓋；登入與帳號的紀錄另存一份在 `security.log`。Windows 用系統匣啟動時另有 `console.log`（只有啟動時的錯誤）與 `update.log`（最近一次更新的輸出），每次重寫 |
| 模型與設定 | 轉換後的模型、編譯快取、硬體設定檔 | 不含你的資料 |

- 日誌會記：
  - 工作：上傳的檔名、工作編號、送出者的使用者編號、處理時間，以及說話者和語者庫比對的相似度（只記編號）。
  - 錯誤：錯誤訊息與完整原因（子行程的錯誤輸出；遠端服務回報錯誤時，那個錯誤回應的前 300 字）、檢查更新失敗的原因、瀏覽器回報的 JavaScript 錯誤訊息與瀏覽器版本（User-Agent）。
  - 連線：每個 HTTP 請求的來源位址、方法、路徑與狀態碼（網頁定時的查詢、熱詞計數與身分確認，成功時不記）；被拒絕的請求另記主機名稱。
  - 帳號：登入與登出的來源位址，帳號的新增、重設與刪除，代理專用權杖送出的寫入。
- 日誌不記：逐字稿（包括燒錄時字型缺少的字）、熱詞內容、說話者名字、帳號名稱、權杖與密碼（包括送來的錯誤權杖與密碼）。見[日誌](docs/deployment.md#日誌)。
- 監看資料夾：服務讀取 `ASR_WATCH_DIR` 裡的錄音，在同一個資料夾寫出結果檔與 `.error.txt`，不刪除也不修改原檔。
- 匯出的檔案不會自動刪除：命令列工具寫到你指定的位置，網頁匯出的由瀏覽器下載到你選的位置。
- 更新時下載的新版與更新前的備份放在專案資料夾的 `.update/`，不含你的資料，下次更新時覆蓋。沒辦法驗證舊版檔案清單時，被換掉的檔案另存在 `.update/replaced-<版本>/`，不會自動刪除。
- 模型的下載快取放在 Hugging Face 的 `HF_HOME`（原生安裝通常是 `%USERPROFILE%\.cache\huggingface`，Docker 版在 `asr-data` volume 裡），只有模型檔與下載工具自己的紀錄（`xet/logs`，記下載的檔案與連線過程），不含你的資料。

## 瀏覽器裡的資料

- `localStorage` 只記介面選項：上次選的模型、檢視方式、說話者與標點選項、是否使用熱詞、用權杖還是密碼登入、是否顯示新年裝扮與開啟新年音效，以及上次開啟的工作編號。不含錄音、逐字稿、熱詞內容、帳號名稱、權杖或密碼。
- 在網頁錄的音與選的檔案，按「辨識」之前只在這個分頁的記憶體裡，不會寫進瀏覽器的儲存空間。
- 服務設了存取權杖時，登入後會留一個 cookie，`HttpOnly`、`SameSite=Strict`，有效 30 天。
  - 以 HTTP 開啟時叫 `breeze_asr_session`；以 HTTPS 開啟時叫 `__Host-breeze_asr_session` 並加上 `Secure`。
  - 值是每次登入時隨機產生的，不是權杖本身。
  - 按工具列上的帳號再按「登出」，它就在服務端失效。「登出其他瀏覽器」讓同一個帳號在其他瀏覽器的登入失效，這個瀏覽器則換成新的 cookie。

## 會連到外面的情況

1. **下載模型**：需要的模型檔不在下載快取裡時，從 [Hugging Face](https://huggingface.co/privacy) 下載辨識、分辨說話者與標點的模型，通常是第一次啟動或 `models.json` 換了模型時。
   - 計算熱詞的 token 數與[自動調校](docs/how-it-works.md#自動調校)也用到這些檔案，快取被刪掉時會重新下載。
   - `models.json` 固定了每個模型的版本，下載過的檔案直接從快取讀取，不會再連線確認。
   - Hugging Face 會看到你的 IP 位址與下載的檔案；錄音與逐字稿不會上傳。
2. **讓其他裝置連線**：開放手機、平板或其他電腦連線時，錄音與逐字稿在那台裝置與服務之間傳送。http 連線是明文，離開這台電腦的連線請用 HTTPS（見 [SECURITY.md](SECURITY.md)）。
3. **轉呼叫遠端服務**：只有 `models.json` 裡設成 [`remote`](docs/configuration.md#remote) 的模型。送過去的資料由那個服務的政策規範。
   - 推論子行程每次啟動時（服務啟動、閒置後喚醒、取消處理中的工作、重新調校或改用其他硬體設定、當掉後重啟），會連到你指定的 Breeze ASR 服務做健康檢查。
   - 辨識時把音訊（WAV）與 `fields` 設定的欄位送過去，再取回逐字稿。
   - 每個請求都帶 `api_key_env` 指定的 API 金鑰。
   - 網址請用 `https://`。用 `http://` 時，音訊、逐字稿與金鑰都以明文傳送；遠端服務在這台電腦上也不安全，它沒開的時候，這台電腦的其他帳號可以占用那個埠收走這些資料。
4. **MCP server 與 Agent Skill**：AI 助理取得的逐字稿、檔名、說話者名字、工作清單、詞彙表與語者庫的名字，會進到你的 AI 工具（例如 Claude）的對話，可能因此送到該 AI 服務，由該服務的政策規範。MCP server 與 Skill 附的腳本本身只連你指定的 ListenMiao 服務：MCP server 看 MCP 設定裡的 `ASR_HOST`、`ASR_PORT`，Skill 的腳本看 `--url` 或 `ASR_HOST`、`ASR_PORT`。
5. **安裝**：
   - 安裝腳本從 astral.sh 下載 uv，再從 PyPI 與 PyTorch 的套件庫下載套件。
   - 這台電腦沒有 Python 3.12 時，uv 會自己從 releases.astral.sh 下載（中斷時改從 GitHub）。
   - Docker 版從 GitHub Container Registry 下載映像檔，自己建置時還會下載基底映像檔與系統套件。
   - 用 `bunx skills add` 安裝 Agent Skill 時，從 npm 下載 `skills` 指令，再從 GitHub 下載 Skill。
6. **更新**：只有按「檢查更新」、「立即更新」或執行更新腳本時才連到 GitHub，查詢最新版本、下載新版與更新程式。GitHub 會看到你的 IP 位址，但不會收到任何使用資料。代理專用權杖不能檢查更新。
   - 更新時還會驗證檔案的來源證明：向 api.github.com 查詢（只送出檔案的 SHA-256）、從 GitHub 指定的位置下載證明，並向 Sigstore 的 tuf-repo-cdn.sigstore.dev 更新信任資料。
   - 信任資料快取在使用者資料夾（Windows 是 `%LOCALAPPDATA%\sigstore\sigstore-python`）。

除此之外，服務不會連到任何地方，也不會把資料送給開發者。

## 用量回報

- ListenMiao 不送任何用量統計或錯誤回報；網頁的 JavaScript 錯誤只回報給你自己的服務，記在日誌裡。
- OpenVINO 與 NNCF 預設會把用量統計（套件版本、作業系統、權重壓縮參數與一組固定的識別碼，不含錄音與字幕）送到 Google Analytics。推論子行程每次啟動、載入 OpenVINO 之前，會寫入 OpenVINO 自己的設定檔把它關閉，這台電腦上其他 OpenVINO 工具的用量回報也會一起關閉。設定檔在 Windows 是 `%LOCALAPPDATA%\Intel Corporation\openvino_telemetry`，Linux、macOS 是 `~/intel/openvino_telemetry`。
- Hugging Face 的用量回報由 `.env` 的 `HF_HUB_DISABLE_TELEMETRY=1` 關閉。

## 刪除資料

- 辨識結果：到期自動刪除。要提早刪除，停止服務後刪掉 `ASR_DATA_DIR/results` 裡以工作編號命名的檔案。
- 語者庫：在工具列的「語者庫」刪除，保留中的結果裡對應到這個人的說話者也會解除對應。設了帳號時，只有第一個記住這個聲音的人或管理員能刪除。
- 刪除使用者：管理員在「帳號」刪除，無法復原。
  - 一起刪除的：他的帳號、工作（包括還沒完成的）、逐字稿、自己燒好的影片與詞彙表。燒好的影片正在下載時，等下載結束才刪除。
  - 留下來的：他記住的聲音（要到「語者庫」刪除）、別人用他分享的工作燒好的影片（到期才刪除）、已經匯出的檔案，以及日誌裡的檔名與編號（輪替後覆蓋）。
- 全部刪除：停止服務後刪掉整個 `ASR_DATA_DIR`。Docker 版用 `docker compose down -v`，會刪除整個 `asr-data` volume（含模型快取）。
- 瀏覽器：清除服務網址的網站資料，介面選項與登入 cookie 就會刪掉。

## 說話者的同意

錄音與逐字稿可能含有別人的個人資料，聲紋更屬於個人生物特徵。分辨說話者、記住別人的聲音之前，請依所在地的個人資料法規取得對方同意。有多個使用者時，記住的聲音會用在所有人的錄音，名字所有人都看得到，徵求同意時請一併說明。不再需要時從「語者庫」刪除。

## 政策變更與聯絡

這份政策的變更記在 git 歷史與 [CHANGELOG.md](CHANGELOG.md)。有問題請在 [GitHub](https://github.com/Scorpio-meow/ListenMiao/issues) 開 issue；安全性問題請依 [SECURITY.md](SECURITY.md#回報漏洞) 私下回報。
