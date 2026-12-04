"""One place for every call to the language model (two lines, skeleton, fix help, review variants, questions).

Backend is chosen in config.json at the project root (copy config.example.json), or by environment variables:
  backend  "ollama" (default, local, nothing leaves the machine) or "openai" (any OpenAI-compatible API)
  base_url Ollama: http://127.0.0.1:11434   API: e.g. https://api.deepseek.com/v1
  model    Ollama: qwen3.5:4b                API: the provider's model name
  api_key  API only. Better: leave it out and set the environment variable L2_LLM_API_KEY.
  json_mode API only. "schema" (structured output, default) or "object" (JSON mode + schema in the prompt,
           for providers without json_schema support). "schema" falls back to "object" by itself on a 400 error.
  extra    API only. Extra fields merged into the request body, e.g. {"enable_thinking": false}.
Env overrides: L2_LLM_BACKEND, L2_LLM_BASE_URL, L2_LLM_MODEL, L2_LLM_API_KEY.
"""
import json, os, time, urllib.error, urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CONFIG_FILE = ROOT / "config.json"
DEFAULTS = {"ollama": {"base_url": "http://127.0.0.1:11434", "model": "qwen3.5:4b"},
            "openai": {"base_url": "https://api.openai.com/v1", "model": ""}}


def load_config():
    c = json.loads(CONFIG_FILE.read_text(encoding="utf-8")).get("llm", {}) if CONFIG_FILE.exists() else {}
    c = dict(c)
    for k in ("backend", "base_url", "model", "api_key"):
        v = os.environ.get("L2_LLM_" + k.upper())
        if v:
            c[k] = v
    c["backend"] = c.get("backend") or "ollama"
    if c["backend"] not in DEFAULTS:
        raise ValueError(f"unknown llm backend {c['backend']!r} in config.json (use 'ollama' or 'openai')")
    for k, v in DEFAULTS[c["backend"]].items():
        c[k] = c.get(k) or v
    c["base_url"] = c["base_url"].rstrip("/")
    c.setdefault("json_mode", "schema")
    c.setdefault("extra", {})
    return c


CFG = load_config()
MODEL = CFG["model"]


def describe():
    """For the page: which backend, and whether the learner's text leaves this machine."""
    host = urllib.request.urlparse(CFG["base_url"]).hostname or ""
    local = host in ("127.0.0.1", "localhost", "::1")
    return dict(backend=CFG["backend"], model=MODEL, host=host, local=local)


def health():
    try:
        if CFG["backend"] == "ollama":
            urllib.request.urlopen(CFG["base_url"] + "/api/tags", timeout=2).read()
        else:
            if not _key() and not describe()["local"]:
                return dict(ok=False, detail="没有 API key：在 config.json 里填 api_key，或设环境变量 L2_LLM_API_KEY")
            urllib.request.urlopen(_req("/models", None, method="GET"), timeout=5).read()
        return dict(ok=True, detail="")
    except urllib.error.HTTPError as e:
        return dict(ok=False, detail=f"HTTP {e.code}")
    except Exception as e:
        return dict(ok=False, detail=type(e).__name__)


# ---------------------------------------------------------------- requests

def _key():
    return CFG.get("api_key") or ""


def _req(path, body, method="POST"):
    h = {"Content-Type": "application/json"}
    if CFG["backend"] == "openai" and _key():
        h["Authorization"] = "Bearer " + _key()
    data = json.dumps(body).encode() if body is not None else None
    return urllib.request.Request(CFG["base_url"] + path, data=data, headers=h, method=method)


def _ollama_body(model, system, user, schema, stream, think):
    b = {"model": model, "stream": stream, "format": schema, "keep_alive": "60m",
         "options": {"temperature": 0, "num_ctx": 4096},
         "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}]}
    if think is None:
        think = False if model.startswith("qwen") else None
    if think is not None:
        b["think"] = think
    return b


def _openai_body(model, system, user, schema, stream, mode):
    if mode == "schema":
        rf = {"type": "json_schema", "json_schema": {"name": "answer", "schema": schema, "strict": False}}
    else:
        system = system + "\n\nReply with one JSON object that matches this JSON schema:\n" + json.dumps(schema, ensure_ascii=False)
        rf = {"type": "json_object"}
    b = {"model": model, "stream": stream, "temperature": 0, "response_format": rf,
         "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}]}
    b.update(CFG["extra"])
    return b


def _open_openai(model, system, user, schema, stream):
    """Open the request; on a 400 with structured output, switch this run to JSON mode and retry once."""
    try:
        return urllib.request.urlopen(_req("/chat/completions", _openai_body(model, system, user, schema, stream, CFG["json_mode"])), timeout=600)
    except urllib.error.HTTPError as e:
        if e.code == 400 and CFG["json_mode"] == "schema":
            CFG["json_mode"] = "object"
            print("llm: provider refused json_schema, using JSON mode from now on", flush=True)
            return urllib.request.urlopen(_req("/chat/completions", _openai_body(model, system, user, schema, stream, "object")), timeout=600)
        raise


def _parse(text):
    text = text.strip()
    if text.startswith("```"):          # some providers wrap JSON mode output in a code fence
        text = text.split("\n", 1)[1].rsplit("```", 1)[0]
    return json.loads(text)


def chat(system, user, schema, model=None, think=None):
    """One structured answer -> (dict, seconds)."""
    model = model or MODEL
    t0 = time.perf_counter()
    if CFG["backend"] == "ollama":
        with urllib.request.urlopen(_req("/api/chat", _ollama_body(model, system, user, schema, False, think)), timeout=600) as r:
            out = json.loads(r.read())["message"]["content"]
    else:
        with _open_openai(model, system, user, schema, False) as r:
            out = json.loads(r.read())["choices"][0]["message"]["content"]
    return _parse(out), time.perf_counter() - t0


def stream(system, user, schema, model=None):
    """Yield the answer's JSON text piece by piece (two lines: the literal line shows up first)."""
    model = model or MODEL
    if CFG["backend"] == "ollama":
        with urllib.request.urlopen(_req("/api/chat", _ollama_body(model, system, user, schema, True, None)), timeout=600) as r:
            for line in r:
                if line.strip():
                    d = json.loads(line)
                    if d.get("message", {}).get("content"):
                        yield d["message"]["content"]
                    if d.get("done"):
                        break
    else:
        with _open_openai(model, system, user, schema, True) as r:
            for line in r:
                line = line.decode("utf-8").strip()
                if not line.startswith("data:"):
                    continue
                data = line[5:].strip()
                if data == "[DONE]":
                    break
                ch = json.loads(data).get("choices") or [{}]
                piece = (ch[0].get("delta") or {}).get("content")
                if piece:
                    yield piece
