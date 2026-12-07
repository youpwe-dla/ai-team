"""Step 7d: validator. Plain code checks every LLM pick before anything is cut.
The grammar already guarantees real IDs and <= 5 picks; this checks what a grammar can't."""
import json, pathlib, re, sys

MIN_S, MAX_S = 20.0, 60.0
TOLERANCE = 1.0                    # snapping to words can shift length slightly; beyond this = reject
MAX_TITLE = 60
PAD_START, PAD_END = 0.15, 0.35    # breathing room before the first word and after the last
GROUNDING_MIN = 0.5                # share of title words that must appear in the clip's speech

STOP = {"the", "and", "for", "are", "but", "not", "you", "your", "with", "this", "that", "what",
        "why", "how", "who", "would", "will", "can", "our", "its", "they", "their", "there",
        "about", "from", "into", "than", "then", "thing", "things", "anyone", "has", "have",
        "was", "were", "been", "does", "did", "all", "out", "when", "where", "which"}


def content_words(s):
    words = re.findall(r"[a-z0-9']+", s.lower())
    out = set()
    for w in words:
        if len(w) <= 2 or w in STOP:
            continue
        if w.endswith("s") and len(w) > 3:   # crude plural fix: caves -> cave
            w = w[:-1]
        out.add(w)
    return out


def grounding(title, text):
    tw = content_words(title)
    return 1.0 if not tw else len(tw & content_words(text)) / len(tw)


def snap(window, segs, total):
    """Exact cut points from word timestamps (fallback: segment edges), plus padding."""
    first, last = segs[window["seg_ids"][0]], segs[window["seg_ids"][1]]
    start = first["words"][0]["start"] if first.get("words") else first["start"]
    end = last["words"][-1]["end"] if last.get("words") else last["end"]
    return max(0.0, start - PAD_START), min(total, end + PAD_END)


def validate(transcript, windows, picks):
    segs = {s["id"]: s for s in transcript["segments"]}
    wins = {w["id"]: w for w in windows}
    seen, results = set(), []
    for rank, p in enumerate(picks, 1):
        issues, flags = [], []
        w = wins.get(p["window_id"])
        title = p.get("hook_title", "").strip()
        if w is None:
            issues.append("unknown window_id")
        elif p["window_id"] in seen:
            issues.append("duplicate pick")
        cut_start = cut_end = None
        if w and not issues:
            cut_start, cut_end = snap(w, segs, transcript["duration"])
            dur = cut_end - cut_start
            if dur < MIN_S - TOLERANCE or dur > MAX_S + TOLERANCE:
                issues.append(f"duration {dur:.1f}s out of range")
            elif not (MIN_S <= dur <= MAX_S):
                flags.append(f"duration {dur:.1f}s just outside {MIN_S:.0f}-{MAX_S:.0f}s")
            if not w["clean_end"]:
                flags.append("ends mid-sentence")
        if not title:
            issues.append("empty hook_title")
        elif len(title) > MAX_TITLE:
            flags.append(f"title {len(title)} chars > {MAX_TITLE}")
        if w and title:
            g = grounding(title, w["text"])
            if g < GROUNDING_MIN:
                flags.append(f"title grounding {g:.0%}: may not be her words")
        seen.add(p["window_id"])
        results.append({
            "rank": rank,
            "window_id": p["window_id"],
            "status": "reject" if issues else ("review" if flags else "pass"),
            "cut_start": round(cut_start, 2) if cut_start is not None else None,
            "cut_end": round(cut_end, 2) if cut_end is not None else None,
            "duration": round(cut_end - cut_start, 2) if cut_start is not None else None,
            "hook_title": title,
            "reason": p.get("reason", ""),
            "issues": issues,
            "flags": flags,
        })
    return results


if __name__ == "__main__":
    if len(sys.argv) != 5:
        sys.exit("usage: python validate.py <transcript.json> <windows.json> <picks.json> <validated.json>")
    load = lambda f: json.loads(pathlib.Path(f).read_text(encoding="utf-8"))
    transcript, windows, picks = load(sys.argv[1]), load(sys.argv[2]), load(sys.argv[3])["picks"]
    res = validate(transcript, windows, picks)
    pathlib.Path(sys.argv[4]).write_text(json.dumps(res, indent=2, ensure_ascii=False), encoding="utf-8")
    for r in res:
        span = f"{r['cut_start']:7.2f}-{r['cut_end']:7.2f} ({r['duration']:.1f}s)" if r["cut_start"] is not None else "-"
        print(f"#{r['rank']} [W{r['window_id']}] {r['status'].upper():6}  {span}  {r['hook_title']}")
        for x in r["issues"] + r["flags"]:
            print(f"      - {x}")
    counts = {s: sum(r["status"] == s for r in res) for s in ("pass", "review", "reject")}
    print(f"summary: {counts}")