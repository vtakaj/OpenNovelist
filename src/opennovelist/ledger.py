"""台帳の更新。

フラグ、出来事、伏線、知識、時系列は、採用したシーンのカードから機械的に更新する。
人物の状態だけは本文からモデルが読み取り、人の承認を経て反映する（apply_patch）。
"""
from __future__ import annotations

from .book import Book, HarnessError
from .models import ForeshadowState, Ledger, LedgerPatch, Plot, SceneCard, TimelineRow, World


def init_ledger(plot: Plot, world: World) -> Ledger:
    led = Ledger()
    for f in plot.foreshadows:
        led.foreshadows[f.id] = ForeshadowState(status="予定")
    for s in world.secrets:
        led.knowledge[s.id] = {k: "始めから" for k in s.knowers}
    return led


def missing_flags(card: SceneCard, plot: Plot, ledger: Ledger) -> list[str]:
    """このシーンの出来事を起こすのに足りないフラグ。同じシーンの中で先に立つものは数えない。"""
    events = {e.id: e for e in plot.events}
    have = set(ledger.flags)
    missing = []
    for eid in card.events:
        ev = events[eid]
        for f in ev.requires:
            if f not in have:
                missing.append(f"{eid} の前提「{f}」")
        have.update(ev.sets)
    return missing


def apply_card(ledger: Ledger, card: SceneCard, plot: Plot, world: World) -> list[str]:
    """採用したシーンのカードを台帳に反映し、変えた点を返す。"""
    changes: list[str] = []
    events = {e.id: e for e in plot.events}
    for eid in card.events:
        ledger.events_done[eid] = card.id
        changes.append(f"出来事 {eid} が済")
        for f in events[eid].sets:
            if f not in ledger.flags:
                ledger.flags[f] = card.id
                changes.append(f"フラグ「{f}」が立った")
    for fid in card.plant:
        st = ledger.foreshadows.setdefault(fid, ForeshadowState())
        st.status, st.plant_scene = "未回収", card.id
        changes.append(f"伏線 {fid} を設置")
    for fid in card.payoff:
        st = ledger.foreshadows.setdefault(fid, ForeshadowState())
        if st.status != "未回収":
            raise HarnessError(f"伏線 {fid} は「{st.status}」で、まだ張られていないので回収できない")
        st.status, st.payoff_scene = "回収済み", card.id
        changes.append(f"伏線 {fid} を回収")
    for ln in card.learns:
        row = ledger.knowledge.setdefault(ln.fact, {})
        if ln.who not in row:
            row[ln.who] = card.id
            changes.append(f"{ln.who} が {ln.fact} を知った")
    ledger.timeline.append(TimelineRow(scene=card.id, when=card.when, place=card.place, summary=card.turn))
    ledger.at_scene = card.id
    return changes


def apply_patch(ledger: Ledger, patch: LedgerPatch) -> None:
    by_id = {c.id: i for i, c in enumerate(ledger.characters)}
    for c in patch.characters:
        if c.id in by_id:
            ledger.characters[by_id[c.id]] = c
        else:
            ledger.characters.append(c)
    rel = {frozenset((r.a, r.b)): i for i, r in enumerate(ledger.relations)}
    for r in patch.relations:
        key = frozenset((r.a, r.b))
        if key in rel:
            ledger.relations[rel[key]] = r
        else:
            ledger.relations.append(r)
    obj = {o.name: i for i, o in enumerate(ledger.objects)}
    for o in patch.objects:
        if o.name in obj:
            ledger.objects[obj[o.name]] = o
        else:
            ledger.objects.append(o)
    ledger.unplanned.extend(patch.unplanned)


def overdue_foreshadows(ledger: Ledger, plot: Plot, chapter: int) -> list[str]:
    out = []
    for f in plot.foreshadows:
        st = ledger.foreshadows.get(f.id)
        if st and st.status == "未回収" and f.deadline_chapter and f.deadline_chapter <= chapter:
            out.append(f"{f.id}（{f.content}）：期限は第{f.deadline_chapter}章")
    return out


def render(book: Book, ledger: Ledger) -> str:
    """人が読むための台帳の表。"""
    plot, world = book.plot(), book.world()
    fores = {f.id: f for f in plot.foreshadows}
    secrets = {s.id: s for s in world.secrets}
    L = [f"# 台帳（{ledger.at_scene or '開始前'} の時点）", "",
         "## フラグ", "", "| フラグ | 立てたシーン |", "|---|---|"]
    L += [f"| {f} | {s} |" for f, s in ledger.flags.items()] or ["| （まだない） | |"]
    L += ["", "## 出来事", "", "| ID | 出来事 | 予定 | 起きたシーン |", "|---|---|---|---|"]
    L += [f"| {e.id} | {e.summary} | {e.scene} | {ledger.events_done.get(e.id, '')} |" for e in plot.events]
    L += ["", "## 伏線", "", "| ID | 種類 | 内容 | 状態 | 設置 | 回収 |", "|---|---|---|---|---|---|"]
    for fid, st in ledger.foreshadows.items():
        f = fores.get(fid)
        L.append(f"| {fid} | {f.kind if f else ''} | {f.content if f else ''} | {st.status} | {st.plant_scene} | {st.payoff_scene} |")
    L += ["", "## 知識（誰がいつ知ったか）", "", "| 秘密 | 内容 | 知っている |", "|---|---|---|"]
    for sid, row in ledger.knowledge.items():
        who = "、".join(f"{k}（{v}）" for k, v in row.items()) or "—"
        L.append(f"| {sid} | {secrets[sid].fact if sid in secrets else ''} | {who} |")
    L += ["", "## 時系列", "", "| シーン | いつ | どこ | 起きたこと |", "|---|---|---|---|"]
    L += [f"| {t.scene} | {t.when} | {t.place} | {t.summary} |" for t in ledger.timeline]
    L += ["", "## 人物の状態", "", "| 人物 | 居場所 | 体 | 気持ちと目標 | 持ち物 | 変化の段階 |", "|---|---|---|---|---|---|"]
    L += [f"| {c.id} | {c.location} | {c.body} | {c.mood_goal} | {'、'.join(c.items)} | {c.arc_stage} |" for c in ledger.characters]
    if ledger.relations:
        L += ["", "## 関係", "", "| 誰と誰 | 今の関係 |", "|---|---|"]
        L += [f"| {r.a} と {r.b} | {r.state} |" for r in ledger.relations]
    if ledger.unplanned:
        L += ["", "## 設計になかったもの", "", "| 種類 | 内容 | シーン |", "|---|---|---|"]
        L += [f"| {u.kind} | {u.content} | {u.scene} |" for u in ledger.unplanned]
    return "\n".join(L) + "\n"
