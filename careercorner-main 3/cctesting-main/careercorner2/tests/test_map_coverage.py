"""At least 80% of programs must have a map position, and every position must be in Portugal."""
from pathlib import Path
import pandas as pd
import pytest

DATA = Path(__file__).resolve().parents[1] / "data"


@pytest.mark.parametrize("name", ["universities_2026_1f.csv", "universities_2025_1f.csv"])
def test_most_programs_have_a_pin_and_all_pins_are_in_portugal(name):
    u = pd.read_csv(DATA / name)
    assert u["lat"].notna().mean() >= 0.80
    assert (u["lat"].notna() == u["lon"].notna()).all()
    pins = u.dropna(subset=["lat", "lon"])
    # mainland, Madeira and the Azores
    assert pins["lat"].between(32.0, 42.2).all()
    assert pins["lon"].between(-31.5, -6.1).all()
