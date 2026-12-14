#!/usr/bin/env python3
"""Build common MP3 pronunciations offline; no production database connection.

Build-only dependencies: kokoro-onnx==0.6.0, numpy, onnxruntime, lameenc.
Model and voice files come from upstream model-files-v1.1 release.
"""
import argparse
import hashlib
import json
import unicodedata
from pathlib import Path

MODEL_SHA = "beb0d1848dee9a49da392cc3df26958d46cfa35d321edf434f52949153f0df3a"
VOICES_SHA = "bca610b8308e8d99f32e6fe4197e7ec01679264efed0cac9140fe9c29f1fbf7d"
PREVIEW = "Hello! Let's learn English together."
DIRECTORY = "audio/voca/kokoro-heart-v1"


def normalized_word(text):
    return " ".join(unicodedata.normalize("NFKC", text).strip().casefold().split())


def build(arguments):
    import lameenc
    import numpy as np
    import onnxruntime as rt
    from kokoro_onnx import Kokoro

    for path, digest in ((arguments.model, MODEL_SHA), (arguments.voices, VOICES_SHA)):
        if hashlib.sha256(path.read_bytes()).hexdigest() != digest:
            raise ValueError("Unverified synthesis model")
    options = rt.SessionOptions()
    options.intra_op_num_threads = 2
    options.inter_op_num_threads = 1
    session = rt.InferenceSession(str(arguments.model), sess_options=options, providers=["CPUExecutionProvider"])
    voice = Kokoro.from_session(session, str(arguments.voices))
    inventory = json.loads(arguments.inventory.read_text())
    words = {normalized_word(item["word"]) for item in inventory["words"]}
    if "" in words:
        raise ValueError("Empty vocabulary word")
    output = arguments.output_root / "app/static" / DIRECTORY
    output.mkdir(parents=True, exist_ok=True)
    records = {}
    for index, text in enumerate(sorted(words) + [PREVIEW], 1):
        key = hashlib.sha256(text.encode()).hexdigest()
        path = output / (key[:24] + ".mp3")
        # Every file is generated and audited in this run; never trust a stale partial.
        audio, rate = voice.create(text + ("." if text[-1].isalnum() else ""), voice="af_heart", speed=0.9, lang="en-us")
        audio = np.asarray(audio, dtype=np.float32)
        duration = len(audio) / rate
        rms = float(np.sqrt(np.mean(audio ** 2)))
        if not 0.15 <= duration <= 12 or not np.isfinite(audio).all() or rms < 0.002:
            raise ValueError("Invalid pronunciation audio: " + repr(text))
        audio = np.concatenate([np.zeros(int(rate * 0.08)), audio, np.zeros(int(rate * 0.18))])
        pcm = np.int16(np.clip(audio, -1, 1) * 32767)
        encoder = lameenc.Encoder()
        encoder.set_bit_rate(64)
        encoder.set_in_sample_rate(rate)
        encoder.set_channels(1)
        encoder.set_quality(2)
        blob = encoder.encode(pcm.tobytes()) + encoder.flush()
        path.write_bytes(blob)
        records[text] = {"path": DIRECTORY + "/" + path.name, "sha256": hashlib.sha256(blob).hexdigest(),
                         "duration": round(duration + 0.26, 3), "rms": round(rms, 6), "bytes": len(blob)}
        if index % 50 == 0:
            print(json.dumps({"generated": index, "total": len(words) + 1}), flush=True)
    manifest = {"version": 1, "normalization": "nfkc-casefold-whitespace-v1", "voice": "af_heart",
                "model_sha256": MODEL_SHA, "voices_sha256": VOICES_SHA,
                "words": {key: records[key] for key in sorted(words)}, "preview": records[PREVIEW]}
    target = arguments.output_root / "app/data/voca_audio.json"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n")
    print(json.dumps({"vocabulary_rows": len(inventory["words"]), "unique_words": len(words),
                      "files": len(records), "bytes": sum(r["bytes"] for r in records.values())}), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", type=Path, required=True)
    parser.add_argument("--voices", type=Path, required=True)
    parser.add_argument("--inventory", type=Path, required=True)
    parser.add_argument("--output-root", type=Path, default=Path(__file__).resolve().parents[1])
    build(parser.parse_args())
