# OpenNovelist を変更するとき

AI に小説を書かせるためのハーネス（Python、uv）。使い方は `README.md`、セキュリティは `SECURITY.md`。
`src/opennovelist/` が本体、`prompts/ja/` がプロンプト、`templates/book/` が `novelist new` の雛形、
`examples/last-bus/` が実際のモデルで通した見本（回帰テストの入力でもある）。

## コマンド

```sh
scripts/check.sh                 # 全部：lint、test、build
scripts/check.sh lint            # ruff と、このリポジトリの規約（数秒）
scripts/check.sh test            # 偽モデルのテストと、見本 book の静的検査
scripts/check.sh build           # wheel を組み立て、入れた先で雛形とプロンプトが使えるか
git config core.hooksPath hooks  # clone ごとに1回。コミット前に lint、push 前に lint と test が走る
```

実際のモデルを呼ぶ確認は、時間と利用枠を使うので、手で実行する。

```sh
uv run python scripts/smoke_real.py --until cards   # 設計とカードまで（約5分）
uv run python scripts/smoke_real.py                 # 書き出しまで（約11分、呼び出し16回）
uv run python scripts/smoke_real.py --out "$TMPDIR/smoke" --resume   # 途中で止まった続きから
```

## 何が変更を拒否するか

| 関門 | 場所 |
|---|---|
| `ruff check .`（`pyproject.toml`：`E` `F` `I` `B`） | `.github/workflows/test.yml` の `lint` ジョブ、`hooks/pre-commit` |
| `tests/test_conventions.py`（下の「規約」） | 同じ `lint` ジョブ、`hooks/pre-commit` |
| `shellcheck -S warning` | 同じ `lint` ジョブ。対象は `*.sh` と `hooks/*` |
| `pytest`（偽モデル。Python 3.11 と 3.13） | `test` ジョブ、`hooks/pre-push` |
| `novelist --book examples/last-bus check` | `test` ジョブ |
| wheel を入れた先での動作 | `build` ジョブ |

`main` のルールセット（`protect-main`）は、PR を必須にし、`lint` `test` `build` が通るまでマージさせない。
強制 push と削除も禁止で、管理者にも抜け道はない。ジョブ名はこの必須チェックと対になっているので、
名前を変えない、matrix にしない、経路フィルター（`paths` / `paths-ignore`）を付けない。
どれも「チェックが報告されず、マージできない PR」になる。`tests/test_conventions.py` がこれを検査している。

## 守る決まり

壊しても動いてしまうが、小説の質が落ちるもの。`tests/test_invariants.py` と `tests/test_flow.py` が守っている。
変える必要があるときは、テストを先に直し、理由をコミットに書く。

- 書き手には、結末、先のビート、まだ明かさない秘密を渡さない
- 読者役の批評には、設計資料を渡さない
- 人の指示（`--note`）は、批評より優先する。以後の改稿と批評（整合・文体）に引き継ぐ
- 承認した後に書き換えられたファイルは、承認済みとして扱わない
- カードの項目が本文に入っていない下書きと、重大な指摘が残る下書きは、`--force` と理由なしに採用できない
- 台帳は、採用時にカードから機械で更新する。モデルに台帳を自由に書かせない
- モデルが断った場面は保留にする。言い換えて再試行しない
- モデルへ送った文面と返ってきた文面は、すべて `.novelist/calls/` に残す
- 埋まっていない `{{項目}}` が残るプロンプトは、モデルに送らない
- book の外へは書かない。モデルが決める値（人物の ID、シーン ID）と題名は、形を検査してからパスにする

## 規約

`tests/test_conventions.py` が検査する。

- `.novelist/calls/`、`.env`、`__pycache__` を git に入れない
- 配布物に、作者の環境に固有の値（ホームのパス、メールアドレス）を残さない。検査の側にも、特定の名前やドメインを名指しで書かない
- 一時ファイルは `tempfile` か `"${TMPDIR:-/tmp}"` に置く。`/tmp` を直接書かない
- スキーマの項目名に `no` `yes` `on` `off` を使わない。YAML が真偽値として読む（章番号を `num` にしたのはこのため）
- ワークフローの既定の権限は `contents: read`。Action は 40 桁のコミットで固定し、版は Dependabot が上げる
- シェルでは `command rm` と `sed -i ''` を使う

検査していないので、自分で守るもの：

- Python 3.11 でも動かす。f-string の中で、外側と同じ引用符を使わない（`test` ジョブが 3.11 で拾う）
- `.gitignore` で途中に `/` がある行は、その `.gitignore` の場所からの相対になる。どの階層でも無視するなら `**/` を付ける
- スキーマは `strict_schema` を通してからモデルに渡す
- `claude_cli` の backend の `--strict-mcp-config` と空の作業フォルダを外さない（利用者の MCP と設定を読み込ませないため）

## 変更の手順

- **不具合を直すとき**：先に、その不具合で落ちるテストを書く。実際のモデルで見つけた不具合も、偽モデルで再現してテストにする
- **プロンプトを足す・項目を変えるとき**：`tests/test_invariants.py` の `PROMPT_FIELDS` を直し、通し確認を実行する
- **スキーマを変えるとき**：`examples/last-bus` が読めなくなる。見本の YAML を直すか、通し確認で作り直して差し替える。承認のハッシュが変わるので、`novelist approve` をやり直す
- **見本の本文や設計を変えるとき**：`novelist export` をやり直し、`export/` も一緒にコミットする（書き出しの再現をテストしている）
- **新しい工程を足すとき**：ゲート（何が承認済みなら実行できるか）、`next_action` の分岐、そのテストを同時に足す

## 言葉

- 文書、プロンプト、CLI の出力、コミットメッセージは日本語。このツールは日本語の小説を書くので、プロンプトは書く言語に合わせる
- コミットメッセージと PR 本文に、AI の署名を付けない
- push と PR の作成は、指示があるときだけ行う

## サンドボックスで失敗するが、コードの不具合ではないもの

- `uv` は `~/.cache/uv` に書けない。`UV_CACHE_DIR="$TMPDIR/uv-cache"` を付ける。ネットワークなしなら `UV_OFFLINE=1`（`build` は依存を取りに行くので通らない）
- `claude` コマンドと `gh` は、サンドボックスの中からは外に届かない。通し確認は `api.anthropic.com` への接続が要る
- `git push`（ssh）はサンドボックスの中では動かない
