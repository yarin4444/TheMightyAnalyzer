"""Stomp-clap anchors: pair matching by interval, single-pair checks against the walking onset, onset fallback."""

from walkability_analyzer.config import SensorConfig
from walkability_analyzer.sensor_processing.anchors import apply_override, load_override, resolve_anchors, save_override

CFG = SensorConfig()


def _cands(start, end, t_last=700.0):
    return {"start": start, "end": end, "threshold": 9.0, "t_first": 0.0, "t_last": t_last}


def test_two_pairs_pick_the_stomps_whose_interval_matches_the_claps():
    # strongest start peak (3.1) is not the stomp: only 11.23 -> 727.26 matches the clap interval
    c = _cands([(3.1, 9.2, True), (11.23, 8.7, True)], [(727.26, 12.1, True), (722.9, 8.8, True)], 747.0)
    r = resolve_anchors(c, 16.40, 16.40 + 716.03 + 0.03, CFG)
    assert r["method"].startswith("two pairs") and r["t_stomp_start"] == 11.23
    assert abs(r["delta"] - 5.17) < 0.01 and abs(r["drift_s"] - 0.03) < 1e-6


def test_single_pair_rejected_when_it_contradicts_the_walking_onset():
    c = _cands([], [(770.6, 8.4, True)], 777.7)
    r = resolve_anchors(c, 11.85, 786.83, CFG, delta_onset=7.66)
    assert r["method"].startswith("walking onset") and r["delta"] == 7.66 and r["rejected"]
    assert r["start_source"] == "clap" and abs(r["t_stomp_start"] - (11.85 - 7.66)) < 1e-6


def test_start_pair_consistent_with_onset_is_kept():
    c = _cands([(3.59, 10.2, True)], [(746.8, 14.3, True)], 761.7)
    r = resolve_anchors(c, 13.68, 777.29, CFG, delta_onset=10.9)
    assert r["method"] == "start pair" and abs(r["delta"] - 10.09) < 0.01
    assert r["end_source"] == "stomp"  # end clap falls after the phone stopped


def test_audio_only_end_clap_completes_the_interval_check_with_tight_tolerance():
    c = _cands([(7.57, 15.2, True)], [(718.385, 17.1, True), (701.0, 10.3, True)], 722.3)
    r = resolve_anchors(c, 15.62, None, CFG, delta_onset=8.54, end_audio=[726.45])
    assert r["method"] == "two pairs (interval check, end clap from audio only)" and abs(r["drift_s"]) <= 0.1
    r = resolve_anchors(c, 15.62, None, CFG, delta_onset=8.54, end_audio=[726.55])  # 0.1 s off: not accepted
    assert r["method"] == "start pair"


def test_manual_override_replaces_delta_and_keeps_the_automatic_result(tmp_path):
    c = _cands([], [], 777.7)
    auto = resolve_anchors(c, 11.85, None, CFG, delta_onset=7.66)
    save_override(tmp_path, 7.2, None, 770.0, note="clap frame read by hand")
    r = apply_override(auto, load_override(tmp_path), 11.85, None)
    assert r["method"] == "manual override" and r["delta"] == 7.2
    assert abs(r["t_stomp_start"] - (11.85 - 7.2)) < 1e-6 and r["start_source"] == "clap"
    assert r["t_stomp_end"] == 770.0 and r["end_source"] == "manual"
    assert r["automatic"]["delta"] == 7.66 and r["override_note"] == "clap frame read by hand"
    assert apply_override(auto, load_override(tmp_path / "none")) is auto


def test_no_clap_no_alignment():
    c = _cands([(6.0, 20.0, True)], [(690.0, 15.0, True)])
    r = resolve_anchors(c, None, None, CFG)
    assert r["delta"] is None and r["t_stomp_start"] == 6.0 and r["t_stomp_end"] == 690.0

