"""Review items and FSRS scheduling .

One item = one thing the learner got stuck on (a pattern or an expression), not one sentence.
Stored in logs/review.json:
  {id, created, source, zh, final_en, original_en, categories, keys, status, card (FSRS dict), history: [...]}
Ratings are given automatically from what happened (第 25 条):
  wrong / looked at the reference           -> Again
  fixed only after "where to fix"           -> Hard
  right without help                        -> Good
  right without help on a NEW sentence      -> Easy
"""
import json, re, threading, uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

from fsrs import Scheduler, Card, Rating

ROOT = Path(__file__).resolve().parent.parent
STORE = ROOT / "logs" / "review.json"
DAILY_MAX = 3
GRADUATE_DAYS = 60          # stability above this: no more active review
SCHED = Scheduler(desired_retention=0.85, learning_steps=(), relearning_steps=(), enable_fuzzing=True)
RATING = {"again": Rating.Again, "hard": Rating.Hard, "good": Rating.Good, "easy": Rating.Easy}
_lock = threading.Lock()


def now():
    return datetime.now(timezone.utc)


def load():
    return json.loads(STORE.read_text(encoding="utf-8")) if STORE.exists() else {"items": []}


def save(db):
    STORE.write_text(json.dumps(db, ensure_ascii=False, indent=1), encoding="utf-8")


def new_words(final_en, original_en):
    """Runs of words the learner added when fixing the sentence: candidates for 'did it come back in later writing'."""
    orig = {w.lower() for w in re.findall(r"[A-Za-z'-]+", original_en)}
    runs, cur = [], []
    for w in re.findall(r"[A-Za-z'-]+", final_en):
        if w.lower() not in orig:
            cur.append(w)
        elif cur:
            runs.append(cur); cur = []
    if cur:
        runs.append(cur)
    # only specific expressions: at least one word of 4+ letters (a lone "the" or "a" is a pattern, not an expression)
    return [" ".join(r) for r in runs if any(len(w) >= 4 for w in r)][:3]


def add(zh, final_en, original_en, categories, source, first_rating):
    """Create an item; the writing event itself counts as its first review (so the first active review is a day or more later)."""
    if not zh or not final_en:
        return None
    with _lock:
        db = load()
        if any(it["final_en"] == final_en for it in db["items"]):
            return None
        card = Card()
        card, _ = SCHED.review_card(card, RATING[first_rating], review_datetime=now())
        it = dict(id=uuid.uuid4().hex[:8], created=now().isoformat(timespec="seconds"), source=source, zh=zh,
                  final_en=final_en, original_en=original_en, categories=categories,
                  keys=new_words(final_en, original_en), status="active", card=card.to_dict(),
                  history=[dict(time=now().isoformat(timespec="seconds"), how="writing", rating=first_rating)])
        db["items"].append(it)
        save(db)
        return it


def _card(it):
    return Card.from_dict(it["card"])


def due(limit=DAILY_MAX):
    """Due active items, the ones most likely forgotten first (第 25 条: 每日上限)."""
    db = load()
    t = now()
    today_done = sum(1 for it in db["items"] for h in it["history"]
                     if h["how"] == "review" and h["time"][:10] == t.isoformat()[:10])
    out = []
    for it in db["items"]:
        c = _card(it)
        if it["status"] == "active" and c.due <= t:
            out.append((SCHED.get_card_retrievability(c, t), it))
    out.sort(key=lambda x: x[0])
    return [it for _, it in out][:max(0, limit - today_done)]


def rate(item_id, rating, how="review", text="", variant_zh=None, help_level=0):
    with _lock:
        db = load()
        it = next(x for x in db["items"] if x["id"] == item_id)
        c, _ = SCHED.review_card(_card(it), RATING[rating], review_datetime=now())
        it["card"] = c.to_dict()
        it["history"].append(dict(time=now().isoformat(timespec="seconds"), how=how, rating=rating, text=text,
                                  variant_zh=variant_zh, help=help_level))
        if c.stability and c.stability > GRADUATE_DAYS:
            it["status"] = "graduated"
        save(db)
        return dict(id=item_id, due=c.due.isoformat(timespec="minutes"), stability=round(c.stability or 0, 1),
                    difficulty=round(c.difficulty or 0, 2), status=it["status"])


def observe(text, has_problems):
    """Normal writing counts as a review: a specific expression from an item used again, with no problem found -> Good.
    At most once per item per day, and only when the item is due within a week (an early 'review' says little)."""
    if has_problems:
        return []
    hits = []
    low = text.lower()
    db = load()
    t = now()
    for it in db["items"]:
        if not it.get("keys") or any(h["time"][:10] == t.isoformat()[:10] for h in it["history"]):
            continue
        if any(k.lower() in low for k in it["keys"]) and _card(it).due <= t + timedelta(days=7):
            hits.append(it["id"])
    return [rate(i, "good", how="writing", text=text) for i in hits]


def stats():
    db = load()
    act = [it for it in db["items"] if it["status"] == "active"]
    return dict(items=len(db["items"]), active=len(act), graduated=len(db["items"]) - len(act),
                due_now=len([1 for it in act if _card(it).due <= now()]))
