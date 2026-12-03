"""Unit tests for the GitHub profile stats and activity SVG generator."""

import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

from scripts.generate_stats import (
    DARK_PALETTE,
    LIGHT_PALETTE,
    DailyContribution,
    compute_rank,
    compute_streaks,
    parse_profile_stats,
    render_activity_svg,
    render_stats_svg,
    write_svg_outputs,
)


def _sample_payload() -> dict[str, object]:
    """Build a representative GitHub GraphQL response payload."""
    sample_days = [
        {"date": f"2026-11-{day:02d}", "contributionCount": (day % 5) * 2} for day in range(1, 31)
    ]
    sample_days.extend(
        [
            {"date": "2026-12-01", "contributionCount": 3},
            {"date": "2026-12-02", "contributionCount": 5},
            {"date": "2026-12-03", "contributionCount": 0},
        ]
    )
    return {
        "data": {
            "user": {
                "contributionsCollection": {
                    "contributionCalendar": {
                        "totalContributions": 218,
                        "weeks": [{"contributionDays": sample_days}],
                    },
                },
                "repositories": {
                    "totalCount": 7,
                    "nodes": [
                        {
                            "stargazerCount": 4,
                            "forkCount": 1,
                            "languages": {
                                "edges": [
                                    {
                                        "size": 700000,
                                        "node": {"name": "Python", "color": "#3572A5"},
                                    },
                                    {
                                        "size": 200000,
                                        "node": {"name": "Vue", "color": "#41b883"},
                                    },
                                    {
                                        "size": 100000,
                                        "node": {"name": "TypeScript", "color": "#3178c6"},
                                    },
                                    {
                                        "size": 50000,
                                        "node": {"name": "Inno Setup", "color": "#264b99"},
                                    },
                                ]
                            },
                        },
                        {
                            "stargazerCount": 1,
                            "forkCount": 1,
                            "languages": {"edges": []},
                        },
                    ],
                },
            }
        }
    }


def test_parse_profile_stats_aggregates_and_excludes_packaging_scripts() -> None:
    """Verify star/fork sums, excluded languages, streaks, and monthly aggregation."""
    stats = parse_profile_stats("youjunxiaji", _sample_payload())

    assert stats.username == "youjunxiaji"
    assert stats.total_stars == 5
    assert stats.total_forks == 2
    assert stats.public_repos == 7
    assert stats.total_contributions == 218
    assert len(stats.monthly_activity) == 2
    assert stats.monthly_activity[0].month == "2026-11"
    assert stats.monthly_activity[1].month == "2026-12"
    assert stats.monthly_activity[1].count == 8
    assert stats.current_streak == 2
    assert stats.longest_streak == 4

    lang_names = [item.name for item in stats.languages]
    assert lang_names == ["Python", "Vue", "TypeScript"]
    assert sum(item.percentage for item in stats.languages) == pytest.approx(100.0)


def test_compute_streaks_handles_unfinished_today() -> None:
    """Verify active streak survives when today has not yet received a commit."""
    days = [
        DailyContribution("2026-11-29", 0),
        DailyContribution("2026-11-30", 2),
        DailyContribution("2026-12-01", 1),
        DailyContribution("2026-12-02", 4),
        DailyContribution("2026-12-03", 0),
    ]
    current, longest = compute_streaks(days)
    assert current == 3
    assert longest == 3


def test_parse_profile_stats_raises_on_graphql_error() -> None:
    """Verify explicit error reporting when GraphQL returns errors."""
    with pytest.raises(ValueError, match="GraphQL returned errors"):
        parse_profile_stats("youjunxiaji", {"errors": [{"message": "rate limited"}]})


def test_compute_rank_returns_ordered_tiers() -> None:
    """Verify rank tiers increase monotonically with activity."""
    low_label, low_ratio = compute_rank(0, 10, 1, 0)
    high_label, high_ratio = compute_rank(80, 500, 12, 10)
    assert low_label == "B"
    assert high_label == "S"
    assert high_ratio > low_ratio


def test_render_and_write_valid_xml_svgs(tmp_path: Path) -> None:
    """Verify dark and light stats and activity SVGs are well-formed XML."""
    stats = parse_profile_stats("youjunxiaji", _sample_payload())

    for palette in (DARK_PALETTE, LIGHT_PALETTE):
        stats_svg = render_stats_svg(stats, palette)
        assert ET.fromstring(stats_svg).tag.endswith("svg")
        assert "youjunxiaji" in stats_svg
        assert "Python" in stats_svg

        activity_svg = render_activity_svg(stats, palette)
        assert ET.fromstring(activity_svg).tag.endswith("svg")
        assert "Contribution Activity" in activity_svg
        assert "STREAK" in activity_svg

    paths = write_svg_outputs(stats, tmp_path)
    assert len(paths) == 4
    for path in paths:
        assert path.exists()
        assert ET.fromstring(path.read_text(encoding="utf-8")).tag.endswith("svg")
