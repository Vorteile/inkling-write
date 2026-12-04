<h1 align="center">Inkling · 点拨</h1>

<p align="center">
  <b>A writing helper for second-language learners that gives hints, not answers</b><br>
  Words that may be wrong light up; you open a hint only when you want one. Runs on your own computer by default.
</p>

<p align="center">
  <a href="README.md">中文</a> · English
</p>

---

**The name**: an *inkling* is a slight idea of something; 点拨 (diǎnbō) means guiding someone with a hint instead of doing it for them.

Most writing tools rewrite your sentence for you. The result reads well, and next time you still can't write it. This tool does the opposite:
- it points at what may be wrong;
- it gives hints step by step, when you ask;
- you make the fix yourself.

It is built for Chinese-speaking learners: hints and explanations are in Chinese, and you can type Chinese where you don't know the English. English is supported now; German is the next stage.

## What it does

Whatever state you start from, there is a way forward:

| Your situation | How the tool helps |
|---|---|
| **You have written English** | Pause for half a second and words that may be wrong light up: red for spelling, yellow for grammar or word choice. At most 2 per sentence, so your train of thought isn't broken. Click a light for replacement hints |
| **You want to know how a reader will understand it** | Press `Ctrl+Enter` for the **two-line check**: one line is what a native speaker would read, taken literally; the other is what you probably meant. Where the two differ is what to fix |
| **You know it in Chinese but not in English** | Type Chinese and press `Tab` to get an English sentence frame, such as `Although ___, ___.`, and fill in the blanks yourself. Stuck? Ask for help step by step: first common collocations for this blank, then the whole sentence |
| **You don't know what to write** | Type a topic with a question mark and press `Tab`. The tool asks two or three small questions; your answers become one Chinese sentence, and you continue as in the row above |
| **You are writing in another program** (Word, mail, a web page, ...) | Copy a sentence (`Ctrl+C`): a small floating window shows the lights, replacement hints and the two-line check. Or select it and press `Ctrl+Alt+H` without copying. It never changes your text; you fix it where it is |

Also:
- **"What should I change?"**: after the two-line check, the tool first marks where to change and explains in Chinese what kind of problem it is. Only if you still can't fix it does it show a minimally corrected sentence, which you have to apply yourself; there is no one-click replace.
- **Warm-up review**: things you got stuck on come back on a spaced-repetition schedule (FSRS), at most 3 per session, each time in a new sentence, to tell real learning from remembering one sentence.
- **Document**: finished sentences go into the document with their lights kept, to look at whenever you like. Multiple articles, autosave, Markdown export.

## Design principles

1. **Hints, not finished text**: lights first, then hints, then a reference sentence last. You open each level yourself.
2. **Low barrier to start**: write English if you can, Chinese if you can't, or start from a topic.
3. **Fast feedback**: lights in about 10 ms; the literal line of the two-line check starts appearing after about 0.4 s.
4. **Mistakes stay private**: by default every model runs locally, and your writing, error records and review deck never leave your computer. No scores, no list of mistakes.

## Installation (Windows)

Requirements:
- Python 3.11, or [uv](https://docs.astral.sh/uv/);
- a language model, either [Ollama](https://ollama.com) (default, runs locally) or an OpenAI-compatible API (see "Language model settings" below);
- preferably an NVIDIA GPU: the local models need about 3 GB of VRAM, and Ollama's qwen3.5:4b about 4 GB more. Without a GPU it still works, only the lights are slower.

Before first use, double-click **`安装.bat`** (install). It can be run again at any time. It:
1. creates the Python environment `.venv`;
2. installs PyTorch: the CUDA 12.8 build if an NVIDIA GPU is found, otherwise the CPU build;
3. installs the other dependencies;
4. downloads the local models, about 2.5 GB;
5. pulls `qwen3.5:4b` with Ollama.

## Usage

Double-click **`启动.bat`** (start). It starts Ollama if needed, starts the server in a minimized window and opens the browser when ready. The first model load takes about half a minute.

It also starts the floating window in the background (hidden until needed): copy an English sentence in any program and it pops up, while the cursor stays where you were typing; or select text and press `Ctrl+Alt+H`. `Esc` closes it.

It only takes what looks like English sentences: Chinese, links, code and single words are ignored, and what password managers copy is never read. To copy other people's text undisturbed, untick "复制即检查" (check on copy) at the top of the window; then only the hotkey works. After a copy, the two-line check starts by itself only with a local model; with an external API you click for it, so not every sentence you copy is sent out.

Close the window named `inkling-write` to stop it; the floating window quits about half a minute later. To close only the floating window, click "退出浮窗" (quit) in it. To start it by hand instead, run the command below and open http://127.0.0.1:8765:

```powershell
.venv\Scripts\python.exe app\server.py
```

| Key | Action |
|---|---|
| `Enter` | Sentence done, move it into the document; in an empty box, start a new paragraph |
| `Ctrl+Enter` | Two-line check |
| `Tab` | Turn Chinese into a frame; inside a frame, jump to the next blank |
| `Ctrl+H` | Inside a frame: hint for this blank; press again for the whole sentence |
| `Esc` | Back from the frame to the Chinese |
| `Ctrl+C` | In any program: copy an English sentence to check it in the floating window (can be switched off there) |
| `Ctrl+Alt+H` | In any program: check the selected English without copying |

<details>
<summary><b>Language model settings: local Ollama or an external API</b></summary>

<br>

The two-line check, frames, "what should I change", review questions and topic questions use a language model. The lights do not; they always run locally.

- **Default**: Ollama's `qwen3.5:4b` on your machine; sentences never leave it.
- **External API**: copy `config.example.json` to `config.json`, set `backend` to `"openai"`, and fill in your provider's `base_url` (usually ending in `/v1`) and `model`. Any OpenAI-compatible API works, for example DeepSeek, Alibaba Bailian, OpenRouter or OpenAI.
  - **Key**: preferably in the environment variable `L2_LLM_API_KEY`; `api_key` in `config.json` also works. `config.json` is never committed.
  - **Structured output**: json_schema is requested by default; if the provider doesn't support it, the tool switches to JSON mode by itself.
  - **Models that "think" first**: turn thinking off with `extra` (see your provider's docs for the parameter). Otherwise the two-line check can take ten seconds or more.
- The environment variables `L2_LLM_BACKEND`, `L2_LLM_BASE_URL`, `L2_LLM_MODEL` and `L2_LLM_API_KEY` override `config.json`. See `app/llm.py`.

</details>

> [!NOTE]
> With an external API, the sentences these features use are sent to that provider, and the page shows a permanent notice saying where they go. The lights are not affected and stay local.

## How it works

```mermaid
flowchart LR
    A[Write an English sentence] --> B[Spelling check<br>dictionary + word frequency]
    A --> C[Error detection<br>ELECTRA]
    B --> D((Lights))
    C --> D
    D -- click --> E[Replacement hints<br>RoBERTa, ranked in context]
    A -- Ctrl+Enter --> F[Two-line check<br>language model]
    F -- what to change? --> G[Positions + explanation in Chinese]
    G -- still stuck --> H[Reference sentence]
    Z[Write Chinese] -- Tab --> Y[Hand-written frame library<br>language model picks a frame]
    Y --> A
```

**Lights** come from two parts:
- **Spelling**: a word that is not in the dictionary and also rare counts as misspelled. A few rules on top: British spellings are fine, lower-case days and nationalities are flagged, units and abbreviations are skipped.
- **Grammar and word choice**: a model trained to find learner errors (ELECTRA) scores every word, and at most 2 above the threshold light up.

Both are small local models, about 10 ms per sentence.

**Hints**: when you click a light, a masked language model (RoBERTa) checks which word fits that position better. It only suggests related words (another form of the same word, a word close in meaning, or another function word such as a preposition or article), never a rewritten sentence.

**Two-line check**: the language model works in two steps. First it reads your sentence word by word, literally, without filling in what you "must have meant"; then it guesses what you meant. The gap between the two lines is what to fix.

**Frames**: about 30 hand-written sentence frames, grouped by logical relation (cause, concession, condition, purpose, ...). The language model only picks a frame and splits your Chinese meaning into its blanks; it writes no English, so the frame's grammar is always right.

**Review**: one card is one pattern or expression, not one sentence. Answers are graded automatically from the checks, and using it correctly in normal writing also counts as a review.

> [!WARNING]
> **Known limitations**
> - A sentence that reads smoothly but uses the wrong technical word (for example *pressure* for *stress*) gets no light; only the two-line check can catch it.
> - The two-line check calls about 45% of correct sentences "not idiomatic", so that label is treated as a weak signal and never raised on its own.
> - Technical terms missing from the dictionary are flagged as misspellings; click "这是对的，以后别标" (this is right, don't flag it again).
> - With the hotkey, the floating window reads the selection by sending `Ctrl+C` and then puts the clipboard back as it was. Programs that don't copy on `Ctrl+C` give it nothing; in a terminal `Ctrl+C` interrupts, so don't press the hotkey there. If the hotkey is taken, set another in `config.json`: `"popup": {"hotkey": "ctrl+alt+j"}`.

## License

The code and documents in this repository are under the [MIT License](LICENSE). The models and libraries used keep their own licenses, listed in [第三方许可.md](第三方许可.md) (Chinese).

> [!IMPORTANT]
> The error-detection model behind the lights is licensed CC BY-NC-SA 4.0: **non-commercial use only**. The tool as a whole is therefore suitable for personal learning, teaching and research only.

<details>
<summary><b>Your data stays local</b></summary>

<br>

All of these are in `.gitignore` and never committed:

| What | Where |
|---|---|
| Your articles | `logs/docs/` (deleted ones in `logs/docs/trash/`) |
| Review deck | `logs/review.json` |
| Usage log | `logs/usage.jsonl` |
| Server output | `logs/server.log`, `logs/popup.log` |
| Exported articles | `exports/` |
| Your settings | `config.json`, `logs/popup.json` (whether check on copy is on) |

</details>

<details>
<summary><b>Files</b></summary>

<br>

- `安装.bat`, `启动.bat`: install, one-click start
- `requirements.txt`: Python dependencies (PyTorch is installed separately by the install script)
- `config.example.json`: language model settings example
- `第三方许可.md`: models and libraries used, with their licenses (Chinese)
- `app/`: the program
  - `server.py`: backend
  - `static/index.html`: the page
  - `popup.py`, `static/popup.html`: the hotkey floating window
  - `static/common.js`: small functions both pages use
  - `spell.py`: spelling check
  - `hints.py`: replacement hints (masked language model)
  - `llm.py`: language model calls (Ollama / OpenAI-compatible API)
  - `two_lines.py`: prompts for the two-line check
  - `frames_en.json`, `frames.py`, `skeleton.py`: frame library, frame picking, full generation (fallback when no frame fits)
  - `review.py`: review and FSRS scheduling
  - `categories.json`: problem categories
  - `setup_models.py`: downloads the local models
  - `restart.sh`: restart under Git Bash

</details>
