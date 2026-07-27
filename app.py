from __future__ import annotations

import os
from datetime import datetime, timezone

import pandas as pd
import streamlit as st

from core.pandascore import DataSourceError, EsportsDataClient, Match
from features.analytics import build_summary, matches_to_frame
from features.daily_report import build_daily_report


st.set_page_config(
    page_title="ArenaSchedule · 真实电竞数据",
    page_icon="🎮",
    layout="wide",
)


def _secret(name: str) -> str | None:
    """Read Streamlit secrets safely, then fall back to environment variables."""
    try:
        value = st.secrets.get(name)
    except (FileNotFoundError, KeyError):
        value = None
    return value or os.getenv(name)


@st.cache_data(ttl=300, show_spinner=False)
def load_matches(pandascore_token: str | None) -> tuple[list[Match], str, str]:
    client = EsportsDataClient(pandascore_token=pandascore_token)
    result = client.fetch_matches()
    fetched_at = datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")
    return result.matches, result.source, fetched_at


def match_card(match: Match) -> None:
    status_labels = {
        "running": "🔴 进行中",
        "not_started": "🟡 未开始",
        "finished": "✅ 已结束",
    }
    with st.container(border=True):
        left, right = st.columns([4, 1])
        with left:
            st.markdown(f"### {match.opponents}")
            st.caption(
                f"{match.game} · {match.league or '未知赛事'} · "
                f"{match.begin_at.astimezone().strftime('%Y-%m-%d %H:%M %Z')}"
            )
            if match.score:
                st.markdown(f"比分：**{match.score}**")
        with right:
            st.markdown(status_labels.get(match.status, match.status))
            if match.url:
                st.link_button("比赛详情", match.url, use_container_width=True)


st.title("🎮 ArenaSchedule")
st.caption("电竞赛程与赛果数据台 · 数据每 5 分钟刷新")

token = _secret("PANDASCORE_TOKEN")
try:
    matches, source, fetched_at = load_matches(token)
except DataSourceError as exc:
    st.error(f"真实数据暂时不可用：{exc}")
    st.info("请稍后重试，或在 Streamlit Secrets 中配置 PANDASCORE_TOKEN。")
    st.stop()

st.caption(f"数据源：{source} ｜ 最近抓取：{fetched_at}")
if source == "OpenDota":
    st.info(
        "当前使用无需密钥的 OpenDota 职业 Dota 2 赛果。配置 PandaScore Token 后，"
        "将自动切换到 LoL、Valorant、CS2、Dota 2 等多项目赛程。"
    )

games = sorted({match.game for match in matches})
leagues = sorted({match.league for match in matches if match.league})
with st.sidebar:
    st.header("筛选")
    keyword = st.text_input("战队或赛事", placeholder="例如 Team Liquid")
    selected_games = st.multiselect("游戏", games, default=games)
    selected_leagues = st.multiselect("赛事", leagues)
    if st.button("立即刷新", use_container_width=True):
        st.cache_data.clear()
        st.rerun()

needle = keyword.strip().casefold()
filtered = [
    match
    for match in matches
    if match.game in selected_games
    and (not selected_leagues or match.league in selected_leagues)
    and (
        not needle
        or needle in match.opponents.casefold()
        or needle in match.league.casefold()
    )
]

summary = build_summary(filtered)
metric_cols = st.columns(4)
metric_cols[0].metric("比赛总数", summary.total)
metric_cols[1].metric("进行中 / 未开始", summary.active)
metric_cols[2].metric("覆盖赛事", summary.leagues)
metric_cols[3].metric("覆盖战队", summary.teams)

tab_matches, tab_daily, tab_data = st.tabs(
    ["🏆 比赛", "🔥 电竞日报", "📊 数据中心"]
)

with tab_matches:
    if not filtered:
        st.warning("没有符合当前筛选条件的比赛。")
    else:
        status_order = {"running": 0, "not_started": 1, "finished": 2}
        for item in sorted(
            filtered, key=lambda x: (status_order.get(x.status, 9), -x.begin_at.timestamp())
        )[:30]:
            match_card(item)

with tab_daily:
    st.markdown(build_daily_report(filtered, source=source))

with tab_data:
    frame = matches_to_frame(filtered)
    if frame.empty:
        st.info("暂无可展示的数据。")
    else:
        chart_data = (
            frame.groupby("赛事", as_index=False)
            .size()
            .sort_values("size", ascending=False)
            .head(10)
            .rename(columns={"size": "比赛数"})
        )
        st.subheader("赛事活跃度")
        st.bar_chart(chart_data, x="赛事", y="比赛数")
        st.subheader("明细数据")
        st.dataframe(frame, use_container_width=True, hide_index=True)
        st.download_button(
            "下载当前筛选结果（CSV）",
            frame.to_csv(index=False).encode("utf-8-sig"),
            file_name=f"arenaschedule-{datetime.now():%Y%m%d-%H%M}.csv",
            mime="text/csv",
        )
