from __future__ import annotations

import pandas as pd

from core.pandascore import Match
from features.query_agent import CHINA_TZ

STATUS_NAMES = {
    "running": "进行中",
    "not_started": "未开始",
    "finished": "已结束",
}


def matches_to_frame(matches: list[Match]) -> pd.DataFrame:
    return pd.DataFrame(
        [
            {
                "北京时间": match.begin_at.astimezone(CHINA_TZ).strftime("%Y-%m-%d %H:%M"),
                "游戏": match.game,
                "赛事": match.league_name or match.league,
                "赛季": match.series or "",
                "阶段": match.stage or "",
                "对阵": match.opponents,
                "比分": match.score or "—",
                "状态": STATUS_NAMES.get(match.status, match.status),
                "赛制": f"BO{match.best_of}" if match.best_of else "—",
                "改期": "是" if match.rescheduled else "",
                "直播地址": match.stream_url or "",
            }
            for match in matches
        ]
    )
