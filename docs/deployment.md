# 部署

[README](../README.md) · **部署** · [設定](configuration.md) · [運作方式](how-it-works.md) · [API](api.md) · [命令列、MCP 與 Skill](cli.md) · [效能實測](benchmarks.md) · [疑難排解](troubleshooting.md)

安裝、啟動、更新與日常維運。每個環境變數的說明見[設定](configuration.md)。

**本頁**：[Windows](#windows-安裝腳本) · [Linux](#linux-安裝腳本) · [macOS](#macos-安裝腳本) · [Docker](#docker) · [第一次啟動](#第一次啟動) · [更新版本](#更新版本) · [讓其他電腦連線](#讓其他電腦連線) · [從手機或平板使用](#從手機或平板使用) · [多人使用](#多人使用) · [監看資料夾](#監看資料夾) · [檔案權限](#檔案權限) · [日誌](#日誌) · [字幕字型](#字幕字型) · [資源限制與轉呼叫](#資源限制與轉呼叫) · [限制](#限制) · [GPU 支援](#gpu-支援) · [不支援或未實測的硬體](#不支援或未實測的硬體)

| 方式 | 適用 | GPU |
| --- | --- | --- |
| [Windows 安裝腳本](#windows-安裝腳本) | 個人電腦 | Intel 內顯（OpenVINO）、NVIDIA（CUDA），自動偵測 |
| [Linux 安裝腳本](#linux-安裝腳本) | 個人電腦、伺服器 | Intel 內顯（OpenVINO）、NVIDIA（CUDA）、AMD（ROCm），自動偵測 |
| [macOS 安裝腳本](#macos-安裝腳本) | Apple Silicon 的 Mac | 不用 GPU，以 CPU（OpenVINO）推論 |
| [Docker](#docker) | 伺服器 | 沒有顯示卡用 `compose.yaml`；NVIDIA 再疊加 `compose.cuda.yaml`，AMD（只限 Linux 主機）再疊加 `compose.rocm.yaml`。不支援 Intel 內顯 |

安裝前先看：

- 請下載 [Releases](https://github.com/Scorpio-meow/ListenMiao/releases/latest) 的 `listenmiao-<版本>.zip`。`git clone` 只給開發用：服務行程讀得到 `.git` 裡的完整歷史與遠端網址，網址裡可能帶著 GitHub 權杖。
- 電腦上有別人的帳號時，請先設定 [`ASR_ACCESS_TOKEN`](configuration.md#存取權杖)。它是 `off` 時，每個帳號都能用瀏覽器讀取、修改所有逐字稿與語者庫，[檔案權限](#檔案權限)擋不住。
- 安裝腳本最後會問要不要安裝 [Agent Skill](cli.md#agent-skill)（已經裝過就不問），直接按 Enter 就會安裝；沒有終端機可以回答時不安裝。

## Windows 安裝腳本

把 `listenmiao-<版本>.zip` 解壓縮，在專案根目錄的 PowerShell 執行：

```powershell
powershell -ExecutionPolicy Bypass -File scripts\install.ps1
```

腳本會安裝 [uv](https://docs.astral.sh/uv/) 與 Python 環境、從 `.env.example` 建立 `.env`，並在桌面建立「ListenMiao」捷徑。偵測到 `nvidia-smi` 時裝 CUDA 版 PyTorch，否則裝 CPU 版。

| 參數 | 作用 |
| --- | --- |
| `-Device cpu`、`-Device cuda` | 指定 PyTorch 版本 |
| `-NoShortcut` | 不建立桌面捷徑 |
| `-Tray` | 這次建立的捷徑不開終端機視窗，即使 `.env` 的 `ASR_TRAY` 是 `off`；下次執行沒加就不算數 |

之後點桌面捷徑或執行 `scripts\start.ps1` 啟動，就緒後自動開啟瀏覽器（加 `-NoBrowser` 則不開）。預設不開終端機視窗（`.env` 的 `ASR_TRAY=on`），圖示放在工作列右下角的系統匣；看不到時，從「顯示隱藏的圖示」把它拖到工作列上。

- 在圖示上按一下開啟網頁；按右鍵可以開啟日誌資料夾，或選「結束 ListenMiao」正常關閉服務。
- 服務已經在執行或啟動中時再點捷徑，只會開啟網頁，不會再啟動一份。
- 啟動失敗或更新出問題時跳出訊息視窗，附上最後幾行輸出。啟動時的錯誤在 `ASR_DATA_DIR/logs/console.log`，更新的輸出在同一個資料夾的 `update.log`，見[日誌](#日誌)。
- 埠被別的程式占用時不會開啟網頁，會用訊息視窗說明。
- 從終端機執行 `scripts\start.ps1` 時，也會改用隱藏視窗重新啟動自己，視窗可能閃一下。

**開著終端機視窗**：把 `.env` 的 `ASR_TRAY` 改成 `off`，再執行一次 `scripts\install.ps1`（不加 `-Tray`）。關閉視窗即停止服務；啟動失敗或服務異常結束時，視窗會停住並顯示原因，按 Enter 才關閉，見[疑難排解](troubleshooting.md#啟動不了)。

不用腳本也可以手動執行，再開啟 <http://127.0.0.1:7860>：

```powershell
uv sync --frozen
uv run --no-sync python -m app.envfile .env.example .env
uv run --no-sync --env-file .env python -m app
```

`.env` 要用第二行建立，不要直接複製 `.env.example`，否則少了依系統而不同的設定，服務會拒絕啟動，見[設定](configuration.md#env)。

模型權重的下載快取沿用 Hugging Face 的 `HF_HOME`（通常是 `%USERPROFILE%\.cache\huggingface`）。

## Linux 安裝腳本

在專案根目錄：

```bash
bash scripts/install.sh
bash scripts/start.sh
```

偵測到 `nvidia-smi` 時裝 CUDA 版 PyTorch，偵測到 `rocm-smi` 或 `amd-smi` 時裝 ROCm 版，否則裝 CPU 版；可以用 `bash scripts/install.sh cpu`、`cuda` 或 `rocm` 指定。ROCm 需要主機已安裝 AMD 的 ROCm 驅動，且使用者在 `video`、`render` 群組。

`.env` 的字幕字型是 `Noto Sans CJK TC`。系統裡沒有時（Debian、Ubuntu 要裝 `fonts-noto-cjk`），燒錄字幕會改用其他字型，見[字幕字型](#字幕字型)。

## macOS 安裝腳本

需要 Apple Silicon（M 系列晶片）與 macOS 14 以上。在專案根目錄的終端機：

```bash
bash scripts/install.sh
bash scripts/start.sh
```

安裝腳本會在桌面建立「ListenMiao」捷徑（`ListenMiao.command`）。之後點兩下捷徑或執行 `bash scripts/start.sh` 啟動，就緒後自動開啟瀏覽器；關閉終端機視窗即停止服務。專案資料夾搬到別處後，要再執行一次 `bash scripts/install.sh` 更新捷徑。

- 推論只用 CPU（OpenVINO），用不到 Apple 的 GPU 與神經網路引擎。
- 字幕字型是 macOS 內建的蘋方，不用另外安裝。0.7.16 與更早的版本建立的 `.env` 要自己改，見[字幕字型](#字幕字型)。
- Intel Mac 無法原生安裝（OpenVINO 2026 與 PyTorch 2.3 起都沒有 Intel Mac 版），請改用 [Docker](#docker) 的 CPU 版。
- Apple Silicon 上用 Docker 時要在本機建置（`docker compose up -d --build`）：發布的映像檔只有 x86（`linux/amd64`），靠模擬執行會明顯變慢。

## Docker

### CPU

適合沒有 Intel 內顯的 Linux 伺服器。Docker Desktop（WSL2）的容器拿不到 Intel 內顯，也只能用 CPU。

1. 建立 `.env`。Linux 與 macOS 用下面的指令，`.env` 一建立就只有你的帳號能讀寫：

   ```bash
   install -m 600 .env.example .env
   ```

   Windows 的 Docker Desktop 改用這個指令，再照[檔案權限](#檔案權限)收緊 `.env`：

   ```powershell
   Copy-Item .env.example .env
   ```

2. 把 `.env` 的 `ASR_ACCESS_TOKEN` 設成一組[存取權杖](configuration.md#存取權杖)。容器內一律監聽 `0.0.0.0`，沒有權杖時服務會拒絕啟動。
3. 建置並啟動：

   ```bash
   docker compose up -d --build
   ```

- 照 `.env.example` 的設定，只能在這台主機用 `http://127.0.0.1:7860` 開啟；從其他電腦連線見[讓其他電腦連線](#讓其他電腦連線)。
- 資料（權重快取、轉換後的模型、硬體設定檔、辨識結果、使用者帳號、詞彙表、語者庫、日誌）存在 `listenmiao_asr-data` volume，重建映像檔不會重新下載或重新調校。
- `ASR_DOCKER_SUBNET` 的網段不能和現有的網路衝突。
- 轉換 Breeze ASR 26（原始權重 6 GB）時容器記憶體峰值約 6 GB，Docker Desktop 建議至少配置 8 GB（WSL2 預設為實體記憶體的一半）。

### NVIDIA GPU（CUDA）

需要 NVIDIA Container Toolkit。在 `.env` 設定：

```dotenv
COMPOSE_FILE=compose.yaml:compose.cuda.yaml
COMPOSE_PATH_SEPARATOR=:
ASR_TORCH_GROUP=cu130
ASR_IMAGE=listenmiao:cuda
ASR_CUDA_DEVICE_ID=0
```

- `ASR_CUDA_DEVICE_ID` 是主機上 `nvidia-smi` 的 GPU 編號（依 PCI 匯流排排序）。容器裡只看得到這一張卡，編號是 0。
- 自動調校會實測這張卡（PyTorch 的 `cuda:0`）與 CPU。OpenVINO 不用 NVIDIA 卡，原因見[自動調校](how-it-works.md#自動調校)。
- 映像檔約 10 GB。

### AMD GPU（ROCm）

只支援 Linux 主機，需要已安裝 AMD 的 ROCm 驅動。在 `.env` 設定：

```dotenv
COMPOSE_FILE=compose.yaml:compose.rocm.yaml
COMPOSE_PATH_SEPARATOR=:
ASR_TORCH_GROUP=rocm72
ASR_IMAGE=listenmiao:rocm
ASR_VIDEO_GID=44
ASR_RENDER_GID=110
```

- `ASR_VIDEO_GID`、`ASR_RENDER_GID` 填主機上 `getent group video render` 顯示的 GID，容器靠這兩個群組存取 `/dev/kfd` 與 `/dev/dri`。
- 不在 ROCm 官方支援清單的消費級顯示卡，可能需要在 `.env` 加上 `HSA_OVERRIDE_GFX_VERSION`。
- 映像檔 10 GB 以上。

### 使用發布的映像檔

每次發布都會把三種映像檔推到 GitHub Container Registry。下表的標籤只跟著最高的版本；每個版本另有 `<版本>-cpu` 這類固定標籤。

| 標籤 | PyTorch |
| --- | --- |
| `ghcr.io/<owner>/<repo>:cpu`、`ghcr.io/<owner>/<repo>:latest` | CPU |
| `ghcr.io/<owner>/<repo>:cuda` | CUDA 13.0 |
| `ghcr.io/<owner>/<repo>:rocm` | ROCm 7.2 |

在 `.env` 把 `ASR_IMAGE` 設成對應的映像檔（GPU 版也照上面設定 `COMPOSE_FILE` 等），然後：

```bash
docker compose pull
docker compose up -d --no-build
```

### 驗證下載的檔案與映像檔

Release 附的 `listenmiao-<版本>.zip`、`listenmiao-<版本>.zip.sha256`、`listenmiao-manifest.json`、`update.py`、`update.ps1`、`update.sh`，以及 GHCR 的三種映像檔，都有 GitHub 的[來源證明（build provenance）](https://docs.github.com/en/actions/how-tos/secure-your-work/use-artifact-attestations/use-artifact-attestations)，證明它們由本專案的發布流程建置。0.7.28 起的版本才有。

用更新腳本或在網頁上更新時，更新程式會自己驗證：

- 執行新版的 `update.py`、換上 zip 裡的檔案之前，都用 [sigstore-python](https://github.com/sigstore/sigstore-python) 驗證：證明要由 GitHub Actions 簽發，簽發者是本專案的 `.github/workflows/release.yml` 在這個版本的標籤上（例如 `refs/tags/v0.7.29`），證明裡的雜湊也要和下載到的檔案相同。
- 找不到證明、任何一項不符，或連不上 GitHub、Sigstore 時，更新會停下，不動任何檔案。
- 這份安裝沒有附檔案清單時，會向 GitHub 下載舊版的清單並同樣驗證。清單沒有可信的證明時（例如 0.7.27 以前的版本），和新版不同的檔案全部換成新版，原本的內容另存在 `.update/replaced-<版本>/`；不刪除任何檔案，`models.json` 仍保留你改過的版本。

從 0.7.27 以前的版本更新的那一次沒辦法驗證。更新腳本會顯示「這次沒辦法驗證」的警告後照常更新；在網頁上更新則不會驗證也不會提醒。在意的話，先照下面的指令手動驗證最新版的 zip 再更新。

手動驗證需要 [GitHub CLI](https://cli.github.com/)，參數見 [`gh attestation verify`](https://cli.github.com/manual/gh_attestation_verify)：

```bash
gh attestation verify listenmiao-<版本>.zip --repo <owner>/<repo> --cert-identity "https://github.com/<owner>/<repo>/.github/workflows/release.yml@refs/tags/v<版本>"
gh attestation verify oci://ghcr.io/<owner>/<repo>:<版本>-cpu --repo <owner>/<repo> --cert-identity "https://github.com/<owner>/<repo>/.github/workflows/release.yml@refs/tags/v<版本>"
```

- `--cert-identity` 限定簽發者是這個版本標籤上的發布流程；只給 `--repo` 的話，這個 repo 裡任何一個工作流程簽發的證明都會通過。
- 網址裡 `<owner>/<repo>` 的大小寫要和 GitHub 上相同，`ghcr.io` 後面的則一律小寫。
- 驗證失敗時不要使用該檔案。
- 映像檔的標籤可以被改指。要固定在驗證過的內容，把 `ASR_IMAGE` 設成 `ghcr.io/<owner>/<repo>@sha256:<digest>`，驗證時也把 `:<版本>-cpu` 換成 `@sha256:<digest>`。

0.7.29 起的映像檔附有 SBOM（所有套件與版本的清單），用 `docker buildx imagetools inspect ghcr.io/<owner>/<repo>:cpu --format "{{json .SBOM}}"` 查看。

### 容器加固

`compose.yaml` 設定了下列限制，GPU 的疊加檔（`compose.cuda.yaml`、`compose.rocm.yaml`）不會取消它們：

- `cap_drop: [ALL]`：容器以非 root 的 `asr`（UID 10001）執行，只聽 `ASR_PORT`（預設 7860），不需要任何 Linux capability。
- `security_opt: ["no-new-privileges:true"]`：行程不能靠 setuid 之類的方式取得更多權限。
- `logging: {driver: local}`：終端機輸出由 Docker 的 [`local` 日誌驅動程式](https://docs.docker.com/engine/logging/drivers/local/)保存，每個容器約保留 100 MB，自動輪替並壓縮。Docker 預設的 `json-file` 不輪替，可能慢慢塞滿主機磁碟。

映像檔的更新：

- 基底映像與 uv 映像在 `Dockerfile` 以 `標籤@sha256:…` 固定，由 Dependabot 提出更新。Python 基底映像不等 7 天冷卻期，只跟著 3.12，不會自動升到 3.13 以上。
- 建置時會先裝好 Debian 當下的更新（`apt-get upgrade`）。自己建置時 Docker 會沿用上次的結果，要拿到新的更新請用 `docker compose build --pull --no-cache`。
- 映像檔裡沒有 uv 與 pip。

沒有加 `read_only: true`，因為推論子行程會把 [OpenVINO 的用量回報設定](../PRIVACY.md#用量回報)寫進家目錄，其他寫入也未實測。要自行嘗試，請把家目錄與 `/tmp` 掛成可寫的 `tmpfs`，並先確認辨識、轉換模型與燒錄字幕都能完成。

`compose.rocm.yaml` 的 `seccomp=unconfined` 會關掉 Docker 預設的系統呼叫過濾，在多人共用的主機上請留意。[ROCm 的 Docker 說明](https://rocm.docs.amd.com/projects/install-on-linux/en/latest/how-to/docker.html)把它列為可選的旗標；沒有它的 ROCm 主機還沒實測過，所以保留。疊加後 `no-new-privileges:true` 仍然有效，因為列表是附加而不是取代（見[合併規則](https://docs.docker.com/reference/compose-file/merge/)）。

### 權杖與 Docker secrets

`ASR_ACCESS_TOKEN` 會出現在容器的環境變數裡，能執行 `docker inspect listenmiao` 的人都看得到。多人共用的主機上，請限制誰能使用 Docker（加入 `docker` 群組等同於 root）。服務只從環境變數讀權杖，不會讀 [Docker secrets](https://docs.docker.com/compose/how-tos/use-secrets/) 掛在 `/run/secrets/` 的檔案。

### 模型下載完後擋下對外連線

所有模型都準備好之後，辨識、分辨說話者與自動標點都不需要連到外面。在 Linux 主機上擋掉容器的對外連線：

1. 在 `.env` 加上 `HF_HUB_OFFLINE=1`，讓 Hugging Face 的程式只用已經下載的檔案；執行 `docker compose up -d` 重新建立容器。
2. 在主機的防火牆擋下容器網段主動發起的連線，網段填 `.env` 的 `ASR_DOCKER_SUBNET`：

   ```bash
   sudo iptables -I DOCKER-USER -s 192.168.202.0/24 ! -d 192.168.202.0/24 -m conntrack --ctstate NEW -j REJECT
   ```

3. 確認連不出去，這行指令應該以錯誤結束：

   ```bash
   docker compose exec listenmiao python -c "import urllib.request; urllib.request.urlopen('https://huggingface.co', timeout=5)"
   ```

- `DOCKER-USER` 是 Docker 留給使用者放規則的地方，見 Docker 的[防火牆說明](https://docs.docker.com/engine/network/firewall-iptables/)。瀏覽器連進來的請求與回應不受影響。
- 這條規則重新開機後會消失，要在 Docker 啟動後再加一次。它擋不住容器連到這台主機本身的服務。
- `models.json` 有 `remote` 模型時要另外放行那台服務。疊加 `compose.remote-net.yaml` 時容器多一個網段，也要替它加規則。
- 網頁上的「檢查更新」會連不上 GitHub。
- 換模型或刪掉快取之後需要重新下載，先拿掉規則與 `HF_HUB_OFFLINE=1`。

## 第一次啟動

第一次啟動會：

- 從 Hugging Face 下載兩個模型的原始權重；分辨說話者與自動標點的模型（共約 330 MB）在背景下載。
- [自動調校](how-it-works.md#自動調校)：實測各裝置與權重格式，挑出最快的設定。在 Core i7-9700（8 GB 記憶體）上約 7–9 分鐘，其他機器見[效能實測](benchmarks.md#辨識速度與自動調校)。期間暫時多佔約 4–7 GB 磁碟，調校完只留選中的格式。
- 把另一個模型轉成選中的格式；Breeze ASR 26 轉 int8 在 Core i7-9700 上約 7 分鐘。

進度顯示在狀態列，預設模型準備好就能先用。之後啟動約 15 秒就緒。

- 記憶體：轉換期間峰值約 9.5 GB；8 GB 記憶體的電腦也能完成，但會大量使用分頁檔、比較慢。
- 磁碟：Hugging Face 原始權重約 8.7 GB（只在轉換時需要）、轉換後的 int8 模型約 3 GB、內顯編譯快取約 3.7 GB。

## 更新版本

用 zip 安裝的有兩種更新方式；用 git 取得的與 Docker 版見本節後半。

**在網頁上更新**：用桌面捷徑或 `scripts/start` 啟動時，按右下角的版本號，再按「檢查更新」（設了存取權杖時，只有管理員看得到）。有新版會出現「立即更新」，按下後：

1. 服務關閉，啟動腳本從 GitHub 下載新版的 zip，[核對 SHA-256 檢查碼與來源證明](#驗證下載的檔案與映像檔)；不符或沒辦法驗證就停下，不動任何檔案。
2. 把要換掉或刪掉的檔案備份到 `.update/backup/`，換上新版，再依你原本的顯示卡重裝套件（`uv sync`）。
3. 重新啟動服務，網頁確認是原本的服務後自動重新載入。

- 套件裝不起來時，還原成更新前的檔案，用原本的版本啟動。開著終端機視窗時，原因顯示在視窗裡；用系統匣啟動時只跳出「安裝新版的套件失敗，還原成更新前的檔案」，要看原因請關閉服務，再執行 `scripts\update.ps1`。
- 套件裝到一半被中斷（例如視窗被關掉）時，下次用啟動腳本啟動會先把套件裝完，顯示「安裝更新後的套件…」。

**服務沒開或起不來時**：關閉服務後執行更新腳本，它會先問要不要更新：

```powershell
powershell -ExecutionPolicy Bypass -File scripts\update.ps1
```

```bash
bash scripts/update.sh
```

更新不會動 `.env`、資料目錄（辨識結果、使用者帳號、語者庫、詞彙表、日誌）與模型。`.venv` 也保留，只重裝套件。

| 你改過的檔案 | 更新後 |
| --- | --- |
| 新版也改了的（例如 `models.json`） | 保留你的版本，新版另存成同名的 `.new` |
| 新版沒有變動，或已經不需要的 | 不動 |
| `pyproject.toml`、`uv.lock` | 換成新版（版本號與套件清單一定要用新版的），你的版本另存成同名的 `.old` |

這些檔案都會在視窗裡列出來；用系統匣啟動、在網頁上更新時改用訊息視窗，完整內容在 `logs/update.log`。

版本發布滿 90 天時，版本號旁會顯示發布了幾天。

**0.7.0 以前的版本**不能用上面的方式更新，要到 Releases 手動下載新版，再把 `.env` 與資料目錄搬過去。

**退回更新前的檔案**：關閉服務後依序執行，第二行會印出第三行要填的套件組別：

```powershell
uv run --no-sync python -m app.update --root . rollback
uv run --no-sync python -m app.update --root . group
uv sync --frozen --no-default-groups --group <組別>
```

有檔案放不回去時（例如被其他程式開著），其他檔案照樣還原，最後列出沒能還原的；關閉使用它們的程式後再執行一次。用啟動腳本啟動也會把還原做完，但不會重裝套件，之後要關閉服務，再執行上面的 `group` 與 `uv sync`。

**用 git 取得的**：

```powershell
git pull
uv sync --frozen
```

NVIDIA 顯示卡改用 `uv sync --frozen --no-default-groups --group cu130`（AMD 換成 `rocm72`），或重跑安裝腳本。

**Docker**：資料留在 volume 裡，不用搬。

- 自己建置：下載新版的 zip 解壓縮，把 `.env`（和你改過的 `models.json`）搬過去，再執行 `docker compose up -d --build`。用 git 取得的改成 `git pull` 後執行同一個指令。
- 用發布的映像檔：執行 `docker compose pull`、`docker compose up -d --no-build`。

> [!IMPORTANT]
> 新版本可能新增 `.env` 變數，見 [CHANGELOG](../CHANGELOG.md)。安裝與啟動腳本會把還沒有的變數補在 `.env` 檔尾並列出來，已經設定的值不會被改。Docker 不經過啟動腳本，缺少變數時服務會拒絕啟動並說出缺少哪一個；照 `.env.example` 手動補上，或在主機上執行 `uv run --no-sync python -m app.envfile .env.example .env`。

## 讓其他電腦連線

> [!WARNING]
> 有 `ASR_ACCESS_TOKEN` 的人就是管理員，看得到所有人的逐字稿。要給別人用時，請替每個人[新增使用者](#多人使用)，不要把這組權杖交出去。開放前請先看 [SECURITY.md](../SECURITY.md)。

1. 產生一組[存取權杖](configuration.md#存取權杖)，填入 `.env` 的 `ASR_ACCESS_TOKEN`。`ASR_HOST` 不是本機位址時，沒有權杖服務會拒絕啟動。
2. 原生執行：把 `.env` 的 `ASR_HOST` 改成 `0.0.0.0`，並確認防火牆允許該埠。Docker：把 `ASR_PUBLISH_ADDRESS` 改成這台主機的區網 IP（例如 `192.168.1.10`），只在那張網卡開放。
   - `ASR_PUBLISH_ADDRESS` 不建議改成 `0.0.0.0`（所有網路介面）：在 Linux 主機上，UFW 擋不住 Docker 發布的埠，firewalld 則預設放行 Docker 的網路，見 Docker 的[封包過濾與防火牆](https://docs.docker.com/engine/network/packet-filtering-firewalls/)。
   - 改成區網 IP 後，這台主機也要用 `http://<區網 IP>:7860` 開啟，`127.0.0.1` 連不到。這個 IP 要固定（路由器的 DHCP 保留或手動設定），變了要跟著改 `.env`。
3. 把其他電腦要用的 IP 或名稱加進 `ASR_ALLOWED_HOSTS`，例如 `ASR_ALLOWED_HOSTS=127.0.0.1,localhost,192.168.1.10`（見[設定](configuration.md#接受的主機名稱)）；沒列入的名稱會回 400。
4. 重新啟動服務，Docker 版執行 `docker compose up -d`。
5. 其他電腦開啟 `http://<這台電腦的 IP>:7860` 並登入；同一個瀏覽器 30 天內不必再登入。

健康檢查 `/api/health` 與 [`/metrics`](api.md#get-metrics) 不需要權杖：連得到服務的人都看得到使用量（工作數、音訊秒數、模型狀態），以及處理中的工作的階段、進度、已處理多久與音訊長度，看不到檔名、使用者與內容。

以 http 連線時，權杖、密碼、錄音與逐字稿都以明文傳送，只適合信任的區網；瀏覽器也只允許 HTTPS 或 `localhost` 的網頁使用麥克風。其他情況請改用 [HTTPS](#從手機或平板使用)。

只想在某台電腦的 Chrome 或 Edge 測試錄音，可以在那台電腦開 `chrome://flags/#unsafely-treat-insecure-origin-as-secure`（Edge 是 `edge://flags/#unsafely-treat-insecure-origin-as-secure`），把「Insecure origins treated as secure」改成 Enabled，填入服務的完整網址（例如 `http://192.168.1.10:7860`，多個用逗號分隔），再按 Relaunch。手機瀏覽器沒有這個選項。

### 反向代理與 HSTS

以 nginx 為例，放在提供 HTTPS 的 `server` 區塊裡：

```nginx
location / {
    proxy_pass http://127.0.0.1:7860;
    proxy_set_header Host $http_host;
    proxy_set_header X-Forwarded-For $remote_addr;
    proxy_set_header X-Forwarded-Proto $scheme;
    proxy_read_timeout 600s;
    proxy_request_buffering off;
    client_max_body_size 2100m;
    add_header Strict-Transport-Security "max-age=31536000" always;
}
```

- **`Host`**：照瀏覽器送來的轉送，連埠號一起。改送代理自己的名稱時，不在 `ASR_ALLOWED_HOSTS` 裡的回 400；在裡面的話網頁打得開，但登入與寫入的 `Origin` 對不上，會回 403。
- **`X-Forwarded-For`**：用連線的來源位址蓋掉，不要照轉用戶端送來的值或接在後面，否則日誌的來源位址與權杖錯誤次數都能偽造。
- **讀取逾時**：`POST /api/jobs` 等檔案解碼完才回應，nginx 預設等 60 秒就斷線，所以上面設 10 分鐘。解碼一個檔案約以 `ASR_MAX_AUDIO_SECONDS` 加 120 秒為限，同時解碼的檔案太多時，之前還會排隊最多 15 分鐘；磁碟很慢或很多人同時上傳時，請把逾時調長。
- **上傳大小**：上限要比 `ASR_MAX_UPLOAD_MB` 大一點；nginx 預設只收 1 MB。
- **`proxy_request_buffering off`**：邊收邊轉送。nginx 預設先把整個檔案存到自己的磁碟才轉給 ListenMiao 檢查權杖，沒有權杖的人也能把磁碟塞滿。
- **http 的請求**：只把網頁轉址到 https，`/api/` 直接拒絕（例如回 403）；或乾脆不開 http 的埠。程式填錯成 `http://` 時，權杖在轉址之前就已經以明文送出，轉址只會讓人沒發現。
- **TLS**：只允許 TLS 1.2 以上。
- **停止 ListenMiao 時**：這台電腦有別人的帳號的話，要一起停掉代理（或至少停掉這個 `server`）。否則別人的程式可以占用 7860 埠，遠端的使用者會把登入的權杖、密碼與 cookie 交給它。
- **主機名稱**：給 ListenMiao 一個自己的名稱（例如 `asr.example.com`）。cookie 不分埠號，同一個名稱上其他埠的服務也會收到登入 cookie，拿到的人就能用它登入。

#### 代理後面的來源位址

ListenMiao 只相信 [`FORWARDED_ALLOW_IPS`](configuration.md#反向代理的來源位址) 列出的代理送來的 `X-Forwarded-For`、`X-Forwarded-Proto`；沒設定時只看連線的真正位址。

| 代理在哪裡 | 在 `.env` 加上 |
| --- | --- |
| 同一台電腦（nginx、Caddy、`tailscale serve`），ListenMiao 不在 Docker 裡 | `FORWARDED_ALLOW_IPS=127.0.0.1` |
| 其他容器或另一台主機 | `FORWARDED_ALLOW_IPS=<代理的位址>`，可以是 IP 或網段，多個用逗號分隔；位址要固定，例如在 `ASR_DOCKER_SUBNET` 內指定 |
| 主機上，ListenMiao 在 Docker 裡 | Docker 閘道的位址：先不設定，經過代理開一次網頁，日誌顯示的來源位址就是要填的 |

- 列了 `127.0.0.1` 或 `::1` 其中一個時，另一個也一起相信。
- 設成 `127.0.0.1` 或 Docker 閘道之後，這台電腦的其他帳號就能編造來源位址。和別人共用的電腦請不要設定。
- 不要設成 `*`，除非服務只有代理連得到：任何能直接連到服務的人都能編造來源位址。

不設定也能使用，登入 cookie 照樣只在 HTTPS 傳送。差別有三個：

- 讀取資料的請求看不出是不是 HTTPS，仍會接受沒有 `__Host-` 前綴的 cookie。
- 日誌的來源都是代理的位址，代理後面的所有裝置共用同一份權杖與密碼的錯誤次數：一分鐘內合計錯 10 次，還沒登入的人都要等一分鐘。
- 代理不在同一台電腦，或 ListenMiao 在 Docker 裡時，代理後面的所有人合用一個來源最多 64 個連線的上限；很多人同時使用時請設定。

#### HSTS

`Strict-Transport-Security` 由 HTTPS 反向代理送，ListenMiao 本身不送：HSTS 會套用到整個主機名稱的所有埠，可能讓同一個名稱下只提供 http 的其他服務打不開。

- 先用較短的 `max-age`（例如 300 秒）試，確認沒問題再拉長到一年（`max-age=31536000`）。
- 所有子網域都提供 HTTPS 時才加 `includeSubDomains`，否則只有 http 的子網域會打不開。
- 不要加 `preload`：加入瀏覽器的預載清單後很難撤回。

## 從手機或平板使用

辨識在這台電腦上跑，手機與平板只用瀏覽器開網頁：上傳或錄音、播放、校對、匯出。iPhone、iPad 的 Safari 只在 HTTPS 網頁開放麥克風，所以要用 HTTPS 連線。

下面兩種做法，ListenMiao 都只監聽 `127.0.0.1:7860`，HTTPS 由 `tailscale serve` 或反向代理負責：

- 請一定設定 `ASR_ACCESS_TOKEN`。這時服務不會強制要求，但網路裡有別人的裝置、或手機遺失時，權杖是最後一道防線。
- 手機網址裡的名稱或 IP 要以逗號接在 `ASR_ALLOWED_HOSTS` 的 `127.0.0.1,localhost` 後面，沒列入會回 400（見[設定](configuration.md#接受的主機名稱)）。

### 用 tailscale serve（建議）

[Tailscale](https://tailscale.com/) 讓登入同一個 tailnet 的裝置互相連線。`tailscale serve` 在這台電腦提供 HTTPS 網址，憑證自動申請與更新，只有 tailnet 裡的裝置連得到，也不必開防火牆。

1. 這台電腦與手機都安裝 Tailscale，登入同一個 tailnet。
2. tailnet 要開啟 MagicDNS 與 HTTPS Certificates（Tailscale 管理頁面的 DNS 分頁）；還沒開的話，第一次執行 `tailscale serve` 時會印出開啟的網址。
3. 在 `.env` 設定 `ASR_ACCESS_TOKEN`。
4. 啟動 ListenMiao 後，在這台電腦執行：

   ```powershell
   tailscale serve --bg 7860
   ```

   會印出 `https://<電腦名稱>.<tailnet 名稱>.ts.net/` 這類網址。
5. 把網址裡的 `<電腦名稱>.<tailnet 名稱>.ts.net` 加進 `ASR_ALLOWED_HOSTS`，重新啟動 ListenMiao。
6. 手機開啟 Tailscale app 並連線，用 Safari 或 Chrome 開啟該網址並登入；第一次按「錄音」時允許使用麥克風。

| 指令 | 作用 |
| --- | --- |
| `tailscale serve status` | 列出目前開放的網址 |
| `tailscale serve reset` | 停止開放（會清掉這台電腦所有的 `tailscale serve` 設定） |

- 不要用 `tailscale funnel`，它會把服務開放到整個網際網路。
- `--bg` 的設定在 ListenMiao 停止、電腦重新開機後仍然生效。這台電腦有別人的帳號時，停止 ListenMiao 之前先執行 `tailscale serve reset`，原因見[反向代理與 HSTS](#反向代理與-hsts)。
- 要讓日誌記下每支裝置的位址、權杖錯誤次數也分開計算，見[代理後面的來源位址](#代理後面的來源位址)。
- 電腦名稱與 tailnet 名稱會出現在公開的憑證透明度紀錄；不想公開的名稱請先在 Tailscale 改名。

### 區網自簽憑證

沒有 Tailscale 時，也可以在這台電腦跑 HTTPS 反向代理（例如 Caddy 的 `tls internal`，或用 mkcert 產生憑證），轉到 `http://127.0.0.1:7860`。代理的設定，以及停止 ListenMiao 時要一起停掉代理的原因，見[反向代理與 HSTS](#反向代理與-hsts)。

- 反向代理用另一個埠（例如 443 或 8443），防火牆只開那個埠；ListenMiao 維持只監聽本機的 7860。
- 每支手機、平板都要安裝並信任自己產生的根憑證。iPhone、iPad 安裝描述檔後，還要到「設定 → 一般 → 關於本機 → 憑證信任設定」打開完整信任；Android 要在系統設定安裝 CA 憑證，有些瀏覽器不採用使用者自行安裝的憑證。
- 不要在憑證警告頁直接按「繼續前往」：連線沒有驗證對方身分，各瀏覽器對這種頁面能不能用麥克風的處理也不一致。
- 憑證綁定網址裡的 IP 或名稱；電腦的區網 IP 變了（例如 DHCP 重新分配）就要重發憑證，或改成固定 IP。
- 根憑證的私鑰要保管好：拿到它的人可以對信任它的裝置冒充任何網站。
- Caddy 轉送時保留原本的 `Host`；其他反向代理若改送自己的名稱，被拒絕時日誌會記下服務實際收到的名稱。

### 手機上操作

- 寬度不到 900 像素時改成單欄，由上往下是工具列、時間軸、字幕、工作、字幕編輯、說話者、匯出與資訊。
- 在波形上輕點會跳到該處，左右拖曳可以移動播放位置；上下滑動照常捲動頁面。
- 匯出的檔案存到瀏覽器的下載位置（iPhone 是「檔案」app 的「下載項目」）。
- iPhone 錄音時請讓 Safari 留在前景、不要鎖定螢幕，否則錄音可能中斷。
- 關掉手機的網頁後工作照樣繼續；重新開啟網頁會回到上次的工作。

## 多人使用

設了 `ASR_ACCESS_TOKEN` 後，可以替每個人新增帳號，各自只看得到自己的工作。持有這組權杖的人是唯一的管理員。它是 `off` 時沒有帳號，連得到服務的人都等於管理員。

### 新增使用者

1. 用 `ASR_ACCESS_TOKEN` 登入網頁，按工具列上的「管理員」開啟「帳號」。
2. 在「使用者」填對方的帳號，按「新增」。
3. 網頁顯示這個人的權杖，只顯示這一次。複製後當面或用加密的管道交給對方；弄丟了就按那個人的「重設」再產生一個。
4. 對方用這個權杖登入網頁，按工具列上自己的帳號，在「目前的密碼或權杖」填這個權杖，再按「換新權杖」，換成只有自己知道的。
   - 也可以在那裡設定密碼，改用帳號與密碼登入，權杖仍然有效。密碼要 12 到 128 個字元，不能太容易猜到，也不能包含自己的帳號。
   - 請先換權杖再設密碼：用權杖確認換新時，原本的密碼會移除。
5. 對方要用命令列工具、MCP server 或 Agent Skill 時，在自己的電腦填自己的權杖，見[連線設定](cli.md#連線設定)。

> [!IMPORTANT]
> 不只你一個人登入時，請用 HTTPS（[`tailscale serve`](#用-tailscale-serve建議) 或[反向代理](#反向代理與-hsts)）。用 http 時，同一個網路裡攔到權杖、密碼或登入 cookie 的人，就能用那個人的身分登入。

### 每個人能做什麼

| 對一個工作 | 送出的人 | 分享對象 | 管理員 |
| --- | --- | --- | --- |
| 看字幕、匯出、燒錄字幕 | 可以 | 可以 | 可以 |
| 取消排隊中或處理中的工作 | 可以 | 不行 | 可以 |
| 修改字幕、替說話者改名、記住聲音、改分享設定 | 可以 | 不行 | 不行 |

- **分享**：開啟自己的工作，在右側的「分享」勾選要給誰看，或勾「公開給所有使用者」。沒登入的人看不到公開的工作。還沒有其他使用者時不會出現「分享」。
- **詞彙表**：熱詞與取代規則每人一份，互相看不到。
- **語者庫**：所有人共用一份，都看得到名字，記住的聲音也會在每個人的錄音裡自動認出；只有第一個記住的人或管理員能刪除。
- **只有管理員能用**：新增與刪除使用者、「硬體」、檢查與執行更新。監看資料夾的工作也算管理員的，用管理員的詞彙表。
- **排隊**：所有人共用同一個佇列，先送先做，`ASR_MAX_QUEUE` 也是合計。

能登入這台電腦並讀取資料目錄的人，不經過網頁就讀得到所有人的資料，見 [SECURITY.md](../SECURITY.md#帳號與權限)。

### 管理使用者

- **忘記密碼或弄丟權杖**：管理員在「帳號」按那個人的「重設」，把新的權杖交給對方，對方登入後再換新一次。原本的權杖、密碼與代理專用權杖都會失效，所有瀏覽器都要重新登入；工作與詞彙表不變。
- **換新權杖、改密碼與登出其他瀏覽器**：還有檔案在上傳時不能做，請等上傳完成。
- **懷疑權杖或密碼外流**：權杖外流時，本人在「帳號」按「換新權杖」；密碼外流時更改密碼。網頁會顯示還有幾個工作是公開或分享中的，請檢查是不是自己設的。哪些憑證會一起失效，見 [SECURITY.md](../SECURITY.md#部署範圍)。
- **刪除使用者**：按「刪除」後，那個人的工作、逐字稿、燒好的影片與詞彙表一起刪除，無法復原；他記住的聲音留在語者庫，要刪除請到「語者庫」。
- **換掉 `ASR_ACCESS_TOKEN`**：改 `.env` 後，原生安裝重新啟動服務；Docker 版執行 `docker compose up -d`（`docker compose restart` 不會重新讀取 `.env`，舊權杖仍然有效）。所有人的瀏覽器都要重新登入，其他人的權杖與密碼不變。權杖外流時還要刪除不認得的使用者、重設每位使用者，見 [SECURITY.md](../SECURITY.md#部署範圍)。
- **帳號存在哪裡**：`ASR_DATA_DIR/users.json`，只有權杖與密碼的雜湊。這個檔案讀不了，或有使用者時把 `ASR_ACCESS_TOKEN` 改回 `off`，服務都會拒絕啟動，見[疑難排解](troubleshooting.md#啟動不了)。

## 監看資料夾

把 `.env` 的 `ASR_WATCH_DIR` 設成一個資料夾，服務開著時，放進去的錄音或影片會自動辨識，結果寫在原檔旁邊，例如 `週會.m4a` 會產生 `週會.m4a.srt`、`週會.m4a.md`。模型、說話者、標點、格式與檢查間隔由 `ASR_WATCH_*` 決定（見[設定](configuration.md#env)），熱詞與取代規則用管理員的「詞彙」。結果也會出現在管理員的「工作」清單，可以校對、匯出或[分享](#多人使用)。

- 只看資料夾本身，不看子資料夾；副檔名要是常見的音訊或影片格式，`.` 或 `~$` 開頭的暫存檔不處理。
- 符號連結、Windows 的 junction 與指到資料夾外面的檔案會略過，並在日誌記一行。
- 檔名太長、寫不出結果檔，或某個檔案讀不到時，只略過那個檔案，原因顯示在管理員的網頁上。
- 檔案大小與修改時間連續兩次檢查都相同才送出，避免讀到還在複製的檔案。
- 所有格式的結果都已存在，或旁邊有 `檔名.error.txt`（無法解析或辨識失敗的原因），就不再處理；刪掉 `.error.txt` 或結果檔即可重新辨識。已存在的結果檔不會被覆蓋。
- 服務沒開時放進去的檔案，下次啟動時會補做；重新啟動時還在處理的檔案會重新辨識。

Docker 版要用 `compose.watch.yaml` 把主機資料夾掛進容器：

```dotenv
COMPOSE_FILE=compose.yaml:compose.watch.yaml
COMPOSE_PATH_SEPARATOR=:
ASR_WATCH_SOURCE=/srv/recordings
```

這時 `ASR_WATCH_DIR` 會被改成容器內的 `/watch`，即使 `.env` 填 `off` 也會啟用監看。容器以 UID 10001 執行，主機資料夾要讓它能讀寫。

## 檔案權限

`.env` 裡有存取權杖與金鑰，資料目錄（`ASR_DATA_DIR`）裡有錄音、逐字稿、語者庫的聲紋與日誌，都只該讓執行服務的帳號讀寫。啟動腳本每次都會檢查這兩者的權限：

- Windows 只要和下面不同、Linux 與 macOS 只要群組或其他人有任何權限，就改掉並印出一行「已把 … 改成只有你的帳號…」。改不成時顯示警告，服務照樣啟動。
- 資料目錄還不存在時會先建立；是連結（symlink 或 Windows 的 junction）時，改的是它指向的資料夾。

**一份 ListenMiao 只給一個帳號執行。** 兩個帳號共用同一個資料夾時：

- 第二個帳號讀不到 `.env`，會啟動失敗。
- 在 Windows 上，第二個帳號用系統管理員身分啟動時，權限會改成它的，換第一個帳號打不開。
- 手動把權限加回去沒有用，下次啟動會被改回來。

要給兩個帳號用，選一種做法：

- 由一個帳號執行、設定 `ASR_ACCESS_TOKEN`，再替另一個人[新增使用者](#多人使用)，用瀏覽器開啟。逐字稿各自分開，但執行服務的那個帳號看得到全部。
- 每個帳號在自己的使用者資料夾裡各裝一份，`ASR_PORT` 用不同的埠。逐字稿與語者庫完全分開。

各系統的做法：

- **Windows**（`scripts\start.ps1`）：用 `icacls` 讓 `.env` 與資料目錄不再繼承上層資料夾的權限，只給目前的帳號、`SYSTEM` 與 `Administrators` 完全控制；安裝腳本建立 `.env` 後也會收緊一次。直接建在 `C:\` 底下的資料夾（例如 `C:\code`）預設讓所有登入的使用者都能修改裡面的檔案，所以需要這一步。
  - **程式資料夾**：安裝與啟動腳本把能修改它的其他帳號改成只能讀取和執行，否則他們改掉裡面的程式，下次啟動就會用你的帳號執行。要改的檔案很多時（`.venv` 裡有幾萬個）可能要等一分鐘左右。
  - **上層資料夾**：權限不會動，能修改它的帳號仍可能把整個程式資料夾換掉。最保險的是把 ListenMiao 放在自己的使用者資料夾裡。
  - **每次啟動檢查到哪裡**：資料目錄裡的每個檔案都檢查；程式資料夾只檢查最上面三層，包含 `app`、`scripts` 與 `.venv` 的執行檔，不含更深的檔案（主要是 `.venv` 裡的套件）。要全部檢查一次，重新執行 `scripts\install.ps1`。裡面的連結（symlink 或 junction）一律跳過，它指向的資料夾要自己確認權限。
  - **搬進資料目錄的檔案**：Windows 在同一個磁碟裡搬移檔案時會保留原本的權限，其他帳號可能還讀得到。搬完用啟動腳本重新啟動一次，權限就會改成和資料目錄一樣。不要自己用 `icacls data\* /reset /T` 處理：它會把裡面的連結指向的資料夾的權限也重設掉，加上 `/L` 也一樣。
- **Linux、macOS**（`scripts/start.sh`）：`.env` 改成 `600`、資料目錄改成 `700`；`python -m app.envfile` 也會把群組或其他人讀寫得到的 `.env` 改成 `600`。磁碟不支援權限設定時改不成（例如 WSL 的 `/mnt/c`、exFAT 隨身碟），請把 ListenMiao 放到支援的磁碟，WSL 是放在 Linux 自己的家目錄裡。
- **Docker**：照 [CPU](#cpu) 一節用 `install -m 600` 建立 `.env`；資料在 Docker 的 volume 裡，主機上只有 root 與能使用 Docker 的人存取得到。Windows 的 Docker Desktop 不經過啟動腳本，在專案根目錄的 PowerShell 執行一次：

  ```powershell
  icacls .env /inheritance:r /grant:r "${env:USERDOMAIN}\${env:USERNAME}:F" "*S-1-5-18:F" "*S-1-5-32-544:F"
  ```

## 日誌

日誌印在終端機（Docker 版用 `docker compose logs`），也寫進 `ASR_DATA_DIR/logs/`。Windows 用系統匣啟動時沒有終端機。

| 檔案 | 內容 |
| --- | --- |
| `listenmiao.log` | 網頁行程的紀錄，見下方 |
| `security.log` | 登入與帳號的紀錄，見下方 |
| `inference.log` | 推論子行程的紀錄，見下方 |
| `listenmiao-crash.log`、`inference-crash.log` | 每次啟動記一行；原生程式碼當掉時寫入當下的 Python 呼叫堆疊 |
| `inference-native.log` | 推論子行程裡 OpenVINO、GPU 驅動等原生函式庫直接印出的訊息（不會出現在終端機） |
| `console.log` | 只有 Windows 用系統匣啟動時才有：日誌開始記錄前的錯誤（例如 `.env` 缺少變數、套件載入失敗），以及服務拒絕啟動的原因（例如埠被占用）。每次啟動時清空；啟動失敗時先看這個檔案 |
| `update.log` | 只有 Windows 用系統匣啟動、在網頁上更新時才有：最近一次更新的輸出 |

`listenmiao.log` 記：

- 啟動與關閉：版本與生效的設定、啟動摘要、關閉時還沒完成的工作。
- 工作：上傳與排隊、每個工作進入的階段與耗時，處理中每 5 分鐘記一行。
- 進度：每跨過 10% 記一行，包括分辨說話者與會回報進度的 PyTorch、遠端服務；OpenVINO 不回報辨識進度。
- 分辨說話者：分群統計與語者庫比對（每位說話者最像的兩個人、相似度與差距，只記編號）。
- 其他操作：字幕編輯、詞彙表、語者庫、燒錄字幕、監看資料夾。
- 錯誤：被拒絕的請求與原因、瀏覽器回報的錯誤。
- HTTP 請求：輪詢、熱詞計數與確認服務身分成功時不記；路徑超過 300 字時只記前面。

`security.log` 記登入與登出、來源位址或帳號因為錯太多次被暫停、密碼與權杖的變更、使用者的新增、重設與刪除：

- `ASR_LOG_LEVEL` 調高也照記，大小與份數和 `listenmiao.log` 相同。
- 等級是 `INFO` 或 `DEBUG` 時，`listenmiao.log` 也有同樣的內容。
- 同一個帳號或來源位址的同一種紀錄一小時內超過 100 筆時，其餘的只記在 `listenmiao.log`，不受 `ASR_LOG_LEVEL` 影響。

`inference.log` 記：

- 啟動：版本、啟動時的例外、編譯快取清理，以及關閉 OpenVINO 用量回報（只在實際改寫設定時記一行，寫不進去時記警告）。
- 模型：自動調校、下載、轉換與載入。
- 每個工作的辨識開始與完成；這兩個時候與載入模型時，附上推論行程的記憶體與系統可用記憶體。
- 辨識期間（不含等模型載入）CPU 平均忙碌幾個核心（分成本行程與本行程以外）與電源狀態；OpenVINO 再記一行分項（視窗數、encoder 與 decoder 各花幾秒、產生幾個 token）。

格式與輪替：

- 每行開頭是含時區的時間、等級與行程編號（推論子行程標「推論」），例如 `2026-10-31 23:36:35.503+08:00 INFO [推論 24884] app.engine: …`。
- 等級、換檔大小與保留份數由 `ASR_LOG_LEVEL`、`ASR_LOG_FILE_MB`、`ASR_LOG_FILE_COUNT` 決定（見[設定](configuration.md#env)），舊檔從 `.log.1` 起編號；`*-crash.log` 與 `inference-native.log` 在啟動時超過大小就換成 `.1`。
- 未處理的例外會記下完整的 traceback。處理工作時遇到未預期的錯誤，那一筆標成失敗，再繼續處理下一筆。
- 子行程（模型轉換、調校實測、分辨說話者、自動標點、燒錄字幕）失敗時記下錯誤輸出（分辨說話者保留最後 200 行，其他全部），成功時有警告也會記下最後 20 行。

關閉服務時：

- Windows 上直接關閉終端機視窗，日誌只來得及記下「終端機視窗被關閉」與還沒完成的工作。要正常關閉請按 Ctrl+C，或從系統匣圖示的選單選「結束 ListenMiao」。
- Docker 版用 `docker compose stop`、`down` 或 `docker stop listenmiao` 停止時，最多等 15 秒（`compose.yaml` 的 `stop_grace_period: 15s`）。辨識中的推論子行程最多等 10 秒結束，日誌會記到「推論行程已結束」。

日誌會記上傳的檔名，以及工作、使用者與說話者的編號，不記字幕內容、熱詞內容、人名與帳號名稱：

- 被拒絕的請求：欄位格式不符時只記欄位名稱；其他情況記錯誤訊息，可能帶有送來的模型名稱、說話者編號、語者庫編號這類識別碼。
- 瀏覽器回報的錯誤：照錯誤訊息記下（移除控制字元、每欄最多 1000 字，整個服務每分鐘最多 30 則）。
- MCP server 的日誌在 MCP 用戶端那邊（標準錯誤）。

Hugging Face 的下載程式另外在 `HF_HOME/xet/logs` 寫自己的日誌（`xet_*.log`），記下載的時間、檔案雜湊、存放路徑與程式版本，沒有錄音、逐字稿與上傳的檔名。`ASR_LOG_*` 管不到它，它會自己清掉舊檔。

讀得到資料目錄的帳號就讀得到日誌（見[檔案權限](#檔案權限)）；Docker 版的終端機輸出，能執行 `docker compose logs` 的人都看得到。要把日誌送到集中保存的系統：

- Docker 版：把 `compose.yaml` 的 `logging` 換成其他[日誌驅動程式](https://docs.docker.com/engine/logging/configure/)，例如 `journald`、`syslog`、`fluentd`。
- Linux 原生執行：用 systemd 服務執行 `scripts/start.sh`，終端機輸出就會進 journald（`journalctl -u <服務名稱>`），再由 journald 轉送。

## 字幕字型

匯出 ASS 與燒錄字幕用的字型由 `ASR_SUBTITLE_FONT` 與 `ASR_SUBTITLE_FONTS_DIR` 決定（見[設定](configuration.md#env)）。

- `ASR_SUBTITLE_FONT` 是字型名稱，系統已安裝的字型依名稱就找得到。`.env.example` 依系統給不同的字型：Windows 是微軟正黑體（`"Microsoft JhengHei"`），macOS 是內建的蘋方（`"PingFang TC"`），Linux 是 `"Noto Sans CJK TC"`。
- Linux 的系統裡沒有這個字型時，請先安裝它（Debian、Ubuntu 是 `fonts-noto-cjk`），或改成系統裡有的中文字型。
- `ASR_SUBTITLE_FONTS_DIR` 是專案裡的 `fonts` 資料夾，只放沒安裝進系統的字型檔。想用某個字型又不想安裝，或 Linux 上燒錄出來的字型不對時，把字型檔放進來，再把 `ASR_SUBTITLE_FONT` 改成它的名稱。
- 不要把 `ASR_SUBTITLE_FONTS_DIR` 指向系統的字型資料夾：裡面的檔案每次燒錄都會整個讀進記憶體。在一台 Windows 電腦上實測，指向 `C:/Windows/Fonts`（約 470 MB）時，每次燒錄多等 3–8 秒，記憶體多用約 475 MB，字幕完全一樣。
- Docker 映像檔內建 Noto Sans CJK，`compose.yaml` 會自動改用它。

舊版建立的 `.env` 不會被改動，要自己改：

- 0.7.16 與更早的版本：把 `ASR_SUBTITLE_FONTS_DIR` 改成 `fonts`。Windows 上原本是 `C:/Windows/Fonts`，改了之後燒錄會快一些；macOS 與 Linux 上原本的資料夾不存在，不改的話服務會拒絕啟動。macOS 再把 `ASR_SUBTITLE_FONT` 改成 `"PingFang TC"`。
- 0.7.22 與更早的版本在 Linux 建立的：`ASR_SUBTITLE_FONT` 是微軟正黑體，改成系統裡有的中文字型。

## 資源限制與轉呼叫

Docker 部署可以限制容器用的 CPU 核心，也可以把某些模型轉呼叫另一個既有的 Breeze ASR 服務：

| 疊加檔 | 作用 | 需要的設定 |
| --- | --- | --- |
| `compose.cpuset.yaml` | 限定容器可用的 CPU 編號，辨識時不佔滿所有核心 | `ASR_CPUSET`（`lscpu -e` 的 CPU 欄，例如 `8-15,24-31`） |
| `compose.remote-net.yaml` | 加入既有 Docker 網路，以容器名稱連到只綁 `127.0.0.1` 的遠端服務 | `ASR_REMOTE_DOCKER_NETWORK` |

```dotenv
COMPOSE_FILE=compose.yaml:compose.remote-net.yaml:compose.cpuset.yaml
COMPOSE_PATH_SEPARATOR=:
```

轉呼叫的模型在 `models.json` 寫成 `remote`，金鑰放在 `.env`（見[設定](configuration.md#remote)）。只屬於某次部署的設定（`.env` 範本、模型清單、部署說明）可以放在 `private/` 資料夾，它已列在 `.gitignore` 與 `.dockerignore`；`ASR_MODELS_SOURCE` 指向其中的模型清單即可。

NVIDIA 卡的顯示記憶體：

- 自動調校只在預估用量放得進那張卡當下的剩餘顯示記憶體時才用 GPU，不夠就改用 CPU。估算方式見[自動調校](how-it-works.md#自動調校)，實測數字見[效能實測](benchmarks.md#顯示記憶體與-cuda-優化)。
- 常駐模型數依調校當下的剩餘量決定；可用顯示記憶體之後可能變少時，調校完可以把硬體設定檔的 `max_loaded_models` 改成 1（見[設定](configuration.md#硬體設定檔)）。
- 模型載入後一直佔著顯示記憶體。卡上的顯示記憶體被用滿時，辨識會以 CUDA 記憶體不足失敗，這時到「硬體」改用 CPU 的設定，或在卡比較空時「重新調校」。

## 限制

- 同一時間只處理一個辨識工作，其餘排隊，所有使用者共用同一個佇列。燒錄字幕另外排隊，一次燒一支，可以和辨識同時進行。
- 重新啟動時還在排隊或處理中的工作會消失。
- 已完成的結果儲存在 `ASR_DATA_DIR/results`，到 `ASR_JOB_TTL_SECONDS` 刪除；每個人超過 1000 筆或合計 512 MB 時會提前刪除，見[結果不見了](troubleshooting.md#結果不見了)。
- 第一次準備模型需要連上 Hugging Face；之後權重都在本機快取，離線環境可設定 `HF_HUB_OFFLINE=1`。要連防火牆一起擋，見[模型下載完後擋下對外連線](#模型下載完後擋下對外連線)。
- `.env.example` 的上限是單檔 2 GB、3 小時。近 3 小時的錄音辨識加分辨說話者約需 1 小時以上、各行程記憶體峰值合計約 8 GB；記憶體較少的電腦可以調低 `ASR_MAX_AUDIO_SECONDS`。

## GPU 支援

| 硬體 | 推論方式 | 作業系統 |
| --- | --- | --- |
| Intel 內顯、Intel Arc 獨顯 | OpenVINO | Windows 原生、Linux 原生（需安裝 Intel GPU 驅動） |
| NVIDIA GPU | PyTorch CUDA 13.0 | Windows、Linux、Docker |
| AMD GPU | PyTorch ROCm 7.2 | Linux、Docker（Linux 主機） |

- 用哪個裝置由[自動調校](how-it-works.md#自動調校)決定，也可以在工具列的「硬體」改用其他實測過的設定。三種方式都支援 Breeze ASR 26 的[句子分段](how-it-works.md#句子分段)。
- 已經調校過的電腦換裝 CUDA 或 ROCm 版 PyTorch 後，要到「硬體」按「重新調校」，GPU 才會納入測試。
- 原生執行、主機有多張 NVIDIA 卡時，PyTorch 預設把最快的卡排成 `cuda:0`，編號不一定和 `nvidia-smi` 相同；「硬體」的實測結果會標出卡名與 PyTorch 的編號。只想用其中一張，在 `.env` 加上 `CUDA_VISIBLE_DEVICES=GPU-<UUID>`（UUID 用 `nvidia-smi -L` 查），再到「硬體」按「重新調校」。

## 不支援或未實測的硬體

| 硬體 | 狀況 |
| --- | --- |
| Intel NPU（AI Boost） | 不支援，自動調校不測。在 Core Ultra 7 155U 上（NPU 驅動 32.0.100.5540，OpenVINO 2026.4.1 與 2026.5.0），照 OpenVINO GenAI 的預設用法，第一次推論時驅動就回報 `DEVICE_LOST`。把模型拆成重複區塊執行後可以辨識，但 decoder 比內顯慢、記憶體約多一倍，CPU 忙碌時差距更大，熱詞也不能用，見[實測](benchmarks.md#core-ultra-7-155u32-gb) |
| Docker 裡的 Intel 內顯 | Docker Desktop（WSL2）的容器看不到內顯，只能用 CPU；Linux 主機把 `/dev/dri` 交給容器理論上可用內顯，但本專案沒有提供對應的 compose 疊加檔，也未實測 |
| Windows ARM64（Snapdragon 等） | 無法安裝：OpenVINO 與 PyTorch 都沒有 Windows ARM64 版，安裝腳本與 `uv sync` 會失敗。改用 x64 版 Python（例如 `uv sync --python cpython-3.12-windows-x86_64-none`）透過 x64 模擬執行，理論上能用 CPU 推論，但會明顯變慢，OpenVINO 需要的 x86 指令集在模擬下能否正常運作也未實測 |
| Qualcomm Hexagon NPU、Adreno GPU | 用不到：Hexagon 需要 Qualcomm QNN，Adreno 不支援 CUDA 或 ROCm，OpenVINO 也不認得這兩種裝置 |
| Apple Silicon | 可以用[安裝腳本](#macos-安裝腳本)安裝，以 CPU（OpenVINO）推論，需要 macOS 14 以上；整套流程（安裝、模型轉換、自動調校、燒錄字幕）都還沒在實機上跑過。Apple GPU（PyTorch 的 MPS）沒有納入自動調校 |
| Intel Mac | 無法原生安裝，見 [macOS 安裝腳本](#macos-安裝腳本)。改用 Docker 的 CPU 版，發布的映像檔可以直接用 |

---

[← README](../README.md) · [設定 →](configuration.md)
