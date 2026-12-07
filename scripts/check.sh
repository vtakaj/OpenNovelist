#!/bin/bash
# 変更を出す前に通す検査。CI（.github/workflows/test.yml）とフック（hooks/）も、これを実行する。
#   scripts/check.sh         lint、test、build を順に
#   scripts/check.sh lint    ruff と、このリポジトリの規約（tests/test_conventions.py）
#   scripts/check.sh test    偽モデルのテストと、見本 book の静的検査
#   scripts/check.sh build   wheel を組み立て、入れた先で雛形とプロンプトが使えるか
# モデルは呼ばない。ネットワークなしで動かすときは UV_OFFLINE=1 を付ける（build は依存を取りに行く）。
set -eu
cd "$(dirname "$0")/.."

do_lint() {
  echo "== lint: ruff"
  uv run ruff check .
  echo "== lint: 規約"
  uv run pytest -q tests/test_conventions.py
}

do_test() {
  echo "== test: 偽モデルのテスト"
  uv run pytest -q
  echo "== test: 見本 book の静的検査"
  uv run novelist --book examples/last-bus check
}

do_build() {
  echo "== build: wheel"
  work=$(mktemp -d "${TMPDIR:-/tmp}/novelist-build.XXXXXX")
  trap 'command rm -rf "$work"' EXIT
  uv build --wheel --out-dir "$work/dist" >/dev/null
  uv venv -q "$work/venv"
  uv pip install -q --python "$work/venv/bin/python" "$work"/dist/*.whl
  echo "== build: 入れた先で雛形とプロンプトを使う"
  "$work/venv/bin/novelist" new "$work/book" >/dev/null
  test -f "$work/book/.gitignore"
  "$work/venv/bin/novelist" --book "$work/book" status >/dev/null
  "$work/venv/bin/python" -c "
from importlib import resources
names = sorted(p.name for p in (resources.files('opennovelist') / 'prompts' / 'ja').iterdir())
assert len(names) == 12, names
print('  プロンプト', len(names), '本、雛形 ok')"
}

case "${1:-all}" in
  lint) do_lint ;;
  test) do_test ;;
  build) do_build ;;
  all) do_lint; do_test; do_build ;;
  *) echo "不明な引数: $1（lint / test / build）" >&2; exit 2 ;;
esac
