"""Thin, timed Ollama client used by trace collection and the live prototype (stdlib only)."""
import json, math, os, re, time, urllib.request, urllib.error
HOST = os.environ.get("P3_OLLAMA_HOST", "http://localhost:11434")  # override only for a non-default Ollama address or the test stub
LABELS = ["alarm","audio","calendar","cooking","datetime","email","general","iot","lists","music",
          "news","play","qa","recommendation","social","takeaway","transport","weather"]
DESC = {"alarm":"set, remove or query alarms","audio":"speaker volume up/down, mute",
 "calendar":"calendar events, meetings, reminders","cooking":"recipes and cooking help",
 "datetime":"current date/time, time zones","email":"read/send emails, contacts",
 "general":"chit-chat, jokes, confirmations, negations, repeat, praise, commands to stop",
 "iot":"smart-home devices: lights, plugs, coffee machine, vacuum/cleaning robot",
 "lists":"to-do and shopping lists","music":"music preferences, likes, song/artist info, music settings",
 "news":"news headlines and topics","play":"play music, radio, podcasts, audiobooks, games",
 "qa":"factual questions, definitions, maths, stock prices, currency",
 "recommendation":"recommend events, places, movies, restaurants","social":"social media posts, complaints to companies",
 "takeaway":"order or query food delivery/takeaway","transport":"taxi, trains, tickets, traffic","weather":"weather questions"}
CATS = "\n".join(f"- {k}: {v}" for k, v in DESC.items())
SYS_FAST = ("You route spoken commands given to a home assistant robot. Categories:\n" + CATS +
            "\nReply with exactly one category name and nothing else.")
SYS_LARGE = ("You route spoken commands given to a home assistant robot. Categories:\n" + CATS +
             "\nFirst write one short sentence of reasoning, then a final line 'Answer: <category>'.")
def parse_label(s):
    s = s.strip().lower()
    m = re.findall(r"answer\s*:\s*\**\s*([a-z]+)", s)
    if m: s = m[-1]
    w = re.findall(r"[a-z]+", s)
    for t in w:
        if t in LABELS: return t
    return "invalid"
RETRIES = []  # transient connection failures (recorded; the prototype logs them)
def _post(path, body, timeout=600):
    req = urllib.request.Request(HOST + path, data=json.dumps(body).encode(), headers={"Content-Type": "application/json"})
    for attempt in range(5):
        try:
            return json.loads(urllib.request.urlopen(req, timeout=timeout).read())
        except urllib.error.URLError as e:
            if attempt == 4: raise
            RETRIES.append((time.time(), str(e))); time.sleep(0.2)
def call(model, system, text, num_predict, logprobs=False, keep_alive="30m", seed=7):
    body = {"model": model, "system": system, "prompt": f"Command: {text}\nCategory:" if not system.startswith("You route") or num_predict < 20 else f"Command: {text}",
            "stream": False, "keep_alive": keep_alive,
            "options": {"temperature": 0, "seed": seed, "num_predict": num_predict}}
    if logprobs: body["logprobs"] = True; body["top_logprobs"] = 5
    t0 = time.perf_counter(); r = _post("/api/generate", body); wall = time.perf_counter() - t0
    out = {"model": model, "wall_s": wall, "response": r.get("response", ""),
           "total_s": r.get("total_duration", 0) / 1e9, "load_s": r.get("load_duration", 0) / 1e9,
           "prompt_tokens": r.get("prompt_eval_count", 0), "prompt_s": r.get("prompt_eval_duration", 0) / 1e9,
           "gen_tokens": r.get("eval_count", 0), "gen_s": r.get("eval_duration", 0) / 1e9}
    out["pred"] = parse_label(out["response"])
    if logprobs and r.get("logprobs"):
        lp = r["logprobs"]; toks = []
        for e in lp:  # label tokens until first newline / end
            if "\n" in e["token"]: break
            toks.append(e)
        out["seq_logprob"] = sum(e["logprob"] for e in toks)
        out["conf"] = math.exp(out["seq_logprob"])
        tl = lp[0].get("top_logprobs", [])
        out["top1_p"] = math.exp(tl[0]["logprob"]) if tl else None
        out["margin"] = (math.exp(tl[0]["logprob"]) - math.exp(tl[1]["logprob"])) if len(tl) > 1 else None
    return out
def unload(model):
    try: _post("/api/generate", {"model": model, "keep_alive": 0}, timeout=120)
    except Exception: pass
def qwen_raw(system, user):
    return f"<|im_start|>system\n{system}<|im_end|>\n<|im_start|>user\n{user}<|im_end|>\n<|im_start|>assistant\n"
ANS = re.compile(r"answer\s*:\s*\**\s*([a-z]+)")
GENERATION_CONTRACT = "chunk-v3-cap80-answer-eos"
MAX_GENERATION_TOKENS = 80

class ChunkGeneration:
    """Generation only; scheduling/allowance/deadline aborts are separate.

    Each request caps tokens at min(k, remaining). Completion is evaluated
    after a whole non-preemptive call: EOS, short call, answer plus trailing
    whitespace, or cumulative cap. All paths use the same raw prompt/seed.
    """
    def __init__(self, model, text, chunk=8, max_tokens=MAX_GENERATION_TOKENS):
        if chunk <= 0 or max_tokens <= 0:
            raise ValueError("chunk and max_tokens must be positive")
        self.model, self.chunk, self.max_tokens = model, chunk, max_tokens
        self.base = qwen_raw(SYS_LARGE, f"Command: {text}")
        self.text, self.tokens, self.reason = "", 0, None

    def step(self, logprobs=False):
        if self.reason is not None:
            raise RuntimeError("generation already completed")
        limit = min(self.chunk, self.max_tokens - self.tokens)
        body = {"model": self.model, "stream": False, "keep_alive": "60m",
                "raw": True, "prompt": self.base + self.text,
                "options": {"temperature": 0, "seed": 7, "num_predict": limit,
                            "stop": ["<|im_end|>"]}}
        if logprobs:
            body["logprobs"] = True
        t0 = time.perf_counter()
        response = _post("/api/generate", body)
        duration = time.perf_counter() - t0
        n = response.get("eval_count", 0)
        if not isinstance(n, int) or not 0 <= n <= limit:
            raise ValueError("runtime violated requested token cap")
        self.text += response.get("response", "")
        self.tokens += n
        if response.get("done_reason") == "stop":
            self.reason = "eos"
        elif n < limit:
            self.reason = "short_chunk"
        elif ANS.search(self.text.lower()) and self.text.rstrip() != self.text:
            self.reason = "answer"
        elif self.tokens >= self.max_tokens:
            self.reason = "token_cap"
        return response, duration

def chunked_large(model, text, chunk=8, max_tokens=80, should_continue=None, logprobs=False):
    generation = ChunkGeneration(model, text, chunk, max_tokens)
    chunks, token_logprobs, aborted = [], [], False
    while generation.reason is None:
        response, duration = generation.step(logprobs=logprobs)
        chunks.append(duration)
        token_logprobs.extend(response.get("logprobs") or [])
        # A completed final chunk consumes the allowance successfully.
        if generation.reason is None and should_continue is not None and not should_continue():
            aborted = True
            break
    return {"aborted": aborted, "chunks": chunks, "response": generation.text,
            "pred": "aborted" if aborted else parse_label(generation.text),
            "gen_tokens": generation.tokens, "stop_reason": "allowance" if aborted else generation.reason,
            "generation_contract": GENERATION_CONTRACT, "logprobs": token_logprobs}
