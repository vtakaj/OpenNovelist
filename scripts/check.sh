#!/bin/sh
# 変更を出す前に通す検査。CI と pre-push フックも、これをそのまま実行する。
# モデルは呼ばない。ネットワークなしで動かすときは UV_OFFLINE=1 を付ける。
set -eu
cd "$(dirname "$0")/.."

echo "== lint"
uv run ruff check .

echo "== テスト（偽モデル）"
uv run pytest -q

echo "== 見本 book の静的検査"
uv run novelist --book examples/last-bus check
