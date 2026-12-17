import re

import pandas as pd


def test_campus_variants_are_not_pinned_on_their_main_campus():
    """A name like 'IST (Tagus Park)' must not share the coordinates of 'IST', or the pins hide each other."""
    for path in ("data/universities_2026_1f.csv", "data/universities_2025_1f.csv"):
        df = pd.read_csv(path)
        spots = df.groupby("institution_name")[["lat", "lon"]].first()
        for name in spots.index:
            if "(" not in name:
                continue
            base = re.sub(r"\s*\(.*\)\s*$", "", name)
            if base in spots.index and not spots.loc[[name, base]].isna().any().any():
                same = (abs(spots.loc[name, "lat"] - spots.loc[base, "lat"]) < 1e-3
                        and abs(spots.loc[name, "lon"] - spots.loc[base, "lon"]) < 1e-3)
                assert not same, f"{name} has the same pin as {base} in {path}"


def test_tagus_park_is_in_oeiras():
    df = pd.read_csv("data/universities_2026_1f.csv")
    row = df[df.institution_name.str.contains("Tagus Park")].iloc[0]
    assert -9.35 < row.lon < -9.25 and 38.70 < row.lat < 38.77
