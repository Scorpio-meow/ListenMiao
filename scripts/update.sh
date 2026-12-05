#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."

if ! grep -Eq '^name = "(listenmiao|breeze-asr-webapp)"$' pyproject.toml 2>/dev/null; then
  echo "找不到 ListenMiao：這支腳本要放在 ListenMiao 資料夾的 scripts 裡執行" >&2
  exit 1
fi
if ! command -v uv >/dev/null 2>&1; then
  export PATH="$HOME/.local/bin:$PATH"
  if ! command -v uv >/dev/null 2>&1; then
    echo "找不到 uv，請先執行 bash scripts/install.sh" >&2
    exit 1
  fi
fi
homepage="$(sed -n 's/^Homepage = "\(.*\)"$/\1/p' pyproject.toml)"
if [ -z "$homepage" ]; then
  echo "這個版本的 pyproject.toml 沒有記錄下載位置（0.3.0 以前的版本），請到 GitHub 的 Releases 頁面手動下載新版" >&2
  exit 1
fi
mkdir -p .update
echo "下載最新的更新程式…"
curl -fsSL -o .update/update.py "$homepage/releases/latest/download/update.py"

uv run --no-sync python .update/update.py --root . apply
if ! group="$(uv run --no-sync python .update/update.py --root . group)" \
  || ! uv sync --frozen --no-default-groups --group "$group"; then
  if [ ! -f .update/packages-pending ]; then
    echo "安裝套件失敗；這次沒有換檔案，所以沒有還原" >&2
    exit 1
  fi
  echo "安裝新版的套件失敗，還原成更新前的檔案" >&2
  if ! uv run --no-sync python .update/update.py --root . rollback; then
    echo "安裝新版的套件失敗，也無法還原成更新前的檔案" >&2
    exit 1
  fi
  if ! group="$(uv run --no-sync python .update/update.py --root . group)" \
    || ! uv sync --frozen --no-default-groups --group "$group"; then
    echo "已還原成更新前的檔案，但裝回原本的套件失敗" >&2
    exit 1
  fi
  rm -f .update/packages-pending
  exit 1
fi
rm -f .update/packages-pending
if ! uv run --no-sync python -m app.envfile .env.example .env; then
  echo "已更新，但無法檢查 .env 是否缺少設定" >&2
  exit 1
fi
echo "完成。執行 bash scripts/start.sh 啟動。"
