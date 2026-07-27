from __future__ import annotations

import os
from datetime import datetime, timezone

import streamlit as st

from core.pandascore import DataSourceError, EsportsDataClient, Match
from features.analytics import STATUS_NAMES, matches_to_frame
from features.query_agent import CHINA_TZ, query_matches, understand_query


st.set_page_config(
    page_title="ArenaSchedule · 真实电竞赛事助手",
    page_icon="🎮",
    layout="wide",
)


def read_secret(name: str) -> str | None:
    try:
        value = st.secrets.get(name)
    except (FileNotFoundError, KeyError):
        value = None
    return value or os.getenv(name)


@st.cache_data(ttl=300, show_spinner=False)
def load_matches(token: str) -> tuple[list[Match], str]:
    matches = EsportsDataClient(token).fetch_matches()
    fetched_at = datetime.now(timezone.utc).astimezone(CHINA_TZ).strftime(
        "%Y-%m-%d %H:%M:%S"
    )
    return matches, fetched_at


def match_card(match: Match) -> None:
    icons = {"running": "🔴", "not_started": "🟡", "finished": "✅"}
    local_time = match.begin_at.astimezone(CHINA_TZ)
    with st.container(border=True):
        main, side = st.columns([5, 1])
        with main:
            st.markdown(f"### {match.opponents}")
            st.caption(
                f"{match.game} · {match.league} · 北京时间 {local_time:%m-%d %H:%M}"
            )
            details = []
            if match.score:
                details.append(f"比分 **{match.score}**")
            if match.best_of:
                details.append(f"BO{match.best_of}")
            if details:
                st.markdown(" · ".join(details))
        with side:
            st.markdown(
                f"{icons.get(match.status, '⚪')} "
                f"{STATUS_NAMES.get(match.status, match.status)}"
            )
            if match.stream_url:
                st.link_button("观看直播", match.stream_url, use_container_width=True)


st.title("🎮 ArenaSchedule")
st.caption("CS2 · VCT · LPL/LCK/LEC/LCS｜顶级赛事、实时状态与赛果查询")

token = read_secret("PANDASCORE_TOKEN")
with st.sidebar:
    st.header("数据设置")
    if not token:
        token = st.text_input(
            "PandaScore API Token",
            type="password",
            help="Token 只用于本次会话。正式部署请使用 Streamlit Secrets。",
        )
    if st.button("立即刷新真实数据", use_container_width=True):
        st.cache_data.clear()
        st.rerun()

if not token:
    st.warning("要查询真实赛事，需要先配置免费的 PandaScore API Token。")
    st.markdown(
        """
1. 前往 [PandaScore](https://www.pandascore.co/) 注册并复制 API Token。
2. 如果只是本地试用，可在左侧临时输入 Token。
3. 如果部署在 Streamlit Cloud，请在 **Settings → Secrets** 中填写：

```toml
PANDASCORE_TOKEN = "你的Token"
```
"""
    )
    st.stop()

try:
    with st.spinner("正在同步真实赛事数据……"):
        matches, fetched_at = load_matches(token)
except DataSourceError as exc:
    st.error(str(exc))
    st.info("请检查 Token 是否有效，或稍后点击“立即刷新真实数据”。")
    st.stop()

st.success(f"已连接 PandaScore · 共取得 {len(matches)} 场主流真实赛事 · {fetched_at} 更新")
st.caption(
    "收录范围：LoL 四大联赛及国际赛；Valorant VCT 主赛；"
    "CS2 Major、IEM、ESL、BLAST、PGL 等顶级赛事。"
)

st.subheader("🤖 智能查询助手")
st.caption("可以输入：明天有哪些 Valorant 比赛｜查 BLG 最近的比赛｜今天 CS2 直播")
query = st.text_input(
    "用一句话描述你要查的赛事",
    placeholder="例如：查一下明天的 LOL 比赛",
    label_visibility="collapsed",
)

with st.sidebar:
    st.header("手动筛选")
    manual_games = st.multiselect(
        "游戏",
        ["CS2", "Valorant", "英雄联盟"],
        default=["CS2", "Valorant", "英雄联盟"],
    )
    manual_statuses = st.multiselect(
        "状态",
        ["running", "not_started", "finished"],
        default=["running", "not_started", "finished"],
        format_func=lambda value: STATUS_NAMES[value],
    )

base_matches = [
    match
    for match in matches
    if match.game in manual_games and match.status in manual_statuses
]

if query.strip():
    intent = understand_query(query)
    filtered = query_matches(base_matches, intent)
    st.info(f"我理解的查询：{intent.description}｜找到 {len(filtered)} 场")
else:
    filtered = query_matches(base_matches, understand_query(""))

running_count = sum(match.status == "running" for match in filtered)
upcoming_count = sum(match.status == "not_started" for match in filtered)
finished_count = sum(match.status == "finished" for match in filtered)
metrics = st.columns(4)
metrics[0].metric("查询结果", len(filtered))
metrics[1].metric("进行中", running_count)
metrics[2].metric("未开始", upcoming_count)
metrics[3].metric("已结束", finished_count)

tab_cards, tab_table = st.tabs(["赛事列表", "数据表"])
with tab_cards:
    if not filtered:
        st.warning("没有找到符合条件的比赛。可以减少关键词或放宽左侧筛选条件。")
    else:
        for item in filtered[:50]:
            match_card(item)
        if len(filtered) > 50:
            st.caption(f"当前展示前 50 场，其余 {len(filtered) - 50} 场可在数据表查看。")

with tab_table:
    frame = matches_to_frame(filtered)
    if frame.empty:
        st.info("暂无数据。")
    else:
        st.dataframe(frame, use_container_width=True, hide_index=True)
        st.download_button(
            "下载查询结果（CSV）",
            frame.to_csv(index=False).encode("utf-8-sig"),
            file_name=f"arenaschedule-{datetime.now():%Y%m%d-%H%M}.csv",
            mime="text/csv",
        )

st.caption("赛事数据来自 PandaScore；页面缓存 5 分钟。时间统一显示为北京时间。")
