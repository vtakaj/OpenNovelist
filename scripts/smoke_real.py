"""実際のモデルで、掌編を最初から最後まで通す確認。

偽モデルのテストでは分からないこと（プロンプトの効き、スキーマが実際に通るか、
批評と改稿のやり取り）を確かめる。モデルを呼ぶので時間と利用枠を使う。CI では動かさない。

    uv run python scripts/smoke_real.py                 # 設計から書き出しまで
    uv run python scripts/smoke_real.py --until cards   # カードまでで止める
    uv run python scripts/smoke_real.py --seed examples/last-bus --out "$TMPDIR/smoke"
    uv run python scripts/smoke_real.py --out "$TMPDIR/smoke" --resume   # 途中で止まった続きから

人が承認する箇所は、この確認の中では自動で承認する。重大な指摘が残った下書きは、
指摘を記録したうえで採用して先へ進む（どこで詰まるかを最後まで見るため）。
終了コード：0 = 通った、1 = ハーネスが止まった、2 = 通ったが重大な指摘が残った。
"""
from __future__ import annotations

import argparse
import json
import shutil
import sys
import tempfile
import time
from pathlib import Path

from opennovelist.book import Book, HarnessError
from opennovelist.compile import check_design, errors
from opennovelist.llm import LLMError
from opennovelist.pipeline import Harness

REPO = Path(__file__).resolve().parents[1]
SEED_FILES = ("concept.yaml", "style.md", "novelist.yaml", "banned.txt", "seeds.md")
STAGES = ("design", "cards", "write", "all")


def log(msg: str) -> None:
    print(f"[{time.strftime('%H:%M:%S')}] {msg}", flush=True)


def run(book: Book, until: str) -> list[str]:
    """最後まで進め、残った重大な指摘を返す。"""
    h = Harness(book)
    left: list[str] = []
    for _ in range(200):
        kind, arg, msg = h.next_action()
        if kind == "done":
            log(f"書き出し: {h.export()}")
            return left
        log(msg)
        if kind == "human":
            if not arg.startswith("approve "):
                raise HarnessError(f"自動では進められない: {msg}")
            target = arg.removeprefix("approve ")
            if target == "design":
                problems = check_design(book)
                for p in problems:
                    log(f"  {p}")
                if errors(problems):
                    raise HarnessError("モデルの作った設計が静的検査を通らない（上の指摘）")
                if until == "design":
                    return left
            if target.startswith("cards:") and until == "cards":
                h.approve(target)
                return left
            if target.startswith("ledger:") and until == "write":
                return left
            h.approve(target)
        elif kind == "design":
            h.design()
        elif kind == "cards":
            _, problems, _ = h.make_cards(int(arg))
            if errors(problems):
                raise HarnessError("モデルの作ったカードが検査を通らない: " + " / ".join(map(str, errors(problems))))
        elif kind == "write":
            r = h.write(arg)
            log(f"  下書き {r['draft']}、{r['chars']} 字、重大 {len(r['blockers'])} 件、軽微 {r['minor']} 件、"
                f"続きを読みたいか {r['want_more']}/5")
        elif kind == "accept":
            try:
                h.accept(arg)
            except HarnessError as e:
                blockers = [line.strip() for line in str(e).splitlines() if line.strip().startswith("- ")]
                left += [f"{arg} {b}" for b in blockers]
                h.accept(arg, force=True, reason="通し確認のため、指摘を記録して先へ進む")
        elif kind == "close":
            h.close(int(arg))
    raise HarnessError("200 手で終わらなかった")


def usage(book: Book) -> dict:
    calls = [json.loads(p.read_text(encoding="utf-8")) for p in sorted((book.root / ".novelist" / "calls").glob("*.json"))]
    by_role: dict[str, int] = {}
    out_tokens = 0
    for c in calls:
        by_role[c["role"]] = by_role.get(c["role"], 0) + 1
        out_tokens += (c.get("usage") or {}).get("output_tokens", 0) or 0
    return {"calls": len(calls), "by_role": by_role, "output_tokens": out_tokens}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--seed", default=str(REPO / "examples" / "last-bus"), help="企画書と文体仕様を借りる book")
    ap.add_argument("--out", help="作業用の book を作る場所（省略すると一時フォルダ）")
    ap.add_argument("--until", choices=STAGES, default="all")
    ap.add_argument("--resume", action="store_true", help="--out の book の続きから進める（途中で止まったとき）")
    args = ap.parse_args()

    seed = Path(args.seed)
    dest = Path(args.out) if args.out else Path(tempfile.mkdtemp(prefix="novelist-smoke-"))
    if dest.exists() and any(dest.iterdir()):
        if not args.resume:
            print(f"{dest} は空ではない。続きから進めるなら --resume を付ける", file=sys.stderr)
            return 1
    else:
        dest.mkdir(parents=True, exist_ok=True)
        for name in SEED_FILES:
            if (seed / name).exists():
                shutil.copy(seed / name, dest / name)
        (dest / "research").mkdir(exist_ok=True)
    book = Book(dest)
    log(f"book: {dest}（backend: {book.config.backend}、{args.until} まで）")

    start, code, left = time.time(), 0, []
    try:
        left = run(book, args.until)
    except (HarnessError, LLMError, ValueError) as e:
        log(f"止まった: {e}")
        code = 1
    u = usage(book)
    log(f"所要 {int(time.time() - start)} 秒、呼び出し {u['calls']} 回 {u['by_role']}、出力 {u['output_tokens']} トークン")
    if left:
        log(f"重大な指摘が残ったシーン（{len(left)} 件）:")
        for x in left:
            log(f"  {x}")
        code = code or 2
    log({0: "通った", 1: "失敗", 2: "通ったが、重大な指摘が残った"}[code] + f"。book は {dest} に残してある")
    return code


if __name__ == "__main__":
    sys.exit(main())
