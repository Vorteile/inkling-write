"""Starting point B with a curated frame library , compared with full generation (skeleton.py).

Level 1 (fast): the model only picks a frame from frames_<lang>.json and splits the learner's meaning into its
slots (in Chinese). Frame text, slot roles and grammatical forms come from the hand-written library.
Level 2/3 (on demand, can be prefetched in the background): the model writes the full sentence that follows the
chosen frame exactly, plus 1-3 collocations per slot.
If no frame fits ("none"), fall back to full generation (skeleton.py).

Usage: frames.py [--model M] "中文句子" ...
"""
import argparse, json, time

import llm
from pathlib import Path

HERE = Path(__file__).resolve().parent


def load_frames(lang="en"):
    return json.loads((HERE / f"frames_{lang}.json").read_text(encoding="utf-8"))["frames"]


def call(model, system, user, schema):
    return llm.chat(system, user, schema, model=model)


def pick_prompt(frames, lang):
    rows = "\n".join(f"{f['id']} | {f['relation']} | {f.get('cue', f['use'])} | {f['frame']} | "
                     + "; ".join(f"({i}) {s['role']}" for i, s in enumerate(f["slots"], 1)) for f in frames)
    return f"""A Chinese learner wants to write one sentence in {lang}. They give the meaning in Chinese, or {lang} with [Chinese in square brackets].
Choose the ONE sentence frame below whose logical relation matches the meaning best, then split the learner's meaning into the frame's slots.

Frames (id | relation | typical Chinese wording | frame | slots):
{rows}

How to choose:
- First look at the connective words in the learner's Chinese (因为, 由于, 通过, 为了, 如果, 只有…才, 不是…而是, 是…的过程, 比…高 …)
  and match them with the "typical Chinese wording" column. Keep the direction of the logic exactly (如果 is never 除非).
- The frame must express ALL of the meaning; every slot must get a part of the learner's meaning.
- If no frame fits the logical relation, answer "none". A wrong frame is worse than "none".

Return JSON:
- frame_id: the chosen id, or "none" if no frame expresses the logical relation of the meaning.
- slots_zh: one string per slot, in slot order: the part of the learner's OWN meaning that goes into that slot,
  COPIED from the learner's words (Chinese stays Chinese; keep any {lang} the learner already wrote).
  Never translate into {lang}: the learner must write the {lang} themselves. Do not add ideas."""


PICK_SCHEMA = lambda ids: {"type": "object", "properties": {
    "frame_id": {"type": "string", "enum": ids + ["none"]},
    "slots_zh": {"type": "array", "items": {"type": "string"}}}, "required": ["frame_id", "slots_zh"]}

FILL_SYSTEM = """A Chinese learner wants to write one sentence in {lang}. Write the complete sentence a native speaker would write
(academic / technical register) that follows the given frame EXACTLY: keep every word of the frame and replace each blank with the
given meaning in the required grammatical form. Keep the learner's meaning exactly: do not swap, drop or add anything.
Then give 1-3 key {lang} words or collocations used for each blank.
Return JSON: full (string), collocations (one list per blank)."""

FILL_SCHEMA = {"type": "object", "properties": {
    "full": {"type": "string"}, "collocations": {"type": "array", "items": {"type": "array", "items": {"type": "string"}}}},
    "required": ["full", "collocations"]}


def leaks(text, slots):
    """True if a slot holds target-language words that the learner did not write (i.e. the model translated)."""
    import re
    def latin(s):
        return {w.lower() for w in re.findall(r"[A-Za-z]{3,}", s)}
    own = latin(text)
    return any(latin(s) - own for s in slots)


def level1(model, text, frames, lang="English"):
    ids = [f["id"] for f in frames]
    r, dt = call(model, pick_prompt(frames, lang), text, PICK_SCHEMA(ids))
    if leaks(text, r["slots_zh"]):  # slot content translated into the target language = the answer given away; retry once
        r, dt2 = call(model, pick_prompt(frames, lang), text + "\n(Slots must be copied from my Chinese words above. Do NOT translate.)",
                      PICK_SCHEMA(ids))
        dt += dt2
    f = next((x for x in frames if x["id"] == r["frame_id"]), None)
    if f and len(r["slots_zh"]) != len(f["slots"]):  # split does not match the frame: do not show a broken skeleton
        return dict(frame=None, slots_zh=r["slots_zh"], frame_id="mismatch:" + f["id"]), dt
    return dict(frame=f, slots_zh=r["slots_zh"], frame_id=r["frame_id"]), dt


def level23(model, text, lv1, lang="English"):
    f = lv1["frame"]
    blanks = "\n".join(f"({i}) {c}  —  form: {s['form']}" for i, (s, c) in enumerate(zip(f["slots"], lv1["slots_zh"]), 1))
    user = f"Learner's meaning: {text}\nFrame: {f['frame']}\nBlanks:\n{blanks}"
    r, dt = call(model, FILL_SYSTEM.format(lang=lang), user, FILL_SCHEMA)
    import re  # drop echoed form descriptions ("form: noun phrase", "名词短语") from the collocations
    r["collocations"] = [[c for c in cs if "form" not in c.lower() and not re.search(r"[一-鿿]", c)]
                         for cs in r["collocations"]]
    return r, dt


def show(text, lv1, dt1, lv23=None, dt23=None):
    print(f"\n输入：{text}")
    f = lv1["frame"]
    if not f:
        print(f"  （库里没有合适的骨架 → 整句生成）  选择耗时 {dt1:.1f} s")
        return
    print(f"  第1级 骨架（{dt1:.1f} s）：{f['frame']}    [{f['relation']}]")
    for i, s in enumerate(f["slots"], 1):
        c = lv1["slots_zh"][i - 1] if i <= len(lv1["slots_zh"]) else "？"
        print(f"         ({i}) {s['role']}：{c}  —  {s['form']}")
    if lv23:
        print(f"  第2级 搭配（{dt23:.1f} s）：" + "；".join(f"({i}) {', '.join(c)}" for i, c in enumerate(lv23["collocations"], 1)))
        print(f"  第3级 全句：{lv23['full']}")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", default=llm.MODEL)
    ap.add_argument("texts", nargs="+")
    a = ap.parse_args()
    frames = load_frames()
    call(a.model, "Reply with JSON.", "test", {"type": "object"})  # warm up
    for t in a.texts:
        lv1, dt1 = level1(a.model, t, frames)
        lv23 = dt23 = None
        if lv1["frame"]:
            lv23, dt23 = level23(a.model, t, lv1)
        show(t, lv1, dt1, lv23, dt23)
