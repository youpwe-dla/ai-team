"""Step 7e: cut validated clips with ffmpeg: exact cut points, 9:16 center crop, 1080x1920, square pixels.
Rejected picks are never cut. Retries intermittent ffmpeg failures and records everything for the audit trail."""
import json, pathlib, subprocess, sys, time

VF = "crop=trunc(ih*9/16/2)*2:ih,scale=1080:1920:flags=lanczos,setsar=1"   # setsar=1: square pixels
MAX_ATTEMPTS = 3      # ffmpeg 9.1 failed once with AVERROR_EXTERNAL, then passed unchanged: retry, don't mask


def ffmpeg_version():
    out = subprocess.run(["ffmpeg", "-version"], capture_output=True, text=True).stdout
    return out.splitlines()[0] if out else "unknown"


def run_with_retry(cmd):
    """Run ffmpeg; on failure keep the stderr tail and retry. Returns (attempts, errors)."""
    errors = []
    for attempt in range(1, MAX_ATTEMPTS + 1):
        p = subprocess.run(cmd, capture_output=True, text=True)
        if p.returncode == 0:
            return attempt, errors
        tail = "\n".join(p.stderr.strip().splitlines()[-5:])
        errors.append(f"attempt {attempt}: exit {p.returncode}\n{tail}")
        print(f"      ffmpeg failed (attempt {attempt}/{MAX_ATTEMPTS}):\n{tail}")
        time.sleep(1)
    raise RuntimeError(f"ffmpeg failed {MAX_ATTEMPTS} times:\n" + "\n".join(errors))


def cut(video, validated_path, out_dir):
    clips = json.loads(pathlib.Path(validated_path).read_text(encoding="utf-8"))
    out_dir = pathlib.Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    stem = pathlib.Path(video).stem
    version = ffmpeg_version()
    made = []
    for c in clips:
        if c["status"] == "reject":
            print(f"#{c['rank']} [W{c['window_id']}] skipped (reject)")
            continue
        out = out_dir / f"{stem}_r{c['rank']}_W{c['window_id']}.mp4"
        cmd = [
            "ffmpeg", "-y", "-loglevel", "error",
            "-ss", f"{c['cut_start']:.2f}", "-i", str(video), "-t", f"{c['duration']:.2f}",
            "-vf", VF,
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "20",
            "-c:a", "aac", "-b:a", "128k",
            "-movflags", "+faststart",
            str(out),
        ]
        t0 = time.time()
        attempts, errors = run_with_retry(cmd)        # list args, no shell: filenames can't inject commands
        c.update({"file": out.name, "ffmpeg_cmd": " ".join(cmd), "ffmpeg_version": version,
                  "attempts": attempts, "errors": errors, "cut_seconds": round(time.time() - t0, 1)})
        made.append(c)
        retry_note = f", {attempts} attempts" if attempts > 1 else ""
        print(f"#{c['rank']} [W{c['window_id']}] {c['status']:6} {c['duration']:.1f}s -> {out.name} "
              f"({c['cut_seconds']}s{retry_note})")
    manifest = out_dir / f"{stem}_clips.json"
    manifest.write_text(json.dumps(made, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"done: {len(made)} clips -> {out_dir}  (manifest: {manifest.name}; {version})")


if __name__ == "__main__":
    if len(sys.argv) != 4:
        sys.exit("usage: python cut.py <video> <validated.json> <out_dir>")
    cut(sys.argv[1], sys.argv[2], sys.argv[3])