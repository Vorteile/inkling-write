"""Two-line check: what a native reader literally understands, and what the writer probably meant.

The model returns, in one JSON answer: literal_zh, other_readings_zh, intent_zh, intent_en, category
(没问题 / 不地道 / 会误解 / 看不懂). The app streams it so the literal line shows up first.
"""
import llm

SYSTEM = """You help a Chinese learner check whether their English sentence says what they mean.
Read the sentence as a native English speaker who does NOT know what the writer meant.

Return JSON with these fields, in this order:
1. literal_zh: In Chinese, what the sentence literally says to such a reader. Do NOT charitably repair errors:
   if a word or phrase is wrong, odd or unclear, render it as it actually reads, or say plainly that this part is unclear.
2. other_readings_zh: other plausible readings in Chinese if the sentence is ambiguous, otherwise an empty list.
3. intent_zh: In Chinese, what the writer most likely meant.
4. intent_en: the same intended meaning as one natural English sentence.
5. category, exactly one of:
   "没问题" - a native reader understands it as intended and it sounds natural;
   "不地道" - understood as intended, but ungrammatical or unnatural;
   "会误解" - a native reader would probably understand something different from the intended meaning;
   "看不懂" - a native reader cannot work out the intended meaning.
Do not give any other correction or explanation."""

STRICT_LITERAL = """1. literal_zh: Translate the sentence into Chinese WORD BY WORD, keeping its original word order and every error:
   wrong words, wrong tenses, missing or extra words, broken structure. If a word makes no sense, keep the English word in quotes.
   This line is supposed to sound broken when the sentence is broken. Never fix anything in this line."""

SCHEMA = {
    "type": "object",
    "properties": {
        "literal_zh": {"type": "string"},
        "other_readings_zh": {"type": "array", "items": {"type": "string"}},
        "intent_zh": {"type": "string"},
        "intent_en": {"type": "string"},
        "category": {"type": "string", "enum": ["没问题", "不地道", "会误解", "看不懂"]},
    },
    "required": ["literal_zh", "other_readings_zh", "intent_zh", "intent_en", "category"],
}


def system_prompt(strict):
    if not strict:
        return SYSTEM
    a = SYSTEM.index("1. literal_zh")
    b = SYSTEM.index("2. other_readings_zh")
    return SYSTEM[:a] + STRICT_LITERAL + "\n" + SYSTEM[b:]


def ask(model, text, think=None, strict=False):
    return llm.chat(system_prompt(strict), text, SCHEMA, model=model, think=think)
