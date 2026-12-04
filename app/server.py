"""Minimal local web app for Inkling · 点拨 (sentence layer).

Run:  .venv\\Scripts\\python app\\server.py      then open http://127.0.0.1:8765
Needs: a language model: Ollama locally (qwen3.5:4b, default; nothing leaves
the machine) or an OpenAI-compatible API set in config.json (then sentences are sent to that provider). See app/llm.py.

Endpoints (all POST, JSON in / JSON out unless noted):
  /api/flags      {text}                 -> spelling + error-detection flags (max 2 non-spelling), char offsets
  /api/hint       {text, start, end}     -> replacement hints for one flagged word (masked LM)
  /api/twolines   {text}                 -> streamed JSON text from the model (literal_zh first)
  /api/skeleton   {text}                 -> level 1 (frame library, fallback: full generation)
  /api/fill       {text, skel}           -> level 2/3 (collocations per blank, full sentence)
  /api/questions  {topic}                -> starting point A: 2-3 short questions
  /api/compose    {topic, answers}       -> one Chinese sentence from the answers
  /api/exempt     {word}                 -> add word to the personal list (never flagged again)
  /api/log        {event, ...}           -> append to logs/usage.jsonl
"""
import json, re, sys, threading, time
from datetime import datetime
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(Path(__file__).resolve().parent))
STATIC = Path(__file__).resolve().parent / "static"
LOGS = ROOT / "logs"
LOGS.mkdir(exist_ok=True)
EXEMPT_FILE = LOGS / "exempt.json"
PORT = 8765
GED_THRESHOLD = 0.68   # "practical" threshold for non-spelling errors, tuned on a learner-essay calibration set
MAX_FLAGS = 2

import torch
from transformers import AutoTokenizer, AutoModelForTokenClassification

print("loading error-detection model ...", flush=True)
GED_ID = "gotutiyan/token-ged-electra-large-bin"
ged_tok = AutoTokenizer.from_pretrained(GED_ID)
DEV = "cuda" if torch.cuda.is_available() else "cpu"   # CPU works, just slower
ged = AutoModelForTokenClassification.from_pretrained(GED_ID, dtype=torch.float16 if DEV == "cuda" else torch.float32).to(DEV).eval()
GED_BAD = ged.config.label2id.get("INCORRECT", 1)
print("loading masked LM for hints ...", flush=True)
import hints as D                      # loads RoBERTa-large + MiniLM (module level)
import llm
import spell as SPL
import frames as FR
import skeleton as SK
import two_lines as TL
import review as RV
FRAMES = FR.load_frames()
MODEL = llm.MODEL
print("language model:", llm.describe(), flush=True)
GPU_LOCK = threading.Lock()            # the small models share the GPU; the language model is a separate process or a remote API

TOKEN_RE = re.compile(r"[A-Za-z0-9]+(?:['’][A-Za-z]+)*|[^\sA-Za-z0-9]")
CJK_RE = re.compile(r"[一-鿿]")


def exempt_words():
    return set(json.loads(EXEMPT_FILE.read_text(encoding="utf-8"))) if EXEMPT_FILE.exists() else set()


def tokens_of(text):
    return [(m.group(), m.start(), m.end()) for m in TOKEN_RE.finditer(text)]


@torch.inference_mode()
def ged_scores(words):
    enc = ged_tok(words, is_split_into_words=True, return_tensors="pt", truncation=True, max_length=512)
    p = torch.softmax(ged(**enc.to(DEV)).logits[0].float(), -1)[:, GED_BAD].tolist()
    out, seen = [0.0] * len(words), set()
    for j, w in enumerate(enc.word_ids()):
        if w is not None and w not in seen:
            seen.add(w)
            out[w] = p[j]
    return out


def flags(text):
    toks = tokens_of(text)
    if not toks:
        return []
    ex = exempt_words()
    spell = SPL.check(text, ex)
    if spell:
        with GPU_LOCK:   # order each word's suggestions by how well they fit this sentence
            for f in spell:
                f["suggestions"] = SPL.rank_in_context(text, f["start"], f["end"], f["suggestions"], D.tok, D.mlm, D.dev)[:3]
    with GPU_LOCK:
        sc = ged_scores([t[0] for t in toks])
    spelled = {(f["start"], f["end"]) for f in spell}
    cand = [(s, i) for i, s in enumerate(sc)
            if s >= GED_THRESHOLD and toks[i][0].lower() not in ex
            and not any(a <= toks[i][1] < b for a, b in spelled)]
    cand.sort(reverse=True)
    other = [dict(kind="ged", category=None, start=toks[i][1], end=toks[i][2], word=toks[i][0], score=round(s, 3))
             for s, i in cand[:MAX_FLAGS]]
    return sorted(spell + other, key=lambda f: f["start"])


def hint(text, start, end):
    toks = tokens_of(text)
    idx = next((i for i, t in enumerate(toks) if t[1] <= start < t[2]), None)
    if idx is None:
        return dict(candidates=[])
    words = [t[0] for t in toks]
    with GPU_LOCK:
        res = D.score_sentence(words)
    if idx not in res:
        return dict(candidates=[])
    lp_w, cands = res[idx]
    out, seen = [], set()
    rest = list(cands)
    for _ in range(3):  # up to 3 related candidates, best first
        b = D.related_best(words[idx], rest, 0.6)
        if not b or b[1] - lp_w <= 0:
            break
        if b[0].lower() not in seen:
            out.append(b[0]); seen.add(b[0].lower())
        rest = [c for c in rest if c[0] != b[0]]
    # a hint is only a hint: also say "maybe delete it" for function words that the model finds superfluous
    return dict(word=words[idx], candidates=out)


def skeleton(text):
    t0 = time.perf_counter()
    lv1, _ = FR.level1(MODEL, text, FRAMES)
    f = lv1["frame"]
    if f:
        slots = [dict(role=s["role"], form=s["form"], zh=(lv1["slots_zh"][i] if i < len(lv1["slots_zh"]) else ""))
                 for i, s in enumerate(f["slots"])]
        return dict(source="library", frame_id=f["id"], relation=f["relation"], frame=f["frame"], slots=slots,
                    seconds=round(time.perf_counter() - t0, 2))
    r, _ = SK.ask(MODEL, "English", text)   # no frame fits: full generation, level 2/3 come with it
    n = len(re.findall(r"___\(\d+\)___", r["skeleton"]))
    slots = [dict(role="", form="", zh=(r["blanks"][i] if i < len(r["blanks"]) else "")) for i in range(n)]
    return dict(source="generate", frame_id="none", relation=r["relation"], frame=r["skeleton"], slots=slots,
                full=r["full"], collocations=r["collocations"], seconds=round(time.perf_counter() - t0, 2))


def fill(text, skel):
    if skel.get("full"):
        return dict(full=skel["full"], collocations=skel["collocations"])
    f = next(x for x in FRAMES if x["id"] == skel["frame_id"])
    r, _ = FR.level23(MODEL, text, dict(frame=f, slots_zh=[s["zh"] for s in skel["slots"]]))
    return r


Q_SYSTEM = """A Chinese learner wants to write ONE sentence on a topic but does not yet know what to say, even in Chinese.
Do not write the content for them. Ask 2-3 very short questions in Chinese that help them find their own point
(e.g. what exactly happens, why, compared with what, under which condition). For each question give 2-3 short example
answers in Chinese as options (the learner may also answer freely). Return JSON: questions: [{q, options: [..]}]."""
Q_SCHEMA = {"type": "object", "properties": {"questions": {"type": "array", "items": {"type": "object", "properties": {
    "q": {"type": "string"}, "options": {"type": "array", "items": {"type": "string"}}}, "required": ["q", "options"]}}},
    "required": ["questions"]}
C_SYSTEM = """Combine the learner's own answers into ONE clear Chinese sentence that states their point.
Use only what the learner said; do not add ideas. Return JSON: {"zh": "..."}."""
C_SCHEMA = {"type": "object", "properties": {"zh": {"type": "string"}}, "required": ["zh"]}


FIX_SYSTEM = """You help a Chinese learner improve one English sentence WITHOUT rewriting it for them.
You get the sentence, how a native reader literally understands it, and what the learner meant (both in Chinese).
Work in this order and return JSON in this order:
1. minimal_en: the sentence with only the necessary changes (errors, unnatural or misleading words); keep everything else word for word.
   Do not change words that are fine or merely a matter of taste. If nothing needs changing, repeat the sentence unchanged.
2. issues: one entry per place you changed in minimal_en (at most 3):
   "span" = the original words from the sentence that you changed, copied exactly;
   "why_zh" = ONE short Chinese sentence (at most 25 Chinese characters) explaining that change: what is wrong and what kind of
   change is needed, e.g. "泛指一类人，要用复数", "这个词带“外人”的意思", "缺少主语".
   NEVER write any English word in why_zh: the learner must find the words.
   "category" = the problem type, exactly one name from this list (name: meaning):
{cats}
   No change, no entry."""
CATS = json.loads((Path(__file__).resolve().parent / "categories.json").read_text(encoding="utf-8"))["categories"]
CAT_NAMES = [c["name"] for c in CATS]
FIX_SYSTEM = FIX_SYSTEM.replace("{cats}", chr(10).join(f"     {c['name']}: {c['desc']}" for c in CATS))
FIX_SCHEMA = {"type": "object", "properties": {
    "minimal_en": {"type": "string"},
    "issues": {"type": "array", "items": {"type": "object", "properties": {"span": {"type": "string"}, "why_zh": {"type": "string"},
                                                                      "category": {"type": "string", "enum": CAT_NAMES}},
                                          "required": ["span", "why_zh", "category"]}}}, "required": ["minimal_en", "issues"]}


def fix(text, literal, intent):
    user = f"Sentence: {text}\nNative reader understands: {literal}\nLearner meant: {intent}"
    r, dt = FR.call(MODEL, FIX_SYSTEM, user, FIX_SCHEMA)
    for it in r["issues"]:  # locate each span in the sentence; drop ones the model did not copy exactly
        i = text.lower().find(it["span"].lower().strip(" .,"))
        it["start"], it["end"] = (i, i + len(it["span"].strip(" .,"))) if i >= 0 else (None, None)
    r["issues"] = [it for it in r["issues"] if it["start"] is not None]
    own = {w.lower() for w in re.findall(r"[A-Za-z]+", text)}
    for it in r["issues"]:  # an English word the learner did not write would give the answer away: hide it
        it["why_zh"] = re.sub(r"[A-Za-z][A-Za-z' -]*[A-Za-z]|[A-Za-z]",
                              lambda m: m.group() if all(w.lower() in own for w in re.findall(r"[A-Za-z]+", m.group())) else "……",
                              it["why_zh"])
    r["seconds"] = round(dt, 2)
    return r


VARIANT_SYSTEM = """A Chinese learner of English studies chemical engineering. Earlier they wrote an English sentence with a mistake and fixed it.
You get the meaning, their wrong version, their fixed version and the problem type.
First state in "point" (in Chinese, one short phrase) exactly which correct form the fix used (e.g. 泛指一类人用复数且不加 the; help sb do sth).
Then write "en": ONE new natural English sentence that USES that same correct form (the exact place where the mistake could happen
again), with different content from chemical engineering (processes, reactors, separation, heat transfer, catalysts, operators,
engineers, safety ...), about as long as the fixed version.
Finally "zh": a natural Chinese translation of "en" (the learner sees only this and must write the English).
Return JSON: {"point": "...", "en": "...", "zh": "..."}."""
VARIANT_SCHEMA = {"type": "object", "properties": {"point": {"type": "string"}, "en": {"type": "string"}, "zh": {"type": "string"}},
                  "required": ["point", "en", "zh"]}


def review_prompt(it):
    """First active review: the original meaning. Later: a new sentence with the same structure (第 24 条)."""
    if not any(h["how"] == "review" for h in it["history"]):
        return dict(id=it["id"], zh=it["zh"], variant=False, categories=it["categories"])
    user = chr(10).join([f"Meaning: {it['zh']}", f"Wrong version: {it['original_en'] or '(none)'}",
                         f"Fixed version: {it['final_en']}", f"Problem types: {', '.join(it['categories']) or 'unknown'}"]
                        + [f"Already used, write something different: {h['variant_zh']}" for h in it["history"] if h.get("variant_zh")])
    r, _ = FR.call(MODEL, VARIANT_SYSTEM, user, VARIANT_SCHEMA)
    return dict(id=it["id"], zh=r["zh"], variant=True, point=r["point"], categories=it["categories"])


def review_check(text, zh):
    fl = [f for f in flags(text) if f["kind"] == "spell"]
    fx = fix(text, "", zh)
    return dict(ok=not fl and not fx["issues"], spell=fl, issues=fx["issues"], minimal_en=fx["minimal_en"])


DOCS = LOGS / "docs"          # one JSON file per article; deleted ones go to docs/trash (recoverable)
DOCS.mkdir(exist_ok=True)


def doc_path(doc_id):
    if not re.fullmatch(r"[0-9a-f]{8,32}", doc_id or ""):
        raise ValueError("bad id")
    return DOCS / f"{doc_id}.json"


def docs_list():
    out = []
    for f in DOCS.glob("*.json"):
        d = json.loads(f.read_text(encoding="utf-8"))
        first = next((x for x in d["sentences"] if x != "¶"), "")
        out.append(dict(id=d["id"], title=d.get("title", ""), preview=first[:60], updated=d["updated"],
                        n=sum(1 for x in d["sentences"] if x != "¶")))
    return sorted(out, key=lambda x: x["updated"], reverse=True)


def doc_save(d):
    import uuid
    d = dict(d)
    d["id"] = d.get("id") or uuid.uuid4().hex[:12]
    f = doc_path(d["id"])
    old = json.loads(f.read_text(encoding="utf-8")) if f.exists() else {}
    d["created"] = old.get("created") or datetime.now().isoformat(timespec="seconds")
    d["updated"] = datetime.now().isoformat(timespec="seconds")
    f.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")
    return d


def health():
    return dict(llm=llm.health(), **llm.describe())


def log(ev):
    ev = dict(time=datetime.now().isoformat(timespec="seconds"), **ev)
    with open(LOGS / "usage.jsonl", "a", encoding="utf-8") as f:
        f.write(json.dumps(ev, ensure_ascii=False) + "\n")


class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _json(self, obj, code=200):
        b = json.dumps(obj, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)

    def do_GET(self):
        p = self.path.split("?")[0]
        p = "/index.html" if p == "/" else p
        f = (STATIC / p.lstrip("/")).resolve()
        if STATIC not in f.parents or not f.is_file():
            self.send_error(404)
            return
        b = f.read_bytes()
        ctype = {".html": "text/html", ".js": "text/javascript", ".css": "text/css"}.get(f.suffix, "application/octet-stream")
        self.send_response(200)
        self.send_header("Content-Type", ctype + "; charset=utf-8")
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)

    def do_POST(self):
        n = int(self.headers.get("Content-Length", 0))
        q = json.loads(self.rfile.read(n) or b"{}")
        try:
            p = self.path
            if p == "/api/flags":
                t0 = time.perf_counter()
                self._json(dict(flags=flags(q["text"]), ms=round((time.perf_counter() - t0) * 1000)))
            elif p == "/api/hint":
                self._json(hint(q["text"], q["start"], q["end"]))
            elif p == "/api/twolines":
                self.send_response(200)
                self.send_header("Content-Type", "text/plain; charset=utf-8")
                self.send_header("Cache-Control", "no-cache")
                self.send_header("Connection", "close")
                self.end_headers()
                for piece in llm.stream(TL.system_prompt(strict=True), q["text"], TL.SCHEMA):
                    self.wfile.write(piece.encode())
                    self.wfile.flush()
                self.close_connection = True
            elif p == "/api/fix":
                self._json(fix(q["text"], q.get("literal", ""), q.get("intent", "")))
            elif p == "/api/review/add":
                first = "again" if q.get("help", 0) >= 2 else "hard"
                it = RV.add(q.get("zh", ""), q.get("final_en", ""), q.get("original_en", ""), q.get("categories", []),
                            q.get("source", ""), first)
                if it:
                    log(dict(event="review_add", id=it["id"], zh=it["zh"], final_en=it["final_en"], keys=it["keys"], first=first))
                self._json(dict(added=bool(it), item=it))
            elif p == "/api/review/due":
                items = RV.due()
                self._json(dict(items=[review_prompt(it) for it in items], stats=RV.stats()))
            elif p == "/api/review/check":
                self._json(review_check(q["text"], q["zh"]))
            elif p == "/api/review/rate":
                r = RV.rate(q["id"], q["rating"], text=q.get("text", ""), variant_zh=q.get("variant_zh"), help_level=q.get("help", 0))
                log(dict(event="review_answer", **q, result=r))
                self._json(r)
            elif p == "/api/review/old":
                it = next((x for x in RV.load()["items"] if x["id"] == q["id"]), None)
                self._json(dict(final_en=it["final_en"] if it else ""))
            elif p == "/api/review/observe":
                res = RV.observe(q["text"], bool(flags(q["text"])))
                for r in res:
                    log(dict(event="review_observed", text=q["text"], result=r))
                self._json(dict(observed=res))
            elif p == "/api/health":
                self._json(health())
            elif p == "/api/docs/list":
                self._json(dict(docs=docs_list()))
            elif p == "/api/docs/get":
                self._json(json.loads(doc_path(q["id"]).read_text(encoding="utf-8")))
            elif p == "/api/docs/save":
                self._json(doc_save(q))
            elif p == "/api/docs/delete":
                f = doc_path(q["id"]); (DOCS / "trash").mkdir(exist_ok=True)
                f.replace(DOCS / "trash" / f.name)
                log(dict(event="doc_delete", id=q["id"]))
                self._json(dict(ok=True))
            elif p == "/api/export":
                name = re.sub(r'[\/:*?"<>|\s]+', "-", q.get("title") or "").strip("-")[:60] or "untitled"
                out_dir = ROOT / "exports"; out_dir.mkdir(exist_ok=True)
                f = out_dir / f"{datetime.now():%Y-%m-%d}-{name}.md"
                f.write_text(q["markdown"], encoding="utf-8")
                log(dict(event="export", file=f.name, chars=len(q["markdown"])))
                self._json(dict(path=str(f)))
            elif p == "/api/skeleton":
                self._json(skeleton(q["text"]))
            elif p == "/api/fill":
                self._json(fill(q["text"], q["skel"]))
            elif p == "/api/questions":
                r, _ = FR.call(MODEL, Q_SYSTEM, q["topic"] or "（没有题目）", Q_SCHEMA)
                self._json(r)
            elif p == "/api/compose":
                qa = "\n".join(f"问：{a['q']}\n答：{a['a']}" for a in q["answers"] if a.get("a"))
                r, _ = FR.call(MODEL, C_SYSTEM, f"题目：{q.get('topic', '')}\n{qa}", C_SCHEMA)
                self._json(r)
            elif p == "/api/exempt":
                ex = exempt_words() | {q["word"].lower()}
                EXEMPT_FILE.write_text(json.dumps(sorted(ex), ensure_ascii=False), encoding="utf-8")
                self._json(dict(ok=True))
            elif p == "/api/log":
                log(q)
                self._json(dict(ok=True))
            else:
                self.send_error(404)
        except Exception as e:  # report to the page instead of dropping the connection
            import traceback; traceback.print_exc()
            try:
                self._json(dict(error=repr(e)), 500)
            except Exception:
                pass


if __name__ == "__main__":
    flags("This is a warm up sentence.")
    hint("This is a warm up sentence.", 0, 4)
    print(f"ready: http://localhost:{PORT}", flush=True)
    ThreadingHTTPServer(("127.0.0.1", PORT), H).serve_forever()
