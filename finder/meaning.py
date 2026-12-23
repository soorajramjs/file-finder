"""Turns text into a meaning fingerprint (384 numbers) with a small open model, bge-small-en-v1.5.

The model is run with plain numpy. The usual libraries take over 30 seconds to start
on my laptop; this takes about a second and needs a fraction of the memory.
"""
import os
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np

from . import config

FILES = ("config.json", "model.safetensors", "tokenizer.json")
MAX_TOKENS = 128


def model_dir():
    own = config.DATA / "model"
    if all((own / f).exists() for f in FILES):
        return own
    hub = Path(os.environ.get("HF_HOME", Path.home() / ".cache" / "huggingface")) / "hub"
    for d in (hub / ("models--" + config.MODEL.replace("/", "--")) / "snapshots").glob("*"):
        if all((d / f).exists() for f in FILES):
            return d
    return None


def download():
    """Only runs on `setup`, and only if the model isn't on this computer already."""
    import urllib.request
    own = config.DATA / "model"
    own.mkdir(parents=True, exist_ok=True)
    for f in FILES:
        part = own / (f + ".part")
        urllib.request.urlretrieve(f"https://huggingface.co/{config.MODEL}/resolve/main/{f}", part)
        part.replace(own / f)


def _gelu(x):
    # exact GELU, with the error function from Abramowitz & Stegun 7.1.26
    z = np.abs(x) * np.float32(0.70710678)
    t = 1 / (1 + np.float32(0.3275911) * z)
    e = 1 - ((((np.float32(1.061405429) * t - np.float32(1.453152027)) * t + np.float32(1.421413741)) * t
              - np.float32(0.284496736)) * t + np.float32(0.254829592)) * t * np.exp(-z * z)
    return x * np.float32(0.5) * (1 + np.copysign(e, x))


class Model:
    def __init__(self):
        from safetensors.numpy import load_file
        from tokenizers import Tokenizer
        d = model_dir()
        if not d:
            raise FileNotFoundError("The meaning model isn't on this computer yet. Run: python -m finder setup")
        w = {k.removeprefix("bert."): v.astype(np.float32) for k, v in load_file(str(d / "model.safetensors")).items() if v.dtype.kind == "f"}
        self.tok = Tokenizer.from_file(str(d / "tokenizer.json"))
        self.tok.enable_truncation(MAX_TOKENS)
        self.tok.no_padding()
        self.words, self.places = w["embeddings.word_embeddings.weight"], w["embeddings.position_embeddings.weight"]
        self.kind = w["embeddings.token_type_embeddings.weight"][0]
        self.norm0 = w["embeddings.LayerNorm.weight"], w["embeddings.LayerNorm.bias"]
        self.layers = []
        n = 0
        while f"encoder.layer.{n}.output.dense.weight" in w:
            g = lambda k: (w[f"encoder.layer.{n}.{k}.weight"].T.copy(), w[f"encoder.layer.{n}.{k}.bias"])
            self.layers.append([g(k) for k in ("attention.self.query", "attention.self.key", "attention.self.value", "attention.output.dense",
                                               "attention.output.LayerNorm", "intermediate.dense", "output.dense", "output.LayerNorm")])
            n += 1
        self.heads = 12

    @staticmethod
    def _norm(x, p):
        x = x - x.mean(-1, keepdims=True)
        return x / np.sqrt((x * x).mean(-1, keepdims=True) + 1e-12) * p[0] + p[1]

    def _run(self, ids, mask):
        b, n = ids.shape
        x = self._norm(self.words[ids] + self.places[:n] + self.kind, self.norm0)
        hide = np.where(mask, 0, np.float32(-1e9))[:, None, None, :]
        size = x.shape[-1] // self.heads
        # contiguous arrays and flat matrices keep numpy on its fast path
        split = lambda y: np.ascontiguousarray(y.reshape(b, n, self.heads, size).transpose(0, 2, 1, 3))
        dense = lambda y, p: (y.reshape(b * n, -1) @ p[0] + p[1]).reshape(b, n, -1)
        for q, k, v, o, n1, up, down, n2 in self.layers:
            keys = np.ascontiguousarray(split(dense(x, k)).transpose(0, 1, 3, 2))
            a = split(dense(x, q)) @ keys / np.float32(size ** 0.5) + hide
            a = np.exp(a - a.max(-1, keepdims=True))
            a /= a.sum(-1, keepdims=True)
            y = (a @ split(dense(x, v))).transpose(0, 2, 1, 3).reshape(b, n, -1)
            x = self._norm(x + dense(y, o), n1)
            x = self._norm(x + dense(_gelu(dense(x, up)), down), n2)
        x = x[:, 0]             # this model puts the meaning of the whole text in the first token
        return x / np.linalg.norm(x, axis=1, keepdims=True)

    def encode(self, texts, batch=2):
        enc = [e.ids for e in self.tok.encode_batch(texts)]
        order = sorted(range(len(enc)), key=lambda i: len(enc[i]))      # similar lengths together wastes less work
        out = np.zeros((len(texts), self.words.shape[1]), np.float32)

        def work(k):
            pick = order[k:k + batch]
            n = max(len(enc[i]) for i in pick)
            ids, mask = np.zeros((len(pick), n), np.int64), np.zeros((len(pick), n), bool)
            for r, i in enumerate(pick):
                ids[r, :len(enc[i])], mask[r, :len(enc[i])] = enc[i], True
            out[pick] = self._run(ids, mask)

        starts = range(0, len(order), batch)
        if len(starts) == 1:
            work(0)
        else:
            with ThreadPoolExecutor(max(2, (os.cpu_count() or 4) // 2)) as pool:    # leave half the laptop free
                list(pool.map(work, starts))
        return out


_model = None


def encode(texts):
    global _model
    if _model is None:
        _model = Model()
    return _model.encode(texts)
