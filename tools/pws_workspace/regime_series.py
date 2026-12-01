# SPDX-License-Identifier: Apache-2.0
"""Deterministic synthetic series for local experiments, written OUTSIDE the PineTS adapter.

`tools/pine_exec/datasets.mjs` is part of the executor fingerprint: changing it would make every calibration
stale. The series of an experiment are therefore generated here, in Python, and written in the same canonical
pws-dataset-v1 text as `canonicalDatasetText` (fixed key order, one bar per line), so the runner loads them as
any local dataset and their SHA-256 is stable.

Two generators, both on the same 32-bit LCG as `lcg-ohlcv-v1` (four draws per bar: move, high wick, low wick,
volume; prices in integer cents):

  lcg-ohlcv-v1         the existing symmetric random walk, reproduced byte for byte (no new behaviour);
  pws-regime-ohlcv-v1  a sequence of segments whose regime is known by construction:
                         range  move = noise + pull back toward the base price (revert_pct % of the distance,
                                truncated toward zero),
                         trend  move = noise + drift_cents.

`stream_states` lists the generator states a series consumes, so a plan can check that two series never share
a state (no overlap between their random streams)."""
import hashlib
import json

M32 = 0xFFFFFFFF
LCG_ID = "lcg-ohlcv-v1"
REGIME_ID = "pws-regime-ohlcv-v1"
T0_MS = 1577836800000          # 2020-01-01T00:00:00Z, the default of datasets.mjs
TF_MS = 3600000


def _lcg(seed):
    x = seed & M32
    while True:
        x = (1664525 * x + 1013904223) & M32
        yield x


def draws_per_series(bars):
    return 4 * bars


def stream_states(seed, draws):
    """The `draws` generator states consumed after `seed` (the seed itself excluded)."""
    g = _lcg(seed)
    return [next(g) for _ in range(draws)]


def _bar(g, o, c_move, vol, t):
    c = o + c_move
    h = max(o, c) + next(g) % vol
    lo = min(o, c) - next(g) % vol
    v = 1000 + next(g) % 9000
    return {"t": t, "o": o, "h": h, "l": lo, "c": c, "v": v}


def lcg_bars(seed, bars, base_cents, vol_cents, t0_ms=T0_MS, tf_ms=TF_MS):
    """Exact mirror of datasets.mjs generateBars."""
    g, out, prev = _lcg(seed), [], base_cents
    for i in range(bars):
        delta = (next(g) % (2 * vol_cents + 1)) - vol_cents
        b = _bar(g, prev, delta, vol_cents, t0_ms + i * tf_ms)
        out.append(b); prev = b["c"]
    return out


def regime_bars(seed, segments, base_cents, vol_cents, t0_ms=T0_MS, tf_ms=TF_MS):
    g, out, prev, i = _lcg(seed), [], base_cents, 0
    for seg in segments:
        for _ in range(seg["bars"]):
            noise = (next(g) % (2 * vol_cents + 1)) - vol_cents
            if seg["kind"] == "range":
                q = abs(prev - base_cents) * seg["revert_pct"] // 100
                pull = -q if prev > base_cents else q
            elif seg["kind"] == "trend":
                pull = seg["drift_cents"]
            else:
                raise ValueError("unknown segment kind: %r" % seg["kind"])
            b = _bar(g, prev, noise + pull, vol_cents, t0_ms + i * tf_ms)
            out.append(b); prev = b["c"]; i += 1
    return out


def regimes_by_construction(segments):
    out, start = [], 0
    for seg in segments:
        r = {"from": start, "to": start + seg["bars"] - 1, "kind": seg["kind"]}
        if seg["kind"] == "trend":
            r["direction"] = "up" if seg["drift_cents"] > 0 else "down"
        out.append(r); start += seg["bars"]
    return out


def canonical_text(descriptor, bars):
    """Python port of datasets.mjs canonicalDatasetText (ASCII descriptors with integer and string values)."""
    desc = json.dumps(descriptor, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    body = ",\n".join('{"t":%d,"o":%d,"h":%d,"l":%d,"c":%d,"v":%d}' % (b["t"], b["o"], b["h"], b["l"], b["c"], b["v"])
                      for b in bars)
    return '{"schema":"pws-dataset-v1",\n"descriptor":' + desc + ',\n"bars":[\n' + body + "\n]}\n"


def build(spec):
    """(descriptor, bars, text, sha256) of one series spec: {generator, seed, bars | segments, base_cents, vol_cents}."""
    t0, tf = spec.get("t0_ms", T0_MS), spec.get("tf_ms", TF_MS)
    if spec["generator"] == LCG_ID:
        bars = lcg_bars(spec["seed"], spec["bars"], spec["base_cents"], spec["vol_cents"], t0, tf)
        desc = {"type": "synthetic", "generator": LCG_ID,
                "params": {"seed": spec["seed"], "bars": spec["bars"], "base_cents": spec["base_cents"],
                           "vol_cents": spec["vol_cents"], "t0_ms": t0, "tf_ms": tf},
                "symbol": "SYNTH", "timeframe_ms": tf, "timezone": "UTC", "price_scale": 100}
    elif spec["generator"] == REGIME_ID:
        bars = regime_bars(spec["seed"], spec["segments"], spec["base_cents"], spec["vol_cents"], t0, tf)
        desc = {"type": "synthetic", "generator": REGIME_ID,
                "params": {"seed": spec["seed"], "segments": spec["segments"], "base_cents": spec["base_cents"],
                           "vol_cents": spec["vol_cents"], "t0_ms": t0, "tf_ms": tf},
                "regimes_by_construction": regimes_by_construction(spec["segments"]),
                "symbol": "SYNTH", "timeframe_ms": tf, "timezone": "UTC", "price_scale": 100}
    else:
        raise ValueError("unknown generator: %r" % spec["generator"])
    text = canonical_text(desc, bars)
    return desc, bars, text, hashlib.sha256(text.encode("utf-8")).hexdigest()


def prefix(parent_text, last_bar):
    """(descriptor, bars, text, sha256) of the exact prefix of a pws-dataset-v1 text: bars 0..last_bar inclusive,
    unchanged, and the parent's descriptor plus `prefix_of` (the parent's SHA-256 and the range). Written in the same
    canonical text, outside the adapter; its SHA-256 differs from the parent's on purpose."""
    parent = json.loads(parent_text)
    if parent.get("schema") != "pws-dataset-v1":
        raise ValueError("the parent is not a pws-dataset-v1 dataset")
    bars = parent["bars"]
    if not isinstance(last_bar, int) or not 0 <= last_bar < len(bars) - 1:
        raise ValueError("the last bar of a prefix must be within 0..%d (the parent has %d bars)" % (len(bars) - 2, len(bars)))
    desc = dict(parent["descriptor"])
    desc["prefix_of"] = {"sha256": hashlib.sha256(parent_text.encode("utf-8")).hexdigest(), "first_bar": 0,
                         "last_bar": last_bar, "bars": last_bar + 1, "parent_bars": len(bars)}
    sub = bars[:last_bar + 1]
    text = canonical_text(desc, sub)
    return desc, sub, text, hashlib.sha256(text.encode("utf-8")).hexdigest()
