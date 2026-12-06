import os, sys, time, pathlib
# Point Windows at the NVIDIA DLLs in the venv, BEFORE faster_whisper loads.
# CTranslate2 loads cuBLAS via the PATH search, so add_dll_directory alone isn't enough.
nv = pathlib.Path(sys.prefix) / "Lib" / "site-packages" / "nvidia"
for sub in ("cublas", "cudnn", "cuda_nvrtc"):
    d = nv / sub / "bin"
    if d.exists():
        os.add_dll_directory(str(d))
        os.environ["PATH"] = str(d) + os.pathsep + os.environ["PATH"]
os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")
from faster_whisper import WhisperModel
t0 = time.time()
model = WhisperModel("small", device="cuda", compute_type="int8")
t1 = time.time()
segments, info = model.transcribe(sys.argv[1], word_timestamps=True)
for s in segments:
    print(f"[{s.start:6.2f} -> {s.end:6.2f}] {s.text.strip()}")
print(f"language={info.language} audio={info.duration:.1f}s load={t1-t0:.1f}s transcribe={time.time()-t1:.1f}s")
