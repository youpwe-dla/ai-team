"""Step 7b: transcribe a video into a cached JSON transcript (local GPU, nothing leaves the machine)."""
import json, os, pathlib, sys, time


def _add_cuda_dlls():
    # Same fix as gpu_smoke.py: CTranslate2 only finds the CUDA DLLs through PATH.
    nv = pathlib.Path(sys.prefix) / "Lib" / "site-packages" / "nvidia"
    for sub in ("cublas", "cudnn", "cuda_nvrtc"):
        d = nv / sub / "bin"
        if d.exists():
            os.add_dll_directory(str(d))
            os.environ["PATH"] = str(d) + os.pathsep + os.environ["PATH"]


def transcribe(video, out, model_size="small"):
    _add_cuda_dlls()
    os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")
    from faster_whisper import WhisperModel

    model = WhisperModel(model_size, device="cuda", compute_type="int8")
    t0 = time.time()
    segments, info = model.transcribe(str(video), word_timestamps=True, vad_filter=True)

    segs = []
    for i, s in enumerate(segments):  # the real work happens here, one segment at a time
        segs.append({
            "id": i,
            "start": round(s.start, 2),
            "end": round(s.end, 2),
            "text": s.text.strip(),
            "words": [{"start": round(w.start, 2), "end": round(w.end, 2), "word": w.word.strip()}
                      for w in (s.words or [])],
        })
        print(f"[{s.start:7.2f}] {s.text.strip()[:80]}", flush=True)

    result = {
        "source": pathlib.Path(video).name,
        "model": model_size,
        "language": info.language,
        "duration": round(info.duration, 2),
        "transcribe_seconds": round(time.time() - t0, 1),
        "segments": segs,
    }
    out = pathlib.Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8")
    return result


if __name__ == "__main__":
    if len(sys.argv) != 3:
        sys.exit("usage: python transcribe.py <video> <out.json>")
    r = transcribe(sys.argv[1], sys.argv[2])
    print(f"done: {len(r['segments'])} segments, audio={r['duration']}s, "
          f"took={r['transcribe_seconds']}s -> {sys.argv[2]}")