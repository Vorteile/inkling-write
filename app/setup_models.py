"""Download the local models once (called by 安装.bat): error detection, masked LM for hints and spelling
suggestions, word embeddings. The language model itself is Ollama's or an external API's: see app/llm.py."""
import sys

from transformers import AutoTokenizer, AutoModel, AutoModelForMaskedLM, AutoModelForTokenClassification

MODELS = [
    ("gotutiyan/token-ged-electra-large-bin", AutoModelForTokenClassification, "错误检测（亮灯）"),
    ("FacebookAI/roberta-large", AutoModelForMaskedLM, "换词提示"),
    ("sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2", AutoModel, "近义判断"),
]

ok = True
for mid, cls, what in MODELS:
    print(f"下载 {what}：{mid} ...", flush=True)
    try:
        AutoTokenizer.from_pretrained(mid)
        cls.from_pretrained(mid)
    except Exception as e:
        ok = False
        print(f"  失败：{e}", flush=True)

print("模型都准备好了。" if ok else "有模型没下好，见上面的提示；可以重跑 安装.bat。", flush=True)
sys.exit(0 if ok else 1)
