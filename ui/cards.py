from __future__ import annotations

import html

import streamlit as st

from core.agent import AgentResponse
from core.domain import CHINA_TZ, Match
from features.analytics import STATUS_NAMES


def render_match_card(match: Match, favorite_teams: tuple[str, ...]) -> None:
    local_time = match.begin_at.astimezone(CHINA_TZ)
    status = STATUS_NAMES.get(match.status, match.status)
    details = " · ".join(
        dict.fromkeys(
            item
            for item in (match.series, match.stage, f"BO{match.best_of}" if match.best_of else None)
            if item and item != match.league_name
        )
    )
    favorite = " ★" if {match.home_team, match.away_team}.intersection(favorite_teams) else ""
    changed = " · 已改期" if match.rescheduled else ""
    score = f'<div class="match-score">{html.escape(match.score)}</div>' if match.score else ""
    stream = (
        f'<a class="match-link" href="{html.escape(match.stream_url, quote=True)}" '
        'target="_blank" rel="noopener noreferrer">转播链接 ↗</a>'
        if match.stream_url
        else ""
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


def render_agent_response(response: AgentResponse) -> None:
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
            query = (
                response.clarification.queries[index] if response.clarification.queries else option
            )
            if columns[index % len(columns)].button(option, key=f"clarify-{index}-{option}"):
                st.session_state.queued_query = query
                st.rerun()
