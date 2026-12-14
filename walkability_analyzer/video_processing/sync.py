"""
Video-sensor synchronization using audio clap detection.
"""

import logging
from pathlib import Path
from typing import Optional, Tuple

import cv2
import numpy as np
from scipy.signal import butter, find_peaks, sosfiltfilt

from walkability_analyzer.config import VIDEO_CONFIG
from walkability_analyzer.data_structures import TimeSync

logger = logging.getLogger(__name__)

# Try to import audio libraries (they might not be installed)
try:
    import librosa
    LIBROSA_AVAILABLE = True
except ImportError:
    LIBROSA_AVAILABLE = False
    logger.warning("librosa not available, audio-based clap detection will be limited")


def _extract_audio_pyav(video_path: Path) -> Tuple[np.ndarray, int]:
    """Mono audio at the native sample rate, decoded with PyAV (thesis Section 4.4 / Table 5)."""
    import av

    with av.open(str(video_path)) as container:
        stream = container.streams.audio[0]
        sr = stream.codec_context.sample_rate
        resampler = av.AudioResampler(format="flt", layout="mono", rate=sr)
        chunks = []
        for frame in container.decode(stream):
            for out in resampler.resample(frame):
                chunks.append(out.to_ndarray().reshape(-1))
    return np.concatenate(chunks).astype(np.float32), int(sr)


def extract_audio_from_video(video_path: Path) -> Optional[Tuple[np.ndarray, int]]:
    """Extract audio track from video file.
    
    Args:
        video_path: Path to video file
        
    Returns:
        Tuple of (audio_signal, sample_rate) or None if extraction fails
    """
    try:
        audio, sr = _extract_audio_pyav(video_path)
        logger.info(f"Extracted audio (PyAV): {len(audio)} samples at {sr} Hz")
        return audio, sr
    except Exception as e:
        logger.warning(f"PyAV audio extraction failed for {video_path}: {e}")

    if not LIBROSA_AVAILABLE:
        logger.warning("librosa not available, cannot extract audio")
        return None
    
    try:
        # Load audio from video file
        audio, sr = librosa.load(str(video_path), sr=None, mono=True)
        logger.info(f"Extracted audio: {len(audio)} samples at {sr} Hz")
        return audio, sr
    except Exception as e:
        logger.error(f"Failed to extract audio from {video_path}: {e}")
        return None


def detect_claps(
    video_path: Path,
    config: Optional[object] = None
) -> Tuple[Optional[float], Optional[float]]:
    """Detect start and end claps in video audio; returns (t_clap_start, t_clap_end) in video seconds."""
    info = detect_claps_detailed(video_path, config)
    return info["t_start"], info["t_end"]


def clap_energy(audio: np.ndarray, sr: int, highpass_hz: float = 0.0) -> Tuple[np.ndarray, np.ndarray]:
    """Short-time RMS energy (thesis Section 4.2): E[m] = sqrt(1/L sum x^2[mH+n]), t = mH/fa, L = 25 ms, H = 10 ms."""
    if highpass_hz and highpass_hz < sr / 2:
        sos = butter(4, highpass_hz, "high", fs=sr, output="sos")
        audio = sosfiltfilt(sos, audio)
    frame_length = int(0.025 * sr)
    hop_length = int(0.010 * sr)
    n_frames = max(0, (len(audio) - frame_length) // hop_length + 1)
    sq = np.concatenate([[0.0], np.cumsum(np.asarray(audio, dtype=np.float64) ** 2)])
    starts = np.arange(n_frames) * hop_length
    return starts / sr, np.sqrt((sq[starts + frame_length] - sq[starts]) / frame_length)


def detect_claps_detailed(video_path: Path, config: Optional[object] = None) -> dict:
    """Clap detection with diagnostics.

    Within each search window the energy peaks above mu_E + k*sigma_E of the whole (high-passed) recording are
    clap candidates, strongest first. Street noise is mostly low-frequency, so the high-pass makes the clap the
    dominant transient (verified on P04: claps at 13.68 s and 777.29 s). With ``clap_visual_check`` a candidate is
    accepted only when the hands come together in the video at the time of the sound (clap_visual.py).
    """
    if config is None:
        config = VIDEO_CONFIG
    info = {"t_start": None, "t_end": None, "method": "audio", "start_in_window": False, "end_in_window": False}

    audio_data = extract_audio_from_video(video_path)
    if audio_data is None:
        logger.warning("Audio extraction failed, using video-based approximation")
        info["t_start"], info["t_end"] = _detect_claps_from_video_frames(video_path, config)
        info["method"] = "video-frame fallback"
        return info

    audio, sr = audio_data
    hp = getattr(config, "clap_highpass_hz", 0.0)
    time, energy = clap_energy(audio, sr, hp)
    if len(energy) == 0:
        return info
    info["highpass_hz"] = hp
    confirm = None
    if getattr(config, "clap_visual_check", False):
        from walkability_analyzer.video_processing.clap_visual import visual_clap_check

        def confirm(t):
            return visual_clap_check(video_path, t, config)
    return pick_claps(time, energy, config, info, confirm=confirm)


def pick_claps(time: np.ndarray, energy: np.ndarray, config, info: Optional[dict] = None, confirm=None) -> dict:
    """Clap per search window from the energy peaks above mu_E + k*sigma_E of the whole recording.

    Without ``confirm`` the strongest peak is taken. With ``confirm(t) -> dict(confirmed=...)`` the candidates are
    checked strongest first and the first visually confirmed one is taken.
    """
    info = info if info is not None else {"t_start": None, "t_end": None, "start_in_window": False, "end_in_window": False}
    threshold = energy.mean() + config.clap_energy_threshold_multiplier * energy.std()
    info.update(threshold=float(threshold), duration_s=float(time[-1]))

    skip = getattr(config, "clap_skip_initial_s", 0.0)
    hop = float(np.median(np.diff(time))) if len(time) > 1 else 0.01
    peaks, _ = find_peaks(np.r_[0.0, energy, 0.0], height=threshold, distance=max(1, int(round(0.3 / hop))))
    peaks = peaks - 1
    n_max = getattr(config, "clap_max_candidates", 5)
    require = confirm is not None and getattr(config, "clap_require_visual", True)

    for key, win_mask in (("start", (time >= skip) & (time < config.clap_search_window_start)),
                          ("end", time > time[-1] - config.clap_search_window_end)):
        win_len = config.clap_search_window_start if key == "start" else config.clap_search_window_end
        cands = sorted(peaks[win_mask[peaks]], key=lambda i: -energy[i])[:n_max]
        in_window = bool(len(cands))
        info[f"{key}_audio_candidates"] = [round(float(time[i]), 3) for i in cands]
        if not cands and len(peaks):
            cands = [peaks[0] if key == "start" else peaks[-1]]
            logger.warning(f"{key.capitalize()} clap not found in its {win_len:.0f} s search window, "
                           f"using the {'first' if key == 'start' else 'last'} peak above threshold")
        chosen, checks = None, []
        for i in cands:
            if confirm is None:
                chosen = i
                break
            chk = confirm(float(time[i]))
            chk["energy_ratio"] = round(float(energy[i] / threshold), 2)
            checks.append(chk)
            if chk.get("confirmed"):
                chosen = i
                break
        if confirm is not None:
            info[f"{key}_visual_checks"] = checks
            info[f"{key}_visual_confirmed"] = chosen is not None
            if chosen is not None:
                info[f"{key}_visual"] = checks[-1]
            elif cands:
                logger.warning(f"{key.capitalize()} clap: none of {len(cands)} audio candidate(s) coincides with the hands "
                               f"meeting in the video{' - clap rejected' if require else ' - using the strongest sound'}")
                if not require:
                    chosen = cands[0]
        if chosen is not None:
            info[f"t_{key}"] = float(time[chosen])
            info[f"{key}_in_window"] = in_window
            info[f"{key}_energy_ratio"] = float(energy[chosen] / threshold)

    if info["t_start"] is None:
        logger.warning("Start clap not detected" + (" (no visually confirmed candidate)" if require else ""))
        return info
    end = f"{info['t_end']:.2f}s" if info["t_end"] is not None else "none"
    logger.info(f"Detected claps: start={info['t_start']:.2f}s, end={end} "
                f"(high-pass {info.get('highpass_hz', 0):.0f} Hz, threshold {threshold:.4f}"
                f"{', visually confirmed' if confirm is not None else ''})")
    return info


def _detect_claps_from_video_frames(
    video_path: Path,
    config: object
) -> Tuple[Optional[float], Optional[float]]:
    """Fallback: detect claps from video frames (looking for sudden brightness changes).
    
    This is a simple heuristic and not as reliable as audio-based detection.
    
    Args:
        video_path: Path to video file
        config: VideoConfig object
        
    Returns:
        Tuple of (t_clap_start, t_clap_end) or (None, None)
    """
    try:
        cap = cv2.VideoCapture(str(video_path))
        fps = cap.get(cv2.CAP_PROP_FPS)
        total_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
        
        # Sample frames and compute brightness changes
        brightness_changes = []
        prev_brightness = None
        
        frame_idx = 0
        while True:
            ret, frame = cap.read()
            if not ret:
                break
            
            # Compute frame brightness
            gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
            brightness = gray.mean()
            
            if prev_brightness is not None:
                change = abs(brightness - prev_brightness)
                brightness_changes.append((frame_idx / fps, change))
            
            prev_brightness = brightness
            frame_idx += 1
        
        cap.release()
        
        if not brightness_changes:
            return None, None
        
        # Find large brightness changes (claps might cause a flash or hand movement)
        changes = np.array([c[1] for c in brightness_changes])
        times = np.array([c[0] for c in brightness_changes])
        
        threshold = changes.mean() + 2 * changes.std()
        peaks = np.where(changes > threshold)[0]
        
        if len(peaks) < 2:
            return None, None
        
        t_start = times[peaks[0]]
        t_end = times[peaks[-1]]
        
        logger.info(f"Detected claps from video frames: start={t_start:.2f}s, end={t_end:.2f}s")
        
        return t_start, t_end
        
    except Exception as e:
        logger.error(f"Failed to detect claps from video frames: {e}")
        return None, None


def video_walk_onset(video_path: Path, t_after: float = 0.0, t_max: float = 70.0) -> Optional[float]:
    """Time the camera wearer starts walking after t_after: median optical flow (5 frames/s, 160 px wide) rises
    to half its walking level (40-70 s) and stays there for 4 s."""
    import av
    from walkability_analyzer.sensor_processing.anchors import walk_onset

    ts, ms = [], []
    try:
        with av.open(str(video_path)) as c:
            s = c.streams.video[0]
            prev, nxt = None, 0.0
            for fr in c.decode(s):
                t = float(fr.pts * s.time_base)
                if t < nxt:
                    continue
                if t > t_max:
                    break
                g = cv2.resize(fr.to_ndarray(format="gray"), (160, 90), interpolation=cv2.INTER_AREA)
                if prev is not None:
                    f = cv2.calcOpticalFlowFarneback(prev, g, None, 0.5, 2, 9, 2, 5, 1.1, 0)
                    ts.append(t)
                    ms.append(float(np.median(np.hypot(f[..., 0], f[..., 1]))))
                prev, nxt = g, t + 0.2
    except Exception as e:
        logger.warning(f"Video walking onset failed: {e}")
        return None
    t, m = np.array(ts), np.convolve(ms, np.ones(5) / 5, mode="same")
    ref = (t > 40) & (t < t_max)
    return walk_onset(t, m, float(np.median(m[ref])), t_min=t_after) if ref.any() else None


def create_time_sync(
    t_clap_start_video: float,
    t_clap_end_video: float,
    t_stomp_start_sensor: float,
    t_stomp_end_sensor: float
) -> TimeSync:
    """Create a time synchronization object between video and sensor timelines.
    
    Linear mapping: t_sensor = a * t_video + b
    
    Args:
        t_clap_start_video: Start clap time in video (seconds)
        t_clap_end_video: End clap time in video (seconds)
        t_stomp_start_sensor: Start stomp time in sensor (seconds)
        t_stomp_end_sensor: End stomp time in sensor (seconds)
        
    Returns:
        TimeSync object
    """
    # Thesis Section 4.2: a single confirmed start anchor with alpha = 1 (offset only). The end clap is not
    # reliable (footstep transients, video chapters that end before the walk), so the two-anchor slope is
    # only logged as a clock-drift diagnostic.
    b = t_stomp_start_sensor - t_clap_start_video
    if t_clap_end_video != t_clap_start_video:
        a_two = (t_stomp_end_sensor - t_stomp_start_sensor) / (t_clap_end_video - t_clap_start_video)
        logger.info(f"Two-anchor slope (diagnostic only, not used): {a_two:.4f}")

    logger.info(f"Created time sync: t_sensor = t_video + {b:.2f}  (video offset Δ = {-b:.2f} s)")

    return TimeSync(a=1.0, b=b)
