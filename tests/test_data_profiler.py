import pandas as pd
import pytest

from src.data_profiler import check_suspicious_values, print_profile, profile_dataframe


def test_profile_dataframe_handles_mixed_object_values():
    df = pd.DataFrame({"label": ["alpha", 123, None], "amount": [10, 0, -5]})

    profile = profile_dataframe(df, "sample")

    assert profile["row_count"] == 3
    assert profile["columns"]["label"]["avg_length"] > 0
    assert profile["columns"]["amount"]["negatives"] == 1


def test_profile_dataframe_requires_dataframe():
    with pytest.raises(TypeError, match="DataFrame"):
        profile_dataframe([{"x": 1}])


def test_check_suspicious_values_flags_negative_revenue():
    df = pd.DataFrame({"monthly_revenue": [100, -10, 95]})

    issues = check_suspicious_values(df, "finance")

    assert any("unexpected negative" in issue for issue in issues)


def test_profile_dataframe_covers_bool_datetime_and_print(capsys):
    df = pd.DataFrame(
        {
            "active": [True, False],
            "event_date": pd.to_datetime(["2025-01-01", "2025-01-03"]),
            "name": ["A", "B"],
        }
    )

    profile = profile_dataframe(df, "events")
    returned = print_profile(profile)

    assert returned is profile
    assert profile["columns"]["active"]["true_count"] == 1
    assert profile["columns"]["event_date"]["date_range_days"] == 2
    assert "DATA PROFILE: events" in capsys.readouterr().out


def test_check_suspicious_values_flags_future_dates():
    future = pd.Timestamp.now() + pd.Timedelta(days=1)
    df = pd.DataFrame({"event_date": [future]})

    issues = check_suspicious_values(df, "events")

    assert any("future dates" in issue for issue in issues)


def test_print_profile_renders_numeric_and_categorical_sections(capsys):
    df = pd.DataFrame(
        {
            "amount": [10, 0, -5, 20],          # exercises range/mean/negatives/zeros
            "category": ["a", "a", "b", "c"],   # exercises the top-values branch
        }
    )

    print_profile(profile_dataframe(df, "mixed"))
    out = capsys.readouterr().out

    assert "Range:" in out and "Mean:" in out
    assert "Negatives:" in out and "Zeros:" in out
    assert "Top:" in out


def test_check_suspicious_values_flags_extreme_outliers():
    # Many tight points keep std small so the lone spike clears the 5-sigma gate.
    df = pd.DataFrame({"score": [10.0] * 50 + [10_000.0]})

    issues = check_suspicious_values(df, "scores")

    assert any("extreme outliers" in issue for issue in issues)
