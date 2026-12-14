"""
Batch analysis of a pilot series: one folder per participant (iPhone CSV + GoPro video + Polar CSV).

    python scripts/run_pilot_batch.py "D:/<series>" --stage sync              # synchronization checks only (fast)
    python scripts/run_pilot_batch.py "D:/<series>" --stage analyze [--sam2]  # full pipeline + Walk Replay reports
    python scripts/run_pilot_batch.py "D:/<series>" --stage summary           # rebuild the summary tables only

Output (default output/<series name>/):
    <Pxx>/                       Walk Replay report, classic report, map, plots, candidate review sheet
    sync_check/<Pxx>/            sync_check.json / .png and frame sheets (scripts/verify_sync.py)
    series_summary.csv           one row per recording: data quality, synchronization, gait, candidate events
    series_candidates.csv        one row per GNSS-flagged candidate, with the automatic IMU check
"""

from __future__ import annotations

import argparse
import json
import logging
import re
import sys
import time
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s", stream=sys.stdout)
log = logging.getLogger("pilot_batch")


def recordings(series: Path, only: list[str] | None) -> list[Path]:
    from walkability_analyzer.io_utils import discover_routes
    return [p for p in discover_routes(series) if not only or p.name in only]


def stage_sync(folders, out: Path) -> None:
    import verify_sync
    for f in folders:
        t = time.time()
        try:
            verify_sync.run(f, out / "sync_check" / f.name)
            log.info(f"sync {f.name}: done in {time.time() - t:.0f} s")
        except Exception as e:  # keep going, the summary shows the failure
            log.error(f"sync {f.name} failed: {e}", exc_info=True)


def stage_analyze(folders, out: Path, sam2: bool) -> None:
    from walkability_analyzer.io_utils import load_route
    from walkability_analyzer.main import process_route
    import candidate_review_sheet

    det = None
    if sam2:
        from walkability_analyzer.config import VIDEO_CONFIG
        from walkability_analyzer.video_processing.sam2_detector import build_sam2_frame_analyzer
        det = build_sam2_frame_analyzer(points_per_side=VIDEO_CONFIG.sam2_points_per_side,
                                        max_input_width=VIDEO_CONFIG.sam2_input_max_width)
    for f in folders:
        t = time.time()
        try:
            process_route(load_route(f), out, process_video=True, sam2_detector=det)
            for rep in (out / f.name).glob("*_report.html"):
                candidate_review_sheet.build(rep, {}, "")
            log.info(f"analyze {f.name}: done in {(time.time() - t) / 60:.1f} min")
        except Exception as e:
            log.error(f"analyze {f.name} failed: {e}", exc_info=True)


def _report_data(rep: Path) -> dict | None:
    m = re.search(r'<script[^>]*id="walk-data"[^>]*>(.*?)</script>', rep.read_text(encoding="utf8"), re.S)
    return json.loads(m.group(1)) if m else None


def stage_summary(folders, out: Path) -> None:
    import candidate_review_sheet

    rows, cands = [], []
    for f in folders:
        r = {"recording": f.name}
        sc_path = out / "sync_check" / f.name / "sync_check.json"
        if sc_path.exists():
            s = json.loads(sc_path.read_text(encoding="utf8"))
            ip, v, p = s.get("iphone", {}), s.get("video", {}), s.get("polar") or {}
            c, an = v.get("claps") or {}, s.get("anchor") or {}
            r.update({
                "iphone_file": ip.get("file"), "start_wallclock": ip.get("start_wallclock"), "fs_hz": ip.get("fs_hz"),
                "phone_duration_s": ip.get("duration_s"), "gaps_over_50ms": ip.get("gaps_over_50ms"),
                "walk_start_s": ip.get("stomp_start_s"), "walk_start_source": ip.get("walk_start_source"),
                "walk_end_s": ip.get("stomp_end_s"), "walk_end_source": ip.get("walk_end_source"),
                "video_file": v.get("file"), "video_duration_s": c.get("duration_s"),
                "clap_start_s": c.get("t_start"), "clap_start_visual": c.get("start_visual_confirmed"),
                "clap_start_audio_candidates": len(c.get("start_visual_checks") or []),
                "clap_end_s": c.get("t_end"), "clap_end_visual": c.get("end_visual_confirmed"),
                "sync_method": an.get("method"), "delta_s": an.get("delta") if an.get("delta") is None else round(an["delta"], 3),
                "pair_interval_residual_ms": _ms(an.get("drift_s")), "delta_walking_onset_s": an.get("delta_onset"),
                "rejected_anchors": "; ".join(an.get("rejected") or []),
                "phone_covers_end_clap": v.get("phone_covers_end_clap"),
                "polar_file": p.get("file"), "polar_offset_s": p.get("offset_s"), "polar_hrv": p.get("hrv_mode"),
                "polar_speed_best_lag_s": (p.get("speed_check") or {}).get("best_lag_s"),
                "polar_speed_r0": (p.get("speed_check") or {}).get("r_at_zero"),
                "polar_speed_rbest": (p.get("speed_check") or {}).get("r_best"),
            })
        reps = sorted((out / f.name).glob("*_report.html"))
        d = _report_data(reps[0]) if reps else None
        if d:
            sm, ev = d["summary"], d["events"]
            cl = candidate_review_sheet.candidates(d)
            r.update({
                "walk_t0_s": d["meta"]["t0"], "walk_t1_s": d["meta"]["t1"], "walk_duration_s": d["meta"]["duration_s"],
                "distance_m": sm.get("distance_m"), "distance_haversine_m": sm.get("distance_haversine_m"),
                "mean_speed_ms": sm.get("mean_speed"), "mean_cadence_spm": sm.get("mean_cadence"),
                "spectral_cadence_spm": sm.get("spectral_cadence"), "candidate_steps": sm.get("steps"),
                "gps_hacc_median_m": d["sources"]["gps"].get("hacc_median"),
                "stops_imu_supported": sm.get("stops"), "stop_fraction_pct": sm.get("stop_fraction"),
                "gnss_candidates": len(cl),
                "imu_supported": sum(c["supported"] for c in cl),
                "imu_supported_rms_only": sum(c["basis"] == "RMS only" for c in cl),
                "imu_not_supported": sum(not c["supported"] for c in cl),
                "hr_spikes": sum(e["type"] == "hr_spike" for e in ev),
                "hr_mean": sm.get("hr_mean"), "hr_baseline": sm.get("hr_baseline"),
                "video_annotations": sum(e["type"] == "video" for e in ev),
                "owi": sm.get("owi"), "warnings": len(d["warnings"]),
            })
            delta = (d["sources"]["gopro"].get("sync") or {}).get("delta_s")
            for c in cl:
                cands.append({"recording": f.name, "kind": c["kind"], "sensor_t_s": round(c["t"], 1),
                              "video_t_s": round(c["t"] + delta, 1) if delta is not None else None,
                              "gnss_speed_ms": c["speed"], "imu_step_rate_pct": c["step_rate_pct"],
                              "imu_rms_pct": c["rms_pct"], "imu_check": f"supported ({c['basis']})" if c["supported"] else "not supported",
                              "analyst_class": "", "notes": ""})
        rows.append(r)
    pd.DataFrame(rows).to_csv(out / "series_summary.csv", index=False, encoding="utf-8-sig")
    pd.DataFrame(cands).to_csv(out / "series_candidates.csv", index=False, encoding="utf-8-sig")
    log.info(f"summary: {len(rows)} recordings, {len(cands)} candidates -> {out}")


def _ms(x):
    return None if x is None else round(1000 * x)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("series", type=Path)
    ap.add_argument("--output", type=Path)
    ap.add_argument("--stage", choices=["sync", "analyze", "summary", "all"], default="all")
    ap.add_argument("--sam2", action="store_true", help="SAM2 video analysis (about 30 min per recording on CPU)")
    ap.add_argument("--only", nargs="*", help="recording folder names, e.g. P01 P02")
    a = ap.parse_args()
    out = a.output or ROOT / "output" / "or_yarden_pilot"
    folders = recordings(a.series, a.only)
    log.info(f"{len(folders)} recordings: {[f.name for f in folders]}")
    if a.stage in ("sync", "all"):
        stage_sync(folders, out)
    if a.stage in ("analyze", "all"):
        stage_analyze(folders, out, a.sam2)
    stage_summary(recordings(a.series, a.only), out)


if __name__ == "__main__":
    main()
