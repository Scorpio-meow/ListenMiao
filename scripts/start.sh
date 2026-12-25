#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."

if [ ! -f .env ]; then
  echo "找不到 .env，請先執行 bash scripts/install.sh" >&2
  exit 1
fi

if ! command -v uv >/dev/null 2>&1; then
  export PATH="$HOME/.local/bin:$PATH"
  if ! command -v uv >/dev/null 2>&1; then
    echo "找不到 uv，請先執行 bash scripts/install.sh" >&2
    exit 1
  fi
fi

uv run --no-sync python -m app.envfile .env.example .env || echo "無法檢查 .env 是否缺少設定，照原本的 .env 繼續啟動" >&2

if ! data="$(uv run --no-sync --env-file .env python -c "import os; print(os.environ['ASR_DATA_DIR'])")"; then
  echo "無法從 .env 讀出 ASR_DATA_DIR" >&2
  exit 1
fi
(umask 077 && mkdir -p "$data")
is_private() {
  case "$(ls -ldL "$1")" in
    ????--[-S]--[-T]*) return 0 ;;
  esac
  return 1
}
changed=""
open=""
owner_only() {
  if is_private "$2"; then
    return
  fi
  chmod "$1" "$2" || true
  if is_private "$2"; then
    changed="${changed:+${changed} 與 }$2"
  else
    open="${open:+${open} 與 }$2"
  fi
}
owner_only 600 .env
owner_only 700 "$data"
if [ -n "$changed" ]; then
  echo "已把 ${changed} 改成只有你的帳號能讀寫"
fi
if [ -n "$open" ]; then
  echo "無法把 ${open} 改成只有你的帳號能讀寫，這台電腦的其他帳號可能讀得到（有些磁碟不支援權限設定，例如 WSL 的 /mnt/c、exFAT 隨身碟）" >&2
fi

if [ "$(uname -s)" = Darwin ]; then
  if ! url="$(uv run --no-sync --env-file .env python -c "from app.cli import load; print(load().service_url(None))")"; then
    echo "無法從 .env 的 ASR_HOST、ASR_PORT 組出服務網址" >&2
    exit 1
  fi
  service_state() {
    curl -fs --noproxy '*' --max-time 2 -o /dev/null "$url/api/health" || return 0
    uv run --no-sync --env-file .env python -c "from app.cli import service_state; print(service_state())"
  }
  echo "ListenMiao：${url}（服務就緒後會自動開啟網頁；關閉這個視窗即停止服務）"
  (
    while true; do
      state="$(service_state)" || state=""
      if [ "$state" = ready ]; then
        open "$url"
        exit 0
      fi
      if [ "$state" = limited ]; then
        echo "嘗試太多次，無法確認 ${url} 是不是 ListenMiao，所以沒有開啟網頁；請一分鐘後再重新啟動 ListenMiao，不要自己開啟這個網址（可能有程式一直帶著打錯或換新之前的權杖連線，也可能是別的程式佔用了這個埠）" >&2
        exit 0
      fi
      if [ "$state" = other ]; then
        echo "${url} 已經被另一個程式佔用，所以沒有開啟網頁；請先關掉那個程式再啟動（也可能是還沒關掉的舊版 ListenMiao，或換 ASR_ACCESS_TOKEN 之前就在執行的 ListenMiao）" >&2
        exit 0
      fi
      sleep 1
    done
  ) &
  opener=$!
  trap 'kill "$opener" 2>/dev/null || true' EXIT
fi

while true; do
  if [ -f .update/rollback-pending ]; then
    echo "上次的更新或還原沒有做完，先還原成更新前的檔案…"
    if ! uv run --no-sync python -m app.update --root . rollback; then
      echo "更新前的檔案沒有完全還原；請關閉正在使用 ListenMiao 資料夾裡檔案的程式後再啟動一次" >&2
      exit 1
    fi
  fi
  if [ -f .update/packages-pending ]; then
    echo "安裝更新後的套件…"
    if ! group="$(uv run --no-sync python -m app.update --root . group)" \
      || ! uv sync --frozen --no-default-groups --group "$group"; then
      echo "安裝新版的套件失敗，還原成更新前的檔案" >&2
      if ! uv run --no-sync python -m app.update --root . rollback; then
        echo "安裝新版的套件失敗，也無法還原成更新前的檔案" >&2
        exit 1
      fi
      if ! group="$(uv run --no-sync python -m app.update --root . group)" \
        || ! uv sync --frozen --no-default-groups --group "$group"; then
        echo "已還原成更新前的檔案，但裝回原本的套件失敗" >&2
        exit 1
      fi
    fi
    rm -f .update/packages-pending
    uv run --no-sync python -m app.envfile .env.example .env || echo "無法檢查 .env 是否缺少設定" >&2
  fi
  status=0
  uv run --no-sync --env-file .env python -m app --updatable || status=$?
  if [ ! -f .update/request.json ]; then
    exit "$status"
  fi
  echo "下載並套用新版…"
  uv run --no-sync python -m app.update --root . apply --yes || echo "更新沒有完成，繼續用原本的版本" >&2
done
