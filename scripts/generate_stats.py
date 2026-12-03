"""Generate dark and light GitHub profile stats, activity, and featured project SVGs."""

import argparse
import json
import os
import urllib.error
import urllib.request
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any, Literal
from xml.sax.saxutils import escape

GITHUB_GRAPHQL_URL = "https://api.github.com/graphql"
EXCLUDED_LANGUAGES = frozenset({"Inno Setup", "Batchfile", "Makefile", "Procfile"})
DEFAULT_LANG_COLOR = "#8b949e"
ACTIVITY_WINDOW_MONTHS = 12

SANS_FONT = (
    "-apple-system, BlinkMacSystemFont, 'Segoe UI', "
    "'PingFang SC', 'Hiragino Sans GB', 'Microsoft YaHei', sans-serif"
)
MONO_FONT = "ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace"
STAR_ICON_PATH = (
    "M6 .6l1.76 3.57 3.94.57-2.85 2.78.67 3.92L6 9.59l-3.52 1.85.67-3.92L.3 4.74l3.94-.57L6 .6z"
)

AccentRole = Literal["accent", "success"]

GRAPHQL_QUERY = """
query($login: String!) {
  user(login: $login) {
    contributionsCollection {
      totalCommitContributions
      totalPullRequestContributions
      totalIssueContributions
      contributionCalendar {
        totalContributions
        weeks {
          contributionDays {
            date
            contributionCount
          }
        }
      }
    }
    repositories(first: 100, ownerAffiliations: OWNER, privacy: PUBLIC, isFork: false) {
      totalCount
      nodes {
        name
        description
        url
        stargazerCount
        forkCount
        primaryLanguage {
          name
          color
        }
        latestRelease {
          tagName
        }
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
class DailyContribution:
    """Single day entry in the GitHub contribution calendar."""

    day: str
    count: int


@dataclass(frozen=True)
class MonthlyContribution:
    """Single month entry aggregated from the GitHub contribution calendar."""

    month: str
    count: int


@dataclass(frozen=True)
class FeaturedProjectSpec:
    """Static curation metadata for a featured repository card."""

    repo_name: str
    accent_role: AccentRole
    summary_lines: tuple[str, str]
    tags: tuple[str, ...]
    fallback_language: str = "Python"
    fallback_language_color: str = "#3572A5"


@dataclass(frozen=True)
class FeaturedProjectCard:
    """Resolved repository metadata ready for rendering a featured project SVG card."""

    repo_name: str
    accent_role: AccentRole
    summary_lines: tuple[str, str]
    tags: tuple[str, ...]
    language_name: str
    language_color: str
    stars: int
    forks: int
    latest_release: str | None


FEATURED_PROJECT_SPECS: tuple[FeaturedProjectSpec, ...] = (
    FeaturedProjectSpec(
        repo_name="gl-mcp-feedback",
        accent_role="accent",
        summary_lines=(
            "交互式反馈 MCP 服务器，支持微信式对话流与图片粘贴",
            "支持多对话消息排队，适用于 Cursor / Cline / Windsurf",
        ),
        tags=("MCP Server", "Web UI", "AI Workflow"),
    ),
    FeaturedProjectSpec(
        repo_name="gl-py2pyd",
        accent_role="success",
        summary_lines=(
            "基于 Cython 将 Python 源码批量编译为 .pyd / .so 模块",
            "交互式终端向导与跨平台构建，兼顾代码保护与分发",
        ),
        tags=("Cython", "CLI Tool", "Packaging"),
    ),
)


@dataclass(frozen=True)
class ProfileStats:
    """Aggregated GitHub profile statistics, monthly activity, and featured projects."""

    username: str
    total_stars: int
    total_contributions: int
    public_repos: int
    total_forks: int
    rank_label: str
    rank_ratio: float
    languages: tuple[LanguageShare, ...]
    monthly_activity: tuple[MonthlyContribution, ...]
    current_streak: int
    longest_streak: int
    featured_projects: tuple[FeaturedProjectCard, ...] = ()


@dataclass(frozen=True)
class ThemePalette:
    """Color tokens for dark or light GitHub SVG cards."""

    card_bg: str
    surface_bg: str
    border: str
    grid_line: str
    title: str
    text: str
    muted: str
    ring_track: str
    accent: str
    success: str
    bar_track: str
    accent_tint_bg: str
    accent_tint_border: str
    accent_tint_text: str
    success_tint_bg: str
    success_tint_border: str
    success_tint_text: str


DARK_PALETTE = ThemePalette(
    card_bg="#161b22",
    surface_bg="#0d1117",
    border="#30363d",
    grid_line="#21262d",
    title="#2f81f7",
    text="#e6edf3",
    muted="#8b949e",
    ring_track="#30363d",
    accent="#2f81f7",
    success="#3fb950",
    bar_track="#21262d",
    accent_tint_bg="#13233a",
    accent_tint_border="#1f4d8f",
    accent_tint_text="#79c0ff",
    success_tint_bg="#12281e",
    success_tint_border="#23663a",
    success_tint_text="#56d364",
)

LIGHT_PALETTE = ThemePalette(
    card_bg="#f6f8fa",
    surface_bg="#ffffff",
    border="#d0d7de",
    grid_line="#d8dee4",
    title="#0969da",
    text="#1f2328",
    muted="#59636e",
    ring_track="#d0d7de",
    accent="#0969da",
    success="#1a7f37",
    bar_track="#eaeef2",
    accent_tint_bg="#ddf4ff",
    accent_tint_border="#54aeff",
    accent_tint_text="#0969da",
    success_tint_bg="#dafbe1",
    success_tint_border="#4ac26b",
    success_tint_text="#1a7f37",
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
        A tuple of `(grade_label, ratio)` where `ratio` is between `0.56` and `0.94`.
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


def compute_streaks(days: list[DailyContribution]) -> tuple[int, int]:
    """Calculate current and longest consecutive contribution streaks.

    If the latest day (today) has zero contributions, the current streak falls back to the preceding
    day so an unfinished day does not break an active streak.

    Args:
        days: Chronologically ordered daily contribution entries.

    Returns:
        A tuple of `(current_streak, longest_streak)` in days.
    """
    if not days:
        return 0, 0

    longest = 0
    running = 0
    for entry in days:
        if entry.count > 0:
            running += 1
            if running > longest:
                longest = running
        else:
            running = 0

    end_index = len(days) - 1
    if days[end_index].count == 0 and end_index > 0:
        end_index -= 1

    current = 0
    for idx in range(end_index, -1, -1):
        if days[idx].count > 0:
            current += 1
        else:
            break

    return current, longest


def _resolve_featured_projects(
    repo_nodes: list[Any],
    specs: tuple[FeaturedProjectSpec, ...] = FEATURED_PROJECT_SPECS,
) -> tuple[FeaturedProjectCard, ...]:
    """Merge curated project definitions with live GitHub repository metrics.

    Args:
        repo_nodes: Raw GraphQL repository node dictionaries.
        specs: Ordered curated featured project definitions.

    Returns:
        Ordered tuple of `FeaturedProjectCard` objects.
    """
    repo_by_name: dict[str, dict[str, Any]] = {}
    for repo in repo_nodes:
        if isinstance(repo, dict):
            name = str(repo.get("name", "")).strip()
            if name:
                repo_by_name[name] = repo

    cards: list[FeaturedProjectCard] = []
    for spec in specs:
        repo = repo_by_name.get(spec.repo_name, {})
        primary_lang = repo.get("primaryLanguage")
        if isinstance(primary_lang, dict) and primary_lang.get("name"):
            lang_name = str(primary_lang["name"]).strip()
            lang_color = str(primary_lang.get("color") or DEFAULT_LANG_COLOR)
        else:
            lang_name = spec.fallback_language
            lang_color = spec.fallback_language_color

        latest_release_obj = repo.get("latestRelease")
        latest_release: str | None = None
        if isinstance(latest_release_obj, dict) and latest_release_obj.get("tagName"):
            latest_release = str(latest_release_obj["tagName"]).strip()

        cards.append(
            FeaturedProjectCard(
                repo_name=spec.repo_name,
                accent_role=spec.accent_role,
                summary_lines=spec.summary_lines,
                tags=spec.tags,
                language_name=lang_name,
                language_color=lang_color,
                stars=int(repo.get("stargazerCount", 0)),
                forks=int(repo.get("forkCount", 0)),
                latest_release=latest_release,
            )
        )
    return tuple(cards)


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

    all_days: list[DailyContribution] = []
    for week in calendar.get("weeks", []):
        if not isinstance(week, dict):
            continue
        for item in week.get("contributionDays", []):
            if not isinstance(item, dict):
                continue
            day_str = str(item.get("date", "")).strip()
            count = int(item.get("contributionCount", 0))
            if day_str:
                all_days.append(DailyContribution(day=day_str, count=count))

    all_days.sort(key=lambda entry: entry.day)
    current_streak, longest_streak = compute_streaks(all_days)

    monthly_totals: dict[str, int] = {}
    for entry in all_days:
        month_key = entry.day[:7]
        if len(month_key) == 7:
            monthly_totals[month_key] = monthly_totals.get(month_key, 0) + entry.count
    sorted_months = sorted(monthly_totals.items())[-ACTIVITY_WINDOW_MONTHS:]
    monthly_activity = tuple(
        MonthlyContribution(month=month_key, count=total) for month_key, total in sorted_months
    )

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
    featured_projects = _resolve_featured_projects(nodes)

    return ProfileStats(
        username=username,
        total_stars=total_stars,
        total_contributions=total_contributions,
        public_repos=public_repos,
        total_forks=total_forks,
        rank_label=rank_label,
        rank_ratio=rank_ratio,
        languages=tuple(languages),
        monthly_activity=monthly_activity,
        current_streak=current_streak,
        longest_streak=longest_streak,
        featured_projects=featured_projects,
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


def _format_month_label(ym: str) -> str:
    """Format a `YYYY-MM` key into compact `Mon` labels for the X axis."""
    try:
        parsed = date.fromisoformat(f"{ym}-01")
    except ValueError:
        return ym
    return parsed.strftime("%b")


def _format_month_full(ym: str) -> str:
    """Format a `YYYY-MM` key into `Mon YYYY` for peak callout text."""
    try:
        parsed = date.fromisoformat(f"{ym}-01")
    except ValueError:
        return ym
    return parsed.strftime("%b %Y")


def _build_smooth_path(points: list[tuple[float, float]], y_bottom: float) -> str:
    """Build a monotone cubic SVG path that never dips below `y_bottom`.

    Args:
        points: Ordered `(x, y)` coordinates in SVG space.
        y_bottom: Baseline Y coordinate (maximum allowed Y value).

    Returns:
        SVG `d` path command string starting with `M`.
    """
    if not points:
        return ""
    if len(points) == 1:
        x0, y0 = points[0]
        return f"M {x0:.1f} {y0:.1f}"

    n = len(points)
    slopes: list[float] = []
    for idx in range(n - 1):
        dx = points[idx + 1][0] - points[idx][0]
        dy = points[idx + 1][1] - points[idx][1]
        slopes.append(dy / dx if dx != 0 else 0.0)

    tangents = [0.0] * n
    tangents[0] = slopes[0]
    tangents[-1] = slopes[-1]
    for idx in range(1, n - 1):
        if slopes[idx - 1] * slopes[idx] <= 0:
            tangents[idx] = 0.0
        else:
            tangents[idx] = (slopes[idx - 1] + slopes[idx]) / 2.0

    commands = [f"M {points[0][0]:.1f} {points[0][1]:.1f}"]
    for idx in range(n - 1):
        x0, y0 = points[idx]
        x1, y1 = points[idx + 1]
        dx = (x1 - x0) / 3.0
        c1y = min(y_bottom, y0 + tangents[idx] * dx)
        c2y = min(y_bottom, y1 - tangents[idx + 1] * dx)
        commands.append(f"C {x0 + dx:.1f} {c1y:.1f}, {x1 - dx:.1f} {c2y:.1f}, {x1:.1f} {y1:.1f}")
    return " ".join(commands)


def _estimate_pill_width(label: str, char_width: float = 7.4, padding: float = 20.0) -> float:
    """Estimate a compact rounded pill width for ASCII tag or release labels."""
    return max(52.0, round(len(label) * char_width + padding, 1))


def render_project_card_svg(project: FeaturedProjectCard, palette: ThemePalette) -> str:
    """Render a standalone clickable-ready Bento SVG card for a featured project.

    Args:
        project: Resolved featured project metadata and live metrics.
        palette: Dark or light color tokens.

    Returns:
        Complete XML SVG document string (`441x188`).
    """
    is_success = project.accent_role == "success"
    stripe_color = palette.success if is_success else palette.accent
    tag_bg = palette.success_tint_bg if is_success else palette.accent_tint_bg
    tag_border = palette.success_tint_border if is_success else palette.accent_tint_border
    tag_text = palette.success_tint_text if is_success else palette.accent_tint_text

    safe_name = escape(project.repo_name)
    safe_line_1 = escape(project.summary_lines[0])
    safe_line_2 = escape(project.summary_lines[1])
    safe_lang = escape(project.language_name)
    safe_lang_color = escape(project.language_color)

    badge_svg = ""
    if project.latest_release:
        safe_release = escape(project.latest_release)
        badge_w = _estimate_pill_width(project.latest_release, char_width=6.8, padding=18.0)
        badge_x = 421.0 - badge_w
        badge_svg = (
            f'<rect x="{badge_x:.1f}" y="19" width="{badge_w:.1f}" height="22" rx="6" '
            f'fill="{palette.surface_bg}" stroke="{palette.border}"/>\n'
            f'    <text x="{badge_x + badge_w / 2:.1f}" y="34" text-anchor="middle" '
            f'class="mono" fill="{stripe_color}" font-size="11" '
            f'font-weight="600">{safe_release}</text>'
        )

    tag_parts: list[str] = []
    cursor_x = 20.0
    for idx, tag in enumerate(project.tags):
        pill_w = _estimate_pill_width(tag, char_width=7.1, padding=18.0)
        fill_bg = tag_bg if idx == 0 else palette.surface_bg
        stroke_c = tag_border if idx == 0 else palette.border
        fill_text = tag_text if idx == 0 else palette.muted
        tag_parts.append(
            f'<rect x="{cursor_x:.1f}" y="108" width="{pill_w:.1f}" height="24" rx="6" '
            f'fill="{fill_bg}" stroke="{stroke_c}"/>\n'
            f'        <text x="{cursor_x + pill_w / 2:.1f}" y="124" text-anchor="middle" '
            f'class="sans" fill="{fill_text}" font-size="11.5" '
            f'font-weight="500">{escape(tag)}</text>'
        )
        cursor_x += pill_w + 8.0
    tags_svg = "\n        ".join(tag_parts)

    fork_text = str(project.forks)
    star_text = str(project.stars)
    fork_text_x = 421.0
    fork_icon_x = fork_text_x - max(len(fork_text), 1) * 7.5 - 16.0
    star_text_x = fork_icon_x - 16.0
    star_icon_x = star_text_x - max(len(star_text), 1) * 7.5 - 17.0

    return f"""<svg xmlns="http://www.w3.org/2000/svg"
    viewBox="0 0 441 188" width="441" height="188"
    role="img" aria-label="{safe_name} featured project card">
    <style>
        .sans {{ font-family: {SANS_FONT}; }}
        .mono {{ font-family: {MONO_FONT}; }}
    </style>

    <rect x="0.5" y="0.5" width="440" height="187" rx="10"
        fill="{palette.card_bg}" stroke="{palette.border}"/>

    <!-- Header -->
    <rect x="20" y="23" width="3" height="14" rx="1.5" fill="{stripe_color}"/>
    <text x="32" y="35" class="sans" fill="{palette.title}"
        font-size="16" font-weight="700" letter-spacing="-0.2">{safe_name}</text>
    {badge_svg}

    <!-- Summary -->
    <g class="sans" font-size="13" fill="{palette.muted}">
        <text x="20" y="67">{safe_line_1}</text>
        <text x="20" y="88">{safe_line_2}</text>
    </g>

    <!-- Tags -->
    <g>
        {tags_svg}
    </g>

    <!-- Footer -->
    <line x1="20" y1="147" x2="421" y2="147" stroke="{palette.grid_line}" stroke-width="1"/>
    <circle cx="25" cy="167" r="4.5" fill="{safe_lang_color}"/>
    <text x="36" y="171" class="sans" fill="{palette.text}"
        font-size="12.5" font-weight="500">{safe_lang}</text>

    <!-- Star & Fork Metrics -->
    <g transform="translate({star_icon_x:.1f}, 160)" fill="{palette.muted}">
        <path d="{STAR_ICON_PATH}"/>
    </g>
    <text x="{star_text_x:.1f}" y="171" text-anchor="end" class="mono"
        fill="{palette.text}" font-size="12" font-weight="600">{star_text}</text>

    <g transform="translate({fork_icon_x:.1f}, 160)" fill="none" stroke="{palette.muted}"
        stroke-width="1.35" stroke-linecap="round" stroke-linejoin="round">
        <circle cx="3" cy="2.6" r="1.6"/>
        <circle cx="9.4" cy="2.6" r="1.6"/>
        <circle cx="6.2" cy="10.4" r="1.6"/>
        <path d="M3 4.2v1.3c0 1.2 1 2 2.2 2h2c1.2 0 2.2-.8 2.2-2V4.2M6.2 7.5v1.3"/>
    </g>
    <text x="{fork_text_x:.1f}" y="171" text-anchor="end" class="mono"
        fill="{palette.text}" font-size="12" font-weight="600">{fork_text}</text>
</svg>
"""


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


def render_activity_svg(stats: ProfileStats, palette: ThemePalette) -> str:
    """Render a 12-month contribution activity area graph with streak KPIs.

    Args:
        stats: Aggregated GitHub profile statistics containing `monthly_activity`.
        palette: Dark or light color tokens.

    Returns:
        Complete XML SVG document string.
    """
    months = list(stats.monthly_activity)
    if not months:
        months = [MonthlyContribution(month="N/A", count=0)]

    peak_entry = max(months, key=lambda item: item.count)
    raw_max = max(4, peak_entry.count)
    step = 10 if raw_max >= 20 else 2
    y_max = ((raw_max + step - 1) // step) * step
    if y_max - peak_entry.count < max(2, y_max * 0.12):
        y_max += step
    y_mid = y_max // 2

    plot_left = 54.0
    plot_right = 874.0
    plot_top = 74.0
    plot_bottom = 188.0
    plot_width = plot_right - plot_left
    plot_height = plot_bottom - plot_top

    count_months = len(months)
    points: list[tuple[float, float]] = []
    for idx, entry in enumerate(months):
        ratio_x = idx / max(count_months - 1, 1)
        x = plot_left + ratio_x * plot_width
        y = plot_bottom - (entry.count / y_max) * plot_height
        points.append((x, y))

    line_d = _build_smooth_path(points, plot_bottom)
    area_d = (
        f"{line_d} L {points[-1][0]:.1f} {plot_bottom:.1f} L {points[0][0]:.1f} {plot_bottom:.1f} Z"
    )

    dots_svg_parts: list[str] = []
    peak_idx = max(range(count_months), key=lambda idx: months[idx].count)
    for idx, (x, y) in enumerate(points):
        is_peak = idx == peak_idx and peak_entry.count > 0
        radius = "4.8" if is_peak else "3.2"
        fill = palette.success if is_peak else palette.accent
        dots_svg_parts.append(
            f'<circle cx="{x:.1f}" cy="{y:.1f}" r="{radius}" fill="{fill}" '
            f'stroke="{palette.card_bg}" stroke-width="1.8"/>'
        )

    peak_callout = ""
    if peak_entry.count > 0:
        px, py = points[peak_idx]
        pill_x = min(max(px - 22.0, plot_left), plot_right - 44.0)
        pill_y = max(py - 28.0, 50.0)
        peak_callout = (
            f'<rect x="{pill_x:.1f}" y="{pill_y:.1f}" width="44" height="19" rx="5" '
            f'fill="{palette.surface_bg}" stroke="{palette.border}"/>\n'
            f'        <text x="{pill_x + 22.0:.1f}" y="{pill_y + 13.0:.1f}" '
            f'text-anchor="middle" class="mono" fill="{palette.success}" '
            f'font-size="11" font-weight="700">{peak_entry.count}</text>'
        )

    x_labels: list[str] = []
    for idx, entry in enumerate(months):
        tx = points[idx][0]
        anchor = "start" if idx == 0 else "end" if idx == count_months - 1 else "middle"
        label = escape(_format_month_label(entry.month))
        x_labels.append(
            f'<text x="{tx:.1f}" y="207" text-anchor="{anchor}" '
            f'class="mono" fill="{palette.muted}" font-size="11">{label}</text>'
        )

    streak_color = palette.success if stats.current_streak > 0 else palette.text
    peak_note = (
        f"Peak: {peak_entry.count} contributions in {_format_month_full(peak_entry.month)}"
        if peak_entry.count > 0
        else "No public contributions recorded in the last 12 months"
    )
    safe_user = escape(stats.username)
    dots_svg = "\n        ".join(dots_svg_parts)
    x_labels_svg = "\n        ".join(x_labels)
    y_mid_pos = (plot_top + plot_bottom) / 2.0

    return f"""<svg xmlns="http://www.w3.org/2000/svg"
    viewBox="0 0 900 242" width="900" height="242"
    role="img" aria-label="{safe_user} last 12 months contribution activity graph">
    <defs>
        <linearGradient id="activityFill" x1="0" y1="0" x2="0" y2="1">
            <stop offset="0%" stop-color="{palette.accent}" stop-opacity="0.28"/>
            <stop offset="100%" stop-color="{palette.accent}" stop-opacity="0.01"/>
        </linearGradient>
    </defs>
    <style>
        .sans {{ font-family: {SANS_FONT}; }}
        .mono {{ font-family: {MONO_FONT}; }}
    </style>

    <rect x="0.5" y="0.5" width="899" height="241" rx="10"
        fill="{palette.card_bg}" stroke="{palette.border}"/>

    <text x="24" y="34" class="sans" fill="{palette.title}"
        font-size="14.5" font-weight="600">Contribution Activity</text>
    <text x="184" y="34" class="mono" fill="{palette.muted}"
        font-size="11.5">Last {len(months)} Months</text>

    <!-- KPI Pills -->
    <g class="mono" font-size="11">
        <rect x="518" y="16" width="116" height="28" rx="6"
            fill="{palette.surface_bg}" stroke="{palette.border}"/>
        <text x="530" y="34" fill="{palette.muted}">YEAR</text>
        <text x="622" y="34" text-anchor="end" fill="{palette.text}"
            font-weight="700">{stats.total_contributions}</text>

        <rect x="642" y="16" width="116" height="28" rx="6"
            fill="{palette.surface_bg}" stroke="{palette.border}"/>
        <text x="654" y="34" fill="{palette.muted}">STREAK</text>
        <text x="746" y="34" text-anchor="end" fill="{streak_color}"
            font-weight="700">{stats.current_streak}d</text>

        <rect x="766" y="16" width="110" height="28" rx="6"
            fill="{palette.surface_bg}" stroke="{palette.border}"/>
        <text x="778" y="34" fill="{palette.muted}">BEST</text>
        <text x="864" y="34" text-anchor="end" fill="{palette.text}"
            font-weight="700">{stats.longest_streak}d</text>
    </g>

    <!-- Grid Lines & Y Axis -->
    <g class="mono" font-size="11" fill="{palette.muted}">
        <line x1="{plot_left:.0f}" y1="{plot_top:.0f}" x2="{plot_right:.0f}"
            y2="{plot_top:.0f}" stroke="{palette.grid_line}" stroke-dasharray="4 4"/>
        <text x="44" y="{plot_top + 4:.0f}" text-anchor="end">{y_max}</text>

        <line x1="{plot_left:.0f}" y1="{y_mid_pos:.0f}" x2="{plot_right:.0f}"
            y2="{y_mid_pos:.0f}" stroke="{palette.grid_line}" stroke-dasharray="4 4"/>
        <text x="44" y="{y_mid_pos + 4:.0f}" text-anchor="end">{y_mid}</text>

        <line x1="{plot_left:.0f}" y1="{plot_bottom:.0f}" x2="{plot_right:.0f}"
            y2="{plot_bottom:.0f}" stroke="{palette.border}"/>
        <text x="44" y="{plot_bottom + 4:.0f}" text-anchor="end">0</text>
    </g>

    <!-- Smooth Area & Line -->
    <path d="{area_d}" fill="url(#activityFill)"/>
    <path d="{line_d}" fill="none" stroke="{palette.accent}"
        stroke-width="2.4" stroke-linejoin="round" stroke-linecap="round"/>

    <g>
        {dots_svg}
        {peak_callout}
    </g>

    <g>
        {x_labels_svg}
    </g>

    <text x="24" y="229" class="mono" fill="{palette.muted}"
        font-size="11">{escape(peak_note)}</text>
    <text x="876" y="229" text-anchor="end" class="mono" fill="{palette.muted}"
        font-size="11">Daily Auto Sync</text>
</svg>
"""


def write_svg_outputs(stats: ProfileStats, output_dir: Path) -> list[Path]:
    """Write dark and light stats, activity, and featured project SVGs to `output_dir`.

    Args:
        stats: Aggregated profile statistics and featured projects.
        output_dir: Destination directory for generated SVG files.

    Returns:
        Ordered list of written SVG file paths.
    """
    output_dir.mkdir(parents=True, exist_ok=True)
    written: list[Path] = []

    stats_dark = output_dir / "stats-dark.svg"
    stats_light = output_dir / "stats-light.svg"
    activity_dark = output_dir / "activity-dark.svg"
    activity_light = output_dir / "activity-light.svg"

    stats_dark.write_text(render_stats_svg(stats, DARK_PALETTE), encoding="utf-8")
    stats_light.write_text(render_stats_svg(stats, LIGHT_PALETTE), encoding="utf-8")
    activity_dark.write_text(render_activity_svg(stats, DARK_PALETTE), encoding="utf-8")
    activity_light.write_text(render_activity_svg(stats, LIGHT_PALETTE), encoding="utf-8")
    written.extend([stats_dark, stats_light, activity_dark, activity_light])

    for project in stats.featured_projects:
        project_dark = output_dir / f"project-{project.repo_name}-dark.svg"
        project_light = output_dir / f"project-{project.repo_name}-light.svg"
        project_dark.write_text(render_project_card_svg(project, DARK_PALETTE), encoding="utf-8")
        project_light.write_text(render_project_card_svg(project, LIGHT_PALETTE), encoding="utf-8")
        written.extend([project_dark, project_light])

    return written


def main() -> int:
    """CLI entry point for generating GitHub profile stats, activity, and project SVGs."""
    parser = argparse.ArgumentParser(
        description="Generate dark and light GitHub profile metrics, activity, and project SVGs."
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
    paths = write_svg_outputs(stats=stats, output_dir=args.output_dir)
    print("Generated:", ", ".join(str(p) for p in paths))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
