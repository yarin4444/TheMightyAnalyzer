"""
Pluggable per-frame detectors for video analysis.
Each detector receives a BGR frame (np.ndarray) and returns Dict[str, float].
Add new detectors here and include them in DEFAULT_DETECTORS to activate them.
"""
from __future__ import annotations

from typing import Callable, Dict, List

import cv2
import numpy as np

FrameDetector = Callable[[np.ndarray], Dict[str, float]]


def brightness_detector(frame: np.ndarray) -> Dict[str, float]:
    """Score overall frame brightness on a 1–10 scale."""
    gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
    raw = float(gray.mean())
    score = round(1.0 + 9.0 * (raw / 255.0), 2)
    return {"brightness_score": score}


def crosswalk_detector(frame: np.ndarray) -> Dict[str, float]:
    """Zebra crossing on the ground ahead: >= 3 wide white bands alternating with dark bands.

    Ground region = lower 45 % of the frame, central 70 % of the width (chest camera). A row is 'white' when at least
    half of it is bright and unsaturated paint, 'dark' when less than a fifth is. The earlier colour + Hough-line rule
    fired on 80 % of the P04 frames (sunlit pavement, walls, kerbs); this band test needs the stripe rhythm itself.
    """
    h, w = frame.shape[:2]
    roi = frame[int(0.55 * h):, int(0.15 * w):int(0.85 * w)]
    roi = cv2.resize(roi, (240, max(8, int(240 * roi.shape[0] / roi.shape[1]))), interpolation=cv2.INTER_AREA)
    hsv = cv2.cvtColor(roi, cv2.COLOR_BGR2HSV)
    v_thr = max(170.0, float(np.percentile(hsv[..., 2], 80)))
    white = (hsv[..., 2] >= v_thr) & (hsv[..., 1] <= 45)
    frac = white.mean(axis=1)
    state = np.where(frac >= 0.5, 1, np.where(frac <= 0.2, -1, 0))
    bands, prev, run = [], 0, 0
    for s in state:  # run-length bands of white (1) and dark (-1), ignoring ambiguous rows
        if s == 0:
            continue
        if s == prev:
            run += 1
        else:
            if prev and run >= 2:
                bands.append(prev)
            prev, run = s, 1
    if prev and run >= 2:
        bands.append(prev)
    alternations = sum(1 for a, b in zip(bands, bands[1:]) if a != b)
    n_white = sum(1 for b in bands if b == 1)
    conf = round(min(1.0, min(n_white, alternations / 2) / 3.0), 3)
    return {"crosswalk_confidence": conf, "crosswalk_detected": int(n_white >= 3 and alternations >= 5)}


def crowd_detector(frame: np.ndarray, _subtractor_cache: dict = {}) -> Dict[str, float]:
    """Estimate crowd/moving-object count using MOG2 background subtraction."""
    key = frame.shape
    if key not in _subtractor_cache:
        _subtractor_cache[key] = cv2.createBackgroundSubtractorMOG2(
            history=200, varThreshold=50, detectShadows=True,
        )
    sub = _subtractor_cache[key]
    fg_mask = sub.apply(frame)
    fg_mask[fg_mask == 127] = 0  # remove shadows
    contours, _ = cv2.findContours(fg_mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    people = [c for c in contours if cv2.contourArea(c) > 500]
    return {"crowd_count": float(len(people))}


def surface_roughness_detector(frame: np.ndarray) -> Dict[str, float]:
    """Estimate pavement roughness from the bottom half of the frame (1–10 scale)."""
    gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
    roi = gray[gray.shape[0] // 2:, :]
    lap_var = float(cv2.Laplacian(roi, cv2.CV_64F).var())
    score = round(min(10.0, 1.0 + 9.0 * (lap_var / 500.0)), 2)
    return {"surface_roughness_score": score}


DEFAULT_DETECTORS: List[FrameDetector] = [
    brightness_detector,
    crosswalk_detector,
    crowd_detector,
    surface_roughness_detector,
]
