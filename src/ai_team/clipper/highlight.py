"""Step 7c-2 (option B): the highlight agent ranks pre-built windows.
Code made the windows (20-60 s, ending on sentences). The model only chooses the best ones.
The schema allows only real window IDs, so made-up IDs can't be generated."""
import json, pathlib, sys, time, urllib.request

OLLAMA_URL = "http://localhost:11434/api/chat"   # local only; nothing leaves the machine
MODEL = "qwen3:8b"
NUM_CTX = 8192
MAX_PICKS = 5

SYSTEM = f"""You are choosing short-form video clips from an interview.
Each window below is already a valid clip length. window_id is the number after W.
Pick the {MAX_PICKS} windows that work best as standalone short videos.
Prefer: a surprising fact, a strong opinion, a personal story, humor, or vivid description.
Avoid: greetings, audio checks, thank-yous, small talk, or anything that needs earlier context.
Each pick must be a different window.
hook_title: under 60 characters, using only what the speaker actually said.
reason: one short sentence."""


def schema(window_ids):
    return {
        "type": "object",
        "properties": {
            "picks": {
                "type": "array",
                "minItems": 1,
                "maxItems": MAX_PICKS,                                 # caps the count during generation
                "items": {
                    "type": "object",
                    "properties": {
                        "window_id": {"type": "integer", "enum": window_ids},  # only real IDs allowed
                        "hook_title": {"type": "string"},
                        "reason": {"type": "string"},
                    },
                    "required": ["window_id", "hook_title", "reason"],
                },
            }
        },
        "required": ["picks"],
    }


def render(windows):
    # No timestamps or durations: the model doesn't need numbers, so it can't get them wrong.
    return "\n\n".join(f"[W{w['id']}] {w['text']}" for w in windows)


def rank(windows_path, out_path):
    windows = json.loads(pathlib.Path(windows_path).read_text(encoding="utf-8"))
    body = {
        "model": MODEL,
        "stream": False,
        "think": False,
        "format": schema([w["id"] for w in windows]),
        "options": {"temperature": 0.2, "num_ctx": NUM_CTX, "num_predict": 1024},
        "messages": [
            {"role": "system", "content": SYSTEM},
            {"role": "user", "content": render(windows)},
        ],
    }
    req = urllib.request.Request(OLLAMA_URL, data=json.dumps(body).encode("utf-8"),
                                 headers={"Content-Type": "application/json"})
    t0 = time.time()
    with urllib.request.urlopen(req, timeout=900) as r:
        resp = json.loads(r.read())

    if resp.get("done_reason") == "length":
        sys.exit(f"Output hit num_predict cap ({resp.get('eval_count')} tokens): "
                 "model likely ignored think=False. Check `ollama --version`.")

    picks = json.loads(resp["message"]["content"])["picks"]
    result = {
        "source_windows": pathlib.Path(windows_path).name,
        "model": MODEL,
        "seconds": round(time.time() - t0, 1),
        "prompt_tokens": resp.get("prompt_eval_count"),
        "output_tokens": resp.get("eval_count"),
        "done_reason": resp.get("done_reason"),
        "picks": picks,
    }
    out = pathlib.Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8")
    return windows, result


if __name__ == "__main__":
    if len(sys.argv) != 3:
        sys.exit("usage: python highlight.py <windows.json> <picks.json>")
    windows, r = rank(sys.argv[1], sys.argv[2])
    by_id = {w["id"]: w for w in windows}
    print(f"model={r['model']} took={r['seconds']}s prompt_tokens={r['prompt_tokens']}/{NUM_CTX} "
          f"output_tokens={r['output_tokens']} done_reason={r['done_reason']}")
    for p in r["picks"]:
        w = by_id[p["window_id"]]
        print(f"  [W{w['id']}] {w['start']:7.1f}-{w['end']:7.1f} ({w['duration']:.0f}s)  {p['hook_title']}")
        print(f"        why: {p['reason']}")