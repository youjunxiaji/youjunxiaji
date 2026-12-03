"""Generate dark and light GitHub profile stats SVG cards via the GraphQL API."""

import argparse
import json
import os
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from xml.sax.saxutils import escape

GITHUB_GRAPHQL_URL = "https://api.github.com/graphql"
EXCLUDED_LANGUAGES = frozenset({"Inno Setup", "Batchfile", "Makefile", "Procfile"})
DEFAULT_LANG_COLOR = "#8b949e"

GRAPHQL_QUERY = """
query($login: String!) {
  user(login: $login) {
    contributionsCollection {
      totalCommitContributions
      totalPullRequestContributions
      totalIssueContributions
      contributionCalendar {
        totalContributions
      }
    }
    repositories(first: 100, ownerAffiliations: OWNER, privacy: PUBLIC, isFork: false) {
      totalCount
      nodes {
        stargazerCount
        forkCount
        languages(first: 10, orderBy: {field: SIZE, direction: DESC}) {
          edges {
            size
            node {
              name
              color
            }
          }
        }
      }
    }
  }
}
"""


@dataclass(frozen=True)
class LanguageShare:
    """Single language share entry for the language bar and legend."""

    name: str
    color: str
    percentage: float


@dataclass(frozen=True)
class ProfileStats:
    """Aggregated GitHub profile statistics for SVG rendering."""

    username: str
    total_stars: int
    total_contributions: int
    public_repos: int
    total_forks: int
    rank_label: str
    rank_ratio: float
    languages: tuple[LanguageShare, ...]


@dataclass(frozen=True)
class ThemePalette:
    """Color tokens for dark or light GitHub SVG cards."""

    card_bg: str
    border: str
    title: str
    text: str
    muted: str
    ring_track: str
    accent: str
    bar_track: str


DARK_PALETTE = ThemePalette(
    card_bg="#161b22",
    border="#30363d",
    title="#2f81f7",
    text="#e6edf3",
    muted="#8b949e",
    ring_track="#30363d",
    accent="#2f81f7",
    bar_track="#21262d",
)

LIGHT_PALETTE = ThemePalette(
    card_bg="#f6f8fa",
    border="#d0d7de",
    title="#0969da",
    text="#1f2328",
    muted="#59636e",
    ring_track="#d0d7de",
    accent="#0969da",
    bar_track="#eaeef2",
)


def compute_rank(
    total_stars: int,
    total_contributions: int,
    public_repos: int,
    total_forks: int,
) -> tuple[str, float]:
    """Compute a display rank grade and progress ring ratio.

    Args:
        total_stars: Total stargazers across owned public repositories.
        total_contributions: Total contributions over the last year.
        public_repos: Number of owned public repositories.
        total_forks: Total forks across owned public repositories.

    Returns:
        A tuple of `(grade_label, ratio)` where `ratio` is between `0.25` and `0.95`.
    """
    score = total_stars * 8 + total_forks * 6 + total_contributions * 0.6 + public_repos * 5
    if score >= 600:
        return "S", 0.94
    if score >= 250:
        return "A+", 0.85
    if score >= 120:
        return "A", 0.78
    if score >= 50:
        return "B+", 0.68
    return "B", 0.56


def parse_profile_stats(username: str, payload: dict[str, Any]) -> ProfileStats:
    """Parse GitHub GraphQL response JSON into `ProfileStats`.

    Args:
        username: GitHub login name.
        payload: Parsed JSON dictionary returned by the GitHub GraphQL API.

    Returns:
        Aggregated `ProfileStats` ready for SVG rendering.

    Raises:
        ValueError: When the GraphQL payload contains errors or lacks user data.
    """
    if "errors" in payload:
        raise ValueError(f"GitHub GraphQL returned errors: {payload['errors']}")

    user = payload.get("data", {}).get("user")
    if not isinstance(user, dict):
        raise ValueError(f"GitHub user not found in GraphQL payload: {username}")

    contrib = user.get("contributionsCollection", {})
    calendar = contrib.get("contributionCalendar", {})
    total_contributions = int(calendar.get("totalContributions", 0))

    repos_obj = user.get("repositories", {})
    public_repos = int(repos_obj.get("totalCount", 0))
    nodes = repos_obj.get("nodes", [])

    total_stars = 0
    total_forks = 0
    lang_sizes: dict[str, int] = {}
    lang_colors: dict[str, str] = {}

    for repo in nodes:
        if not isinstance(repo, dict):
            continue
        total_stars += int(repo.get("stargazerCount", 0))
        total_forks += int(repo.get("forkCount", 0))
        edges = repo.get("languages", {}).get("edges", [])
        for edge in edges:
            if not isinstance(edge, dict):
                continue
            size = int(edge.get("size", 0))
            node = edge.get("node", {})
            name = str(node.get("name", "")).strip()
            color = str(node.get("color") or DEFAULT_LANG_COLOR)
            if not name or size <= 0 or name in EXCLUDED_LANGUAGES:
                continue
            lang_sizes[name] = lang_sizes.get(name, 0) + size
            lang_colors[name] = color

    top_items = sorted(lang_sizes.items(), key=lambda item: item[1], reverse=True)[:4]
    top_total = sum(size for _, size in top_items)
    languages: list[LanguageShare] = []

    if top_total > 0:
        allocated = 0.0
        for index, (name, size) in enumerate(top_items):
            if index == len(top_items) - 1:
                pct = max(round(100.0 - allocated, 1), 0.1)
            else:
                pct = round((size / top_total) * 100.0, 1)
                allocated += pct
            languages.append(LanguageShare(name=name, color=lang_colors[name], percentage=pct))
    else:
        languages.append(LanguageShare(name="Python", color="#3572A5", percentage=100.0))

    rank_label, rank_ratio = compute_rank(
        total_stars=total_stars,
        total_contributions=total_contributions,
        public_repos=public_repos,
        total_forks=total_forks,
    )

    return ProfileStats(
        username=username,
        total_stars=total_stars,
        total_contributions=total_contributions,
        public_repos=public_repos,
        total_forks=total_forks,
        rank_label=rank_label,
        rank_ratio=rank_ratio,
        languages=tuple(languages),
    )


def fetch_github_stats(username: str, token: str) -> ProfileStats:
    """Query the GitHub GraphQL API for a user's public statistics.

    Args:
        username: GitHub login name to inspect.
        token: GitHub personal access token or `GITHUB_TOKEN`.

    Returns:
        Parsed `ProfileStats` for the requested user.

    Raises:
        RuntimeError: If the HTTP request fails.
    """
    body = json.dumps({"query": GRAPHQL_QUERY, "variables": {"login": username}}).encode("utf-8")
    request = urllib.request.Request(
        GITHUB_GRAPHQL_URL,
        data=body,
        headers={
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
            "User-Agent": f"{username}-profile-stats",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=20) as response:
            raw = response.read().decode("utf-8")
    except urllib.error.URLError as exc:
        raise RuntimeError(f"Failed to query GitHub GraphQL API: {exc}") from exc

    payload = json.loads(raw)
    return parse_profile_stats(username=username, payload=payload)


def render_stats_svg(stats: ProfileStats, palette: ThemePalette) -> str:
    """Render a dual-card minimalist engineering SVG matching the profile banner.

    Args:
        stats: Aggregated GitHub profile statistics.
        palette: Dark or light color tokens.

    Returns:
        Complete XML SVG document string.
    """
    circumference = 201.06
    dash = round(circumference * stats.rank_ratio, 2)
    safe_user = escape(stats.username)

    bar_x = 478.0
    bar_width = 398.0
    bar_gap = 3.0
    num_langs = len(stats.languages)
    usable_width = bar_width - bar_gap * max(num_langs - 1, 0)

    bar_segments: list[str] = []
    cursor_x = bar_x
    for idx, lang in enumerate(stats.languages):
        if idx == num_langs - 1:
            seg_w = max(bar_x + bar_width - cursor_x, 4.0)
        else:
            seg_w = max(round(usable_width * (lang.percentage / 100.0), 2), 4.0)
        bar_segments.append(
            f'<rect x="{cursor_x:.2f}" y="68" width="{seg_w:.2f}" height="10" '
            f'rx="3" fill="{escape(lang.color)}"/>'
        )
        cursor_x += seg_w + bar_gap

    legend_items: list[str] = []
    for idx, lang in enumerate(stats.languages):
        col = idx % 2
        row = idx // 2
        lx = 478 + col * 204
        ly = 112 + row * 32
        legend_items.append(
            f'<circle cx="{lx + 5}" cy="{ly - 4}" r="4.5" fill="{escape(lang.color)}"/>\n'
            f'        <text x="{lx + 17}" y="{ly}" fill="{palette.text}" '
            f'font-size="13" font-weight="500">{escape(lang.name)}</text>\n'
            f'        <text x="{lx + 188}" y="{ly}" text-anchor="end" '
            f'fill="{palette.muted}" font-family="{MONO_FONT}" '
            f'font-size="12.5">{lang.percentage:.1f}%</text>'
        )

    bar_svg = "\n        ".join(bar_segments)
    legend_svg = "\n        ".join(legend_items)

    return f"""<svg xmlns="http://www.w3.org/2000/svg"
    viewBox="0 0 900 184" width="900" height="184"
    role="img" aria-label="{safe_user} GitHub metrics and top languages">
    <style>
        .sans {{ font-family: {SANS_FONT}; }}
        .mono {{ font-family: {MONO_FONT}; }}
    </style>

    <!-- Left Card: GitHub Stats -->
    <rect x="0.5" y="0.5" width="441" height="183" rx="10"
        fill="{palette.card_bg}" stroke="{palette.border}"/>
    <text x="24" y="34" class="sans" fill="{palette.title}"
        font-size="14.5" font-weight="600">{safe_user}'s GitHub Stats</text>
    <text x="418" y="34" text-anchor="end" class="mono"
        fill="{palette.muted}" font-size="11">Auto Sync</text>

    <g class="sans" font-size="13">
        <text x="24" y="68" fill="{palette.muted}">Total Stars Earned</text>
        <text x="288" y="68" text-anchor="end" class="mono"
            fill="{palette.text}" font-weight="600">{stats.total_stars}</text>

        <text x="24" y="97" fill="{palette.muted}">Contributions (Last Year)</text>
        <text x="288" y="97" text-anchor="end" class="mono"
            fill="{palette.text}" font-weight="600">{stats.total_contributions}</text>

        <text x="24" y="126" fill="{palette.muted}">Public Repositories</text>
        <text x="288" y="126" text-anchor="end" class="mono"
            fill="{palette.text}" font-weight="600">{stats.public_repos}</text>

        <text x="24" y="155" fill="{palette.muted}">Total Forks</text>
        <text x="288" y="155" text-anchor="end" class="mono"
            fill="{palette.text}" font-weight="600">{stats.total_forks}</text>
    </g>

    <g transform="translate(364, 108)">
        <circle cx="0" cy="0" r="32" fill="none" stroke="{palette.ring_track}" stroke-width="6"/>
        <circle cx="0" cy="0" r="32" fill="none" stroke="{palette.accent}" stroke-width="6"
            stroke-dasharray="{dash} {circumference}" stroke-linecap="round"
            transform="rotate(-90)"/>
        <text x="0" y="6" text-anchor="middle" class="mono"
            fill="{palette.text}" font-size="18" font-weight="700">{escape(stats.rank_label)}</text>
    </g>

    <!-- Right Card: Most Used Languages -->
    <rect x="458.5" y="0.5" width="441" height="183" rx="10"
        fill="{palette.card_bg}" stroke="{palette.border}"/>
    <text x="478" y="34" class="sans" fill="{palette.title}"
        font-size="14.5" font-weight="600">Most Used Languages</text>
    <text x="876" y="34" text-anchor="end" class="mono"
        fill="{palette.muted}" font-size="11">Public Repos</text>

    <rect x="478" y="68" width="398" height="10" rx="5" fill="{palette.bar_track}"/>
    <g>
        {bar_svg}
    </g>

    <g class="sans">
        {legend_svg}
    </g>
</svg>
"""


SANS_FONT = (
    "-apple-system, BlinkMacSystemFont, 'Segoe UI', "
    "'PingFang SC', 'Hiragino Sans GB', 'Microsoft YaHei', sans-serif"
)
MONO_FONT = "ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace"


def write_svg_outputs(stats: ProfileStats, output_dir: Path) -> tuple[Path, Path]:
    """Write dark and light stats SVGs to `output_dir`.

    Args:
        stats: Aggregated profile statistics.
        output_dir: Destination directory for generated SVG files.

    Returns:
        Paths to `(stats-dark.svg, stats-light.svg)`.
    """
    output_dir.mkdir(parents=True, exist_ok=True)
    dark_path = output_dir / "stats-dark.svg"
    light_path = output_dir / "stats-light.svg"
    dark_path.write_text(render_stats_svg(stats, DARK_PALETTE), encoding="utf-8")
    light_path.write_text(render_stats_svg(stats, LIGHT_PALETTE), encoding="utf-8")
    return dark_path, light_path


def main() -> int:
    """CLI entry point for generating GitHub profile stats SVGs."""
    parser = argparse.ArgumentParser(
        description="Generate dark and light GitHub profile metrics SVGs."
    )
    parser.add_argument(
        "--username",
        default=os.environ.get("GITHUB_USERNAME", "youjunxiaji"),
        help="GitHub username to fetch stats for.",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=Path("dist"),
        help="Output directory for generated SVG files.",
    )
    args = parser.parse_args()

    token = os.environ.get("GITHUB_TOKEN", "").strip()
    if not token:
        raise SystemExit("GITHUB_TOKEN environment variable is required.")

    stats = fetch_github_stats(username=args.username, token=token)
    dark_path, light_path = write_svg_outputs(stats=stats, output_dir=args.output_dir)
    print(f"Generated {dark_path} and {light_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
