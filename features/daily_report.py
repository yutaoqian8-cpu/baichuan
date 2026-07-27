from __future__ import annotations

from collections import Counter
from datetime import datetime

from core.pandascore import Match


def build_daily_report(matches: list[Match], source: str) -> str:
    generated_at = datetime.now().astimezone().strftime("%Y-%m-%d %H:%M %Z")
    if not matches:
        return (
            "## 今日电竞数据简报\n\n"
            "当前筛选条件下没有比赛。调整左侧筛选条件后即可重新生成。\n\n"
            f"> 数据源：{source} · 生成于 {generated_at}"
        )

    leagues = Counter(match.league for match in matches if match.league)
    teams = Counter(
        team
        for match in matches
        for team in (match.home_team, match.away_team)
        if team and team != "TBD"
    )
    recent = sorted(matches, key=lambda item: item.begin_at, reverse=True)[:5]
    lines = [
        "## 今日电竞数据简报",
        "",
        f"- 当前结果包含 **{len(matches)}** 场比赛、**{len(leagues)}** 个赛事。",
        f"- 最活跃赛事：**{leagues.most_common(1)[0][0]}**"
        if leagues
        else "- 暂无赛事分类。",
        f"- 出现频率最高的战队：**{teams.most_common(1)[0][0]}**"
        if teams
        else "- 暂无战队统计。",
        "",
        "### 最近比赛",
        "",
    ]
    for match in recent:
        score = f"（{match.score}）" if match.score else ""
        lines.append(
            f"- {match.begin_at.astimezone():%m-%d %H:%M} · "
            f"**{match.opponents}** {score} · {match.league}"
        )
    lines.extend(["", f"> 数据源：{source} · 生成于 {generated_at}"])
    return "\n".join(lines)
