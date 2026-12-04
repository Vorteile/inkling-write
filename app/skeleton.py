"""Starting point B : you know it in Chinese, not in the target language.
Input: Chinese, or target language mixed with [Chinese in brackets].
Output, revealed level by level (here all printed for testing):
  level 1  skeleton: target-language sentence frame; YOUR content goes into numbered blanks,
           each blank has a Chinese hint saying what goes there (not the word itself)
  level 2  key collocations / words for each blank
  level 3  full reference sentence
Usage: skeleton.py [--lang English|German] [--model M] "中文句子" ...
"""
import argparse, json, time

import llm

SYSTEM = """You help a Chinese learner write a sentence in {lang} by themselves.
The learner gives the meaning in Chinese, or a {lang} sentence with [Chinese in square brackets] for the parts they cannot express.

Work in this order and return JSON with the fields in this order:
- relation: the logical structure of the meaning in Chinese, e.g. 因果, 让步, 对比, 条件, 目的, 定义, 并列, 递进, 否定+转折.
- full: first write one complete, natural {lang} sentence a native speaker would write (level 3, hidden until requested).
  Keep whatever the learner already wrote in {lang} unless it is wrong.
- skeleton: copy "full" and replace every CONTENT part (the learner's own ideas: subjects, objects, the specific facts) with a numbered
  blank like ___(1)___. Keep the structural words exactly as in "full" (connectors, structure-carrying verbs, prepositions, word order).
  Use ONE blank per meaning unit of the learner's input (usually one per clause or idea, normally 2-3 blanks in total).
  Never blank a connector or structural word (because, although, thereby, not ... but, only when, due to ...).
- blanks: for each blank, a short Chinese hint: which part of the meaning goes there, and its grammatical form, which must match exactly
  what was removed from "full" (e.g. 完整从句（主语+谓语）, 名词短语, 动词原形短语, 动名词短语). Do not give the {lang} words.
- collocations: for each blank, 1-3 key {lang} words or collocations taken from or close to "full" (level 2 help)."""

SCHEMA = {
    "type": "object",
    "properties": {
        "relation": {"type": "string"},
        "full": {"type": "string"},
        "skeleton": {"type": "string"},
        "blanks": {"type": "array", "items": {"type": "string"}},
        "collocations": {"type": "array", "items": {"type": "array", "items": {"type": "string"}}},
    },
    "required": ["relation", "full", "skeleton", "blanks", "collocations"],
}


def ask(model, lang, text):
    return llm.chat(SYSTEM.format(lang=lang), text, SCHEMA, model=model)


EXAMPLES = [
    "结果不好不是因为方法错了，而是因为温度没有控制好。",
    "催化剂的作用是降低反应的活化能，从而加快反应速率。",
    "虽然提高压力可以增加产率，但是设备成本也会随之上升。",
    "只有当进料浓度足够高时，这个反应器才能稳定运行。",
    "The yield was low because [温度没有控制好，而且停留时间太短].",
]

if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--lang", default="English")
    ap.add_argument("--model", default="qwen3.5:9b")
    ap.add_argument("texts", nargs="*")
    a = ap.parse_args()
    ask(a.model, a.lang, "测试。")  # warm up
    for t in a.texts or EXAMPLES:
        r, dt = ask(a.model, a.lang, t)
        print(f"\n输入：{t}   （{dt:.1f} s）")
        print(f"  逻辑关系：{r['relation']}")
        print(f"  第1级 骨架：{r['skeleton']}")
        for i, b in enumerate(r["blanks"], 1):
            print(f"         ({i}) {b}")
        print("  第2级 搭配：" + "；".join(f"({i}) {', '.join(c)}" for i, c in enumerate(r["collocations"], 1)))
        print(f"  第3级 全句：{r['full']}")
