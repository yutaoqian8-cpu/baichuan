"""Streamlit entry point. Wire concrete providers and stores here."""

from __future__ import annotations

import os
from datetime import UTC, datetime, timedelta
from hashlib import sha256

import streamlit as st

from core.pandascore import GAME_ENDPOINTS, EsportsDataClient
from core.schedule import QuerySession
from core.storage import MatchCache, MemoryCache
from core.sync import DataSourceError, ScheduleData, SnapshotStore, load_schedule
from ui import page

st.set_page_config(
    page_title="ArenaSchedule · 智能电竞赛事助手",
    page_icon="🎮",
    layout="wide",
    initial_sidebar_state="auto",
)


def read_secret(name: str) -> str | None:
    try:
        value = st.secrets.get(name)
    except (FileNotFoundError, KeyError):
        value = None
    return value or os.getenv(name)


def _sync(token: str | None, store: SnapshotStore) -> ScheduleData:
    client = EsportsDataClient(token) if token else None
    try:
        return load_schedule(client, store, now=datetime.now(UTC))
    finally:
        if client is not None:
            client.session.close()


@st.cache_data(ttl=300, max_entries=4, show_spinner=False)
def _shared_schedule(token: str | None) -> ScheduleData:
    return _sync(token, MatchCache())


def _load(token: str | None, *, personal: bool, refresh: bool) -> ScheduleData:
    state = st.session_state
    identity = sha256(token.encode()).digest() if personal and token else None
    if state.get("personal_id") != identity:
        state.personal_id = identity
        state.personal_store = MemoryCache()
        state.personal_data = None
        state.conversation = QuerySession()
        state.favorite_teams = []
        state.queued_query = None
        state.query_input = ""
    if not personal:
        if refresh:
            _shared_schedule.clear(token)
        return _shared_schedule(token)
    now = datetime.now(UTC)
    if refresh or state.personal_data is None or now >= state.next_sync:
        state.personal_data = None
        state.personal_data = _sync(token, state.personal_store)
        state.next_sync = now + timedelta(minutes=5)
    return state.personal_data


def main() -> None:
    page.setup()
    configured = read_secret("PANDASCORE_TOKEN")
    token = configured
    with st.sidebar:
        st.markdown("### 赛程设置")
        if not configured:
            token = (
                st.text_input(
                    "PandaScore Token",
                    type="password",
                    help="手动输入时仅在当前会话缓存赛事，不会把 Token 写入本地文件。",
                ).strip()
                or None
            )
        refresh = st.button("↻ 刷新赛事数据", use_container_width=True)
    try:
        with st.spinner("正在同步真实赛事……"):
            data = _load(token, personal=bool(token and not configured), refresh=refresh)
    except DataSourceError as exc:
        page.show_error(str(exc))
        return
    page.render(data, tuple(GAME_ENDPOINTS))


if __name__ == "__main__":
    main()
