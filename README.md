# OpenNovelist

AI に小説を書かせるためのハーネス。題材とジャンルは作品ごとに変わるが、書き上げるための工程は変わらない。OpenNovelist はその工程をコードで持つ。

プロンプトで「先の展開をほのめかすな」「設定と矛盾させるな」と頼んでも、長編では守られない。OpenNovelist は頼まない。先の展開は書き手に渡さず、設定との矛盾は書く前に機械で検出し、承認していない設計では書かせない。

## 仕組み

| ハーネスがすること | 方法 |
|---|---|
| 設計をデータで持つ | 人物、世界設定、プロット、章立て、シーンカードを YAML で書き、スキーマで検証する |
| 筋の矛盾を書く前に見つける | 出来事の前提フラグ、伏線の設置と回収、秘密を明かす順を検査する（`novelist check`）。モデルは呼ばない |
| 工程を飛ばさせない | 企画 → 設計 → カード → 本文 → 章末、の順に承認がないと先へ進めない。承認はファイルのハッシュで記録し、承認後に書き換えると無効になる |
| 書き手に渡す情報を選ぶ | 今のビートまでの筋、場にいる人物、今の状態、この章の既出の本文、シーンカード1枚だけを渡す。結末、先の章、誰も知らない秘密は渡さない |
| 書き手と批評役を分ける | 下書きのあと、整合・文体・読者の3つの批評を別々の呼び出しで並行に行う。読者役には設計を見せない |
| 採否を機械で判定する | 字数、カードの項目が本文に入ったか、重大な指摘の有無で判定する。通らない下書きは採用できない（理由を残せば人が押し切れる） |
| 台帳を機械で更新する | フラグ、出来事、伏線、誰が何を知ったか、時系列は、採用したシーンのカードから更新する。モデルに思い出させない |
| 記録を残す | モデルに渡した文面と返答、採用した下書き、押し切った理由をすべてファイルに残す |

人が決めるのは、企画、文体の見本、設計の承認、シーンの採否、章末の確認。面白さの判断と、結末のような波及の大きい決定は人に残してある。

## 使い方

Python 3.11 以上と [uv](https://docs.astral.sh/uv/) が要る。

```bash
uv sync
```

```bash
uv run novelist new ~/novels/my-book
```

以後は book のフォルダの中で実行する。迷ったら `novelist status` が次の一手を教える。

| 段階 | コマンド | 人がすること |
|---|---|---|
| 題材 | `novelist ideas` | `seeds.md` に題材を書く。出た案から選ぶ |
| 企画 | `novelist concept` → `novelist approve concept` | `concept.yaml` の結末、視点、約束を自分で決める |
| 文体 | `novelist approve style` | `style.md` に自分の文章の見本を貼る |
| 取材 | `novelist research "調べること"` | 出典を開いて確かめる |
| 設計 | `novelist design` → `novelist check` → `novelist approve design` | `design/` を読んで直す |
| カード | `novelist cards 1` → `novelist approve cards:1` | `cards/` を読んで直す |
| 本文 | `novelist write next` → `novelist accept S01-01` | 下書きと点検を読み、採用するか `--note` で直しを指示する |
| 章末 | `novelist close 1` → `novelist approve ledger:1` | 点検と台帳の更新案を確かめる |
| 完成 | `novelist export` | |

`novelist run` は、人の判断が要るところまで自動で進める。`--auto-accept` を付けると、重大な指摘のない下書きを自動で採用し、章末で止まる。

`novelist context S01-01` で、書き手に実際に渡る文面を確かめられる。

`--note` の指示は `drafts/シーンID/notes.md` にたまり、そのシーンの以後の改稿と批評（整合・文体）に引き継がれる。批評が指示と食い違っても、改稿は指示を優先する。

`examples/last-bus/` に、実際のモデルで最後まで通した掌編（1章2シーン）の book を、下書き・批評・台帳ごと置いてある。

## book の中身

```
novelist.yaml      設定（モデル、字数、改稿の往復の上限）
seeds.md           ネタ帳
concept.yaml       企画書
style.md           文体仕様と見本
banned.txt         機械検査で数える表現（正規表現）
research/          資料ノート
design/            人物、世界設定、プロット、章立て
cards/             シーンカード（S01-01.yaml）
ledger.yaml        台帳（ハーネスが更新する。ledger.md は人が読むための表）
drafts/            下書き、批評、点検の記録
manuscript/        採用した本文
reviews/           章末の点検、台帳の更新案
prompts/           ここに同名のファイルを置くと、組み込みのプロンプトを差し替えられる
.novelist/         承認の記録、モデル呼び出しの記録（calls/。全文が入るので git では無視している）
```

## イベントとフラグ

出来事の因果は、プロットの `events` に書く。

```yaml
events:
  - id: E001
    summary: 葵が封筒を見つける
    sets: [封筒を見つけた]
    scene: S01-01
  - id: E002
    summary: 葵が蓮を問い詰める
    requires: [封筒を見つけた]
    scene: S01-02
```

`novelist check` は、`requires` のフラグがより前のシーンで立つことを確かめる。シーンを採用するとフラグが立ち、前提のフラグが立っていないシーンは書けない。伏線（`foreshadows`）と秘密（`secrets`）も同じ考え方で、設置より前の回収、期限を過ぎた未回収、知らないはずの人物が知っている、を検出する。

## モデル

`novelist.yaml` の `backend` で呼び出し方を選ぶ。

| backend | 呼び出し方 | 必要なもの |
|---|---|---|
| `anthropic` | Anthropic API（公式 SDK） | `ANTHROPIC_API_KEY` |
| `claude-cli` | Claude Code の非対話モード（`claude -p`） | Claude Code へのログイン |
| `auto` | API キーがあれば `anthropic`、なければ `claude-cli` | |

モデルは役割ごとに変えられる。既定はすべて `claude-opus-5-5`。

```yaml
models:
  default: claude-opus-5-5
  designer: claude-fable-5-2
  ledger: claude-sonnet-5-5
```

`anthropic` では、内容の判定でモデルが断ったときに API 側で別のモデルへ回す設定（`refusal_fallback`）を既定で有効にしている。それでも断られたシーンは保留になり、言い換えての再試行はしない。

## 開発

```bash
scripts/check.sh                                    # lint、偽モデルのテスト、wheel の確認
uv run python scripts/smoke_real.py --until cards   # 実際のモデルでの通し確認（利用枠を使う）
git config core.hooksPath hooks                     # コミットと push の前に検査を走らせる
```

変更するときの決まりは `CLAUDE.md`、セキュリティは `SECURITY.md` にある。CI（GitHub Actions）は同じ検査を `lint` `test` `build` の3つのジョブで実行し、`main` へのマージはこの3つが通った PR だけにしている。

## ライセンス

MIT（`LICENSE`）。

## 今の制約

- 日本語の小説だけを対象にしている（プロンプトと機械検査が日本語用）。
- 実際のモデルで通したのは `claude-cli` の backend で、`examples/last-bus`（1章2シーン）の1本だけ。`anthropic` の backend、`ideas` `concept` `research` `run` は、実際のモデルでは動かしていない。長編（複数章）も未検証。
- 台帳はカードどおりに更新する。秘密の一部しか本文に出なかったときのずれは、章末の点検（`close`）で拾う。
- 設計を途中で変える手続き（影響するシーンの洗い出し）は、まだ人の作業になっている。`design/` を直して承認し直す。
- 取材は資料ノートを作るところまで。出典の確認は人が行う。
