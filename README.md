<div align="center">

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/brand/listenmiao-logo-dark.svg">
  <img src="docs/brand/listenmiao-logo.svg" alt="ListenMiao" width="360">
</picture>

# ListenMiao

**在自己的電腦上，把會議錄音、課程與影片轉成可以校對的字幕與逐字稿。**

[![Release](https://img.shields.io/github/v/release/Scorpio-meow/ListenMiao?label=Release)](https://github.com/Scorpio-meow/ListenMiao/releases/latest)
[![CI](https://github.com/Scorpio-meow/ListenMiao/actions/workflows/ci.yml/badge.svg)](https://github.com/Scorpio-meow/ListenMiao/actions/workflows/ci.yml)
[![Python 3.12](https://img.shields.io/badge/Python-3.12-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![FastAPI](https://img.shields.io/badge/FastAPI-009688?logo=fastapi&logoColor=white)](https://fastapi.tiangolo.com/)
[![OpenVINO](https://img.shields.io/badge/OpenVINO-0071C5?logo=intel&logoColor=white)](https://github.com/openvinotoolkit/openvino)
[![Docker](https://img.shields.io/badge/Docker-CPU%20%C2%B7%20CUDA%20%C2%B7%20ROCm-2496ED?logo=docker&logoColor=white)](docs/deployment.md#docker)
[![License: MIT](https://img.shields.io/badge/License-MIT-green)](LICENSE)
[![M8ven Score](https://m8ven.ai/badge/mcp/scorpio-meow/listenmiao)](https://m8ven.ai/mcp/scorpio-meow/listenmiao?s=readme)

<a href="https://twapps.tw/product/listenmiao/">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="https://twapps.tw/assets/badges/twapps-dark.svg">
    <img src="https://twapps.tw/assets/badges/twapps-light.svg" alt="TW Apps 收錄" width="180" height="48">
  </picture>
</a>

[官網](https://scorpio-meow.github.io/ListenMiao/) · [快速開始](#快速開始) · [功能](#功能) · [系統需求](#系統需求) · [常用設定](#常用設定) · [文件](#文件) · [更新紀錄](CHANGELOG.md)

</div>

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/hero-dark.png">
  <img src="docs/images/hero-light.png" alt="左邊是一段聲音波形，往右逐漸分成四列並依說話者上色，最後變成四列字幕，每列有時間戳記、說話者名字與加了標點的文字">
</picture>

用 MediaTek Research 的 Breeze ASR 25／26 模型辨識臺灣華語、中英夾雜與臺灣台語，自動加標點、分辨說話者，在網頁上校對後匯出字幕檔或 Word 逐字稿。可以完全在本機執行，錄音不必上傳到任何雲端服務。

https://github.com/user-attachments/assets/21ef72a4-efcb-4d96-98b9-fec20fdd01df

> [!NOTE]
> 這是使用 MediaTek Research 釋出的 [Breeze ASR](https://huggingface.co/MediaTek-Research/Breeze-ASR-25) 模型的非官方專案，與 MediaTek 無關。

A local web app for transcribing speech with the Breeze ASR 25/26 models: waveform timeline, subtitle editor with undo, hotwords, automatic punctuation, speaker diarization with a voice library, video preview and subtitle burn-in, a watched folder, optional multi-user accounts, a CLI, an MCP server and an Agent Skill, and SRT/VTT/ASS/TXT/Markdown/DOCX/JSON export. Unofficial; not affiliated with MediaTek.

![工具列、波形時間軸與說話者軌道、加了標點的字幕列表，右側是工作清單、字幕編輯、說話者與匯出面板](docs/screenshot.png)

## 快速開始

不確定用哪一種方式，見[部署](docs/deployment.md)開頭的比較表。

### 1. 下載

從 [Releases](https://github.com/Scorpio-meow/ListenMiao/releases/latest) 下載 `listenmiao-<版本>.zip` 並解壓縮，不需要 git。日後按網頁右下角的版本號更新，見[更新版本](docs/deployment.md#更新版本)。

### 2. 安裝並啟動

安裝腳本會安裝 [uv](https://docs.astral.sh/uv/) 與符合顯示卡的 PyTorch（CPU、CUDA 或 ROCm），並從 `.env.example` 建立 `.env`。預設只有這台電腦連得到、不用權杖。電腦有別人的帳號時，請在啟動前設定[存取權杖](docs/configuration.md#存取權杖)，否則對方開網頁就能讀你的逐字稿。

**Windows**：在專案根目錄開 PowerShell 執行，裝好後點桌面的「ListenMiao」捷徑啟動。

```powershell
powershell -ExecutionPolicy Bypass -File scripts\install.ps1
```

服務在背景執行，圖示在工作列右下角的系統匣。想看終端機輸出，把 `.env` 的 `ASR_TRAY` 改成 `off` 後重跑上面的指令，見[部署](docs/deployment.md#windows-安裝腳本)。

**Linux、macOS（Apple Silicon）**：在專案根目錄執行。

```bash
bash scripts/install.sh
```

Linux 的字幕字型預設是 Noto Sans CJK TC，系統沒有時先安裝它（Debian、Ubuntu 是 `fonts-noto-cjk`），或把 `.env` 的 `ASR_SUBTITLE_FONT` 改成現有的中文字型，見[字幕字型](docs/deployment.md#字幕字型)。接著啟動：

```bash
bash scripts/start.sh
```

macOS 也可以點兩下桌面的「ListenMiao」捷徑啟動。

**Docker**：先建立 `.env`，把 `ASR_ACCESS_TOKEN` 設成一組[存取權杖](docs/configuration.md#存取權杖)，沒設時服務會拒絕啟動。

```bash
install -m 600 .env.example .env
```

再建置並啟動：

```bash
docker compose up -d --build
```

NVIDIA、AMD 顯示卡與 GitHub 發布的映像檔，見[部署](docs/deployment.md#docker)。

> [!IMPORTANT]
> 第一次啟動會下載約 9 GB 的模型並[自動調校](docs/how-it-works.md#自動調校)，需要數分鐘到十幾分鐘，進度在底部狀態列；之後啟動約 15 秒。見[第一次啟動](docs/deployment.md#第一次啟動)。

### 3. 開始辨識

開啟 <http://127.0.0.1:7860>（Windows 與 macOS 會自動開啟），把音訊或影片拖進視窗，按「辨識」。完成後在網頁上校對，再從「匯出」下載字幕或逐字稿。

### 4. 讓 AI 工具使用（選用）

服務啟動後，安裝 [Agent Skill](docs/cli.md#agent-skill)，Claude Code、Codex 等 AI 工具就能幫你轉逐字稿、替說話者改名、整理會議紀錄與燒錄字幕。

```bash
bunx skills@1.8.0 add Scorpio-meow/ListenMiao@v0.7.33 --skill listenmiao -g
```

沒有 [Bun](https://bun.sh) 時把 `bunx` 換成 `npx`；手動安裝與更新見[安裝 Skill](docs/cli.md#安裝-skill)。服務設了存取權杖時，可以另設一組[代理專用權杖](docs/configuration.md#代理專用權杖)給 AI，它就不能改詞彙表、語者庫或服務設定。

## 功能

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/pipeline-dark.png">
  <img src="docs/images/pipeline-light.png" alt="四個步驟：錄音或影片、本機辨識、網頁校對、交付">
</picture>

**辨識**

- **上傳與錄音**：上傳音訊或影片（m4a、mp3、wav、mp4 等常見格式，可一次選多個排隊）、拖進視窗或用瀏覽器錄音；顯示排隊位置與預估時間，排隊中或處理中都能取消
- **熱詞**：先給人名、公司名與術語，辨識時比較容易寫對；詞彙表的取代規則自動修正同音字
- **自動標點**：辨識完用獨立的標點模型補上全形標點
- **[分辨說話者](docs/how-it-works.md#分辨說話者)**：自動判斷或指定人數；取名後存進語者庫，之後自動認出；分錯時可以合併或改給別人；沒開也能手動標

**校對與輸出**

- **字幕編輯**：波形時間軸、影片預覽疊上字幕、直接改字、對時、分割合併、尋找取代、復原與重做
- **工作清單**：保留中的結果都列在「工作」，重新整理後自動開啟上次那一份
- **匯出**：SRT、VTT、ASS、TXT、Markdown、DOCX、JSON，也能把字幕燒錄到原始影片

**多人使用**

- **[帳號](docs/deployment.md#多人使用)**：設了存取權杖後，管理員在網頁新增使用者，用權杖或自己設的密碼登入；每個人只看得到自己的工作，管理員看得到全部；詞彙表每人一份，語者庫共用
- **分享**：把工作給指定的人看，或公開給所有使用者；對方可以匯出與燒錄字幕，不能修改

**自動化**

- **[監看資料夾](docs/deployment.md#監看資料夾)**：放進去的錄音自動辨識，結果寫在原檔旁邊
- **[命令列工具、MCP server 與 Agent Skill](docs/cli.md)**：批次轉檔，或讓 Claude 等 AI 工具直接呼叫；裝上 [Skill](skills/listenmiao/SKILL.md) 後，AI 會自己轉逐字稿、替說話者改名、整理會議紀錄與燒錄字幕

**硬體**

- **[自動調校](docs/how-it-works.md#自動調校)**：選用 OpenVINO（CPU、Intel 內顯）或 PyTorch（NVIDIA CUDA、AMD ROCm），也能在工具列的「硬體」改用其他實測過的設定；「硬體」同時顯示目前的記憶體用量與每次辨識的速度紀錄
- **轉呼叫遠端服務**：在 `models.json` 把模型設成 [`remote`](docs/configuration.md#remote)，轉呼叫既有的 Breeze ASR 服務

## 支援的模型

| 模型 | 適用情境 |
| --- | --- |
| [Breeze ASR 25](https://huggingface.co/MediaTek-Research/Breeze-ASR-25) | 臺灣華語、中英夾雜；時間戳記準，適合做字幕 |
| [Breeze ASR 26](https://huggingface.co/MediaTek-Research/Breeze-ASR-26) | 臺灣台語，輸出華語漢字 |

其他 Whisper 架構的模型，在 `models.json` 加一筆就能使用，見[設定](docs/configuration.md#modelsjson)。

## 系統需求

| 項目 | 需求 |
| --- | --- |
| 作業系統 | Windows（x64）、Linux、macOS 14 以上（Apple Silicon，未實機實測），或任何能執行 Docker 的系統；Windows ARM64 與 Intel Mac 無法原生安裝，見[不支援或未實測的硬體](docs/deployment.md#不支援或未實測的硬體) |
| Python | 3.12（uv 會自動下載） |
| 記憶體 | 建議 16 GB 以上；第一次轉換模型時峰值約 9.5 GB，8 GB 也能完成，但會大量使用分頁檔 |
| 磁碟 | 約 16 GB（原始權重、轉換後的模型、編譯快取）；第一次自動調校期間暫時多約 4–7 GB |
| 加速 | Intel 內顯（OpenVINO）、NVIDIA GPU（CUDA）、AMD GPU（ROCm，僅 Linux），沒有也能用 CPU；Intel NPU 與 Qualcomm 的 NPU、GPU 都用不到，見 [GPU 支援](docs/deployment.md#gpu-支援) |

## 常用設定

設定都在 `.env`，每個變數都要填，缺少或格式錯誤時服務會說明原因並拒絕啟動。最常改的如下，其他見[設定](docs/configuration.md)。

| 變數 | 用途 | `.env.example` |
| --- | --- | --- |
| `ASR_HOST`、`ASR_PORT` | 監聽位址與埠 | `127.0.0.1`、`7860` |
| `ASR_ACCESS_TOKEN` | [存取權杖](docs/configuration.md#存取權杖)，也是管理員的登入權杖；`ASR_HOST` 不是本機位址或用 Docker 時必須設定 | `off` |
| `ASR_AGENT_TOKEN` | 管理員的[代理專用權杖](docs/configuration.md#代理專用權杖)，給 MCP 與 Agent Skill 用，不能改詞彙表、語者庫或更新服務 | `off` |
| `ASR_ALLOWED_HOSTS` | [接受的主機名稱](docs/configuration.md#接受的主機名稱)，讓其他裝置連線時要加上它們網址裡的名稱 | `127.0.0.1,localhost` |
| `ASR_SUBTITLE_FONT`、`ASR_SUBTITLE_FONTS_DIR` | ASS 匯出與燒錄字幕的[字型](docs/deployment.md#字幕字型) | Windows `"Microsoft JhengHei"`、macOS `"PingFang TC"`、Linux `"Noto Sans CJK TC"`；`fonts` |
| `ASR_MAX_UPLOAD_MB`、`ASR_MAX_AUDIO_SECONDS` | 單檔大小與音訊長度上限 | `2048`、`10800`（2 GB、3 小時） |
| `ASR_JOB_TTL_SECONDS` | 辨識結果保留多久，從最後一次修改字幕起算 | `86400`（1 天） |
| `ASR_MODEL_IDLE_SECONDS` | 閒置多久後釋出模型佔用的記憶體，下一個工作送來時再載入；一直留著填 `off` | `1800`（30 分鐘） |
| `ASR_WATCH_DIR` | [監看資料夾](docs/deployment.md#監看資料夾)；不監看填 `off` | `off` |

## 文件

| 文件 | 內容 |
| --- | --- |
| [部署](docs/deployment.md) | 安裝腳本、Docker、更新版本、從其他電腦與手機連線、多人使用、監看資料夾、日誌、GPU 支援 |
| [疑難排解](docs/troubleshooting.md) | 啟動不了、網頁打不開、辨識失敗或變慢、錄音、燒錄字幕、更新與系統匣的常見狀況與處理 |
| [設定](docs/configuration.md) | `.env`、`models.json`、硬體設定檔 |
| [運作方式](docs/how-it-works.md) | 架構、自動調校、句子分段、分辨說話者與語者庫、熱詞、自動標點、編輯與燒錄字幕 |
| [API](docs/api.md) | 各端點的參數與回應；機器可讀的規格是 [`openapi.yaml`](docs/openapi.yaml) |
| [命令列工具、MCP server 與 Agent Skill](docs/cli.md) | 批次轉檔、讓 MCP 用戶端呼叫、安裝給 AI 工具用的 Skill |
| [效能實測](docs/benchmarks.md) | 辨識速度、自動調校、句子分段、分辨說話者、熱詞 |
| [Agent Skill](skills/listenmiao/SKILL.md) | 給 AI 工具讀的操作說明（英文） |
| [更新紀錄](CHANGELOG.md) | 各版本的變更 |
| [隱私權政策](PRIVACY.md)、[安全性](SECURITY.md) | 資料存放與對外連線；部署範圍、已有的防護與漏洞回報 |
| [第三方聲明](NOTICE.md) | 模型、範例語音與參考程式碼的授權 |

## 安全性與隱私

> [!WARNING]
> 讓手機、平板或其他電腦連線前，必須設定存取權杖，並把網址裡的名稱加進 `ASR_ALLOWED_HOSTS`，見[從手機或平板使用](docs/deployment.md#從手機或平板使用)；也請先看 [SECURITY.md](SECURITY.md)。

錄音、逐字稿、詞彙表與語者庫都只存在本機的資料目錄；聲紋屬於個人生物特徵，記住別人的聲音前請先取得對方同意。多人使用時，管理員與讀得到資料目錄的人看得到所有人的逐字稿。資料存在哪裡、保留多久、會送到哪裡，見[隱私權政策](PRIVACY.md)。

## 無障礙

介面以 WCAG 2.2 AA 為目標，主要工作只用鍵盤就能完成。支援的環境、已知限制與回報方式見 [ACCESSIBILITY.md](ACCESSIBILITY.md)。

## 參與開發

歡迎回報問題、提出建議與送 Pull Request。開發環境、提交前檢查與 issue 範本見 [CONTRIBUTING.md](CONTRIBUTING.md)，行為準則見 [CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md)。

## 授權

程式碼以 [MIT](LICENSE) 授權釋出。模型、範例語音與參考的程式碼各有授權，見 [NOTICE.md](NOTICE.md)；模型都是執行時從 Hugging Face 下載，不隨本專案散布。
