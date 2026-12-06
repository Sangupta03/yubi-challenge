import sys
from functools import lru_cache
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from fairband.engine import Engine  # noqa: E402
from fairband.simulate import simulate  # noqa: E402


@lru_cache(maxsize=1)
def small_market():
    return simulate(seed=3, n_issuers=30, n_bonds=150, n_days=220)


@lru_cache(maxsize=1)
def warm_engine():
    engine = Engine(small_market()[0])
    engine.warm_up(calibration_days=60)
    return engine
