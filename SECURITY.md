# 安全性

**本頁**：[部署範圍](#部署範圍) · [資料](#資料) · [已有的防護](#已有的防護) · [回報漏洞](#回報漏洞) · [支援的版本](#支援的版本)

## 部署範圍

本服務是給個人電腦、自己的手機平板，或受信任的區網使用的工具。

> [!WARNING]
> **只有一組共用的存取權杖，沒有帳號與權限之分**。連得到服務又有權杖的人（`ASR_ACCESS_TOKEN=off` 時則是任何連得到服務的人），都能上傳音訊、讀取與修改辨識結果、修改詞彙表、燒錄字幕、取消工作、切換硬體設定，以及檢視和刪除語者庫。另一組選用的[代理專用權杖](docs/configuration.md#代理專用權杖)（`ASR_AGENT_TOKEN`）能做的事比較少，給 MCP server 與 Agent Skill 用。

- `.env.example` 只監聽 `127.0.0.1`（`ASR_HOST`、`ASR_PUBLISH_ADDRESS`），`ASR_ACCESS_TOKEN` 是 `off`。這時同一台電腦的任何帳號打開 `http://127.0.0.1:7860` 就能使用服務、讀取所有逐字稿，電腦有別人的帳號時請設定權杖。`ASR_HOST` 不是本機位址時沒設權杖，服務會拒絕啟動；Docker 版的容器內一律監聽 `0.0.0.0`，所以一定要設定。
- 用 `tailscale serve` 或反向代理開放給其他裝置時，`ASR_HOST` 仍是 `127.0.0.1`，服務不會強制要求權杖，請自己設定 `ASR_ACCESS_TOKEN`。
- 不要把服務直接暴露到網際網路，有權杖也一樣；從外面使用請透過只限自己裝置的 `tailscale serve` 或 VPN，不要用 `tailscale funnel`。
- 以 http 連線時，權杖、錄音與逐字稿都以明文傳送；離開這台電腦的連線請用 HTTPS（`tailscale serve` 或 HTTPS 反向代理）。HSTS 由 HTTPS 反向代理送，ListenMiao 本身不送，見[反向代理與 HSTS](docs/deployment.md#反向代理與-hsts)。
- 權杖外流或手機遺失時，改掉 `.env` 的 `ASR_ACCESS_TOKEN` 並重新啟動服務，所有瀏覽器的登入都會失效；只有某個瀏覽器要登出時，在那個瀏覽器按版本號再按「登出」；在其他瀏覽器按「登出其他瀏覽器」，也能讓拿不回來的那一台失效。`ASR_AGENT_TOKEN` 外流時同樣改掉它再重新啟動。
- `models.json` 裡 `remote` 模型的 API 金鑰外流時，到遠端服務那邊換一組，再改掉 `api_key_env` 指的環境變數並重新啟動。`remote` 的網址請用 `https://`；用 `http://` 連到這台電腦以外的位址時，服務啟動時會在日誌記一行警告。

設定方式見[存取權杖](docs/configuration.md#存取權杖)、[接受的主機名稱](docs/configuration.md#接受的主機名稱)與[從手機或平板使用](docs/deployment.md#從手機或平板使用)。

## 資料

錄音、逐字稿與聲紋存在哪裡、保留多久、會送到哪裡，以及怎麼關閉用量回報與刪除資料，見[隱私權政策](PRIVACY.md)。

- `.env` 含存取權杖，也可能含遠端服務的 API 金鑰，已列在 `.gitignore`，不要提交。

## 已有的防護

- 設定 `ASR_ACCESS_TOKEN` 後，除了健康檢查、監控指標（`/metrics`）、登入端點與網頁本身的靜態檔案，所有請求（包括 API 規格與匯出、下載）都要帶權杖：程式用 `Authorization: Bearer`，瀏覽器用登入後的 cookie。權杖以固定時間比對。監控指標只有工作數、音訊與處理秒數、版本與模型狀態，沒有檔名、逐字稿或錄音內容，但連得到服務的人都看得到使用量。
- 每次登入都發一個新的隨機 cookie，`HttpOnly`、`SameSite=Strict`，有效 30 天；以 HTTPS 開啟時改用 `__Host-` 開頭的名稱並加上 `Secure`。服務只存 cookie 的 HMAC-SHA256 雜湊，金鑰由權杖與隨機 salt 經 scrypt 導出，不存權杖本身；登出時在服務端失效並請瀏覽器清掉快取，改掉權杖時全部失效。同一個瀏覽器重新登入時，原本的登入同時失效；按版本號可以看到有幾個瀏覽器登入中，並把其他的全部登出。最多記住 1000 個登入中的瀏覽器，超過時最早到期的要重新登入，日誌會記一行。
- 同一個來源位址一分鐘內權杖錯 10 次（網頁登入與 `Authorization: Bearer` 合計），這一分鐘內這個位址的登入與帶 `Authorization: Bearer` 的請求一律拒絕，連正確的權杖也一樣；其他位址與已經登入的瀏覽器不受影響。輸錯的權杖與被拒絕的寫入都會連同來源位址記在日誌裡，不記權杖本身；某個位址達到 10 次、開始被暫停時另記一行。服務在反向代理後面時，來源位址取自代理送的 `X-Forwarded-For`；代理要用連線的真正位址蓋掉用戶端自己填的值，否則這項限制擋不住，見[反向代理與 HSTS](docs/deployment.md#反向代理與-hsts)。權杖只用了很少幾種字元、含產品名稱、常見密碼或鍵盤上連續的字、由同一小段文字重複組成，或同一個字元連續出現 4 次以上時，服務啟動時會記一行警告；`ASR_ACCESS_TOKEN` 是 `off` 但 `ASR_ALLOWED_HOSTS` 有本機以外的名稱時也會警告。
- 代理專用權杖由服務端限制能做的事：錄音裡有人說「取消所有工作」「刪掉語者庫」，AI 照做也會被拒絕。前提是 AI 工具讀不到服務的 `.env`；讀得到時，它仍可能改用其中的 `ASR_ACCESS_TOKEN`，設定方式見[代理專用權杖](docs/configuration.md#代理專用權杖)。代理專用權杖送出的每個寫入都會記在日誌，和人在網頁上的操作分得開。
- 上傳檔只允許常見音訊／影片容器格式與本機檔案協定，避免偽裝成音檔的播放清單讀取其他檔案或網址。格式依檔案內容判斷，不看副檔名與瀏覽器宣稱的類型；上傳的原檔不會提供下載，解碼完就刪除。服務不掃描病毒。解析檔案的 ffmpeg、分辨說話者與自動標點的子行程，環境變數裡沒有權杖與金鑰。
- 瀏覽器從其他網站送來的寫入請求（`POST`、`PUT`、`PATCH`、`DELETE`）一律拒絕，開著的其他網頁無法替你送出這些操作：有 `Sec-Fetch-Site` 標頭時看它；以 http 從其他電腦開啟時瀏覽器不送這個標頭，改比對 `Origin` 與 `Host` 的主機名稱和埠號，`Origin` 是 `null` 也拒絕。沒有 `Origin` 的請求（命令列、Agent Skill、MCP、curl）不受影響。
- `Host` 標頭不在 `ASR_ALLOWED_HOSTS` 裡的請求一律回 400（包括網頁本身與健康檢查；不成形的 HTTP 請求由網頁伺服器直接回 400，沒有安全標頭），用來擋 DNS rebinding：惡意網站把自己的網域改指向 `127.0.0.1` 後，瀏覽器把請求當成同一個網站（`Sec-Fetch-Site` 是 `same-origin`），上一條擋不住，`ASR_ACCESS_TOKEN=off` 時對方的網頁就能讀取、修改資料；這種請求的 `Host` 是對方的網域，所以會被拒絕。設了權杖時，權杖與 cookie 也不會帶給對方的網域。
- 單檔大小、音訊長度與排隊數量都有上限（`ASR_MAX_UPLOAD_MB`、`ASR_MAX_AUDIO_SECONDS`、`ASR_MAX_QUEUE`）；還在上傳、解碼的工作也算進排隊數量，在讀取上傳內容之前就檢查；傳到一半超過 60 秒沒有資料時停止接收並還回名額。燒錄字幕的影片有每秒像素數上限（`ASR_MAX_RENDER_PIXELS`，影格率低於 24 fps 時以 24 計算，所以單張畫面也有上限），燒錄最久跑影片長度的 `ASR_RENDER_TIMEOUT_RATIO` 倍，燒好的影片最多保留 `ASR_MAX_QUEUE` 支，超過時刪除最舊的。其他請求內容的大小、解碼與讀取檔案資訊的時間、ffmpeg 的錯誤輸出，以及遠端服務的回應大小與時間也都有上限，詞彙表的取代規則一次套用、不會互相接續放大文字。
- API 的回應一律 `Cache-Control: no-store`，逐字稿與匯出的檔案不會留在共用電腦的瀏覽器快取裡；服務發生未預期的錯誤（500）時也帶同樣的安全標頭。錯誤訊息不含伺服器上的路徑、子行程的錯誤輸出或遠端服務的回應內容，只說哪一步失敗，細節記在日誌；422 不會回傳送來的值。唯一會顯示的路徑是硬體設定頁上 `ASR_HARDWARE_PROFILE` 的設定值。
- 檔名、說話者名字、字幕文字、熱詞、詞彙表與模型輸出裡看不見的字元（控制字元、雙向文字控制、零寬字元、變體選擇符、標籤字元、顯示成空白的填充字元）都會拿掉，換行改成空白，避免偽造字幕段落或讓畫面顯示的文字和實際內容不同。匯出 SRT 時，會被播放器當成標籤或樣式指令的 `<` 與 `{\` 換成全形。
- 換掉權杖或登入到期、網頁要求重新登入時，畫面上的逐字稿、音訊與工作清單會清掉；還有沒存的修改、錄音或上傳時，改成藏起來，登入後才再顯示。按「登出」時連不到服務，也會先清掉畫面，再自動重試到登出為止。
- `.env` 與資料目錄只讓執行服務的帳號存取：Windows 的啟動腳本以 `icacls` 只留目前的帳號、`SYSTEM` 與 `Administrators`；Linux、macOS 的啟動腳本把 `.env` 改成 `600`、資料目錄改成 `700`。Windows 的安裝與啟動腳本另外把程式資料夾改成其他帳號只能讀取和執行，他們不能改掉程式、等你下次啟動時執行。見[檔案權限](docs/deployment.md#檔案權限)。
- Docker 映像檔以非 root 使用者執行，容器移除所有 Linux capability 並禁止取得額外權限，見[容器加固](docs/deployment.md#容器加固)。
- 更新只會下載 GitHub Releases 上最新的正式版，不能指定其他網址或檔案；下載網址與轉址都必須是 GitHub 的 https 網址，比已安裝版本舊的更新程式會被拒絕，解壓縮前先檢查檔案數與大小。下載後先核對 SHA-256，再用 sigstore 驗證 GitHub 的來源證明：必須由 GitHub Actions 簽發、簽發者是這個 repo 的 `.github/workflows/release.yml` 在該版本的標籤上，證明裡的雜湊也要和下載到的 zip 相同；找不到證明、任何一項不符，或連不上 GitHub、Sigstore，都會停下，不動任何檔案。`scripts/update.ps1`、`scripts/update.sh` 下載的新版 `update.py` 也先經過同樣的驗證才執行。所以只能上傳 Release 檔案的人，就算把 zip 和檢查碼一起換掉也過不了驗證；能推送版本標籤、讓發布流程替他建置的人不在這個保護範圍內。從 0.7.27 以前的版本更新到 0.7.28 的那一次還沒有 sigstore，沒辦法驗證，見[驗證下載的檔案與映像檔](docs/deployment.md#驗證下載的檔案與映像檔)。按「立即更新」需要和其他寫入操作一樣的權杖，且有辨識、燒錄工作在進行時會拒絕。
- Release 的 zip、更新腳本與 GHCR 映像檔附有 GitHub 的來源證明，更新程式會自動驗證 zip 與 `update.py`；手動驗證的方式見[驗證下載的檔案與映像檔](docs/deployment.md#驗證下載的檔案與映像檔)。映像檔另外附上 SBOM（所有套件與版本的清單）。相依套件（`uv.lock`）與最新發布的 `:cpu` 映像檔每天自動掃描一次已知漏洞，映像檔的掃描包含 Debian 基底映像的系統套件。

## 金鑰與加密

| 項目 | 放在哪裡 | 用途與保護方式 |
|---|---|---|
| `ASR_ACCESS_TOKEN` | `.env` | 網頁登入與 API 的權杖，以固定時間比對；不寫進日誌 |
| `ASR_AGENT_TOKEN` | `.env` | 給 AI 代理的第二組權杖，能做的事由服務端限制 |
| 遠端模型的 API 金鑰 | `models.json` 的 `api_key_env` 指定的環境變數 | 只放在送往遠端服務的 `Authorization` 標頭；網址不能含帳號密碼 |
| 網頁的登入 cookie | 使用者的瀏覽器 | 每次登入產生的 256 位元隨機值，30 天到期；登出、改掉權杖時失效 |
| 登入紀錄 | 資料目錄的 `sessions.json` | 只存 cookie 的 HMAC-SHA256 雜湊與 128 位元隨機 salt，金鑰由權杖經 scrypt（N=2¹⁷、r=8、p=1）導出 |
| 工作、燒錄與語者庫的編號 | 網址與資料目錄 | 128 位元隨機值；只是編號，不能代替權杖 |
| 傳輸加密 | 反向代理或 `tailscale serve` | 服務本身只說 http；自己架的反向代理只允許 TLS 1.2 以上 |
| 存檔加密 | 作業系統的磁碟加密 | 服務不另外加密資料目錄，需要時用 BitLocker、FileVault 或 LUKS |
| 發布檔案的來源證明 | GitHub 的 attestation | 更新時以 sigstore 驗證；檔案的雜湊是 SHA-256 |

密碼學運算都用 Python 標準函式庫（`secrets`、`hashlib`、`hmac`）與 sigstore，沒有自己實作的演算法。權杖沒有固定的更換週期，懷疑外流時立刻更換。

## 回報漏洞

請不要在公開的 issue 回報安全性問題。請使用 GitHub 的 [Private vulnerability reporting](https://docs.github.com/zh/code-security/security-advisories/guidance-on-reporting-and-writing-information-about-vulnerabilities/privately-reporting-a-security-vulnerability)（repo 的 Security 分頁 → Report a vulnerability），附上影響範圍與重現步驟。收到後會盡快回覆並在修正後公開說明。

## 支援的版本

只有 `main` 分支的最新版本會收到安全性修正。

相依套件出現已知漏洞時（Dependabot 或 GitHub 安全公告），依它標示的嚴重程度發布修正版：高與嚴重的在 7 天內，其他的在 30 天內。

確認過漏洞所在的功能 ListenMiao 沒有用到，而修正版還不能用（例如另一個必要的套件還不支援）或還沒有發布時，不受這個時限限制：漏洞編號、不受影響的理由與重新評估的期限（最長 90 天）記在 [`osv-scanner.toml`](osv-scanner.toml) 與 [`.trivyignore.yaml`](.trivyignore.yaml)，期限一到，每天的掃描會再次失敗。

沒有漏洞的一般更新，由 Dependabot 每週檢查一次，套件發布滿 7 天後才提出。

Docker 基底映像（Debian 與 Python）的系統套件出現已有修正版的漏洞時，同樣依嚴重程度在 7 天或 30 天內重新建置並發布映像檔，重新建置時會套用 Debian 當下的所有更新；CUDA 與 ROCm 版用同一個基底，一起重建；Debian 還沒有修正版的漏洞要等上游。`imageio-ffmpeg` 內附的 ffmpeg 執行檔不在自動掃描範圍內，它的漏洞要等 `imageio-ffmpeg` 發布新版才能更新，不在上述時限內。
