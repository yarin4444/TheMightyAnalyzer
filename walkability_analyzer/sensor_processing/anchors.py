"""
Stomp-clap anchors: which IMU stomp belongs to which video clap, and the resulting offset Delta.

The participant performs a combined stomp and clap at the start and at the end of the walk. The phone records the
stomp, the camera records the clap, so for a true pair
    t_clap(video) = t_stomp(phone) + Delta,
and when both pairs are recorded the two intervals must agree:
    (t_clap_end - t_clap_start) - (t_stomp_end - t_stomp_start) = clock drift  (a few ms over a walk).
This consistency is used to pick the right stomps among the candidate peaks and to verify the alignment.

Stomp candidates are peaks of the 1 Hz high-passed acceleration magnitude (prominence >= min_stomp_prominence) in
the first/last stomp_search_window seconds, ranked by height. Without a clap to check against, only candidates
above mu + k*sigma of the whole recording are accepted, the strongest one in the window.

Independent coarse check: walking starts right after the stomp-clap, so the walking onset in the video minus the
walking onset in the IMU estimates Delta. On the 9 pilot recordings with a stomp-clap anchor this estimate was
low by 1.37 s on average (SD 0.53 s, max error 0.65 s after the bias correction). A single-pair anchor that
disagrees with it by more than onset_tolerance_s is rejected, and when no pair is usable the onset estimate is
used as an approximate alignment (about +-1 s, flagged in the report).
"""

from __future__ import annotations

import json
import logging
from datetime import datetime
from itertools import product
from pathlib import Path
from typing import Dict, List, Optional

import numpy as np
import pandas as pd
from scipy.signal import find_peaks

from walkability_analyzer.config import SENSOR_CONFIG
from walkability_analyzer.sensor_processing.preprocessing import highpass_filter

logger = logging.getLogger(__name__)

OVERRIDE_FILE = "sync_override.json"


def load_override(folder: Path) -> Optional[Dict]:
    """Analyst's manual sync correction for a recording folder: {delta_s, walk_start_s, walk_end_s, note}."""
    f = Path(folder) / OVERRIDE_FILE
    if not f.exists():
        return None
    try:
        ov = json.loads(f.read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        logger.error(f"Ignoring unreadable {f}: {e}")
        return None
    return {k: ov.get(k) for k in ("delta_s", "walk_start_s", "walk_end_s", "note", "saved")}


def save_override(folder: Path, delta_s: Optional[float], walk_start_s: Optional[float] = None,
                  walk_end_s: Optional[float] = None, note: str = "") -> Path:
    f = Path(folder) / OVERRIDE_FILE
    f.write_text(json.dumps({"delta_s": delta_s, "walk_start_s": walk_start_s, "walk_end_s": walk_end_s, "note": note,
                             "saved": datetime.now().isoformat(timespec="seconds"),
                             "meaning": "video time = sensor time + delta_s; walk bounds in sensor seconds"}, indent=2),
                 encoding="utf-8")
    return f


def apply_override(res: Dict, ov: Optional[Dict], clap_start: Optional[float] = None,
                   clap_end: Optional[float] = None) -> Dict:
    """Replace the automatic Delta and/or walk bounds with the analyst's values (kept as res['automatic'])."""
    if not ov or all(ov.get(k) is None for k in ("delta_s", "walk_start_s", "walk_end_s")):
        return res
    res = {**res, "automatic": {k: res.get(k) for k in ("method", "delta", "t_stomp_start", "t_stomp_end", "drift_s")},
           "override_note": ov.get("note") or ""}
    if ov.get("delta_s") is not None:
        d = float(ov["delta_s"])
        res.update(delta=d, method="manual override", drift_s=None, rejected=[])
        if res.get("start_source") == "clap" and clap_start is not None:
            res["t_stomp_start"] = round(clap_start - d, 3)
        if res.get("end_source") == "clap" and clap_end is not None:
            res["t_stomp_end"] = round(clap_end - d, 3)
    for k, key in (("start", "walk_start_s"), ("end", "walk_end_s")):
        if ov.get(key) is not None:
            res[f"t_stomp_{k}"], res[f"{k}_source"] = float(ov[key]), "manual"
    logger.warning(f"Manual sync override applied: {describe(res)[0]}")
    return res


def stomp_candidates(acc_mag: pd.Series, fs: float, config=None) -> Dict:
    """Ranked stomp candidates in the start and end windows: {'start': [(t, height, strong)], 'end': [...], 'threshold'}."""
    config = config or SENSOR_CONFIG
    a = highpass_filter(acc_mag, cutoff=1.0, fs=fs)
    t, v = a.index.to_numpy(dtype=float), a.to_numpy()
    thr = float(v.mean() + config.stomp_threshold_multiplier * v.std())
    pk, _ = find_peaks(v, prominence=config.min_stomp_prominence, distance=max(1, int(0.5 * fs)))
    n = getattr(config, "stomp_max_candidates", 5)
    out = {"threshold": round(thr, 2)}
    for key, sel in (("start", t[pk] <= t[0] + config.stomp_search_window_start),
                     ("end", t[pk] >= t[-1] - config.stomp_search_window_end)):
        c = sorted(pk[sel], key=lambda i: -v[i])[:n]
        out[key] = [(round(float(t[i]), 3), round(float(v[i]), 2), bool(v[i] >= thr)) for i in c]
    out["t_first"], out["t_last"] = float(t[0]), float(t[-1])
    return out


def walk_onset(t: np.ndarray, x: np.ndarray, level: float, t_min: float = 0.0, frac: float = 0.5,
               hold: float = 4.0) -> Optional[float]:
    """First time >= t_min after which the activity x stays >= frac * level for `hold` seconds."""
    ok = x >= frac * level
    n = max(1, int(hold / float(np.median(np.diff(t)))))
    for i in np.where((t >= t_min) & ok)[0]:
        if ok[i:i + n].all():
            return float(t[i])
    return None


def imu_walk_onset(acc_mag: pd.Series, fs: float) -> Optional[float]:
    sd = acc_mag.rolling(max(1, int(fs)), center=True, min_periods=1).std()
    t, x = sd.index.to_numpy(dtype=float), sd.to_numpy()
    ref = (t > 40) & (t < 120)
    return walk_onset(t, x, float(np.median(x[ref]))) if ref.any() else None


def onset_delta(acc_mag: pd.Series, fs: float, video_onset: Optional[float], config=None) -> Optional[float]:
    """Coarse Delta from walking onsets (video - IMU), bias-corrected."""
    config = config or SENSOR_CONFIG
    t_imu = imu_walk_onset(acc_mag, fs)
    if video_onset is None or t_imu is None:
        return None
    return round(video_onset - t_imu + getattr(config, "onset_bias_s", 1.37), 2)


def resolve_anchors(cands: Dict, clap_start: Optional[float], clap_end: Optional[float], config=None,
                    delta_onset: Optional[float] = None, end_audio: Optional[List[float]] = None) -> Dict:
    """Choose the stomps and the offset Delta (video = sensor + Delta).

    end_audio: audio-only end-clap candidates (not visually confirmed, e.g. dark video); they can still complete the
    interval check, with the tighter tolerance stomp_pair_audio_tolerance_s.
    Returns t_stomp_start / t_stomp_end (sensor s, may be inferred from a clap), delta, method, drift_s,
    and per-anchor provenance ('stomp' detected / 'clap' inferred via Delta / 'recording edge').
    """
    config = config or SENSOR_CONFIG
    tol = getattr(config, "stomp_pair_tolerance_s", 0.25)
    atol = getattr(config, "stomp_pair_audio_tolerance_s", 0.10)
    otol = getattr(config, "onset_tolerance_s", 2.0)
    res = {"delta": None, "method": "none", "drift_s": None, "start_source": None, "end_source": None,
           "t_stomp_start": None, "t_stomp_end": None, "delta_onset": delta_onset, "rejected": [], "candidates": cands}
    strong = {k: [c for c in cands[k] if c[2]] for k in ("start", "end")}

    def onset_ok(d):
        return delta_onset is None or abs(d - delta_onset) <= otol

    ends = ([(clap_end, tol, "")] if clap_end is not None else []) + \
           [(a, atol, ", end clap from audio only") for a in (end_audio or []) if a != clap_end]
    if clap_start is not None and cands["start"] and cands["end"]:
        for c_end, t_ol, note in ends:
            target = c_end - clap_start
            best = min(product(cands["start"], cands["end"]), key=lambda p: abs((p[1][0] - p[0][0]) - target))
            resid = target - (best[1][0] - best[0][0])
            if abs(resid) <= t_ol and onset_ok(clap_start - best[0][0]):
                res.update(t_stomp_start=best[0][0], t_stomp_end=best[1][0], delta=clap_start - best[0][0],
                           method=f"two pairs (interval check{note})", drift_s=round(resid, 3),
                           start_source="stomp", end_source="stomp", clap_end_used=c_end)
                return res
        if clap_end is not None:
            logger.warning("No stomp pair matches the clap interval")

    start_ok = [c for c in strong["start"] if onset_ok(clap_start - c[0])] if clap_start is not None else []
    end_ok = [c for c in strong["end"] if onset_ok(clap_end - c[0])] if clap_end is not None else []
    for k, clap, lst in (("start", clap_start, start_ok), ("end", clap_end, end_ok)):
        if clap is not None and strong[k] and not lst and not (k == "end" and start_ok):
            res["rejected"].append(f"{k} pair (Delta {clap - strong[k][0][0]:+.2f} s) disagrees with the walking-onset "
                                   f"estimate {delta_onset:+.2f} s")
    if start_ok:
        s = start_ok[0][0]
        res.update(t_stomp_start=s, delta=clap_start - s, method="start pair", start_source="stomp")
    elif end_ok:
        e = end_ok[0][0]
        res.update(t_stomp_end=e, delta=clap_end - e, method="end pair", end_source="stomp")
    elif delta_onset is not None and (clap_start is not None or clap_end is not None):
        res.update(delta=delta_onset, method="walking onset (approximate, about +-1 s)")
    else:  # no usable pair: the walking segment from the strongest stomps alone, video not aligned
        if strong["start"]:
            res.update(t_stomp_start=strong["start"][0][0], start_source="stomp")
        if strong["end"]:
            res.update(t_stomp_end=strong["end"][0][0], end_source="stomp")

    d = res["delta"]
    if res["t_stomp_start"] is None:
        if d is not None and clap_start is not None and clap_start - d >= cands["t_first"]:
            res.update(t_stomp_start=round(clap_start - d, 3), start_source="clap")
        elif strong["start"] and d is None:
            res.update(t_stomp_start=strong["start"][0][0], start_source="stomp")
        else:
            res.update(t_stomp_start=cands["t_first"], start_source="recording edge")
    if res["t_stomp_end"] is None:
        if d is not None and clap_end is not None and clap_end - d <= cands["t_last"]:
            res.update(t_stomp_end=round(clap_end - d, 3), end_source="clap")
        elif strong["end"]:
            res.update(t_stomp_end=strong["end"][0][0], end_source="stomp")
        else:
            res.update(t_stomp_end=cands["t_last"], end_source="recording edge")
    if res["t_stomp_end"] <= res["t_stomp_start"]:
        res.update(t_stomp_end=cands["t_last"], end_source="recording edge")
    return res


def describe(res: Dict) -> List[str]:
    """Readable lines for logs and reports."""
    out = [f"anchor: {res['method']}" + (f", Delta = {res['delta']:+.3f} s" if res["delta"] is not None else ", video not aligned")]
    if res["drift_s"] is not None:
        out.append(f"interval check: stomp and clap intervals differ by {1000 * res['drift_s']:+.0f} ms")
    if res.get("delta_onset") is not None:
        out.append(f"walking-onset estimate of Delta: {res['delta_onset']:+.2f} s")
    out += [f"rejected: {r}" for r in res.get("rejected", [])]
    out.append(f"walk start {res['t_stomp_start']:.2f} s ({res['start_source']}), end {res['t_stomp_end']:.2f} s ({res['end_source']})")
    return out
