#!/usr/bin/env python3
"""Word-level timestamps for a comp's normalized clips (for tools/auto_edit.py).

Run with the voice venv Python (has faster-whisper + the cached base.en model):
    C:\\Users\\<you>\\.config\\opencode\\voice\\.venv\\Scripts\\python.exe tools\\whisper_words.py ^
        --manifest edit-comp2/manifest.json --out edit-comp2/words.json

Output: {"<clip index>": {"streamer": ..., "words": [[start, end, word], ...]}}
Words are [[start_s, end_s, " word"], ...] in source-clip seconds.
"""

from __future__ import annotations

import argparse
import json
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def main() -> int:
    ap = argparse.ArgumentParser(description="Whisper word timestamps for normalized clips.")
    ap.add_argument("--manifest", required=True, help="edit-compN/manifest.json")
    ap.add_argument("--out", required=True, help="Output words JSON")
    ap.add_argument("--model", default="base.en")
    ap.add_argument("--threads", type=int, default=0, help="cpu_threads (0 = library default)")
    args = ap.parse_args()

    from faster_whisper import WhisperModel  # noqa: PLC0415

    manifest = json.loads(Path(args.manifest).read_text(encoding="utf-8"))
    models_dir = Path.home() / ".config" / "opencode" / "voice" / "models"
    kwargs = {"device": "cpu", "compute_type": "int8"}
    if models_dir.is_dir():
        kwargs["download_root"] = str(models_dir)
    if args.threads > 0:
        kwargs["cpu_threads"] = args.threads
    model = WhisperModel(args.model, **kwargs)

    out = {}
    t0 = time.time()
    for c in manifest:
        # manifest paths are absolute; fall back to the manifest's own directory/clips
        abs_path = Path(c["path"])
        if not abs_path.is_file():
            abs_path = Path(args.manifest).resolve().parent / "clips" / c["file"]
        try:
            segments, _info = model.transcribe(str(abs_path), word_timestamps=True, vad_filter=False, beam_size=1)
            words = [[round(w.start, 2), round(w.end, 2), w.word] for s in segments for w in s.words]
        except Exception as exc:  # noqa: BLE001 - keep other clips going
            words = []
            print(f"  #{c['index']} ERROR {type(exc).__name__}: {str(exc)[:120]}")
        out[str(c["index"])] = {"streamer": c.get("streamer", ""), "file": c["file"], "words": words}
        tail = "".join(w[2] for w in words[-5:]).strip()
        print(f"  #{c['index']:02d} {c.get('streamer', ''):14} {len(words):3d} words | tail: {tail[:60]}")
    Path(args.out).write_text(json.dumps(out, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(f"wrote {args.out} in {time.time() - t0:.0f}s")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
