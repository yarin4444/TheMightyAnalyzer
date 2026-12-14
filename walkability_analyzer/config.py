"""
Configuration constants and default values for the walkability analyzer.
"""

from dataclasses import dataclass
from typing import Dict


# Column name mappings for sensor CSV files
DEFAULT_COLUMN_MAPPING = {
    "timestamp": ["timestamp", "time", "Time", "Timestamp"],
    "accel_x": ["accel_x", "AccelerationX", "ax", "Acceleration x (m/s^2)", "Acceleration x", "Acceleration_X_1", "Acceleration X_1"],
    "accel_y": ["accel_y", "AccelerationY", "ay", "Acceleration y (m/s^2)", "Acceleration y", "Acceleration_Y_1", "Acceleration Y_1"],
    "accel_z": ["accel_z", "AccelerationZ", "az", "Acceleration z (m/s^2)", "Acceleration z", "Acceleration_Z_1", "Acceleration Z_1"],
    "gyro_x": ["gyro_x", "GyroscopeX", "gx", "Gyroscope x (rad/s)", "Gyroscope x", "AngularVelocity_X_2", "AngularVelocity X_2"],
    "gyro_y": ["gyro_y", "GyroscopeY", "gy", "Gyroscope y (rad/s)", "Gyroscope y", "AngularVelocity_Y_2", "AngularVelocity Y_2"],
    "gyro_z": ["gyro_z", "GyroscopeZ", "gz", "Gyroscope z (rad/s)", "Gyroscope z", "AngularVelocity_Z_2", "AngularVelocity Z_2"],
    "latitude": ["latitude", "Latitude", "lat"],
    "longitude": ["longitude", "Longitude", "lon", "lng"],
    "altitude": ["altitude", "Altitude", "alt"],
    "speed": ["speed", "Speed", "gps_speed"],
    "course": ["course", "Course", "heading", "Heading"],
}


@dataclass
class SensorConfig:
    """Configuration for sensor data processing."""
    
    # Stomp detection parameters
    stomp_search_window_start: float = 30.0  # seconds from start (pilot stomps at 3-14 s)
    stomp_search_window_end: float = 30.0  # seconds from end
    stomp_threshold_multiplier: float = 3.0  # N * std above mean
    min_stomp_prominence: float = 5.0  # minimum peak prominence
    stomp_max_candidates: int = 5  # per window, strongest first
    stomp_pair_tolerance_s: float = 0.15  # |clap interval - stomp interval| for a verified two-pair alignment (pilot: -3..139 ms)
    stomp_pair_audio_tolerance_s: float = 0.05  # same, when the end clap is heard but not visually confirmed (pilot: 10, 13 ms)
    onset_bias_s: float = 1.37  # Delta - (video walking onset - IMU walking onset), pilot mean (SD 0.53 s)
    onset_tolerance_s: float = 2.0  # single-pair anchors further than this from the onset estimate are rejected
    
    # Step detection parameters
    step_peak_distance: float = 0.3  # minimum seconds between steps
    step_threshold_multiplier: float = 1.5  # N * std above mean
    
    # Weird segment detection
    stop_speed_threshold: float = 0.3  # m/s
    stop_min_duration: float = 2.0  # seconds
    speed_change_threshold: float = 1.0  # m/s change within speed_change_window_s
    speed_change_window_s: float = 1.0  # seconds (time-based; GPS is resampled to 100 Hz)
    window_size: int = 10  # samples for sliding window
    
    # GPS processing
    gps_interpolation_limit: int = 5  # max consecutive missing GPS points to interpolate
    distance_method: str = "speed"  # "speed" (trapezoidal integral of speed) or "haversine" (sum of fix distances)

    # Orientation-invariant gait processing (thesis Section 4.1.1)
    step_method: str = "vertical"  # "vertical" (gravity-projected, band-passed) or "magnitude" (legacy detect_steps)
    gravity_cutoff_hz: float = 0.3
    gait_band_low_hz: float = 0.5
    gait_band_high_hz: float = 3.0
    step_prominence_k: float = 0.5  # minimum peak prominence in std of the band-passed signal
    stride_min_interval: float = 0.6  # seconds between gyroscope stride peaks
    welch_window_s: float = 10.0

    # GPS-speed reductions and IMU confirmation (thesis Section 4.5)
    slowdown_median_window_s: float = 2.0
    slowdown_rel_threshold: float = 0.7  # local minimum <= 0.7 x segment mean speed
    slowdown_min_separation_s: float = 5.0
    slowdown_edge_margin_s: float = 10.0  # ignore stops/slowdowns this close to the walk start/end (protocol pause; pilot: up to 9 s)
    slowdown_confirm_window_s: float = 3.0  # +- window for IMU step rate / RMS
    slowdown_confirm_ratio: float = 0.8  # confirmed if IMU step rate <= 0.8 x segment rate
    slowdown_confirm_rms_ratio: float = 0.7  # ... or vertical-acceleration RMS <= 0.7 x segment RMS
    

@dataclass
class VideoConfig:
    """Configuration for video processing."""
    
    # Clap detection parameters
    clap_energy_threshold_multiplier: float = 5.0  # N * std above mean
    clap_search_window_start: float = 30.0  # seconds from start (P04: clap at 13.7 s)
    clap_search_window_end: float = 30.0  # seconds from end
    clap_highpass_hz: float = 2000.0  # claps are broadband; removes traffic/wind energy (0 = off)
    clap_skip_initial_s: float = 1.0  # ignore the camera start beep
    clap_max_candidates: int = 5  # audio peaks per window checked against the video, strongest first
    clap_visual_check: bool = True  # the sound must coincide with the hands meeting in the video
    clap_require_visual: bool = True  # reject the clap if no audio candidate is visually confirmed
    clap_visual_window_before_s: float = 0.35  # hands approach within this time before the sound ...
    clap_visual_window_after_s: float = 0.10  # ... or this time after it
    clap_visual_min_convergence: float = 0.15  # frame widths / s (pilot claps 0.20-1.22, walking < 0)
    clap_visual_max_common_ratio: float = 0.6  # whole-camera sideways motion / convergence (claps <= 0.48)
    
    # Video analysis parameters
    crosswalk_annotations: bool = False  # classical zebra detector, unvalidated (old rule flagged 80 % of P04 frames)
    frame_sample_rate: float = 1.0  # analyze one frame per second (classical CV)
    sam2_frame_sample_rate: float = 0.2  # frames/sec when SAM2 is active (~1 per 5 s, much cheaper on CPU)
    sam2_input_max_width: int = 640  # resize frames to at most this width before SAM2 (speeds up encoder)
    sam2_points_per_side: int = 12   # SAM2 grid density; 16=coarse, 12=faster, 8=fastest
    # EEI normalisation: raw SAM2 values at these counts → score = 1.0 (worst)
    eei_crowd_max: float = 10.0      # crowd_count at which crowding_w = 1.0 (calibrated: realistic range 2-9)
    eei_obstacle_max: float = 20.0   # obstacle_count at which obstacle_load_w = 1.0
    crowd_threshold_low: int = 3  # moving objects
    crowd_threshold_high: int = 10  # moving objects
    brightness_threshold_dark: int = 50  # 0-255
    brightness_threshold_bright: int = 180  # 0-255
    

@dataclass
class WalkabilityConfig:
    """Configuration for walkability scoring."""
    
    # Component weights (should sum to 1.0)
    weights: Dict[str, float] = None
    
    def __post_init__(self):
        if self.weights is None:
            self.weights = {
                "speed": 0.15,
                "variability": 0.15,
                "stops": 0.20,
                "crowd": 0.15,
                "shade": 0.10,
                "crosswalk": 0.15,
                "surface": 0.10,
            }
    
    # Normalization ranges for indicators
    speed_range: tuple = (0.5, 2.0)  # m/s
    variability_range: tuple = (0.0, 0.8)  # m/s std
    stop_ratio_range: tuple = (0.0, 0.5)  # fraction
    crowding_range: tuple = (0.0, 1.0)  # already 0-1
    shade_ratio_range: tuple = (0.0, 1.0)  # already 0-1
    crosswalk_density_range: tuple = (0.0, 5.0)  # per km
    surface_roughness_range: tuple = (0.0, 10.0)  # acceleration variance


@dataclass
class ScoringConfig:
    """Configuration for the modular OWI v1 scoring pipeline."""

    # Score version selector: "owi_v1_modular" (new default) or "cardoso_v2" (legacy)
    score_version: str = "owi_v1_modular"

    # Module enable flags
    enable_motion_module: bool = True
    enable_environment_module: bool = True   # will be skipped if no env data
    enable_physiology_module: bool = True    # will be skipped if no physio data

    # Hard-require flags (raise error instead of graceful skip when True)
    physiology_required: bool = False
    video_required: bool = False

    # Sliding-window parameters
    window_length_sec: float = 5.0
    window_overlap: float = 0.5   # 50 % overlap

    # OWI module weights (alpha+beta+gamma = 1.0)
    owi_alpha: float = 0.50   # MSI weight
    owi_beta:  float = 0.25   # EEI weight
    owi_gamma: float = 0.25   # PCI weight

    # Route-level aggregation weights
    route_mean_weight: float = 0.70
    route_p10_weight:  float = 0.30

    # MSI subcomponent weights (should sum to 1.0)
    msi_w_speed:      float = 0.30
    msi_w_cadence:    float = 0.25
    msi_w_regularity: float = 0.20
    msi_w_stop:       float = 0.15
    msi_w_abnormal:   float = 0.10

    # MSI signal parameters
    sigma_speed:               float = 0.5    # m/s — Gaussian width for speed deviation
    sigma_cadence:             float = 15.0   # steps/min — Gaussian width for cadence dev
    cv_max:                    float = 0.5    # max step-interval CV before regularity = 0
    abnormal_jerk_threshold:   float = 15.0   # m/s³ — threshold for abnormal jerk
    abnormal_max:              float = 0.30   # fraction of abnormal samples → score = 0
    stop_speed_threshold_scoring: float = 0.3  # m/s — below this = stopped sample

    # Baseline estimation parameters
    baseline_warmup_skip_sec: float = 3.0    # skip first N sec after stomp
    baseline_duration_sec:    float = 25.0   # duration of the baseline window

    # GPS quality filter
    hacc_max: float = 10.0   # meters — discard GPS samples with hacc above this


# Default configuration instances
SENSOR_CONFIG = SensorConfig()
VIDEO_CONFIG = VideoConfig()
WALKABILITY_CONFIG = WalkabilityConfig()
SCORING_CONFIG = ScoringConfig()
