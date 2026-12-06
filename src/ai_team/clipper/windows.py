"""Step 7c-1 (option B): build candidate clip windows in plain code.
The rules the LLM broke (duration, boundaries, counting) are enforced here, the same way every run."""
import json, pathlib, statistics, sys

MIN_S, MAX_S = 20.0, 60.0            # clip length rules, enforced in code, not in the prompt
SENTENCE_END = (".", "?", "!")


def ends_sentence(text):
    return text.rstrip().endswith(SENTENCE_END)


def build_windows(segments, min_s=MIN_S, max_s=MAX_S):
    """Greedy and non-overlapping: start at a segment, grow until the window is at least min_s,
    then stop at the first sentence end. Never exceed max_s."""
    windows, i, n = [], 0, len(segments)
    while i < n:
        start = segments[i]["start"]
        best_end = None                      # last segment index that gives a valid length
        j = i
        while j < n and segments[j]["end"] - start <= max_s:
            if segments[j]["end"] - start >= min_s:
                best_end = j                 # valid length: remember it as a fallback
                if ends_sentence(segments[j]["text"]):
                    break                    # clean stop at the end of a sentence
            j += 1
        if best_end is None:                 # can't make a valid window starting here
            i += 1
            continue
        segs = segments[i:best_end + 1]
        windows.append({
            "id": len(windows),
            "start": segs[0]["start"],
            "end": segs[-1]["end"],
            "duration": round(segs[-1]["end"] - segs[0]["start"], 2),
            "seg_ids": [segs[0]["id"], segs[-1]["id"]],
            "clean_end": ends_sentence(segs[-1]["text"]),
            "text": " ".join(s["text"] for s in segs),
        })
        i = best_end + 1                     # next window starts right after this one
    return windows


if __name__ == "__main__":
    if len(sys.argv) != 3:
        sys.exit("usage: python windows.py <transcript.json> <windows.json>")
    t = json.loads(pathlib.Path(sys.argv[1]).read_text(encoding="utf-8"))
    w = build_windows(t["segments"])
    pathlib.Path(sys.argv[2]).write_text(json.dumps(w, indent=2, ensure_ascii=False), encoding="utf-8")

    durs = [x["duration"] for x in w]
    covered = sum(durs)
    chars = sum(len(x["text"]) for x in w)
    print(f"windows={len(w)}  duration min/median/max = "
          f"{min(durs):.0f}/{statistics.median(durs):.0f}/{max(durs):.0f}s")
    print(f"clean sentence ends: {sum(x['clean_end'] for x in w)}/{len(w)}")
    print(f"coverage: {covered:.0f}s of {t['duration']:.0f}s ({100*covered/t['duration']:.0f}%)")
    print(f"approx prompt tokens: {chars // 4}")
    for x in w[:5]:
        print(f"  [W{x['id']}] {x['start']:7.1f}-{x['end']:7.1f} ({x['duration']:.0f}s) {x['text'][:70]}")