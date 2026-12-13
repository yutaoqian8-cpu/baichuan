from __future__ import annotations

import html
from datetime import UTC, datetime
from itertools import groupby
from pathlib import Path

import streamlit as st

from core.domain import CHINA_TZ, PAST_DAYS, UPCOMING_DAYS, Match
from core.entities import team_names
from core.schedule import Filters, QuerySession, View, outside_window
from core.sync import ScheduleData
from features.analytics import STATUS_NAMES, matches_to_frame
from features.calendar_export import matches_to_ics
from features.daily_report import build_daily_report
from ui.cards import render_agent_response, render_match_card

CARDS_PER_PAGE = 18
WEEKDAYS = "一二三四五六日"


def _load_styles() -> None:
    css_path = Path(__file__).resolve().parents[1] / "assets" / "styles.css"
    st.markdown(f"<style>{css_path.read_text(encoding='utf-8')}</style>", unsafe_allow_html=True)


def _reset_conversation(*, clear_history: bool = True) -> None:
    st.session_state.conversation.reset(clear_history=clear_history)
    st.session_state.query_input = ""
    st.session_state.queued_query = None


def _render_hero(data: ScheduleData | None = None) -> None:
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


def setup() -> None:
    _load_styles()
    if "conversation" not in st.session_state:
        st.session_state.conversation = QuerySession()
        st.session_state.favorite_teams = []


def show_error(message: str) -> None:
    _render_hero()
    st.warning(message)
    st.markdown(
        """
        #### 首次使用

        1. 前往 [PandaScore](https://www.pandascore.co/) 注册并复制 API Token。
        2. 在左侧输入 Token；正式部署请使用 Streamlit Secrets。
        3. 手动输入 Token 时，完整赛程仅缓存在当前会话。
        """
    )
    st.stop()


def _sidebar(
    data: ScheduleData, games: tuple[str, ...]
) -> tuple[tuple[str, ...], frozenset[str], frozenset[str]]:
    teams = team_names(data.matches)
    with st.sidebar:
        st.divider()
        st.markdown("#### 个性化")
        favorites = st.multiselect(
            "关注战队",
            teams,
            default=[team for team in st.session_state.favorite_teams if team in teams],
            placeholder="选择你关注的战队",
        )
        st.session_state.favorite_teams = favorites
        manual_games = st.multiselect(
            "游戏范围",
            list(games),
            default=list(games),
        )
        manual_statuses = st.multiselect(
            "赛事状态",
            list(STATUS_NAMES),
            default=list(STATUS_NAMES),
            format_func=lambda value: STATUS_NAMES[value],
        )

        st.button("清空对话", use_container_width=True, on_click=_reset_conversation)
    return tuple(favorites), frozenset(manual_games), frozenset(manual_statuses)


def _history(session: QuerySession) -> None:
    with st.sidebar:
        if session.history:
            with st.expander("最近查询"):
                for item in reversed(session.history):
                    st.caption("· " + item)
        with st.expander("隐私与运行指标"):
            st.caption(f"本次会话查询 {session.queries} 次 · 零结果 {session.zero_results} 次")
            st.caption("指标仅保存在当前会话，不上传查询内容或 Token。")


def _query_form() -> tuple[str | None, bool]:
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

    queued = st.session_state.pop("queued_query", None)
    return queued or quick_query or (query_input if submitted else None), scope == "重点赛事"


def render(data: ScheduleData, games: tuple[str, ...]) -> None:
    session: QuerySession = st.session_state.conversation
    _render_hero(data)
    favorites, selected_games, statuses = _sidebar(data, games)
    if data.stale:
        st.warning("正在使用上次保存的赛程。比分、状态和开赛时间可能已更新。")
    elif data.warnings:
        st.info("本次只加载了部分赛事。")
    if data.warnings:
        with st.expander("查看数据状态"):
            for warning in data.warnings:
                st.write(warning)

    if data.cache_error:
        st.warning("赛事已加载，但无法保存本地缓存。")
    query, mainstream = _query_form()
    filters = Filters(selected_games, statuses, mainstream, favorites)
    now = datetime.now(CHINA_TZ)
    view = View.UPCOMING
    if not (query or "").strip() and session.response is None:
        view = View(st.selectbox("赛历视图", [item.value for item in View]))
    filtered = session.run(data, filters, now=now, query=query, view=view)
    _history(session)
    response = session.response
    if response:
        render_agent_response(response)
        if outside_window(response, data.fetched_at):
            st.caption("查询日期超出已加载范围，结果可能不完整。")
        st.button("返回赛历", on_click=_reset_conversation, kwargs={"clear_history": False})
    recent_results = response.intent.statuses == {"finished"} if response else view == View.RECENT
    _results(filtered, favorites, recent_results, data, now)


def _results(
    filtered: list[Match],
    favorites: tuple[str, ...],
    recent_results: bool,
    data: ScheduleData,
    now: datetime,
) -> None:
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
                    render_match_card(match, favorites)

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
            upcoming = [
                match
                for match in filtered
                if match.status == "not_started" and match.begin_at >= now
            ]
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
