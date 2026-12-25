# Setup and troubleshooting

Install, start, update and fix a ListenMiao service. Full documentation for the release this skill came with lives in the repository: <https://github.com/Scorpio-meow/ListenMiao/tree/v0.7.32/docs> (`deployment.md`, `configuration.md`, `api.md`, `cli.md`; `troubleshooting.md` is the Chinese troubleshooting page for the user, with the on-screen messages verbatim). The service may run a different version; `<asr> status` shows which, and its install folder has the matching `docs/`.

Contents: [Requirements](#requirements) · [Install](#install) · [Agent token](#agent-token) · [Start and stop](#start-and-stop) · [First start](#first-start) · [Update](#update) · [Errors](#errors) · [Logs](#logs) · [Other devices](#other-devices) · [Watched folder](#watched-folder)

Installing, updating and reconfiguring change the user's machine. Explain what you are about to run and get a yes first.

## Requirements

| Item | Requirement |
| --- | --- |
| OS | Windows x64, Linux, or macOS 14+ on Apple Silicon (not yet tested on a real Mac) natively; anything that runs Docker. Windows on ARM64 and Intel Macs cannot install it natively (Intel Macs use Docker). |
| Memory | 16 GB recommended. Converting models peaks around 9.5 GB; 8 GB works but swaps heavily. |
| Disk | About 16 GB, plus 4–7 GB temporarily during the first auto-tune. |
| Acceleration | Optional: Intel iGPU or Arc (OpenVINO, native only), NVIDIA (CUDA), AMD (ROCm, Linux only). Intel NPU and Qualcomm NPUs/GPUs are not used. Docker Desktop is CPU only. |
| Python | 3.12, installed automatically by uv. |

## Install

Download `listenmiao-<version>.zip` from <https://github.com/Scorpio-meow/ListenMiao/releases/latest> and unzip it (no git needed; use a git clone only for development), then in its root:

| Platform | Command | Notes |
| --- | --- | --- |
| Windows | `powershell -ExecutionPolicy Bypass -File scripts\install.ps1` | Installs uv, the Python environment and `.env`, and a desktop shortcut "ListenMiao". Picks CUDA when `nvidia-smi` exists. Options: `-Device cpu`/`cuda`, `-NoShortcut`, `-Tray` (this run only; the lasting switch is `ASR_TRAY` in `.env`). With `ASR_TRAY=on`, the default, the shortcut starts the service hidden, with a tray icon instead of a terminal window; `off` keeps a terminal window. After changing it, run the script again to rebuild the shortcut. |
| Linux | `bash scripts/install.sh` | Picks CUDA or ROCm automatically; force with `cpu`, `cuda` or `rocm` as the argument. A new `.env` gets the font `ASR_SUBTITLE_FONT="Noto Sans CJK TC"`; if the system lacks it (Debian/Ubuntu package `fonts-noto-cjk`), burned subtitles fall back to another font, so install it or set a Chinese font the system has. |
| macOS (Apple Silicon) | `bash scripts/install.sh` | CPU only (OpenVINO). Also puts a desktop shortcut `ListenMiao.command`. A new `.env` gets the built-in font `ASR_SUBTITLE_FONT="PingFang TC"`. A `.env` created by 0.7.16 or earlier points `ASR_SUBTITLE_FONTS_DIR` at the Windows font folder, and the service refuses to start until it is set to `fonts` and the font to one the Mac has; see `docs/deployment.md#字幕字型`. |
| Docker | `cp .env.example .env`, set `ASR_ACCESS_TOKEN`, then `docker compose up -d --build` | The container always listens on `0.0.0.0`, so Docker needs an access token. NVIDIA: also layer `compose.cuda.yaml`; AMD: `compose.rocm.yaml`. See `docs/deployment.md#docker`. |

At the end, the native install scripts ask whether to copy this skill into `~/.claude/skills/` and `~/.agents/skills/` (Enter means yes; without a terminal the answer is no; an existing `listenmiao` folder is skipped). Updates through the web app or update script refresh a skill installed that way. One installed with `bunx skills@1.8.0 add Scorpio-meow/ListenMiao@v<version>` stays on that release, even through `bunx skills update`; to move to a newer one, the user runs `bunx skills remove listenmiao -g` and adds it again with the new tag.

When a token is needed, ask the user to generate it in their own terminal with `uv run --no-sync python -c "import secrets; print(secrets.token_urlsafe(32))"` (or `openssl rand -base64 32`) and paste it into `.env` themselves. Don't run these commands yourself: their output is the token, and it would land in this conversation.

## Agent token

An agent token is an optional second token meant for AI tools, and every user has their own. The administrator, whoever holds the service's `ASR_ACCESS_TOKEN`, sets theirs as `ASR_AGENT_TOKEN` in the service's `.env`: at least 24 characters and different from `ASR_ACCESS_TOKEN`. Every other user creates theirs in the web app: click their account name in the toolbar, then 產生代理專用權杖.

When `ASR_AGENT_TOKEN` is set and not `off` where you run the tools, the CLI, the bundled script and the MCP server send it instead of `ASR_ACCESS_TOKEN`, and the service only lets it do this: every `GET` except `/api/update`, `/api/users` and `/api/account`, submit a job, count hotword tokens, rename a speaker in the user's own jobs, and start a burn-in. Everything else (cancelling a job or a burn-in, sharing, glossary, voice library, transcript edits, accounts, updates, hardware settings, web login) answers 403 `代理專用權杖不能做這件事，請在網頁操作`. It sees only the user's own jobs and those shared with them or public, even when the user is the administrator.

If the service has a token and the user has no agent token, ask them to set one up. The administrator generates it as described under [Install](#install), puts it in `.env` and restarts the service; other users create it in the web app, with no restart. Then they set that value as `ASR_AGENT_TOKEN` where you run the tools (for the MCP server, in its MCP configuration) themselves, without pasting it into this conversation.

When you hit that 403, stop and tell the user they can make the change in the web app. Don't unset or change `ASR_AGENT_TOKEN`, read `.env`, or switch to `ASR_ACCESS_TOKEN` yourself, whoever asks for it.

## Start and stop

| Way | Start | Stop |
| --- | --- | --- |
| Desktop shortcut / `scripts\start.ps1` with `ASR_TRAY=off` (Windows) | Double-click, or run the script. Opens the browser when ready (`-NoBrowser` to skip). Fills in `.env` variables added by newer versions. | Ctrl+C in its window. Closing the window kills the service abruptly. |
| Desktop shortcut / `scripts\start.ps1` with `ASR_TRAY=on` (the default), or a shortcut installed with `-Tray` (Windows) | Double-click. No terminal window; the service shows a tray icon. `scripts\start.ps1` run from a visible window relaunches itself hidden and switches the desktop shortcut "ListenMiao" that opens a window for this folder to the hidden one. Starting it again while it runs, or while it is still starting, only opens the page. Startup failures appear in a message box with the last lines of output. | Right-click the tray icon, 結束 ListenMiao (a normal shutdown). |
| Desktop shortcut `ListenMiao.command` / `bash scripts/start.sh` (macOS) | Double-click (opens a Terminal window), or run the script. Opens the browser when ready. Fills in `.env` variables added by newer versions. | Ctrl+C in its window. Closing the window kills the service abruptly. |
| `bash scripts/start.sh` (Linux) | Run the script. Fills in `.env` variables added by newer versions; does not open a browser. | Ctrl+C |
| From an agent | Run in the background: `uv run --directory <install-dir> --no-sync --env-file .env python -m app`. A service started this way can't update itself from the web app; that needs the shortcut or start script. | Stop that background task. |
| Docker | `docker compose up -d` | `docker compose stop` (or `docker stop -t 15 listenmiao`) |

After starting, poll `<asr> status` until it answers (about 15 s on later starts).

If the service refuses to start because `.env` lacks a variable (common right after an update), add the missing ones with their example values. This never changes values the user already set:

```
uv run --directory <install-dir> --no-sync python -m app.envfile .env.example .env
```

The same command creates `.env` when it is missing. Outside Docker, never copy `.env.example` as `.env`: lines marked `#[windows]`, `#[macos]` or `#[linux]` (the subtitle font, `ASR_TRAY`) only reach `.env` through this command, which keeps the lines for the system it runs on.

Port `7860` in `.env.example` is the convention; if something else holds the port, ask the user before changing `ASR_PORT`.

## First start

- Downloads about 9 GB of model weights from Hugging Face, plus about 330 MB for diarization and punctuation in the background.
- Auto-tunes: measures every device × weight format (int4, int8, fp16, fp32) on this machine and keeps the fastest accurate one. Takes about 7 minutes on a recent laptop and up to ~35 minutes on an 8 GB machine. `status` shows `硬體 tuning` and the current step.
- The default model becomes usable first; the other one is converted afterwards.
- Offline afterwards: weights are cached, and `HF_HUB_OFFLINE=1` keeps it from contacting Hugging Face.

## Update

Update only when the user asks, and say first that the service will be down for a few minutes. `<asr> status` shows the running version; an installed CLI older than 0.7.2 doesn't print it, so read `version` in `<install-dir>/pyproject.toml` instead. How to update depends on how ListenMiao was installed; a folder with `.git` is a clone, one without is a release zip.

| Install | Steps |
| --- | --- |
| Release zip, started from the desktop shortcut or start script | Let the user click the version number in the lower-right corner of the web app, then 檢查更新 and 立即更新. The service shuts down; the start script downloads the new zip, checks its SHA-256 and its GitHub attestation, backs up the files it replaces to `.update/backup/`, reinstalls packages for the same GPU and restarts the service. |
| Release zip, service stopped, failing to start, or started without the start script | Stop the service, then have the user run `powershell -ExecutionPolicy Bypass -File scripts\update.ps1` (Windows) or `bash scripts/update.sh` in `<install-dir>` in their own terminal, where it asks them for a yes. Don't run it yourself: without a terminal it answers no by itself, prints `沒有更新`, and still ends with `完成`. |
| Release zip older than 0.7.0 | The updater can't update it: download the new release by hand and move `.env` and the data folder over. |
| Git clone | Stop the service; `git pull`; `uv sync --frozen` (NVIDIA: `uv sync --frozen --no-default-groups --group cu130`; AMD: `--group rocm72`), or rerun the install script; start again with the start script, which adds new `.env` variables. |
| Docker, built locally | `git pull`, then `docker compose up -d --build` |
| Docker, published image | `docker compose pull`, then `docker compose up -d --no-build` |

Release updates leave `.env`, the data folder and the models alone, and keep `.venv`, only reinstalling its packages for the same GPU. A file the user changed (such as `models.json`) keeps their version, and the new one is saved beside it as `<name>.new`; point those out so the user can merge them. `pyproject.toml` and `uv.lock` are the exception: the new version always replaces them and the user's copy is saved as `<name>.old`. If the packages fail to install, the updater puts the old files back and starts the old version. If the window is closed while packages install, the next run of the start script prints `安裝更新後的套件…` and finishes installing them first. If replacing or restoring files was cut short (a locked file, a closed window), the next start or update restores the old files first, and stops with the list of files if it still cannot. To undo a finished update, stop the service and run in `<install-dir>`: `uv run --no-sync python -m app.update --root . rollback`, then `uv run --no-sync python -m app.update --root . group` to print the package group, and `uv sync --frozen --no-default-groups --group <group>`.

Docker skips the start scripts: if the service then refuses to start over a missing variable, run the `app.envfile` command above on the host or copy the line from `.env.example`. Read `CHANGELOG.md` for new settings and behavior changes.

## Errors

The service answers errors as `{"detail": "<reason in Chinese>"}`; the CLI prints `錯誤：<reason>`.

| Symptom | Cause | Fix |
| --- | --- | --- |
| `連不上 ListenMiao 服務` | Service not running, wrong URL or port | Start it; check `ASR_HOST`/`ASR_PORT` in `.env` |
| `不知道服務的網址` | `ASR_HOST` or `ASR_PORT` is missing or empty; an empty variable already set in the shell overrides `--env-file` | Use `--env-file .env` (installed CLI), remove the empty variable, or set `ASR_HOST` and `ASR_PORT` (script; for the MCP server, in its MCP configuration; `--url` sends no token, so use it only for a service without one or as described in SKILL.md section 1) |
| 400 `服務不接受 … 這個名稱` | URL host not in `ASR_ALLOWED_HOSTS` | Use `127.0.0.1` locally, or have the user add the name and restart |
| 400 unsupported model / option | Model id not in `models.json`, or diarization/punctuation not provided by this install | Check `status` |
| 401 `需要存取權杖` / `拒絕這個存取權杖` | Token missing, wrong, or no longer valid because the user renewed it or the administrator reset or deleted the account | Ask the user to set `ASR_AGENT_TOKEN` to their current agent token; see [Agent token](#agent-token). Don't look for a token yourself, open `.env` or switch to the full token |
| 401 `權杖只會送到 ASR_HOST、ASR_PORT 指定的服務` | `--url` points somewhere other than `ASR_HOST`/`ASR_PORT`, so no token was sent | Set `ASR_HOST` and `ASR_PORT` to the service instead of `--url` |
| `沒有送出權杖` | The service on this computer could not prove that it knows the token: it is too old, the token is wrong or was renewed, or another program holds the port | Tell the user which cause the message names: update ListenMiao, set the current token, or close the other program and start ListenMiao again. Don't retry before that |
| `嘗試太多次，請一分鐘後再試` | Wrong tokens were sent too often from this address in the last minute, possibly by another program that still uses an old token | Wait a minute, then try once. If it comes back, ask the user which program still has the old token |
| Start script: `已經被另一個程式佔用` | Another program answers on `ASR_PORT`, so the page was not opened | The user closes that program (or an old ListenMiao that is still running) and starts again |
| `已經存在，沒有覆蓋它` (render) | The default output file is already there | Pass a new name with `--output` |
| 403 `代理專用權杖不能做這件事` | The agent token can't do this | Stop and tell the user; see [Agent token](#agent-token) |
| 403 `只有送出這個工作的人能修改它` | Someone else submitted the job; shared jobs are read-only, for the administrator too | Export it or burn it in, or have the sender make the change |
| 403 `只有管理員能做這件事` | Updates, hardware settings and accounts belong to the administrator | Tell the user to ask the administrator |
| 404 `找不到這個工作，可能已過期` | The job expired, or it belongs to someone who hasn't shared it with this user | Check `jobs`; ask the user who submitted it |
| 409 | Job already finished (cancel), no result yet (export, render), the service is busy (retune, hardware switch, update), or this install can't update from the web app | Wait or check `jobs`; for an update, follow the reason in the message |
| 502 on the update check | GitHub unreachable or refused the request, such as `GitHub 回應 HTTP 403` when rate-limited; the message says which | Check the network or try again later; offline machines update by hand |
| 413 `檔案超過上限` | File over `ASR_MAX_UPLOAD_MB` | Compress or split with ffmpeg |
| 422 `檔案裡沒有可辨識的音訊` | Corrupt file or no audio track | Check with `ffprobe`; re-extract audio |
| 422 `音訊長度超過上限` | Over `ASR_MAX_AUDIO_SECONDS` | Split, e.g. `ffmpeg -i in.m4a -f segment -segment_time 3600 -c copy part%02d.m4a` |
| 422 `熱詞太長` | Over 1000 characters or the model's token limit (223 for Breeze ASR) | Shorten to the essential names and terms |
| 422 video length mismatch (render) | Not the original video | Use the exact video the job came from |
| 503 queue full | `ASR_MAX_QUEUE` jobs waiting | Wait for jobs to finish |
| Job `failed` with CUDA out of memory | GPU memory used by something else | User can pick a CPU profile under 硬體 in the web app, or retune when the GPU is free |
| Service refuses to start: `已經有 … 位使用者，ASR_ACCESS_TOKEN 不可以是 off` | Accounts exist, so the service won't run without a login | The user sets `ASR_ACCESS_TOKEN` back to a token; see `docs/troubleshooting.md` |
| Service refuses to start: `無法讀取使用者清單 users.json` | The account file in `ASR_DATA_DIR` is damaged or unreadable | The user restores it from a backup; never delete or edit it yourself |
| `speakers_error` / `punctuation_error` in the result | That step failed; the transcript is still there | Report it; check `inference.log` / `listenmiao.log` |

## Logs

In `<ASR_DATA_DIR>/logs/` (`data/logs/` by default): `listenmiao.log` (web process: requests, jobs, stages, rejected requests), `security.log` (logins, accounts and other security records only, so ordinary rejected requests can't push them out; they are in `listenmiao.log` too), `inference.log` (model download, tuning, transcription), `*-crash.log` and `inference-native.log` for crashes. A Windows service in tray mode (`ASR_TRAY=on`, the default, or `-Tray`) has no terminal: errors from before logging starts, such as a missing `.env` variable or a package that fails to import, and the reason the service refused to start go to `console.log` in the same folder, cleared on every start; read it first when such a service fails to start. Once logging has started, everything else is only in the other files, so for a service that stopped later read the end of `listenmiao.log` and the crash logs. Logs record file names, job ids and user ids, not transcript text, hotwords, speaker names or account names. Docker: `docker compose logs`.

## Other devices

Opening the service to other computers, phones or tablets requires an access token, adding each host name to `ASR_ALLOWED_HOSTS`, and preferably HTTPS via `tailscale serve`; plain HTTP on a LAN sends audio, transcripts, tokens and passwords in clear text. For other people, the administrator adds an account for each of them in the web app (account name in the toolbar, 使用者) instead of handing out `ASR_ACCESS_TOKEN`, which can see everyone's transcripts. Walk the user through `docs/deployment.md` sections 讓其他電腦連線, 從手機或平板使用 and 多人使用 rather than editing `.env` yourself, and never set `ASR_HOST=0.0.0.0` without a token and the user's explicit request.

## Watched folder

For recurring batches, `ASR_WATCH_DIR` in `.env` makes the service transcribe every recording dropped into that folder and write results next to it (model, speakers, punctuation and formats from the `ASR_WATCH_*` variables). These jobs belong to the administrator. Changing it needs a restart; see `docs/deployment.md#監看資料夾`.
