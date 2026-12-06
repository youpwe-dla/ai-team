"""Step 7c: highlight agent. A local LLM proposes clip candidates from the cached transcript.
The model picks SEGMENT IDS, never timestamps; step 7d validates everything it returns."""
import json, pathlib, sys, time, urllib.request

OLLAMA_URL = "http://localhost:11434/api/chat"   # local Ollama server; nothing leaves the machine
MODEL = "qwen3:8b"
NUM_CTX = 8192                                    # context window in tokens

SCHEMA = {  # Ollama forces the output to match this JSON shape
    "type": "object",
    "properties": {
        "candidates": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "start_id": {"type": "integer"},
                    "end_id": {"type": "integer"},
                    "hook_title": {"type": "string"},
                    "reason": {"type": "string"},
                },
                "required": ["start_id", "end_id", "hook_title", "reason"],
            },
        }
    },
    "required": ["candidates"],
}

SYSTEM = """You pick short-form video clips from an interview transcript.
Each line is: [segment_id] start_seconds-end_seconds text
Return 5 candidate clips. Rules:
- A clip is a continuous run of segments from start_id to end_id (inclusive).
- Each clip must be 20 to 60 seconds long (start of start_id to end of end_id).
- A clip must stand on its own: start at the beginning of a thought, end when it ends.
- Prefer a clear hook: a surprising fact, a strong opinion, a personal story, or humor.
- Clips must not overlap.
- hook_title: under 60 characters, plain words, nothing the speaker did not say.
- reason: one sentence on why this works as a standalone clip.
Use only segment ids that appear in the transcript."""


def compact(transcript):
    # One short line per segment keeps the prompt small. Words/timestamps stay in the JSON.
    return "\n".join(f"[{s['id']}] {s['start']:.1f}-{s['end']:.1f} {s['text']}"
                     for s in transcript["segments"])


def propose(transcript_path, out_path):
    t = json.loads(pathlib.Path(transcript_path).read_text(encoding="utf-8"))
    body = {
        "model": MODEL,
        "stream": False,          # wait for the full answer instead of token-by-token
        "think": False,           # qwen3 'thinking' off: faster, and output stays pure JSON
        "format": SCHEMA,
        "options": {"temperature": 0.2, "num_ctx": NUM_CTX},
        "messages": [
            {"role": "system", "content": SYSTEM},
            {"role": "user", "content": compact(t)},
        ],
    }
    req = urllib.request.Request(OLLAMA_URL, data=json.dumps(body).encode("utf-8"),
                                 headers={"Content-Type": "application/json"})
    t0 = time.time()
    with urllib.request.urlopen(req, timeout=900) as r:
        resp = json.loads(r.read())

    candidates = json.loads(resp["message"]["content"])["candidates"]
    result = {
        "source": t["source"],
        "model": MODEL,
        "seconds": round(time.time() - t0, 1),
        "prompt_tokens": resp.get("prompt_eval_count"),
        "output_tokens": resp.get("eval_count"),
        "candidates": candidates,
    }
    out = pathlib.Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8")
    return t, result


if __name__ == "__main__":
    if len(sys.argv) != 3:
        sys.exit("usage: python highlight.py <transcript.json> <candidates.raw.json>")
    t, r = propose(sys.argv[1], sys.argv[2])
    seg = {s["id"]: s for s in t["segments"]}
    print(f"model={r['model']} took={r['seconds']}s prompt_tokens={r['prompt_tokens']}/{NUM_CTX} "
          f"output_tokens={r['output_tokens']}")
    for c in r["candidates"]:
        a, b = seg.get(c["start_id"]), seg.get(c["end_id"])
        dur = f"{b['end'] - a['start']:.0f}s" if a and b else "BAD-ID"
        print(f"  [{c['start_id']}-{c['end_id']}] {dur:>6}  {c['hook_title']}")