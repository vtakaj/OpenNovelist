"""工程の本体。各工程は、前提（ゲート）を確かめてからモデルを呼び、結果をファイルに残す。"""
from __future__ import annotations

import re
import subprocess
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from importlib import resources
from pathlib import Path
from typing import TypeVar

import yaml
from pydantic import BaseModel

from . import context as ctx
from . import ledger as led
from .book import Book, HarnessError, dump_yaml, load_yaml, safe_name
from .checks import count_chars, load_rules, run_checks
from .compile import check_card, check_design, errors
from .llm import Backend, LLMError, Refused, make_backend
from .llm.base import parse_reply, strict_schema
from .models import (
    Audit,
    CardsProposal,
    Chapters,
    Concept,
    Critique,
    DesignProposal,
    Ideas,
    LedgerPatch,
    SceneCard,
    scene_key,
)

T = TypeVar("T", bound=BaseModel)
CRITIC_LABEL = {"continuity": "整合", "style": "文体", "reader": "読者"}


class Harness:
    def __init__(self, book: Book, backend: Backend | None = None):
        self.book = book
        self._backend = backend

    @property
    def backend(self) -> Backend:
        if self._backend is None:
            self._backend = make_backend(self.book.config.backend,
                                         refusal_fallback=self.book.config.refusal_fallback)
        return self._backend

    # ---------- モデル呼び出し ----------

    def _prompt(self, name: str) -> tuple[str, str]:
        """(system, 指示)。book の prompts/ に同名のファイルがあれば、そちらを使う。"""
        override = self.book.root / "prompts" / f"{name}.md"
        if override.exists():
            text = override.read_text(encoding="utf-8")
        else:
            lang = self.book.config.language
            text = (resources.files("opennovelist") / "prompts" / lang / f"{name}.md").read_text(encoding="utf-8")
        system, _, task = text.partition("\n---\n")
        return system.strip(), task.strip()

    def _call(self, role: str, prompt: str, context: str, *, schema: type[T] | None = None,
              web: bool = False, fill: dict | None = None):
        system, task = self._prompt(prompt)
        for k, v in (fill or {}).items():
            task = task.replace("{{" + k + "}}", str(v))
        left = re.findall(r"\{\{\w+\}\}", task)
        if left:  # 埋め忘れた指示を、そのままモデルに送らない
            raise HarnessError(f"プロンプト {prompt} に埋まっていない項目がある: {'、'.join(sorted(set(left)))}")
        # 資料を先、指示を最後に置く
        user = ctx.join(context, task)
        cfg = self.book.config
        kwargs = dict(role=role, model=cfg.model_for(role), effort=cfg.effort_for(role),
                      system=system, user=user, web=web,
                      schema=strict_schema(schema) if schema else None)
        last: Exception | None = None
        for _attempt in (1, 2):
            reply = self.backend.complete(**kwargs)
            self.book.log_call({"role": role, "prompt": prompt, "backend": self.backend.name,
                                "model": reply.model or kwargs["model"], "usage": reply.usage,
                                "system": system, "user": user, "reply": reply.text})
            if schema is None:
                return reply.text.strip()
            try:
                return parse_reply(reply.text, schema)
            except LLMError as e:
                last = e  # 形式が合わなければ1回だけやり直す
        raise last  # type: ignore[misc]

    # ---------- 企画と取材 ----------

    def ideas(self, n: int = 8) -> Path:
        seeds = self._read_optional("seeds.md")
        out: Ideas = self._call("planner", "ideas", ctx.tag("ネタ帳", seeds), schema=Ideas, fill={"n": n})
        path = self.book.root / "ideas.md"
        stamp = datetime.now().strftime("%Y-%m-%d %H:%M")
        block = [f"\n## {stamp} の案\n"] + [
            f"### {i.title}\n\n- もし：{i.what_if}\n- 引き：{i.hook}\n- 新しさ：{i.why_fresh}\n" for i in out.ideas]
        self.book.write(path, (path.read_text(encoding="utf-8") if path.exists() else "# 案\n") + "\n".join(block))
        return path

    def draft_concept(self, idea: str = "") -> Path:
        if self.book.approval_state("concept") == "承認済み":
            raise HarnessError("企画は承認済み。作り直すなら concept.yaml を自分で書き換えてから承認し直す")
        context = ctx.join(ctx.tag("ネタ帳", self._read_optional("seeds.md")),
                           ctx.tag("選んだ案", idea),
                           ctx.tag("今の企画書", self.book.concept_path.read_text(encoding="utf-8")))
        concept: Concept = self._call("planner", "concept", context, schema=Concept)
        return self.book.save_yaml(self.book.concept_path, concept)

    def research(self, topic: str, name: str = "") -> Path:
        concept = self.book.concept()
        text = self._call("researcher", "research", ctx.tag("企画", concept.logline),
                          web=True, fill={"topic": topic})
        fname = safe_name(name or topic.replace(" ", "_")[:40], "note") + ".md"
        return self.book.write(self.book.research_dir / fname, text + "\n")

    def _read_optional(self, rel: str) -> str:
        p = self.book.root / rel
        return p.read_text(encoding="utf-8") if p.exists() else ""

    # ---------- 設計 ----------

    def design(self, redo: bool = False) -> list:
        b = self.book
        b.require_approved("concept", "企画書")
        b.require_approved("style", "文体仕様")
        if b.has_design() and not redo:
            raise HarnessError("設計はすでにある。作り直すなら --redo を付ける（今の設計は上書きされる）")
        if b.approval_state("design") == "承認済み" and any(b.is_accepted(s) for s in b.chapters().scene_ids()):
            raise HarnessError("採用済みのシーンがあるので、設計は作り直せない。design/ のファイルを直接直して承認し直す")
        research = "\n\n".join(p.read_text(encoding="utf-8") for p in sorted(b.research_dir.glob("*.md")))
        context = ctx.join(ctx.tag("企画書", dump_yaml(b.concept())), ctx.tag("文体仕様", b.style()),
                           ctx.tag("資料", research))
        prop: DesignProposal = self._call("designer", "designer", context, schema=DesignProposal)
        for old in (b.design_dir / "characters").glob("*.yaml"):
            old.unlink()
        for c in prop.characters:
            b.save_yaml(b.design_dir / "characters" / f"{c.id}.yaml", c)
        b.save_yaml(b.design_dir / "world.yaml", prop.world)
        b.save_yaml(b.design_dir / "plot.yaml", prop.plot)
        b.save_yaml(b.design_dir / "chapters.yaml", Chapters(chapters=prop.chapters))
        return check_design(b)

    def make_cards(self, chapter: int, redo: bool = False) -> tuple[list[SceneCard], list, list[str]]:
        b = self.book
        b.require_approved("design", "設計")
        self._require_no_design_errors()
        chapters = b.chapters()
        ch = next((c for c in chapters.chapters if c.num == chapter), None)
        if not ch:
            raise HarnessError(f"第{chapter}章が章立てにない")
        ledger = b.ledger()
        if chapter > 1 and (chapter - 1) not in ledger.closed_chapters:
            raise HarnessError(f"第{chapter - 1}章がまだ閉じられていない。先に `novelist close {chapter - 1}` と承認を済ませる")
        existing = b.cards(chapter)
        if existing and not redo:
            raise HarnessError(f"第{chapter}章のカードはすでにある。作り直すなら --redo を付ける")
        if any(b.is_accepted(c.id) for c in existing):
            raise HarnessError("採用済みのシーンがある章のカードは作り直せない")
        want = [s.id for s in ch.scenes]
        prev_audit = self._read_optional(f"reviews/ch{chapter - 1:02d}_audit.md")
        context = ctx.join(ctx.design_summary(b), ctx.tag("台帳", led.render(b, ledger)),
                           ctx.tag("前の章の点検", prev_audit),
                           ctx.tag("前の章の最後", ctx.story_so_far(b, want[0]) if want else ""))
        prop: CardsProposal = self._call("designer", "cards", context, schema=CardsProposal,
                                         fill={"chapter": chapter, "scene_ids": "、".join(want)})
        cards = [c for c in prop.cards if c.id in want]
        for old in b.cards_dir.glob(f"S{chapter:02d}-*.yaml"):
            old.unlink()
        for c in cards:
            b.save_yaml(b.cards_dir / f"{c.id}.yaml", c)
        problems = [p for c in cards for p in check_card(b, c)]
        missing = [s for s in want if s not in {c.id for c in cards}]
        problems_txt = [f"カードが作られなかったシーン: {s}" for s in missing]
        return cards, problems, [*problems_txt, *prop.notes]

    def _require_no_design_errors(self) -> None:
        errs = errors(check_design(self.book))
        if errs:
            raise HarnessError("設計に矛盾がある。`novelist check` で確かめて直す\n" + "\n".join(f"  {e}" for e in errs[:10]))

    # ---------- 承認 ----------

    def approve(self, target: str) -> str:
        b = self.book
        if target.startswith("ledger:"):
            return self._approve_ledger(int(target.split(":", 1)[1]))
        if target == "concept":
            c = b.concept()
            empty = [k for k in ("logline", "pov", "ending") if not getattr(c, k).strip()]
            if empty:
                raise HarnessError(f"企画書の {'、'.join(empty)} が空。結末と視点が決まるまで設計に進めない")
        if target == "style" and "TODO" in b.style():
            raise HarnessError("style.md に TODO が残っている。見本の文章を貼り、仕様を埋めてから承認する")
        if target == "design":
            self._require_no_design_errors()
        if target.startswith("cards:"):
            ch = int(target.split(":", 1)[1])
            want = [s.id for c in b.chapters().chapters if c.num == ch for s in c.scenes]
            have = {c.id for c in b.cards(ch)}
            missing = [s for s in want if s not in have]
            if missing:
                raise HarnessError(f"カードがないシーンがある: {'、'.join(missing)}")
            errs = [p for c in b.cards(ch) for p in errors(check_card(b, c))]
            if errs:
                raise HarnessError("カードに矛盾がある\n" + "\n".join(f"  {e}" for e in errs))
        b.approve(target)
        if target == "design" and not b.ledger_path.exists():
            b.save_ledger(led.init_ledger(b.plot(), b.world()))
            self._render_ledger()
        return f"{target} を承認した"

    def _approve_ledger(self, chapter: int) -> str:
        b = self.book
        path = b.reviews_dir / f"ch{chapter:02d}_ledger_patch.yaml"
        if not path.exists():
            raise HarnessError(f"第{chapter}章の台帳の更新案がない。先に `novelist close {chapter}` を実行する")
        patch = load_yaml(path, LedgerPatch)
        ledger = b.ledger()
        led.apply_patch(ledger, patch)
        if chapter not in ledger.closed_chapters:
            ledger.closed_chapters.append(chapter)
        b.save_ledger(ledger)
        self._render_ledger()
        self._commit(f"第{chapter}章を閉じる")
        return f"第{chapter}章の台帳を更新し、章を閉じた"

    def _render_ledger(self) -> None:
        self.book.write(self.book.root / "ledger.md", led.render(self.book, self.book.ledger()))

    # ---------- 執筆 ----------

    def _gate_write(self, scene_id: str) -> SceneCard:
        b = self.book
        ch, _ = scene_key(scene_id)
        b.require_approved("design", "設計")
        if not (b.cards_dir / f"{scene_id}.yaml").exists():
            raise HarnessError(f"{scene_id} のシーンカードがない。`novelist cards {ch}` で作る")
        b.require_approved(f"cards:{ch}", f"第{ch}章のシーンカード")
        card = b.card(scene_id)
        errs = errors(check_card(b, card))
        if errs:
            raise HarnessError("カードに矛盾がある\n" + "\n".join(f"  {e}" for e in errs))
        if b.is_accepted(scene_id):
            raise HarnessError(f"{scene_id} はすでに採用されている")
        earlier = [s for s in b.chapters().scene_ids() if scene_key(s) < scene_key(scene_id)]
        pending = [s for s in earlier if not b.is_accepted(s)]
        if pending:
            raise HarnessError(f"前のシーン {pending[0]} がまだ採用されていない。シーンは順に書く")
        missing = led.missing_flags(card, b.plot(), b.ledger())
        if missing:
            raise HarnessError("この場面の出来事の前提が満たされていない: " + "、".join(missing))
        return card

    def write(self, scene_id: str, note: str = "", redo: bool = False) -> dict:
        b = self.book
        card = self._gate_write(scene_id)
        d = b.draft_dir(scene_id)
        latest = b.latest_draft(scene_id)
        held = d / "HELD.md"
        try:
            if latest is None or redo:
                n = (latest[0] if latest else 0) + 1
                text = self._call("writer", "writer", ctx.writer_context(b, card),
                                  fill={"target": ctx.target_chars(b, card), "scene_id": scene_id})
                b.write(d / f"draft{n}.md", text + "\n")
            elif note:
                self._add_note(scene_id, note)
                n, text = self._revise(card, latest[0], latest[1])
            else:
                raise HarnessError(
                    f"{scene_id} には下書き {latest[0]} がある。採用するなら `novelist accept {scene_id}`、"
                    "直しを指示するなら --note、最初から書き直すなら --redo")
            for round_ in range(b.config.scene.max_revisions + 1):
                review = self._review(card, n, text)
                if not review["blockers"] or round_ == b.config.scene.max_revisions:
                    break
                n, text = self._revise(card, n, text)
        except Refused as e:
            b.write(held, f"# 保留：{scene_id}\n\nモデルがこの場面を書くのを断った。{e}\n\n"
                          "言い換えて何度も試さず、カードの内容を見直す。\n")
            raise HarnessError(f"{scene_id} は保留にした。モデルが書くのを断った（{held.relative_to(b.root)}）") from None
        held.unlink(missing_ok=True)
        return {"scene": scene_id, "draft": n, **review}

    def _review(self, card: SceneCard, n: int, text: str) -> dict:
        """機械検査と3観点の批評を行い、結果を保存して判定を返す。"""
        b = self.book
        d = b.draft_dir(card.id)
        check = run_checks(text, load_rules(b.banned_path.read_text(encoding="utf-8")) if b.banned_path.exists() else [])
        check_md = check.to_markdown()

        def run(kind: str) -> tuple[str, Critique]:
            notes = self._notes(card.id)
            context = {"continuity": lambda: ctx.continuity_context(b, card, text, notes),
                       "style": lambda: ctx.style_context(b, card, text, check_md, notes),
                       "reader": lambda: ctx.reader_context(b, card, text)}[kind]()
            return kind, self._call(f"critic_{kind}", f"critic_{kind}", context, schema=Critique)

        # 観点ごとに別の呼び出しにし、並行で動かす
        with ThreadPoolExecutor(max_workers=3) as pool:
            critiques = dict(pool.map(run, b.config.critics))
        b.save_yaml(d / f"critique{n}.yaml", {k: v.model_dump() for k, v in critiques.items()})
        verdict = self._verdict(card, text, critiques)
        b.write(d / f"review{n}.md", self._review_md(card, n, check_md, critiques, verdict))
        return verdict

    def _verdict(self, card: SceneCard, text: str, critiques: dict[str, Critique]) -> dict:
        b = self.book
        blockers: list[str] = []
        chars, target = count_chars(text), ctx.target_chars(b, card)
        lo, hi = int(target * b.config.scene.min_ratio), int(target * b.config.scene.max_ratio)
        if not lo <= chars <= hi:
            blockers.append(f"字数が {chars} 字で、目安（{lo}〜{hi} 字）から外れている")
        if "continuity" in critiques:
            realized = {i.id: i.realized for i in critiques["continuity"].card_items}
            want = [*card.events, *card.plant, *card.payoff, *[f"{l.who}:{l.fact}" for l in card.learns]]
            for item in want:
                if not realized.get(item, False):
                    blockers.append(f"カードの項目 {item} が本文に入っていない（または確かめられていない）")
        for kind, c in critiques.items():
            blockers += [f"[{CRITIC_LABEL.get(kind, kind)}] {i.problem}" for i in c.issues if i.severity == "重大"]
        minor = sum(1 for c in critiques.values() for i in c.issues if i.severity == "軽微")
        want_more = critiques["reader"].want_more if "reader" in critiques else 0
        return {"chars": chars, "blockers": blockers, "minor": minor, "want_more": want_more}

    def _review_md(self, card, n, check_md, critiques, verdict) -> str:
        count = len(verdict["blockers"])
        L = [f"# {card.id} 下書き {n} の点検", "",
             "- 判定：" + (f"重大な指摘 {count} 件" if count else "重大な指摘なし"),
             f"- 軽微な指摘：{verdict['minor']} 件", f"- 続きを読みたいか（読者役）：{verdict['want_more']} / 5", ""]
        if verdict["blockers"]:
            L += ["## 重大", ""] + [f"- {x}" for x in verdict["blockers"]] + [""]
        L += ["## 機械検査", "", check_md, ""]
        for kind, c in critiques.items():
            L += [f"## {CRITIC_LABEL.get(kind, kind)}の批評", "", c.summary, ""]
            for i in c.issues:
                L.append(f"- **{i.severity}** {i.problem}" + (f"（「{i.quote}」）" if i.quote else "")
                         + (f" → {i.suggestion}" if i.suggestion else ""))
            L.append("")
        return "\n".join(L)

    def _notes(self, scene_id: str) -> str:
        """このシーンに人が出した指示のすべて。自動の改稿と批評役にも引き継ぐ。"""
        p = self.book.draft_dir(scene_id) / "notes.md"
        return p.read_text(encoding="utf-8") if p.exists() else ""

    def _add_note(self, scene_id: str, note: str) -> None:
        p = self.book.draft_dir(scene_id) / "notes.md"
        self.book.write(p, self._notes(scene_id) + f"- {note.strip()}\n")

    def _revise(self, card: SceneCard, n: int, text: str) -> tuple[int, str]:
        b = self.book
        d = b.draft_dir(card.id)
        review = d / f"review{n}.md"
        context = ctx.join(ctx.writer_context(b, card), ctx.tag("下書き", text),
                           ctx.tag("批評", review.read_text(encoding="utf-8") if review.exists() else ""),
                           ctx.tag("人の指示", self._notes(card.id)))
        new = self._call("writer", "reviser", context, fill={"target": ctx.target_chars(b, card)})
        b.write(d / f"draft{n + 1}.md", new + "\n")
        return n + 1, new

    def accept(self, scene_id: str, force: bool = False, reason: str = "") -> list[str]:
        b = self.book
        card = self._gate_write(scene_id)
        latest = b.latest_draft(scene_id)
        if latest is None:
            raise HarnessError(f"{scene_id} の下書きがない。`novelist write {scene_id}` で書く")
        n, text = latest
        crit_path = b.draft_dir(scene_id) / f"critique{n}.yaml"
        if crit_path.exists():
            raw = yaml.safe_load(crit_path.read_text(encoding="utf-8")) or {}
            verdict = self._verdict(card, text, {k: Critique.model_validate(v) for k, v in raw.items()})
            blockers = verdict["blockers"]
        else:
            blockers = [f"下書き {n} はまだ点検されていない"]
        if blockers and not force:
            raise HarnessError(
                f"{scene_id} の下書き {n} には重大な指摘が残っている\n" + "\n".join(f"  - {x}" for x in blockers)
                + "\n直しを指示するなら `novelist write " + scene_id + " --note \"...\"`、"
                  "承知のうえで採用するなら `novelist accept " + scene_id + " --force --reason \"...\"`")
        if force and blockers and not reason:
            raise HarnessError("--force で採用するときは --reason で理由を残す")
        ledger = b.ledger()
        changes = led.apply_card(ledger, card, b.plot(), b.world())
        b.write(b.manuscript_path(scene_id), text.rstrip() + "\n")
        b.save_ledger(ledger)
        self._render_ledger()
        log = b.meta / "accepts.yaml"
        data = (yaml.safe_load(log.read_text(encoding="utf-8")) or {}) if log.exists() else {}
        data[scene_id] = {"draft": n, "forced": bool(force and blockers), "reason": reason,
                          "at": datetime.now().isoformat(timespec="seconds")}
        b.save_yaml(log, data)
        self._commit(f"{scene_id} を採用（下書き {n}）")
        return changes

    # ---------- 章末 ----------

    def close(self, chapter: int) -> dict:
        b = self.book
        ids = [s for s in b.chapters().scene_ids() if scene_key(s)[0] == chapter]
        if not ids:
            raise HarnessError(f"第{chapter}章にシーンがない")
        pending = [s for s in ids if not b.is_accepted(s)]
        if pending:
            raise HarnessError(f"まだ採用されていないシーンがある: {'、'.join(pending)}")
        ledger, plot = b.ledger(), b.plot()
        text = ctx.chapter_text(b, chapter)
        names = {i: c.name for i, c in b.characters().items()}
        cards = "\n\n".join(ctx.render_card(c, plot, b.world(), names) for c in b.cards(chapter))
        base = ctx.join(ctx.tag("台帳", led.render(b, ledger)), ctx.tag("シーンカード", cards),
                        ctx.tag("採用した本文", text))
        patch: LedgerPatch = self._call("ledger", "ledger", base, schema=LedgerPatch, fill={"chapter": chapter})
        b.save_yaml(b.reviews_dir / f"ch{chapter:02d}_ledger_patch.yaml", patch)

        # 機械的に分かる問題は、モデルに聞かずに数える
        found = [f"回収の期限を過ぎた伏線：{x}" for x in led.overdue_foreshadows(ledger, plot, chapter)]
        found += [f"予定の出来事が起きていない：{e.id}（{e.summary}）" for e in plot.events
                  if e.scene in ids and e.id not in ledger.events_done]
        found += [f"台帳と本文の食い違い：{c}" for c in patch.conflicts]
        found += [f"設計になかったもの（採用するか消すかを決める）：[{u.kind}] {u.content}（{u.scene}）" for u in patch.unplanned]

        audit: Audit = self._call(
            "auditor", "audit",
            ctx.join(ctx.tag("企画書", dump_yaml(b.concept())), ctx.design_summary(b),
                     ctx.tag("文体仕様", b.style()), base), schema=Audit, fill={"chapter": chapter})
        L = [f"# 第{chapter}章 章末点検", "", audit.summary, "", "## 機械的に見つかったもの", ""]
        L += [f"- {x}" for x in found] or ["- なし"]
        L += ["", "## 点検の指摘", ""]
        L += [f"- **{i.severity}**（直す場所：{i.fix_target}、設計変更：{i.change_level}）{i.where}：{i.problem}"
              for i in audit.issues] or ["- なし"]
        L += ["", "## 次の章に反映したいこと", ""] + ([f"- {x}" for x in audit.next_notes] or ["- なし"])
        L += ["", f"台帳の更新案は `reviews/ch{chapter:02d}_ledger_patch.yaml`。確かめて（必要なら直して）"
                  f"`novelist approve ledger:{chapter}` で反映する。", ""]
        path = b.write(b.reviews_dir / f"ch{chapter:02d}_audit.md", "\n".join(L))
        return {"audit": path, "found": found,
                "blockers": [i for i in audit.issues if i.severity == "重大"]}

    # ---------- 状態と次の一手 ----------

    def next_action(self) -> tuple[str, str, str]:
        """(種類, 引数, 説明)。種類が human なら人の作業、それ以外はハーネスが実行できる。"""
        b = self.book
        for target, label in (("concept", "企画書（concept.yaml）"), ("style", "文体仕様（style.md）")):
            if b.approval_state(target) != "承認済み":
                return "human", f"approve {target}", f"{label}を埋めて承認する"
        if not b.has_design():
            return "design", "", "設計の案を作る"
        if b.approval_state("design") != "承認済み":
            return "human", "approve design", "設計（design/）を確かめ、直して承認する"
        ledger = b.ledger()
        for ch in b.chapters().chapters:
            if ch.num in ledger.closed_chapters:
                continue
            ids = [s.id for s in ch.scenes]
            if not b.cards(ch.num):
                return "cards", str(ch.num), f"第{ch.num}章のシーンカードを作る"
            if b.approval_state(f"cards:{ch.num}") != "承認済み":
                return "human", f"approve cards:{ch.num}", f"第{ch.num}章のカード（cards/）を確かめ、直して承認する"
            for s in ids:
                if b.is_accepted(s):
                    continue
                if b.is_held(s):
                    return "human", f"write {s} --redo", f"{s} は保留中。カードを見直してから書き直す"
                if b.latest_draft(s) is None:
                    return "write", s, f"{s} を書く"
                return "accept", s, f"{s} の下書きを読み、採用するか直しを指示する"
            if not (b.reviews_dir / f"ch{ch.num:02d}_ledger_patch.yaml").exists():
                return "close", str(ch.num), f"第{ch.num}章を点検する"
            return "human", f"approve ledger:{ch.num}", f"第{ch.num}章の点検と台帳の更新案を確かめて承認する"
        return "done", "", "全章を書き終えた。`novelist export` で1つのファイルにまとめる"

    def export(self) -> Path:
        b = self.book
        concept = b.concept()
        parts = [f"# {concept.title or '無題'}", ""]
        for ch in b.chapters().chapters:
            parts += [f"## 第{ch.num}章 {ch.title}".rstrip(), ""]
            bodies = ["\n".join(l for l in b.accepted_text(s.id).splitlines() if not l.startswith("#")).strip()
                      for s in ch.scenes if b.is_accepted(s.id)]
            # 場面の切れ目は、空行と「＊」で示す
            parts += ["\n\n＊\n\n".join(bodies), ""]
        return b.write(b.root / "export" / f"{safe_name(concept.title, 'novel')}.md", "\n".join(parts))

    def _commit(self, message: str) -> None:
        if not self.book.config.git_commit:
            return
        root = str(self.book.root)
        if subprocess.run(["git", "-C", root, "rev-parse", "--git-dir"], capture_output=True).returncode != 0:
            return
        subprocess.run(["git", "-C", root, "add", "-A", "."], capture_output=True)
        subprocess.run(["git", "-C", root, "commit", "-q", "-m", message], capture_output=True)
