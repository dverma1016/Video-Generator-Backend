import numpy as np

from app.services.voice_agent import outro_cut

RATE = 24000


def speech(seconds: float) -> np.ndarray:
    t = np.arange(int(seconds * RATE)) / RATE
    return (0.12 * np.sin(2 * np.pi * 180 * t) * (0.6 + 0.4 * np.sin(2 * np.pi * 3 * t))).astype(np.float32)


def burst() -> np.ndarray:
    rng = np.random.default_rng(1)
    loud = 0.15 * rng.standard_normal(int(0.06 * RATE)).astype(np.float32)
    quiet = np.zeros(int(0.03 * RATE), np.float32)
    return np.concatenate([loud, quiet, 0.12 * rng.standard_normal(int(0.1 * RATE)).astype(np.float32)])


def test_the_fixed_outro_burst_is_found_and_cut_before_it():
    dip = np.full(int(0.05 * RATE), 0.004, np.float32)
    take = np.concatenate([speech(2.0), dip, burst()])
    cut = outro_cut(take, RATE)
    assert cut is not None and 1.95 * RATE < cut < 2.12 * RATE


def test_a_normal_ending_is_left_alone():
    assert outro_cut(np.concatenate([speech(2.0), np.full(int(0.2 * RATE), 0.001, np.float32)]), RATE) is None
