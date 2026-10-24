import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


@pytest.fixture(scope="session")
def small_data():
    """A small synthetic dataset shared by the ML tests (~20s to build once)."""
    from ml import synthetic
    return synthetic.generate(n_companies=40, months=15, end_month="2026-09", seed=7)
