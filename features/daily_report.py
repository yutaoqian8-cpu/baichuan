from __future__ import annotations

from collections import Counter
from datetime import datetime

from core.pandascore import Match
from features.query_agent import CHINA_TZ


def build_daily_report(matches: list[Match], source: str) -> str:
    generated_at = datetime.now(CHINA_TZ).strftime("%Y-%m-%d %H:%M") + "（北京时间）"
    if not matches:
        return (
            "## 赛事简报\n\n"
            "当前筛选条件下没有比赛。切换日期或赛事范围后可重新查看。\n\n"
            f"> 数据源：{source} · 生成于 {generated_at}"
        )

    leagues = Counter(match.league_name or match.league for match in matches)
    teams = Counter(
        team
        for match in matches
        for team in (match.home_team, match.away_team)
        if team and team not in {"待定", "TBD"}
    )
    recent = matches[:5]
    lines = [
        "## 赛事简报",
        "",
        f"- 当前结果包含 **{len(matches)}** 场比赛、**{len(leagues)}** 个赛事。",
        f"- 最活跃赛事：**{leagues.most_common(1)[0][0]}**" if leagues else "- 暂无赛事分类。",
        f"- 出现频率最高的战队：**{teams.most_common(1)[0][0]}**" if teams else "- 暂无战队统计。",
        "",
        "### 比赛摘录",
        "",
    ]
    for match in recent:
        score = f"（{match.score}）" if match.score else ""
        lines.append(
            f"- {match.begin_at.astimezone(CHINA_TZ):%m-%d %H:%M} · "
            f"**{match.opponents}** {score} · {match.league}"
        )
    lines.extend(["", f"> 数据源：{source} · 生成于 {generated_at}"])
    return "\n".join(lines)
