from __future__ import annotations

import html
import os
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from itertools import groupby
from pathlib import Path

import streamlit as st

from core.agent import AgentResponse, ArenaScheduleAgent
from core.entities import EntityIndex
from core.pandascore import (
    GAME_ENDPOINTS,
    PAST_DAYS,
    UPCOMING_DAYS,
    DataSourceError,
    EsportsDataClient,
    Match,
    is_mainstream_match,
)
from core.storage import MatchCache
from features.analytics import STATUS_NAMES, matches_to_frame
from features.calendar_export import matches_to_ics
from features.daily_report import build_daily_report
from features.query_agent import CHINA_TZ

CARDS_PER_PAGE = 18
WEEKDAYS = "一二三四五六日"

st.set_page_config(
    page_title="ArenaSchedule · 智能电竞赛事助手",
    page_icon="🎮",
    layout="wide",
    initial_sidebar_state="auto",
)


@dataclass(frozen=True)
class DataLoadResult:
    matches: tuple[Match, ...]
    fetched_at: datetime
    source: str
    stale: bool = False
    warnings: tuple[str, ...] = ()


def _load_styles() -> None:
    css_path = Path(__file__).parent / "assets" / "styles.css"
    st.markdown(f"<style>{css_path.read_text(encoding='utf-8')}</style>", unsafe_allow_html=True)


def read_secret(name: str) -> str | None:
    try:
        value = st.secrets.get(name)
    except (FileNotFoundError, KeyError):
        value = None
    return value or os.getenv(name)


@st.cache_data(ttl=300, show_spinner=False)
def load_matches(token: str | None) -> DataLoadResult:
    cache = MatchCache()
    if token:
        try:
            client = EsportsDataClient(token)
            fetched_at = datetime.now(UTC)
            matches = client.fetch_matches(now=fetched_at)
            warnings = list(client.warnings)
            if not warnings:
                try:
                    cache.save(matches, fetched_at)
                except OSError:
                    pass
            return DataLoadResult(
                matches=tuple(matches),
                fetched_at=fetched_at,
                source="PandaScore 实时数据",
                warnings=tuple(warnings),
            )
        except DataSourceError as exc:
            snapshot = cache.load()
            if snapshot:
                return DataLoadResult(
                    matches=snapshot.matches,
                    fetched_at=snapshot.fetched_at,
                    source="本地降级缓存",
                    stale=True,
                    warnings=(str(exc),),
                )
            raise
    snapshot = cache.load()
    if snapshot:
        return DataLoadResult(
            matches=snapshot.matches,
            fetched_at=snapshot.fetched_at,
            source="本地缓存",
            stale=snapshot.stale,
        )
    raise DataSourceError("需要 PandaScore API Token 才能首次获取真实赛事", code="missing_token")


def _init_state() -> None:
    defaults = {
        "conversation_context": None,
        "agent_response": None,
        "active_query": "",
        "active_query_context": None,
        "query_history": [],
        "favorite_teams": [],
        "queued_query": None,
        "usage_metrics": {"queries": 0, "zero_results": 0, "clarifications": 0},
        "last_filter_signature": None,
    }
    for key, value in defaults.items():
        if key not in st.session_state:
            st.session_state[key] = value


def _queue_query(query: str) -> None:
    st.session_state.queued_query = query


def _reset_conversation(*, clear_history: bool = True) -> None:
    st.session_state.conversation_context = None
    st.session_state.agent_response = None
    st.session_state.active_query = ""
    st.session_state.active_query_context = None
    if clear_history:
        st.session_state.query_history = []
    st.session_state.query_input = ""


def _render_hero(data: DataLoadResult | None = None) -> None:
    data_label = "等待连接数据源"
    if data:
        minutes = max(0, int((datetime.now(UTC) - data.fetched_at).total_seconds() // 60))
        if minutes < 1:
            freshness = "刚刚更新"
        elif minutes < 60:
            freshness = f"{minutes} 分钟前更新"
        else:
            freshness = f"{minutes // 60} 小时前更新"
        data_label = f"{data.source} · {freshness}"
    st.markdown(
        f"""
        <section class="arena-hero">
          <h1>ArenaSchedule</h1>
          <p>英雄联盟 · 无畏契约 · CS2</p>
          <div style="margin-top:1rem"><span class="data-chip">● {html.escape(data_label)}</span></div>
        </section>
        """,
        unsafe_allow_html=True,
    )


def _render_match_card(match: Match, favorite_teams: tuple[str, ...]) -> None:
    local_time = match.begin_at.astimezone(CHINA_TZ)
    status = STATUS_NAMES.get(match.status, match.status)
    details = " · ".join(
        dict.fromkeys(
            item for item in (match.series, match.stage, f"BO{match.best_of}" if match.best_of else None)
            if item and item != match.league_name
        )
    )
    favorite = " ★" if {match.home_team, match.away_team}.intersection(favorite_teams) else ""
    changed = " · 已改期" if match.rescheduled else ""
    score = f'<div class="match-score">{html.escape(match.score)}</div>' if match.score else ""
    stream = (
        f'<a class="match-link" href="{html.escape(match.stream_url, quote=True)}" '
        'target="_blank" rel="noopener noreferrer">转播链接 ↗</a>'
        if match.stream_url else ""
    )
    st.markdown(
        f"""
        <article class="match-shell">
          <div class="match-top">
            <div class="match-time">
              <time datetime="{local_time.isoformat()}">{local_time:%H:%M}</time>
              <small>{local_time:%m/%d}{changed}</small>
            </div>
            <div class="match-body">
              <div class="match-game">{html.escape(match.game)} · {html.escape(match.league_name or match.league)}{favorite}</div>
              <div class="match-title">{html.escape(match.opponents)}</div>
              <div class="match-meta">{html.escape(details)}</div>
            </div>
            <div class="match-result">
              <span class="status-chip status-{html.escape(match.status)}">{html.escape(status)}</span>
              {score}
              {stream}
            </div>
          </div>
        </article>
        """,
        unsafe_allow_html=True,
    )


def _render_agent_response(response: AgentResponse) -> None:
    insight_html = "".join(
        f"<div class='assistant-copy'>• {html.escape(item)}</div>" for item in response.insights
    )
    st.markdown(
        f"""
        <div class="assistant-panel">
          <div class="assistant-title">✦ 智能助理</div>
          <div class="assistant-copy">{html.escape(response.message)}</div>
          {insight_html}
          <span class="intent-chip">{html.escape(response.intent.description)}</span>
        </div>
        """,
        unsafe_allow_html=True,
    )
    if response.suggestions:
        st.caption("建议 · " + " ｜ ".join(response.suggestions))
    if response.clarification:
        st.markdown(f"**{response.clarification.prompt}**")
        columns = st.columns(min(3, len(response.clarification.options)))
        for index, option in enumerate(response.clarification.options):
            query = response.clarification.queries[index] if response.clarification.queries else option
            if columns[index % len(columns)].button(option, key=f"clarify-{index}-{option}"):
                _queue_query(query)
                st.rerun()


_load_styles()
_init_state()

token = read_secret("PANDASCORE_TOKEN")
with st.sidebar:
    st.markdown("### 赛程设置")
    if not token:
        token = st.text_input(
            "PandaScore Token",
            type="password",
            help="Token 仅用于请求赛事，不会写入缓存。",
        )
    refresh = st.button("↻ 刷新赛事数据", use_container_width=True)
    if refresh:
        load_matches.clear()

try:
    with st.spinner("正在同步真实赛事……"):
        data = load_matches(token)
except DataSourceError as exc:
    _render_hero()
    st.warning(str(exc))
    st.markdown(
        """
        #### 首次使用

        1. 前往 [PandaScore](https://www.pandascore.co/) 注册并复制 API Token。
        2. 在左侧输入 Token；正式部署请使用 Streamlit Secrets。
        3. 成功获取一次数据后，短时网络故障仍可使用本地缓存。
        """
    )
    st.stop()

matches = list(data.matches)
entity_index = EntityIndex(matches)
_render_hero(data)

with st.sidebar:
    st.divider()
    st.markdown("#### 个性化")
    favorites = st.multiselect(
        "关注战队",
        entity_index.teams,
        default=[team for team in st.session_state.favorite_teams if team in entity_index.teams],
        placeholder="选择你关注的战队",
    )
    st.session_state.favorite_teams = favorites
    manual_games = st.multiselect(
        "游戏范围",
        list(GAME_ENDPOINTS),
        default=list(GAME_ENDPOINTS),
    )
    manual_statuses = st.multiselect(
        "赛事状态",
        ["running", "not_started", "finished"],
        default=["running", "not_started", "finished"],
        format_func=lambda value: STATUS_NAMES[value],
    )
    st.button("清空对话", use_container_width=True, on_click=_reset_conversation)
    if st.session_state.query_history:
        with st.expander("最近查询"):
            for item in reversed(st.session_state.query_history[-5:]):
                st.caption("· " + item)
    with st.expander("隐私与运行指标"):
        usage = st.session_state.usage_metrics
        st.caption(f"本次会话查询 {usage['queries']} 次 · 零结果 {usage['zero_results']} 次")
        st.caption("指标仅保存在当前会话，不上传查询内容或 Token。")

if data.stale:
    st.warning("正在使用上次保存的赛程。比分、状态和开赛时间可能已更新。")
elif data.warnings:
    st.info("本次只加载了部分赛事。")
if data.warnings:
    with st.expander("查看数据状态"):
        for warning in data.warnings:
            st.write(warning)

st.subheader("赛程查询")
st.caption(f"北京时间 · 已结束赛事回看 {PAST_DAYS} 天 · 未开始赛事前瞻 {UPCOMING_DAYS} 天")


quick_prompts = ("今天有哪些直播", "BLG 下一场比赛", "本周无畏契约赛程", "最近五场 CS2 比赛")
quick_columns = st.columns(4)
quick_query: str | None = None
for index, prompt in enumerate(quick_prompts):
    if quick_columns[index].button(prompt, use_container_width=True, key=f"quick-{index}"):
        quick_query = prompt

with st.form("query-form", clear_on_submit=False):
    query_input = st.text_input(
        "自然语言查询",
        placeholder="例如：BLG 最近五场比赛，然后继续问“只看赢了的”",
        label_visibility="collapsed",
        key="query_input",
    )
    submitted = st.form_submit_button("智能查询", use_container_width=True, type="primary")

scope = st.radio("赛事范围", ("重点赛事", "全部已收录"), horizontal=True)
base_matches = [
    match for match in matches
    if match.game in manual_games
    and match.status in manual_statuses
    and (scope == "全部已收录" or is_mainstream_match(match))
]

now = datetime.now(CHINA_TZ)
today = now.date()
queued_query = st.session_state.queued_query
st.session_state.queued_query = None
new_query = queued_query or quick_query or (query_input if submitted else None)
agent = ArenaScheduleAgent()
filter_signature = (
    data.fetched_at,
    today,
    scope,
    tuple(sorted(manual_games)),
    tuple(sorted(manual_statuses)),
    tuple(sorted(favorites)),
)

if new_query and new_query.strip():
    st.session_state.active_query_context = st.session_state.conversation_context
    response = agent.answer(
        new_query, base_matches, now=now,
        context=st.session_state.active_query_context, favorite_teams=tuple(favorites),
    )
    st.session_state.agent_response = response
    st.session_state.conversation_context = response.context
    st.session_state.active_query = new_query
    if not st.session_state.query_history or st.session_state.query_history[-1] != new_query:
        st.session_state.query_history.append(new_query)
    usage = st.session_state.usage_metrics
    usage["queries"] += 1
    usage["zero_results"] += int(not response.matches and response.clarification is None)
    usage["clarifications"] += int(response.clarification is not None)
elif st.session_state.active_query and st.session_state.last_filter_signature != filter_signature:
    response = agent.answer(
        st.session_state.active_query, base_matches, now=now,
        context=st.session_state.active_query_context, favorite_teams=tuple(favorites),
    )
    st.session_state.agent_response = response
    st.session_state.conversation_context = response.context
st.session_state.last_filter_signature = filter_signature

response = st.session_state.agent_response
if response is not None:
    _render_agent_response(response)
    filtered = list(response.matches)
    if response.intent.start and response.intent.end and (
        response.intent.start < data.fetched_at - timedelta(days=PAST_DAYS)
        or response.intent.end > data.fetched_at + timedelta(days=UPCOMING_DAYS)
    ):
        st.caption("查询日期超出已加载范围，结果可能不完整。")
    if st.session_state.active_query:
        st.button("返回赛历", on_click=_reset_conversation, kwargs={"clear_history": False})
else:
    view = st.selectbox("赛历视图", ("未来 7 天与直播", "今天", "近 7 天赛果", "全部已加载"))
    filtered = base_matches
    if view == "今天":
        filtered = [match for match in filtered if match.begin_at.astimezone(CHINA_TZ).date() == today]
    elif view == "近 7 天赛果":
        since = today - timedelta(days=6)
        filtered = [
            match for match in filtered
            if match.status == "finished" and since <= match.begin_at.astimezone(CHINA_TZ).date() <= today
        ]
        filtered = list(reversed(filtered))
    elif view == "未来 7 天与直播":
        until = today + timedelta(days=7)
        filtered = [
            match for match in filtered
            if match.status == "running"
            or (match.status == "not_started" and now <= match.begin_at and match.begin_at.astimezone(CHINA_TZ).date() < until)
        ]

metrics = st.columns(4)
metrics[0].metric("比赛", len(filtered))
metrics[1].metric("进行中", sum(match.status == "running" for match in filtered))
metrics[2].metric("未开始", sum(match.status == "not_started" for match in filtered))
metrics[3].metric("已结束", sum(match.status == "finished" for match in filtered))

tab_cards, tab_table, tab_report = st.tabs(["赛历", "结果与导出", "赛程简报"])
with tab_cards:
    if not filtered:
        st.info("暂无符合条件的比赛。可切换赛事范围、赛历视图或查询其他日期。")
    else:
        recent_results = (
            response.intent.statuses == {"finished"} if response is not None else view == "近 7 天赛果"
        )
        ordered = sorted(filtered, key=lambda item: item.begin_at, reverse=recent_results)
        pages = (len(ordered) + CARDS_PER_PAGE - 1) // CARDS_PER_PAGE
        page = 1
        if pages > 1:
            page = st.selectbox(
                "赛历页码",
                range(1, pages + 1),
                format_func=lambda value: f"第 {value} / {pages} 页",
            )
        start = (page - 1) * CARDS_PER_PAGE
        for day, events in groupby(
            ordered[start : start + CARDS_PER_PAGE],
            key=lambda item: item.begin_at.astimezone(CHINA_TZ).date(),
        ):
            st.markdown(f"#### {day:%m月%d日} · 周{WEEKDAYS[day.weekday()]}")
            for match in events:
                _render_match_card(match, tuple(favorites))

with tab_table:
    frame = matches_to_frame(filtered)
    if frame.empty:
        st.info("暂无可导出的数据。")
    else:
        st.dataframe(frame, use_container_width=True, hide_index=True)
        csv_column, calendar_column = st.columns(2)
        csv_column.download_button(
            "下载查询结果（CSV）",
            frame.to_csv(index=False).encode("utf-8-sig"),
            file_name=f"arenaschedule-{now:%Y%m%d-%H%M}.csv",
            mime="text/csv",
            use_container_width=True,
        )
        upcoming = [match for match in filtered if match.status == "not_started" and match.begin_at >= now]
        calendar_column.download_button(
            "加入日历并提前 15 分钟提醒",
            matches_to_ics(upcoming),
            file_name="arenaschedule-reminders.ics",
            mime="text/calendar",
            disabled=not upcoming,
            use_container_width=True,
        )

with tab_report:
    st.markdown(build_daily_report(filtered, data.source))

st.markdown(
    f"<p class='tiny-note'>数据来源：{html.escape(data.source)} · 更新时间：{data.fetched_at.astimezone(CHINA_TZ):%Y-%m-%d %H:%M:%S} · 所有时间均为北京时间</p>",
    unsafe_allow_html=True,
)
