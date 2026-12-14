"""Visual confirmation of the start/end clap in the chest-camera video.

In the egocentric view both forearms enter the frame and move toward each other until the hands meet. Dense
optical flow (Farnebäck) is split by a vertical line, and the horizontal convergence
    c = (mean u of moving pixels left of the line - mean u right of the line) / W * fps   [frame widths / s]
is maximized over candidate lines (the hands rarely meet at the image centre). The common motion
    m = |mean u left + mean u right| / 2 / W * fps
measures how much the whole camera moves sideways at the same time.

A sound is confirmed as a clap when, in a short window around it (0.35 s before to 0.1 s after), the peak
convergence is at least 0.15 frame widths / s and the common motion is below 0.6 of that peak, i.e. the hands
approach each other while the camera itself is steady. Walking gives c < 0 (forward motion expands the image).
Calibration on the Or and Yarden pilot (12 recordings): 16 real claps peaked at 0.20-1.22 with common/peak <= 0.48,
walking samples peaked at -0.06 to -0.44, and phone handling had common/peak = 0.81.
Hand-landmark models (MediaPipe) detect hands in fewer than 5 % of the clap frames in this viewpoint (sleeves,
partial hands at the frame edge, back-light), which is why a motion cue is used.
"""

import logging
from pathlib import Path
from typing import Dict, List, Tuple

import cv2
import numpy as np

logger = logging.getLogger(__name__)

_WIDTH = 320
_SPLITS = np.linspace(0.3, 0.7, 9)
_MIN_SIDE_MOVING = 0.15


def _gray_frames(video_path: Path, t0: float, t1: float) -> Tuple[List[Tuple[float, np.ndarray]], float]:
    import av

    out = []
    with av.open(str(video_path)) as c:
        s = c.streams.video[0]
        fps = float(s.average_rate or 30.0)
        c.seek(int(max(0.0, t0 - 1.0) / s.time_base), stream=s, backward=True)
        for fr in c.decode(s):
            t = float(fr.pts * s.time_base)
            if t < t0:
                continue
            if t > t1:
                break
            g = fr.to_ndarray(format="gray")
            h = int(round(g.shape[0] * _WIDTH / g.shape[1]))
            out.append((t, cv2.resize(g, (_WIDTH, h), interpolation=cv2.INTER_AREA)))
    return out, fps


def hand_convergence(frames: List[Tuple[float, np.ndarray]], fps: float) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Per consecutive frame pair: time of the second frame, convergence and common motion (frame widths / s).

    NaN where one side of every split line has too little motion."""
    mag_thr = 0.1 * _WIDTH / fps  # 0.1 frame widths / s
    times, conv, common = [], [], []
    for (_, a), (tb, b) in zip(frames, frames[1:]):
        flow = cv2.calcOpticalFlowFarneback(a, b, None, 0.5, 3, 21, 3, 5, 1.1, 0)
        u = flow[..., 0]
        moving = np.hypot(u, flow[..., 1]) > mag_thr
        best, best_m = np.nan, np.nan
        for xs in _SPLITS:
            x = int(_WIDTH * xs)
            left, right = moving[:, :x], moving[:, x:]
            if left.mean() < _MIN_SIDE_MOVING or right.mean() < _MIN_SIDE_MOVING:
                continue
            ul, ur = u[:, :x][left].mean(), u[:, x:][right].mean()
            c = (ul - ur) / _WIDTH * fps
            if np.isnan(best) or c > best:
                best, best_m = c, abs(ul + ur) / 2 / _WIDTH * fps
        times.append(tb)
        conv.append(best)
        common.append(best_m)
    return np.array(times), np.array(conv), np.array(common)


def hands_meet(times: np.ndarray, conv: np.ndarray, common: np.ndarray, t_audio: float, config) -> Dict:
    """Peak hand convergence in the window around t_audio and whether it qualifies as a clap."""
    before = getattr(config, "clap_visual_window_before_s", 0.35)
    after = getattr(config, "clap_visual_window_after_s", 0.10)
    min_conv = getattr(config, "clap_visual_min_convergence", 0.15)
    max_common = getattr(config, "clap_visual_max_common_ratio", 0.6)
    w = (times >= t_audio - before) & (times <= t_audio + after) & np.isfinite(conv)
    if not w.any():
        return {"t_hands": None, "peak_convergence": None, "common_ratio": None, "confirmed": False}
    i = np.where(w)[0][np.argmax(conv[w])]
    peak, ratio = float(conv[i]), float(common[i] / max(conv[i], 1e-6)) if conv[i] > 0 else None
    return {"t_hands": float(times[i]), "peak_convergence": round(peak, 3),
            "common_ratio": None if ratio is None else round(ratio, 3),
            "confirmed": bool(peak >= min_conv and ratio is not None and ratio <= max_common)}


def visual_clap_check(video_path: Path, t_audio: float, config) -> Dict:
    """Does the sound at t_audio coincide with the two hands coming together in the video?"""
    res = {"t_audio": float(t_audio), "t_hands": None, "lag_s": None, "peak_convergence": None, "confirmed": False}
    try:
        frames, fps = _gray_frames(video_path, t_audio - 0.6, t_audio + 0.3)
    except Exception as e:  # unreadable video stream
        logger.warning(f"Visual clap check failed at {t_audio:.2f} s: {e}")
        res["error"] = str(e)
        return res
    if len(frames) < 3:
        return res
    times, conv, common = hand_convergence(frames, fps)
    res.update(hands_meet(times, conv, common, t_audio, config))
    if res["t_hands"] is not None:
        res["lag_s"] = round(res["t_audio"] - res["t_hands"], 3)
    return res
