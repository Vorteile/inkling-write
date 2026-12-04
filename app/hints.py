"""Replacement hints for a lit word.

A masked language model (RoBERTa-large) scores every word of the sentence in context and lists
the words it would rather see there. Only *related* candidates are offered: another form of the
same word, a word close in meaning (multilingual MiniLM embeddings, cosine >= tau), or another
function word for a function word. Loaded once at import.
"""
import re, difflib, torch
from transformers import AutoTokenizer, AutoModelForMaskedLM, AutoModel

model_id = "FacebookAI/roberta-large"
TOPK = 50
dev = "cuda" if torch.cuda.is_available() else "cpu"   # CPU works, just slower
DTYPE = torch.float16 if dev == "cuda" else torch.float32
tok = AutoTokenizer.from_pretrained(model_id)
mlm = AutoModelForMaskedLM.from_pretrained(model_id, dtype=DTYPE).to(dev).eval()
MASK = tok.mask_token_id

FUNC = set("""a an the this that these those my your his her its our their some any no every each
in on at by for with about against between into through during before after above below to from up down
of off over under again further than as like since until upon within without toward towards onto among
across along around behind beyond despite except inside near outside per via
i me you he him she it we us they them myself yourself himself herself itself ourselves themselves
who whom whose which what where when why how
is are was were be been being am have has had having do does did will would shall should can could may might must
and but or nor so yet because although though while if unless whether
not very too also only just much many more most less least few little such own other another
there here then now""".split())

# word embeddings for the "meaning" test
EMB_ID = "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2"
etok = AutoTokenizer.from_pretrained(EMB_ID)
emod = AutoModel.from_pretrained(EMB_ID).to(dev).eval()
_emb = {}

NO_SPACE_BEFORE = {",", ".", "!", "?", ";", ":", ")", "]", "}", "%", "n't", "'s", "'re", "'ve", "'ll", "'d", "'m", "'S", "N'T"}
NO_SPACE_AFTER = {"(", "[", "{", "$"}


def detok(tokens):
    """Join tokens into natural text; return text and per-token (start, end) char spans."""
    text, spans = "", []
    prev = None
    for t in tokens:
        if prev is not None and t not in NO_SPACE_BEFORE and prev not in NO_SPACE_AFTER and not re.fullmatch(r"'\w{1,2}|n't", t, re.I):
            text += " "
        spans.append((len(text), len(text) + len(t)))
        text += t
        prev = t
    return text, spans


def char_to_token(spans, pos):
    """Index of the token containing char position pos (or the next token after a space)."""
    for i, (a, b) in enumerate(spans):
        if pos < b:
            return i
    return len(spans) - 1


@torch.inference_mode()
def emb(words):
    need = [w for w in set(words) if w not in _emb]
    for i in range(0, len(need), 512):
        chunk = need[i:i + 512]
        e = etok(chunk, padding=True, return_tensors="pt").to(dev)
        h = emod(**e).last_hidden_state
        m = e.attention_mask.unsqueeze(-1).float()
        v = torch.nn.functional.normalize((h * m).sum(1) / m.sum(1), dim=-1)
        for w, x in zip(chunk, v):
            _emb[w] = x
    return [_emb[w] for w in words]


def morph_related(w, c):
    n = 0
    for x, y in zip(w, c):
        if x != y:
            break
        n += 1
    return n >= 4 or (min(len(w), len(c)) >= 3 and difflib.SequenceMatcher(None, w, c).ratio() >= 0.75)


@torch.inference_mode()
def score_sentence(tokens):
    """{word index: (log-prob of the written word, [(candidate, log-prob), ...])}."""
    text, spans = detok(tokens)
    enc = tok(text, return_offsets_mapping=True, return_tensors="pt")
    ids = enc.input_ids[0]
    offs = enc.offset_mapping[0].tolist()
    # subword positions of each word
    groups = [[] for _ in tokens]
    for j, (a, b) in enumerate(offs):
        if b <= a:
            continue  # special tokens
        piece = text[a:b]
        a += len(piece) - len(piece.lstrip())
        groups[char_to_token(spans, a)].append(j)
    words = [i for i, g in enumerate(groups) if g]
    # batch: one-mask variant per word (candidates); all-subwords-masked variant for multi-subword words
    single = ids.repeat(len(words), 1)
    for r, i in enumerate(words):
        single[r, groups[i][0]] = MASK
        for j in groups[i][1:]:
            single[r, j] = -1  # placeholder: drop later subwords so the slot is one token
    rows = [single[r][single[r] != -1] for r in range(len(words))]
    multi_idx = [i for i in words if len(groups[i]) > 1]
    multi = ids.repeat(max(1, len(multi_idx)), 1)
    for r, i in enumerate(multi_idx):
        multi[r, groups[i]] = MASK
    batch = torch.nn.utils.rnn.pad_sequence(rows + ([multi[r] for r in range(len(multi_idx))]),
                                            batch_first=True, padding_value=tok.pad_token_id).to(dev)
    att = (batch != tok.pad_token_id).long()
    logp = torch.log_softmax(mlm(input_ids=batch, attention_mask=att).logits.float(), -1)

    res = {}
    for r, i in enumerate(words):
        g = groups[i]
        lp = logp[r, g[0]]
        if len(g) == 1:
            lp_w = lp[ids[g[0]]].item()
        else:
            mr = len(words) + multi_idx.index(i)
            lp_w = sum(logp[mr, j, ids[j]].item() for j in g)
        top = torch.topk(lp, TOPK)
        cands = []
        for v, t in zip(top.values.tolist(), top.indices.tolist()):
            c = tok.decode([t]).strip()
            if c and c.lower() != tokens[i].lower() and (c.isalpha() or c.lower() in FUNC):
                cands.append((c, v))
        res[i] = (lp_w, cands)
    return res


def related_best(w, cands, tau):
    """The most probable candidate related to w, or None."""
    wl = w.lower()
    if not cands:
        return None
    sims = None
    for c, v in cands:  # cands sorted by probability, so the first related one is the best
        cl = c.lower()
        if wl in FUNC and cl in FUNC:
            return c, v
        if wl.isalpha() and morph_related(wl, cl):
            return c, v
        if tau is not None and wl.isalpha():
            if sims is None:
                ev = emb([wl] + [x.lower() for x, _ in cands])
                sims = {x.lower(): float(ev[0] @ e) for (x, _), e in zip(cands, ev[1:])}
            if sims[cl] >= tau:
                return c, v
    return None
