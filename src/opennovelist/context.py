"""モデルに渡す文脈の組み立て。

何を渡し、何を渡さないかをここで決める。書き手には、先の章の筋、結末、
まだ読者に明かしていない秘密（場にいる人物が知っているものを除く）を渡さない。
「ほのめかすな」と頼むのではなく、そもそも見せない。
"""
from __future__ import annotations

from .book import Book
from .ledger import render as render_ledger
from .models import Character, Ledger, Plot, SceneCard, World, scene_key


def tag(name: str, body: str) -> str:
    return f"<{name}>\n{body.strip()}\n</{name}>" if body and body.strip() else ""


def join(*parts: str) -> str:
    return "\n\n".join(p for p in parts if p)


def render_character(c: Character) -> str:
    v = c.voice
    rows = [
        ("名前", f"{c.name}（{c.reading}）" if c.reading else c.name), ("ID", c.id), ("役割", c.role),
        ("要約", c.summary), ("求めているもの", c.want), ("本当に必要なもの", c.need),
        ("思い込み", c.lie), ("その元になった出来事", c.ghost), ("恐れ", c.fear), ("変化", c.arc),
        ("外見", "、".join(c.looks)), ("癖・持ち物", "、".join(c.habits)),
        ("一人称", v.first_person), ("相手の呼び方", v.second_person), ("敬語", v.politeness),
        ("語彙", v.vocabulary), ("文の長さと間", v.rhythm), ("言わないこと", v.avoids),
    ]
    L = [f"- {k}：{val}" for k, val in rows if val]
    if v.samples:
        L.append("- 台詞の見本：" + " ／ ".join(f"「{s.strip('「」')}」" for s in v.samples))
    for r in c.relations:
        L.append(f"- {r.with_id} との関係：{r.start}" + (f"（隠していること：{r.hides}）" if r.hides else ""))
    return "\n".join(L)


def render_card(card: SceneCard, plot: Plot, world: World, names: dict[str, str]) -> str:
    events = {e.id: e for e in plot.events}
    fores = {f.id: f for f in plot.foreshadows}
    secrets = {s.id: s for s in world.secrets}
    who = lambda i: "読者" if i == "reader" else names.get(i, i)
    rows = [
        ("シーン", f"{card.id} {card.title}".strip()), ("種類", card.kind), ("視点人物", who(card.pov)),
        ("日時", card.when), ("前のシーンからの経過", card.elapsed), ("場所", card.place),
        ("場にいる人物", "、".join(who(p) for p in card.present)),
        ("話に出るだけの人物", "、".join(who(p) for p in card.mentioned)),
        ("視点人物が得たいもの", card.goal), ("妨げるもの", card.obstacle), ("転換点", card.turn),
        ("結果", card.outcome),
        ("変わるもの", f"{card.value_shift.start} → {card.value_shift.end}"),
        ("次に向かう決断", card.decision), ("始め方", card.open), ("終わり方", card.close), ("調子", card.tone),
    ]
    L = [f"- {k}：{v}" for k, v in rows if v]
    if card.flow:
        L += ["", "流れ："] + [f"{i}. {s}" for i, s in enumerate(card.flow, 1)]
    if card.events:
        L += ["", "この場面で起きる出来事："] + [f"- {e}：{events[e].summary}" for e in card.events if e in events]
    if card.plant:
        L += ["", "張る伏線（目立たせずに入れる）："] + [f"- {f}：{fores[f].content}" for f in card.plant if f in fores]
    if card.payoff:
        L += ["", "回収する伏線："] + [f"- {f}：{fores[f].content}" for f in card.payoff if f in fores]
    if card.learns:
        L += ["", "この場面で知ること："] + [
            f"- {who(l.who)} が知る（{l.fact}）：{secrets[l.fact].fact}" for l in card.learns if l.fact in secrets]
    if card.details:
        L += ["", "入れたい細部："] + [f"- {d}" for d in card.details]
    return "\n".join(L)


def _beats_so_far(book: Book, plot: Plot, chapter_no: int) -> str:
    """今の章のビートまでを返す。先のビートと結末は渡さない。"""
    ch = next((c for c in book.chapters().chapters if c.num == chapter_no), None)
    ids = [b.id for b in plot.beats]
    if not ch or ch.beat not in ids:
        return ""
    upto = ids.index(ch.beat)
    return "\n".join(f"- {b.name}：{b.what}" for b in plot.beats[: upto + 1])


def _visible_secrets(card: SceneCard, world: World, ledger: Ledger) -> tuple[list[str], list[str]]:
    """(書き手に見せる秘密, 読者に明かしてはいけないものの注意)"""
    show, withhold = [], []
    reveals_now = {l.fact for l in card.learns if l.who == "reader"}
    for s in world.secrets:
        knows = ledger.knowledge.get(s.id, {})
        reader_knows = "reader" in knows or s.id in reveals_now
        present_know = [p for p in card.present if p in knows or any(l.who == p and l.fact == s.id for l in card.learns)]
        if not reader_knows and not present_know:
            continue  # 誰も知らず、読者も知らない秘密は、書き手に見せない
        note = "読者は知っている" if reader_knows else "読者はまだ知らない"
        show.append(f"- {s.id}：{s.fact}（知っている人物：{'、'.join(present_know) or 'この場にはいない'}。{note}）")
        if not reader_knows:
            withhold.append(f"{s.id} の内容を、地の文や台詞で読者に明かさない（知っている人物は、知っている者として振る舞う）")
        if card.pov not in present_know and not reader_knows:
            withhold.append(f"視点人物は {s.id} を知らない。知っているかのような地の文を書かない")
    return show, withhold


def _state_view(book: Book, ledger: Ledger, card: SceneCard, plot: Plot) -> str:
    fores = {f.id: f for f in plot.foreshadows}
    L = []
    if ledger.flags:
        L.append("これまでに起きたこと（フラグ）：" + "、".join(ledger.flags))
    chars = [c for c in ledger.characters if c.id in card.present or c.id in card.mentioned]
    for c in chars:
        bits = [b for b in (f"居場所 {c.location}" if c.location else "", f"体 {c.body}" if c.body else "",
                            c.mood_goal, f"持ち物 {'、'.join(c.items)}" if c.items else "",
                            f"変化の段階 {c.arc_stage}" if c.arc_stage else "") if b]
        L.append(f"- {c.id}：{' ／ '.join(bits)}")
    for r in ledger.relations:
        if r.a in card.present or r.b in card.present:
            L.append(f"- {r.a} と {r.b} の関係：{r.state}")
    for o in ledger.objects:
        L.append(f"- {o.name}：{o.state}" + (f"（{o.holder}）" if o.holder else ""))
    open_f = [f"- {fid}：{fores[fid].content}" for fid, st in ledger.foreshadows.items()
              if st.status == "未回収" and fid in fores]
    if open_f:
        L += ["まだ回収していない伏線（矛盾させない。このカードにないものは回収しない）："] + open_f
    if ledger.timeline:
        L += ["直近の時系列："] + [f"- {t.scene}：{t.when} {t.place} {t.summary}" for t in ledger.timeline[-5:]]
    return "\n".join(L)


def story_so_far(book: Book, scene_id: str) -> str:
    """この章で採用済みのシーンの本文。章の最初なら、前の章の最後のシーン。"""
    ch, _ = scene_key(scene_id)
    ids = book.chapters().scene_ids()
    before = [s for s in ids if scene_key(s) < scene_key(scene_id) and book.is_accepted(s)]
    same = [s for s in before if scene_key(s)[0] == ch]
    use = same or before[-1:]
    return "\n\n".join(book.accepted_text(s) for s in use)


def writer_context(book: Book, card: SceneCard) -> str:
    concept, plot, world = book.concept(), book.plot(), book.world()
    chars, ledger = book.characters(), book.ledger()
    names = {i: c.name for i, c in chars.items()}
    ch, _ = scene_key(card.id)

    concept_txt = "\n".join(f"- {k}：{v}" for k, v in (
        ("1文の要約", concept.logline), ("ジャンル", concept.genre), ("想定読者", concept.audience),
        ("視点と人称", concept.pov), ("調子の約束", concept.promises.tone),
    ) if v)
    people = "\n\n".join(render_character(chars[p]) for p in card.present if p in chars)
    mentioned = "\n".join(f"- {chars[p].name}：{chars[p].summary}" for p in card.mentioned if p in chars)

    refs = set(card.world_refs)
    w = [f"- いつ：{world.when}" if world.when else "", f"- どこ：{world.where}" if world.where else ""]
    w += [f"- 規則 {r.id}：{r.rule}（できること：{r.can}／できないこと：{r.cannot}）" for r in world.rules if r.id in refs]
    w += [f"- 場所 {p.name}：{p.senses} {p.note}".rstrip() for p in world.places if p.id in refs]
    w += [f"- 用語 {t.term}（{t.reading}）：{t.meaning}" for t in world.terms]
    secrets, withhold = _visible_secrets(card, world, ledger)
    withhold = [*card.withhold, *withhold]

    research = "\n\n".join((book.research_dir / r).read_text(encoding="utf-8") for r in card.research_refs)

    return join(
        tag("文体仕様", book.style()),
        tag("企画", concept_txt),
        tag("ここまでの筋", _beats_so_far(book, plot, ch)),
        tag("人物", people),
        tag("話に出るだけの人物", mentioned),
        tag("世界設定", "\n".join(x for x in w if x)),
        tag("秘密", "\n".join(secrets)),
        tag("資料", research),
        tag("現在の状態", _state_view(book, ledger, card, plot)),
        tag("ここまでの本文", story_so_far(book, card.id)),
        tag("シーンカード", render_card(card, plot, world, names)),
        tag("明かさないこと", "\n".join(f"- {x}" for x in withhold)),
    )


def target_chars(book: Book, card: SceneCard) -> int:
    return card.target_chars or book.config.scene.target_chars


def continuity_context(book: Book, card: SceneCard, draft: str, notes: str = "") -> str:
    plot, world, chars = book.plot(), book.world(), book.characters()
    names = {i: c.name for i, c in chars.items()}
    people = "\n\n".join(render_character(chars[p]) for p in card.present if p in chars)
    items = [*card.events, *card.plant, *card.payoff, *[f"{l.who}:{l.fact}" for l in card.learns]]
    return join(
        tag("シーンカード", render_card(card, plot, world, names)),
        tag("確かめる項目のID", "\n".join(f"- {i}" for i in items)),
        tag("台帳", render_ledger(book, book.ledger())),
        tag("人物", people),
        tag("ここまでの本文", story_so_far(book, card.id)),
        tag("作者の指示", notes),
        tag("下書き", draft),
    )


def style_context(book: Book, card: SceneCard, draft: str, check_md: str, notes: str = "") -> str:
    chars = book.characters()
    voices = "\n\n".join(render_character(chars[p]) for p in card.present if p in chars)
    return join(tag("文体仕様", book.style()), tag("人物", voices),
                tag("機械検査の結果", check_md), tag("作者の指示", notes), tag("下書き", draft))


def reader_context(book: Book, card: SceneCard, draft: str) -> str:
    # 読者役には設計資料を渡さない。初めて読む人として読ませるため
    return join(tag("ここまでの本文", story_so_far(book, card.id)), tag("下書き", draft))


def chapter_text(book: Book, chapter: int) -> str:
    ids = [s for s in book.chapters().scene_ids() if scene_key(s)[0] == chapter]
    return "\n\n".join(book.accepted_text(s) for s in ids if book.is_accepted(s))


def design_summary(book: Book) -> str:
    """設計の全体（カードを作る担当と章末の点検に渡す。書き手には渡さない）。"""
    from .book import dump_yaml
    chars = book.characters()
    return join(
        tag("人物", "\n\n".join(render_character(c) for c in chars.values())),
        tag("世界設定", dump_yaml(book.world())),
        tag("全体プロット", dump_yaml(book.plot())),
        tag("章立て", dump_yaml(book.chapters())),
    )
