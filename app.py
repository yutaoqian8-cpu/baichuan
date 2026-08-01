from __future__ import annotations

import html
import os
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

import streamlit as st

from core.agent import AgentResponse, ArenaScheduleAgent
from core.entities import EntityIndex
from core.pandascore import DataSourceError, EsportsDataClient, Match
from core.storage import MatchCache
from features.analytics import STATUS_NAMES, matches_to_frame
from features.calendar_export import matches_to_ics
from features.daily_report import build_daily_report
from features.query_agent import CHINA_TZ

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
            matches = client.fetch_matches()
            fetched_at = datetime.now(UTC)
            warnings = list(client.warnings)
            try:
                cache.save(matches, fetched_at)
            except OSError:
                warnings.append("本地缓存写入失败")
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


def _reset_conversation() -> None:
    st.session_state.conversation_context = None
    st.session_state.agent_response = None
    st.session_state.active_query = ""
    st.session_state.query_history = []
    st.session_state.query_input = ""


def _render_hero(data: DataLoadResult | None = None) -> None:
    data_label = "等待连接数据源"
    if data:
        age = datetime.now(UTC) - data.fetched_at.astimezone(UTC)
        freshness = (
            "刚刚更新"
            if age.total_seconds() < 600
            else f"{max(1, int(age.total_seconds() // 3600))} 小时前更新"
        )
        data_label = f"{data.source} · {freshness}"
    st.markdown(
        f"""
        <section class="arena-hero">
          <div class="arena-kicker">ARENASCHEDULE · LIVE ESPORTS INTELLIGENCE</div>
          <h1>你的智能电竞赛事助理</h1>
          <p>用自然语言查询 CS2、Valorant 与英雄联盟顶级赛事。支持多轮追问、战队简称、实时赛况与个性化关注。</p>
          <div style="margin-top:1rem"><span class="data-chip">● {html.escape(data_label)}</span></div>
        </section>
        """,
        unsafe_allow_html=True,
    )


def _render_match_card(match: Match, favorite_teams: tuple[str, ...]) -> None:
    local_time = match.begin_at.astimezone(CHINA_TZ)
    status = STATUS_NAMES.get(match.status, match.status)
    favorite = (
        " ★" if match.home_team in favorite_teams or match.away_team in favorite_teams else ""
    )
    score = html.escape(match.score or (f"BO{match.best_of}" if match.best_of else "待开赛"))
    st.markdown(
        f"""
        <article class="match-shell">
          <div class="match-top">
            <div>
              <div class="match-game">{html.escape(match.game)}{favorite}</div>
              <div class="match-title">{html.escape(match.opponents)}</div>
              <div class="match-meta">{html.escape(match.league)}<br>北京时间 · {local_time:%m月%d日 %H:%M}</div>
            </div>
            <div style="text-align:right">
              <span class="status-chip status-{html.escape(match.status)}">{html.escape(status)}</span>
              <div class="match-score" style="margin-top:.55rem">{score}</div>
            </div>
          </div>
        </article>
        """,
        unsafe_allow_html=True,
    )
    if match.stream_url:
        st.link_button("↗ 观看官方直播", match.stream_url, use_container_width=False)


def _render_agent_response(response: AgentResponse) -> None:
    confidence = f"理解置信度 {response.confidence:.0%}"
    insight_html = "".join(
        f"<div class='assistant-copy'>• {html.escape(item)}</div>" for item in response.insights
    )
    st.markdown(
        f"""
        <div class="assistant-panel">
          <div class="assistant-title">✦ 智能助理</div>
          <div class="assistant-copy">{html.escape(response.message)}</div>
          {insight_html}
          <span class="intent-chip">{html.escape(response.intent.description)} · {confidence}</span>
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
            query = option.split("（", 1)[0]
            if columns[index % len(columns)].button(option, key=f"clarify-{index}-{option}"):
                _queue_query(f"换成 {query}" if "（" in option else query)
                st.rerun()


_load_styles()
_init_state()

token = read_secret("PANDASCORE_TOKEN")
with st.sidebar:
    st.markdown("### ArenaSchedule")
    st.caption("真实赛事 · 北京时间")
    if not token:
        token = st.text_input(
            "PandaScore Token",
            type="password",
            help="Token 仅用于请求赛事，不会写入缓存。",
        )
    refresh = st.button("↻ 刷新赛事数据", use_container_width=True)
    if refresh:
        st.cache_data.clear()
        st.rerun()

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
        ["CS2", "Valorant", "英雄联盟"],
        default=["CS2", "Valorant", "英雄联盟"],
    )
    manual_statuses = st.multiselect(
        "赛事状态",
        ["running", "not_started", "finished"],
        default=["running", "not_started", "finished"],
        format_func=lambda value: STATUS_NAMES[value],
    )
    if st.button("清空对话", use_container_width=True):
        _reset_conversation()
        st.rerun()
    if st.session_state.query_history:
        with st.expander("最近查询"):
            for item in reversed(st.session_state.query_history[-5:]):
                st.caption("· " + item)
    with st.expander("隐私与运行指标"):
        usage = st.session_state.usage_metrics
        st.caption(f"本次会话查询 {usage['queries']} 次 · 零结果 {usage['zero_results']} 次")
        st.caption("指标仅保存在当前会话，不上传查询内容或 Token。")

if data.stale:
    st.warning("当前展示的是缓存数据，可能不是最新赛况；恢复网络后请点击刷新。")
elif data.warnings:
    st.info("部分赛事接口暂时不可用，页面已展示其余可用数据。")

st.markdown(
    "<div class='section-heading'><h3>问问赛事助理</h3><p>可以连续追问，例如先查 BLG，再说“只看赢了的”或“换成 TES”。</p></div>",
    unsafe_allow_html=True,
)

quick_prompts = ("今天有哪些直播", "BLG 下一场比赛", "本周 Valorant 赛程", "最近五场 CS2 比赛")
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

base_matches = [
    match for match in matches if match.game in manual_games and match.status in manual_statuses
]
queued_query = st.session_state.queued_query
st.session_state.queued_query = None
new_query = queued_query or quick_query or (query_input if submitted else None)

agent = ArenaScheduleAgent()
filter_signature = (
    tuple(sorted(manual_games)),
    tuple(sorted(manual_statuses)),
    tuple(sorted(favorites)),
)
if new_query is not None and new_query.strip():
    response = agent.answer(
        new_query,
        base_matches,
        context=st.session_state.conversation_context,
        favorite_teams=tuple(favorites),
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
elif st.session_state.agent_response is None:
    st.session_state.agent_response = agent.answer(
        "", base_matches, favorite_teams=tuple(favorites)
    )
elif st.session_state.last_filter_signature != filter_signature:
    st.session_state.agent_response = agent.answer(
        st.session_state.active_query,
        base_matches,
        context=st.session_state.conversation_context,
        favorite_teams=tuple(favorites),
    )
st.session_state.last_filter_signature = filter_signature

response = st.session_state.agent_response
_render_agent_response(response)
filtered = list(response.matches)

metrics = st.columns(4)
metrics[0].metric("查询结果", len(filtered))
metrics[1].metric("正在进行", sum(match.status == "running" for match in filtered))
metrics[2].metric("即将开始", sum(match.status == "not_started" for match in filtered))
metrics[3].metric("已结束", sum(match.status == "finished" for match in filtered))

st.markdown(
    "<div class='section-heading'><h3>赛事结果</h3><p>优先展示直播、关注战队和重要赛事。</p></div>",
    unsafe_allow_html=True,
)
tab_cards, tab_table, tab_report = st.tabs(["赛事卡片", "数据与导出", "智能简报"])
with tab_cards:
    if not filtered:
        st.info("暂无符合条件的赛事。可以使用上方建议调整查询。")
    else:
        for item in filtered[:50]:
            _render_match_card(item, tuple(favorites))
        if len(filtered) > 50:
            st.caption(f"已展示前 50 场，其余 {len(filtered) - 50} 场请在数据表查看。")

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
            file_name=f"arenaschedule-{datetime.now():%Y%m%d-%H%M}.csv",
            mime="text/csv",
            use_container_width=True,
        )
        upcoming = [match for match in filtered if match.status == "not_started"]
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
