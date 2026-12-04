"""Spelling check without Java (replaces LanguageTool's spelling rule).

A word is misspelled when it is not in the pyspellchecker dictionary AND rare in wordfreq (zipf < ZIPF_MAX).
The second condition lets British spellings (colour, realise) and common new words through; the dictionary
alone flags them.
Extra rules:
  - capitalised words inside the sentence are names: flagged only when wordfreq has never seen them (Singapoore)
  - days, months, languages and nationalities written in lower case: flagged as capitalisation (english -> English)
  - acronyms (all caps, up to 5 letters) and single letters are skipped; "i" alone -> "I"
  - words of 4 letters or fewer must be in the dictionary (fragments like thi, ther are frequent on the web)
  - COMMON_ERRORS: frequent web forms that are wrong in writing (alot, dont, childrens), with fixed suggestions
Suggestions: dictionary words within 1 edit (else 2; always adding 2-edit words costs 0.2-0.9 s per word, so
prosses -> process is missed when a 1-edit word exists), plus splitting run-together words (alot -> a lot);
ranked in context by the masked LM when one is given (rank_in_context), otherwise by word frequency.
"""
import re

import torch
from spellchecker import SpellChecker
from wordfreq import zipf_frequency

SP = SpellChecker(language="en")
ZIPF_MAX = 3.0
MAX_CANDS = 12
WORD_RE = re.compile(r"[A-Za-z]+(?:['’][A-Za-z]+)*")
CLITIC = re.compile(r"^(.*?)['’](s|re|ll|ve|d|m|t)$", re.I)

PROPER = {w.lower(): w for w in """
Monday Tuesday Wednesday Thursday Friday Saturday Sunday
January February April June July August September October November December
English British American Chinese German French Spanish Italian Russian Japanese Korean Indian Arabic
Portuguese Dutch Swedish Norwegian Danish Finnish Czech Greek Turkish Ukrainian Serbian Hungarian
Romanian Austrian Swiss Belgian Irish Scottish Welsh Canadian Mexican Brazilian Australian African
European Asian Christian Muslim Islamic Jewish Buddhist Latin Persian Vietnamese Thai Indonesian
Europe Asia Africa America China Germany France Spain Italy Russia Japan Korea India Britain England
Facebook Instagram YouTube Twitter Google
""".split()}
# May, March, Polish (polish), Internet (internet) are left out: the lower-case forms are words too


SHORT = set("a i an as at be by do go he if in is it me my no of on or so to up us we".split())


# frequent on the web, so the frequency rule would let them through, but wrong in written English
COMMON_ERRORS = {"alot": ["a lot"], "infact": ["in fact"], "inspite": ["in spite"], "aswell": ["as well"],
                 "eachother": ["each other"], "noone": ["no one"], "untill": ["until"], "everytime": ["every time"],
                 "childrens": ["children's", "children"], "mens": ["men's", "men"], "womens": ["women's", "women"],
                 "peoples": ["people's", "people"], "todays": ["today's"], "thats": ["that's"], "whats": ["what's"],
                 "dont": ["don't"], "doesnt": ["doesn't"], "didnt": ["didn't"], "cant": ["can't"], "wont": ["won't"],
                 "isnt": ["isn't"], "arent": ["aren't"], "wasnt": ["wasn't"], "couldnt": ["couldn't"],
                 "shouldnt": ["shouldn't"], "wouldnt": ["wouldn't"], "im": ["I'm"], "ive": ["I've"],
                 "youre": ["you're"], "theyre": ["they're"]}


# units and abbreviations that are fine in (technical) writing although short and not in the dictionary
ALLOWED = set("""km kg mg mm cm nm ml mol mmol kmol kpa mpa gpa kj mj kw kwh mw hz khz mhz ppm ppb rpm atm
bar mbar psi degc wt vol etc vs eg ie al approx tv pc pcs ph pka pkb""".split())


def _known(lw):
    if lw in COMMON_ERRORS:
        return False
    if lw in ALLOWED:
        return True
    if lw in SP:
        return True
    return len(lw) > 4 and zipf_frequency(lw, "en") >= ZIPF_MAX   # short fragments (thi, ther, bu) need the dictionary


def problem(word, first):
    """None if fine; 'spell' or 'case' otherwise."""
    lw = word.lower().replace("’", "'")
    if len(word) == 1:
        return "case" if word == "i" else None
    if word.isupper() and len(word) <= 5:
        return None
    if word == lw and lw in PROPER and not first:
        return "case"
    if _known(lw):
        return None
    m = CLITIC.match(lw)
    if m and m.group(1) and _known(m.group(1)):        # children's, Tom's
        return None
    if word[0].isupper() and not first:                 # a name: only flag what nobody has ever written
        return "spell" if zipf_frequency(lw, "en") == 0 and lw not in SP else None
    return "spell"


def candidates(word):
    lw = word.lower()
    if lw in PROPER and word == lw:
        return [PROPER[lw]]
    if word == "i":
        return ["I"]
    if lw in COMMON_ERRORS:
        out = COMMON_ERRORS[lw]
        return [w[0].upper() + w[1:] for w in out] if word[0].isupper() else out
    c = set(SP.candidates(lw) or ()) - {lw}
    for i in range(1, len(lw)):                         # alot -> a lot, infact -> in fact
        a, b = lw[:i], lw[i:]
        if all((len(x) > 2 or x in SHORT) and x in SP for x in (a, b)) and min(zipf_frequency(x, "en") for x in (a, b)) >= 4:
            c.add(a + " " + b)
    out = sorted(c, key=lambda w: -zipf_frequency(w, "en"))[:MAX_CANDS]
    if word[0].isupper():
        out = [w[0].upper() + w[1:] for w in out]
    return out


def check(text, exempt=()):
    out = []
    for i, m in enumerate(WORD_RE.finditer(text)):
        w = m.group()
        if w.lower() in exempt:
            continue
        if len(w) == 1 and text[m.end():m.end() + 1] == ".":   # i.e., e.g.
            continue
        first = not text[:m.start()].strip() or text[:m.start()].rstrip()[-1] in ".!?"
        kind = problem(w, first)
        if kind:
            out.append(dict(kind="spell", category="拼写" if kind == "spell" else "标点大小写",
                            start=m.start(), end=m.end(), word=w, suggestions=candidates(w)))
    return out


@torch.inference_mode()
def rank_in_context(text, start, end, cands, tok, mlm, dev):
    """Order candidates by how well they fit the sentence: the masked LM's log-probability of the candidate's
    subwords, all masked at once (same scoring as hints.score_sentence's log p(w)), plus a small frequency prior
    and a penalty for splitting one word into two."""
    if len(cands) < 2:
        return cands
    rows, spans = [], []
    for c in cands:
        t = text[:start] + c + text[end:]
        enc = tok(t, return_offsets_mapping=True)
        pos = [j for j, (a, b) in enumerate(enc.offset_mapping) if b > a and a < start + len(c) and b > start]
        ids = list(enc.input_ids)
        gold = [ids[j] for j in pos]
        for j in pos:
            ids[j] = tok.mask_token_id
        rows.append(torch.tensor(ids)); spans.append((pos, gold))
    batch = torch.nn.utils.rnn.pad_sequence(rows, batch_first=True, padding_value=tok.pad_token_id).to(dev)
    logp = torch.log_softmax(mlm(input_ids=batch, attention_mask=(batch != tok.pad_token_id).long()).logits.float(), -1)
    score = []
    for r, (c, (pos, gold)) in enumerate(zip(cands, spans)):
        lp = sum(logp[r, j, g].item() for j, g in zip(pos, gold))
        split = 4.0 if " " in c else 0.0               # sportmen: "sportsmen", not "sport men"
        score.append(lp + 0.5 * zipf_frequency(c, "en") - split)
    return [c for _, c in sorted(zip(score, cands), key=lambda x: -x[0])]
