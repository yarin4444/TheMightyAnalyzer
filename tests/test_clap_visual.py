"""Visual clap check: the hands-meet time from optical-flow convergence, and audio candidates gated by it."""

import numpy as np

from walkability_analyzer.config import VideoConfig
from walkability_analyzer.video_processing.clap_visual import hand_convergence, hands_meet
from walkability_analyzer.video_processing.sync import pick_claps

FPS = 30.0


def _clip(contact_frame=20, n=36, shift=0.0):
    """Two textured 'forearms' slide in from the sides and stop when they touch; the scene drifts by `shift` px/frame."""
    rng = np.random.default_rng(0)
    tex = (rng.random((180, 400)) * 255).astype(np.uint8)
    bg = (rng.random((180, 800)) * 255).astype(np.uint8)
    frames = []
    for k in range(n):
        x = int(160 * min(k, contact_frame) / contact_frame)  # 0 -> 160 px, so the inner edges meet at x = 160
        off = int(round(shift * k))
        img = bg[:, 200 + off:520 + off].copy()
        img[40:140, :x] = tex[40:140, 160 - x:160]
        img[40:140, 320 - x:] = tex[40:140, 200:200 + x]
        frames.append((k / FPS, img))
    return frames


def test_hands_converging_at_the_sound_are_confirmed():
    times, conv, common = hand_convergence(_clip(contact_frame=20), FPS)
    res = hands_meet(times, conv, common, t_audio=20 / FPS, config=VideoConfig())
    assert res["confirmed"] and res["peak_convergence"] >= 0.15
    assert -0.35 <= res["t_hands"] - 20 / FPS <= 0.1


def test_sound_long_after_the_hands_met_is_not_confirmed():
    times, conv, common = hand_convergence(_clip(contact_frame=10, n=40), FPS)
    assert not hands_meet(times, conv, common, t_audio=1.2, config=VideoConfig())["confirmed"]


def test_camera_pan_alone_does_not_converge():
    times, conv, common = hand_convergence(_clip(contact_frame=1000, shift=4.0), FPS)  # hands never enter, scene pans
    assert not hands_meet(times, conv, common, t_audio=0.5, config=VideoConfig())["confirmed"]


def _energy():
    t = np.arange(0, 120, 0.01)
    e = np.full(t.size, 0.01)
    for tc, a in ((5.0, 3.0), (13.7, 1.0), (110.3, 1.0), (115.0, 2.0)):  # louder non-clap sounds in both windows
        e[int(round(tc / 0.01))] = a
    return t, e


def test_strongest_sound_without_visual_check():
    t, e = _energy()
    info = pick_claps(t, e, VideoConfig())
    assert abs(info["t_start"] - 5.0) < 0.02 and abs(info["t_end"] - 115.0) < 0.02


def test_visual_check_picks_the_sound_where_hands_meet():
    t, e = _energy()
    hands = (13.7, 110.3)
    confirm = lambda ta: {"confirmed": any(abs(ta - h) < 0.05 for h in hands), "t_hands": ta}  # noqa: E731
    info = pick_claps(t, e, VideoConfig(), confirm=confirm)
    assert abs(info["t_start"] - 13.7) < 0.02 and abs(info["t_end"] - 110.3) < 0.02
    assert info["start_visual_confirmed"] and len(info["start_visual_checks"]) == 2


def test_unconfirmed_clap_is_rejected_when_required():
    t, e = _energy()
    info = pick_claps(t, e, VideoConfig(clap_require_visual=True), confirm=lambda ta: {"confirmed": False})
    assert info["t_start"] is None and info["start_visual_confirmed"] is False
    info = pick_claps(t, e, VideoConfig(clap_require_visual=False), confirm=lambda ta: {"confirmed": False})
    assert abs(info["t_start"] - 5.0) < 0.02
