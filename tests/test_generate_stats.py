"""Unit tests for the GitHub profile stats, activity, and featured project SVG generator."""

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
    render_project_card_svg,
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
                    "totalCount": 4,
                    "nodes": [
                        {
                            "name": "gl-mcp-feedback",
                            "stargazerCount": 4,
                            "forkCount": 1,
                            "primaryLanguage": {"name": "Python", "color": "#3572A5"},
                            "latestRelease": {"tagName": "v3.0.3"},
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
                            "name": "gl-py2pyd",
                            "stargazerCount": 1,
                            "forkCount": 1,
                            "primaryLanguage": {"name": "Python", "color": "#3572A5"},
                            "latestRelease": {"tagName": "v0.3.2"},
                            "languages": {"edges": []},
                        },
                    ],
                },
            }
        }
    }


def test_parse_profile_stats_aggregates_and_excludes_packaging_scripts() -> None:
    """Verify star/fork sums, excluded languages, streaks, monthly data, and featured projects."""
    stats = parse_profile_stats("youjunxiaji", _sample_payload())

    assert stats.username == "youjunxiaji"
    assert stats.total_stars == 5
    assert stats.total_forks == 2
    assert stats.public_repos == 4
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

    assert [project.repo_name for project in stats.featured_projects] == [
        "gl-mcp-feedback",
        "gl-py2pyd",
    ]
    mcp_card, py2pyd_card = stats.featured_projects
    assert mcp_card.stars == 4
    assert mcp_card.forks == 1
    assert mcp_card.latest_release == "v3.0.3"
    assert py2pyd_card.stars == 1
    assert py2pyd_card.forks == 1
    assert py2pyd_card.latest_release == "v0.3.2"


def test_featured_projects_fallback_when_release_or_repo_missing() -> None:
    """Verify featured project cards render cleanly even when optional GraphQL fields are absent."""
    payload: dict[str, object] = {
        "data": {
            "user": {
                "contributionsCollection": {
                    "contributionCalendar": {"totalContributions": 0, "weeks": []},
                },
                "repositories": {"totalCount": 0, "nodes": []},
            }
        }
    }
    stats = parse_profile_stats("youjunxiaji", payload)
    assert len(stats.featured_projects) == 2
    for project in stats.featured_projects:
        assert project.stars == 0
        assert project.forks == 0
        assert project.latest_release is None
        svg = render_project_card_svg(project, DARK_PALETTE)
        assert ET.fromstring(svg).tag.endswith("svg")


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
    """Verify dark and light stats, activity, and project SVGs are well-formed XML."""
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

        for project in stats.featured_projects:
            card_svg = render_project_card_svg(project, palette)
            assert ET.fromstring(card_svg).tag.endswith("svg")
            assert project.repo_name in card_svg
            assert project.latest_release is not None
            assert project.latest_release in card_svg

    paths = write_svg_outputs(stats, tmp_path)
    assert len(paths) == 8
    for path in paths:
        assert path.exists()
        assert ET.fromstring(path.read_text(encoding="utf-8")).tag.endswith("svg")
