"""Unit tests for the GitHub profile stats SVG generator."""

import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

from scripts.generate_stats import (
    DARK_PALETTE,
    LIGHT_PALETTE,
    compute_rank,
    parse_profile_stats,
    render_stats_svg,
    write_svg_outputs,
)


def _sample_payload() -> dict[str, object]:
    """Build a representative GitHub GraphQL response payload."""
    return {
        "data": {
            "user": {
                "contributionsCollection": {
                    "contributionCalendar": {"totalContributions": 218},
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
    """Verify star/fork sums, excluded languages, and percentage normalization."""
    stats = parse_profile_stats("youjunxiaji", _sample_payload())

    assert stats.username == "youjunxiaji"
    assert stats.total_stars == 5
    assert stats.total_forks == 2
    assert stats.public_repos == 7
    assert stats.total_contributions == 218

    lang_names = [item.name for item in stats.languages]
    assert lang_names == ["Python", "Vue", "TypeScript"]
    assert sum(item.percentage for item in stats.languages) == pytest.approx(100.0)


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
    """Verify dark and light SVG outputs are well-formed XML documents."""
    stats = parse_profile_stats("youjunxiaji", _sample_payload())

    for palette in (DARK_PALETTE, LIGHT_PALETTE):
        svg_text = render_stats_svg(stats, palette)
        root = ET.fromstring(svg_text)
        assert root.tag.endswith("svg")
        assert "youjunxiaji" in svg_text
        assert "Python" in svg_text

    dark_path, light_path = write_svg_outputs(stats, tmp_path)
    assert dark_path.exists()
    assert light_path.exists()
    assert ET.fromstring(dark_path.read_text(encoding="utf-8")).tag.endswith("svg")
    assert ET.fromstring(light_path.read_text(encoding="utf-8")).tag.endswith("svg")
