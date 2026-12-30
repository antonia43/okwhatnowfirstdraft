"""The map positions: every institution has one, and the build script gives the same result as the saved CSV."""
import sys
from pathlib import Path

import pandas as pd

APP = Path(__file__).resolve().parent.parent
DATA = APP / "data"
sys.path.insert(0, str(APP / "scripts"))


def _tables():
    return {year: pd.read_csv(DATA / f"universities_{year}_1f.csv") for year in (2025, 2026)}


def test_every_program_has_a_map_position():
    for year, df in _tables().items():
        assert df["lat"].notna().all() and df["lon"].notna().all(), f"{year}: programs without a position"


def test_positions_are_inside_portugal_and_the_islands():
    table = pd.read_csv(DATA / "institution_coordinates.csv")
    assert table["institution_name"].is_unique
    assert table["lat"].between(32.4, 42.2).all()      # Madeira in the south, Minho in the north
    assert table["lon"].between(-31.4, -6.1).all()     # the Azores in the west, Bragança in the east


def test_the_build_script_reproduces_the_saved_positions():
    import build_dges_universities as build

    for year, df in _tables().items():
        rebuilt = build.add_coordinates(df.drop(columns=["lat", "lon"]))
        assert rebuilt[["lat", "lon"]].equals(df[["lat", "lon"]]), f"{year}: the script gives other positions"
