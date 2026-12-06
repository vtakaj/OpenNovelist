"""novelist コマンド。"""
from __future__ import annotations

import argparse
import shutil
import sys
from importlib import resources
from pathlib import Path

from . import context as ctx
from .book import Book, HarnessError, find_root
from .compile import check_design, errors
from .llm import LLMError
from .models import scene_key
from .pipeline import Harness


def _harness(args) -> Harness:
    return Harness(Book(find_root(Path(args.book) if args.book else None)))


def cmd_new(args) -> None:
    dest = Path(args.dir).resolve()
    if dest.exists() and any(dest.iterdir()):
        raise HarnessError(f"{dest} は空ではない。新しいフォルダを指定する")
    src = resources.files("opennovelist") / "templates" / "book"
    with resources.as_file(src) as p:
        shutil.copytree(p, dest, dirs_exist_ok=True)
    print(f"{dest} を作った。\n次にすること：\n"
          "  1. seeds.md に題材や気になっていることを書く（`novelist ideas` で案を広げられる）\n"
          "  2. concept.yaml を埋める（`novelist concept` で下書きを作れる）→ `novelist approve concept`\n"
          "  3. style.md に自分の文章の見本を貼る → `novelist approve style`\n"
          "  4. `novelist status` で次の一手を確かめる")


def cmd_status(args) -> None:
    h = _harness(args)
    b = h.book
    print(f"book: {b.root}")
    for t, label in (("concept", "企画書"), ("style", "文体仕様"), ("design", "設計")):
        print(f"  {label}: {b.approval_state(t)}")
    if b.has_design():
        ledger = b.ledger()
        for ch in b.chapters().chapters:
            marks = []
            for s in ch.scenes:
                if b.is_accepted(s.id):
                    marks.append(f"{s.id}=採用")
                elif b.is_held(s.id):
                    marks.append(f"{s.id}=保留")
                elif (d := b.latest_draft(s.id)):
                    marks.append(f"{s.id}=下書き{d[0]}")
                else:
                    marks.append(f"{s.id}=未着手")
            state = "閉じた" if ch.num in ledger.closed_chapters else f"カード {b.approval_state(f'cards:{ch.num}')}"
            print(f"  第{ch.num}章（{state}）: {' '.join(marks)}")
    kind, arg, msg = h.next_action()
    who = "あなた" if kind in ("human", "accept", "done") else "ハーネス"
    cmd = {"human": arg, "accept": f"accept {arg}", "done": "export"}.get(kind, f"{kind} {arg}".strip())
    print(f"\n次の一手（{who}）: {msg}\n  novelist {cmd}")


def cmd_check(args) -> None:
    b = _harness(args).book
    problems = check_design(b)
    for p in problems:
        print(p)
    n_err = len(errors(problems))
    print(f"\nエラー {n_err} 件、警告 {len(problems) - n_err} 件")
    if n_err:
        sys.exit(1)


def cmd_ideas(args) -> None:
    print(f"案を {_harness(args).ideas(args.n)} に足した。選ぶのはあなた")


def cmd_concept(args) -> None:
    path = _harness(args).draft_concept(args.idea or "")
    print(f"{path} に企画書の下書きを書いた。open_questions を見て、自分で決めて書き直す")


def cmd_research(args) -> None:
    path = _harness(args).research(args.topic, args.name or "")
    print(f"{path} に資料ノートを書いた。出典を自分で開いて確かめ、確認の欄を「済」にする")


def cmd_design(args) -> None:
    problems = _harness(args).design(redo=args.redo)
    print("design/ に設計の案を書いた。")
    for p in problems:
        print(f"  {p}")
    print("読んで直し、`novelist check` が通ったら `novelist approve design`")


def cmd_cards(args) -> None:
    cards, problems, notes = _harness(args).make_cards(args.chapter, redo=args.redo)
    print(f"第{args.chapter}章のカードを {len(cards)} 枚、cards/ に書いた。")
    for p in problems:
        print(f"  {p}")
    for n in notes:
        print(f"  メモ: {n}")
    print(f"読んで直し、`novelist approve cards:{args.chapter}`")


def _print_review(r: dict) -> None:
    print(f"{r['scene']} 下書き {r['draft']}（{r['chars']} 字）、軽微な指摘 {r['minor']} 件、"
          f"続きを読みたいか {r['want_more']}/5")
    if r["blockers"]:
        print("重大な指摘が残っている：")
        for x in r["blockers"]:
            print(f"  - {x}")
    print(f"  本文: drafts/{r['scene']}/draft{r['draft']}.md\n  点検: drafts/{r['scene']}/review{r['draft']}.md")


def cmd_write(args) -> None:
    h = _harness(args)
    scene = args.scene
    if scene == "next":
        kind, arg, msg = h.next_action()
        if kind != "write":
            raise HarnessError(f"いま書けるシーンはない。次の一手：{msg}")
        scene = arg
    r = h.write(scene, note=args.note or "", redo=args.redo)
    _print_review(r)
    print(f"読んで、採用するなら `novelist accept {scene}`、直すなら `novelist write {scene} --note \"...\"`")


def cmd_accept(args) -> None:
    changes = _harness(args).accept(args.scene, force=args.force, reason=args.reason or "")
    print(f"{args.scene} を採用した。台帳の更新：")
    for c in changes:
        print(f"  - {c}")


def cmd_close(args) -> None:
    r = _harness(args).close(args.chapter)
    print(f"第{args.chapter}章の点検を {r['audit']} に書いた。")
    for x in r["found"]:
        print(f"  - {x}")
    print(f"確かめて `novelist approve ledger:{args.chapter}`")


def cmd_approve(args) -> None:
    print(_harness(args).approve(args.target))


def cmd_context(args) -> None:
    b = _harness(args).book
    print(ctx.writer_context(b, b.card(args.scene)))


def cmd_export(args) -> None:
    print(f"{_harness(args).export()} に書き出した")


def cmd_run(args) -> None:
    """人の判断が要るところまで、ハーネスだけで進める。"""
    h = _harness(args)
    for _ in range(args.max_steps):
        kind, arg, msg = h.next_action()
        if kind in ("human", "done") or (kind == "accept" and not args.auto_accept):
            print(f"\nここで止まる。次の一手：{msg}")
            return
        print(f"→ {msg}")
        if kind == "design":
            h.design()
        elif kind == "cards":
            h.make_cards(int(arg))
        elif kind == "write":
            _print_review(h.write(arg))
        elif kind == "accept":
            h.accept(arg)  # 重大な指摘が残っていれば、ここでエラーになって止まる
            print(f"  {arg} を自動で採用した")
        elif kind == "close":
            h.close(int(arg))
    print("\n--max-steps に達したので止まる")


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(prog="novelist", description="AI に小説を書かせるためのハーネス")
    ap.add_argument("--book", help="book のフォルダ（省略すると、今のフォルダから上へ探す）")
    sub = ap.add_subparsers(dest="cmd", required=True)

    def add(name, fn, help_):
        p = sub.add_parser(name, help=help_)
        p.set_defaults(fn=fn)
        return p

    add("new", cmd_new, "新しい book を作る").add_argument("dir")
    add("status", cmd_status, "進み具合と次の一手を表示する")
    add("check", cmd_check, "設計の矛盾を機械的に検査する")
    add("ideas", cmd_ideas, "seeds.md から案を広げる").add_argument("-n", type=int, default=8)
    add("concept", cmd_concept, "企画書の下書きを作る").add_argument("--idea", help="選んだ案や方向")
    p = add("research", cmd_research, "資料ノートを作る（ウェブ検索を使う）")
    p.add_argument("topic"); p.add_argument("--name")
    add("design", cmd_design, "設計の案を作る").add_argument("--redo", action="store_true")
    p = add("cards", cmd_cards, "1章ぶんのシーンカードを作る")
    p.add_argument("chapter", type=int); p.add_argument("--redo", action="store_true")
    p = add("write", cmd_write, "シーンを書く（下書き → 検査 → 批評 → 改稿）")
    p.add_argument("scene", help="シーン ID、または next")
    p.add_argument("--note", help="人の指示を付けて改稿する"); p.add_argument("--redo", action="store_true")
    p = add("accept", cmd_accept, "下書きを採用し、台帳を更新する")
    p.add_argument("scene"); p.add_argument("--force", action="store_true"); p.add_argument("--reason")
    add("close", cmd_close, "章を点検し、台帳の更新案を作る").add_argument("chapter", type=int)
    add("approve", cmd_approve, "承認する").add_argument(
        "target", help="concept / style / design / cards:章番号 / ledger:章番号")
    add("context", cmd_context, "書き手に渡す文脈を表示する").add_argument("scene")
    add("export", cmd_export, "採用した本文を1つのファイルにまとめる")
    p = add("run", cmd_run, "人の判断が要るところまで自動で進める")
    p.add_argument("--auto-accept", action="store_true", help="重大な指摘がなければ自動で採用する")
    p.add_argument("--max-steps", type=int, default=50)

    args = ap.parse_args(argv)
    try:
        args.fn(args)
    except (HarnessError, LLMError, ValueError) as e:
        print(f"novelist: {e}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
