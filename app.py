from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import requests
import streamlit as st
from dotenv import load_dotenv
from openai import OpenAI

load_dotenv()


@dataclass(frozen=True)
class Settings:
    openai_api_key: str
    pandascore_token: str
    openai_model: str
    timezone_name: str

    @classmethod
    def from_env(cls) -> "Settings":
        return cls(
            openai_api_key=os.getenv("OPENAI_API_KEY", "").strip(),
            pandascore_token=os.getenv("PANDASCORE_TOKEN", "").strip(),
            openai_model=os.getenv("OPENAI_MODEL", "gpt-5.6-luna").strip()
            or "gpt-5.6-luna",
            timezone_name=os.getenv("APP_TIMEZONE", "Asia/Shanghai").strip()
            or "Asia/Shanghai",
        )

BASE_URL = "https://api.pandascore.co"
SUPPORTED_GAMES = {"all", "lol", "valorant", "csgo"}
SUPPORTED_STATUSES = {"upcoming", "running", "past"}

GAME_LABELS = {
    "all": "全部项目",
    "lol": "英雄联盟",
    "valorant": "无畏契约",
    "csgo": "CS2",
}

STATUS_LABELS = {
    "upcoming": "即将开始",
    "running": "正在进行",
    "past": "已经结束",
}


class PandaScoreError(RuntimeError):
    """PandaScore API request or data error."""


def normalize_name(value: str | None) -> str:
    """Normalize team names for loose matching across spaces and punctuation."""
    if not value:
        return ""
    return re.sub(r"[^a-z0-9\u4e00-\u9fff]", "", value.casefold())


def parse_api_datetime(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def safe_timezone(timezone_name: str) -> ZoneInfo:
    try:
        return ZoneInfo(timezone_name)
    except ZoneInfoNotFoundError:
        return ZoneInfo("Asia/Shanghai")


def _team_candidates(match: dict[str, Any]) -> list[str]:
    candidates: list[str] = []
    for item in match.get("opponents") or []:
        opponent = item.get("opponent") or {}
        for key in ("name", "acronym", "slug"):
            value = opponent.get(key)
            if value:
                candidates.append(str(value))
    return candidates


def _matches_team(match: dict[str, Any], keyword: str) -> bool:
    normalized_keyword = normalize_name(keyword)
    if not normalized_keyword:
        return True
    for candidate in _team_candidates(match):
        normalized_candidate = normalize_name(candidate)
        if (
            normalized_keyword in normalized_candidate
            or normalized_candidate in normalized_keyword
        ):
            return True
    return False


def _stream_url(match: dict[str, Any]) -> str | None:
    for stream in match.get("streams_list") or []:
        raw_url = stream.get("raw_url") or stream.get("embed_url")
        if raw_url:
            return str(raw_url)
    return None


def _extract_result(match: dict[str, Any]) -> str | None:
    results = match.get("results") or []
    if not results:
        return None

    score_by_team: dict[int, int] = {}
    for result in results:
        team_id = result.get("team_id")
        score = result.get("score")
        if isinstance(team_id, int) and isinstance(score, int):
            score_by_team[team_id] = score

    labels: list[str] = []
    for item in match.get("opponents") or []:
        opponent = item.get("opponent") or {}
        team_id = opponent.get("id")
        name = opponent.get("name") or "TBD"
        if isinstance(team_id, int) and team_id in score_by_team:
            labels.append(f"{name} {score_by_team[team_id]}")

    return " : ".join(labels) if labels else None


def _compact_match(
    match: dict[str, Any], timezone_name: str
) -> dict[str, Any]:
    local_tz = safe_timezone(timezone_name)
    begin_at = parse_api_datetime(
        match.get("begin_at") or match.get("scheduled_at")
    )
    local_time = (
        begin_at.astimezone(local_tz).strftime("%Y-%m-%d %H:%M")
        if begin_at
        else "时间待定"
    )

    teams: list[str] = []
    for item in match.get("opponents") or []:
        opponent = item.get("opponent") or {}
        teams.append(opponent.get("name") or opponent.get("acronym") or "TBD")
    while len(teams) < 2:
        teams.append("TBD")

    videogame = match.get("videogame") or {}
    league = match.get("league") or {}
    serie = match.get("serie") or {}
    tournament = match.get("tournament") or {}
    winner = match.get("winner") or {}

    return {
        "match_id": match.get("id"),
        "game": videogame.get("name") or videogame.get("slug") or "未知项目",
        "time": local_time,
        "timezone": timezone_name,
        "team_1": teams[0],
        "team_2": teams[1],
        "league": league.get("name") or "未知联赛",
        "series": serie.get("full_name") or serie.get("name"),
        "tournament": tournament.get("name"),
        "format": match.get("match_type"),
        "games": match.get("number_of_games"),
        "status": match.get("status"),
        "winner": winner.get("name"),
        "score": _extract_result(match),
        "stream_url": _stream_url(match),
        "source_url": f"https://www.pandascore.co/matches/{match.get('id')}"
        if match.get("id")
        else None,
        "_sort_time": begin_at.isoformat() if begin_at else None,
    }


class PandaScoreClient:
    def __init__(self, token: str, timeout_seconds: int = 20) -> None:
        if not token:
            raise PandaScoreError("缺少 PANDASCORE_TOKEN，请先在 .env 中配置。")
        self.token = token
        self.timeout_seconds = timeout_seconds

    def search_matches(
        self,
        game: str = "all",
        status: str = "upcoming",
        team: str = "",
        days: int = 7,
        timezone_name: str = "Asia/Shanghai",
        limit: int = 20,
    ) -> dict[str, Any]:
        game = game.casefold().strip()
        status = status.casefold().strip()
        if game not in SUPPORTED_GAMES:
            raise PandaScoreError(f"不支持的游戏：{game}")
        if status not in SUPPORTED_STATUSES:
            raise PandaScoreError(f"不支持的状态：{status}")

        days = max(1, min(int(days), 30))
        limit = max(1, min(int(limit), 50))
        path = f"/matches/{status}" if game == "all" else f"/{game}/matches/{status}"
        params: dict[str, Any] = {
            "per_page": 100,
            "sort": "-begin_at" if status == "past" else "begin_at",
        }
        headers = {
            "Authorization": f"Bearer {self.token}",
            "Accept": "application/json",
            "User-Agent": "ArenaScheduleAgent/1.0",
        }

        try:
            response = requests.get(
                f"{BASE_URL}{path}",
                params=params,
                headers=headers,
                timeout=self.timeout_seconds,
            )
        except requests.RequestException as exc:
            raise PandaScoreError(f"连接 PandaScore 失败：{exc}") from exc

        if response.status_code == 401:
            raise PandaScoreError("PandaScore Token 无效或已过期。")
        if response.status_code == 403:
            raise PandaScoreError("当前 PandaScore 套餐没有访问该接口的权限。")
        if response.status_code == 429:
            raise PandaScoreError("PandaScore 请求过于频繁，请稍后再试。")
        try:
            response.raise_for_status()
        except requests.HTTPError as exc:
            raise PandaScoreError(
                f"PandaScore 返回错误 {response.status_code}：{response.text[:300]}"
            ) from exc

        try:
            raw_matches = response.json()
        except ValueError as exc:
            raise PandaScoreError("PandaScore 返回了无法解析的数据。") from exc
        if not isinstance(raw_matches, list):
            raise PandaScoreError("PandaScore 返回的数据格式异常。")

        now_utc = datetime.now(timezone.utc)
        future_limit = now_utc + timedelta(days=days)
        past_limit = now_utc - timedelta(days=days)

        filtered: list[dict[str, Any]] = []
        for raw in raw_matches:
            if not isinstance(raw, dict) or not _matches_team(raw, team):
                continue

            begin_at = parse_api_datetime(raw.get("begin_at") or raw.get("scheduled_at"))
            if status == "upcoming" and begin_at:
                if not (now_utc - timedelta(hours=2) <= begin_at <= future_limit):
                    continue
            elif status == "past" and begin_at:
                if not (past_limit <= begin_at <= now_utc + timedelta(hours=2)):
                    continue

            filtered.append(_compact_match(raw, timezone_name))

        filtered.sort(
            key=lambda item: item.get("_sort_time") or "9999",
            reverse=status == "past",
        )
        for item in filtered:
            item.pop("_sort_time", None)

        return {
            "query": {
                "game": game,
                "game_label": GAME_LABELS[game],
                "status": status,
                "status_label": STATUS_LABELS[status],
                "team": team,
                "days": days,
                "timezone": timezone_name,
            },
            "count": min(len(filtered), limit),
            "matches": filtered[:limit],
            "source": "PandaScore REST API",
            "notice": "比赛时间可能因赛事方调整而变化。",
        }

STATUS_TEXT = {
    "not_started": "未开始",
    "running": "进行中",
    "finished": "已结束",
    "canceled": "已取消",
    "postponed": "已延期",
}


def format_matches_markdown(payload: dict[str, Any]) -> str:
    matches = payload.get("matches") or []
    query = payload.get("query") or {}
    if not matches:
        team_text = f"‘{query.get('team')}’" if query.get("team") else "符合条件的"
        return (
            f"当前数据源没有查到{team_text}比赛。\n\n"
            "可能原因：赛程尚未公布、战队名称不完全匹配，或数据源暂未收录。"
        )

    title = f"### 找到 {len(matches)} 场比赛"
    blocks: list[str] = [title]
    for index, match in enumerate(matches, start=1):
        competition = " · ".join(
            part
            for part in (
                match.get("league"),
                match.get("series"),
                match.get("tournament"),
            )
            if part and part != "未知联赛"
        ) or "赛事名称待定"
        status = STATUS_TEXT.get(match.get("status"), match.get("status") or "未知")
        format_text = match.get("format") or (
            f"BO{match.get('games')}" if match.get("games") else "赛制待定"
        )
        score = f"\n- 比分：{match['score']}" if match.get("score") else ""
        winner = f"\n- 胜者：{match['winner']}" if match.get("winner") else ""
        stream = (
            f"\n- [观看直播]({match['stream_url']})"
            if match.get("stream_url")
            else ""
        )
        blocks.append(
            f"#### {index}. {match.get('team_1')} vs {match.get('team_2')}\n"
            f"- 时间：{match.get('time')}（{match.get('timezone')}）\n"
            f"- 项目：{match.get('game')}\n"
            f"- 赛事：{competition}\n"
            f"- 赛制：{format_text}\n"
            f"- 状态：{status}{score}{winner}{stream}"
        )

    blocks.append(f"> 数据来源：{payload.get('source')}。{payload.get('notice', '')}")
    return "\n\n".join(blocks)

TOOL_NAME = "search_esports_matches"

TOOLS = [
    {
        "type": "function",
        "name": TOOL_NAME,
        "description": (
            "查询英雄联盟、无畏契约、CS2或全部电竞项目的即将开始、"
            "正在进行或已结束比赛。只要用户询问真实赛程、对阵、时间或结果就必须调用。"
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "game": {
                    "type": "string",
                    "enum": ["all", "lol", "valorant", "csgo"],
                    "description": "英雄联盟用lol，无畏契约用valorant，CS2用csgo。",
                },
                "status": {
                    "type": "string",
                    "enum": ["upcoming", "running", "past"],
                    "description": "未来赛程upcoming，正在直播running，历史结果past。",
                },
                "team": {
                    "type": "string",
                    "description": "战队名或缩写；未指定时传空字符串。",
                },
                "days": {
                    "type": "integer",
                    "minimum": 1,
                    "maximum": 30,
                    "description": "查询未来或过去的天数。今天通常为1，本周通常为7。",
                },
                "timezone_name": {
                    "type": "string",
                    "description": "IANA时区，默认Asia/Shanghai。",
                },
            },
            "required": ["game", "status", "team", "days", "timezone_name"],
            "additionalProperties": False,
        },
        "strict": True,
    }
]


def build_instructions(timezone_name: str) -> str:
    now = datetime.now(ZoneInfo(timezone_name))
    return f"""
你是 ArenaSchedule，一名严谨的中文电竞赛程助手。
当前当地时间：{now.strftime('%Y-%m-%d %H:%M %A')}，默认时区：{timezone_name}。

规则：
1. 用户询问赛程、比赛时间、正在进行的比赛、历史比分或下一场比赛时，必须调用工具，禁止凭记忆编造。
2. 英雄联盟、LOL、LPL、LCK、MSI、全球总决赛映射到 lol。
3. 无畏契约、瓦罗兰特、Valorant、VCT 映射到 valorant。
4. CS、CS2、反恐精英映射到 csgo。
5. “今天/今晚”通常查询1天，“明天”可查询2天，“本周/未来一周”查询7天。
6. 默认用北京时间；用户明确要求日本时间时用 Asia/Tokyo。
7. 工具没有结果时明确说明，不要制造对阵、时间或比分。
8. 回答应简洁清楚，每场展示时间、对阵、赛事、赛制、状态；有比分、胜者、直播链接时一并展示。
9. 最后提醒：赛事时间可能因主办方调整而变化。
""".strip()


def run_agent(
    question: str,
    openai_api_key: str,
    pandascore_token: str,
    model: str = "gpt-5.6-luna",
    timezone_name: str = "Asia/Shanghai",
    history: list[dict[str, str]] | None = None,
) -> tuple[str, list[dict[str, Any]]]:
    if not openai_api_key:
        raise ValueError("缺少 OPENAI_API_KEY。")
    if not pandascore_token:
        raise ValueError("缺少 PANDASCORE_TOKEN。")

    client = OpenAI(api_key=openai_api_key)
    schedule_client = PandaScoreClient(pandascore_token)

    input_list: list[Any] = []
    for message in (history or [])[-6:]:
        role = message.get("role")
        content = message.get("content")
        if role in {"user", "assistant"} and content:
            input_list.append({"role": role, "content": content})
    input_list.append({"role": "user", "content": question})

    tool_results: list[dict[str, Any]] = []
    for _ in range(3):
        response = client.responses.create(
            model=model,
            instructions=build_instructions(timezone_name),
            tools=TOOLS,
            tool_choice="auto",
            input=input_list,
        )
        input_list += response.output
        function_calls = [
            item for item in response.output if item.type == "function_call"
        ]
        if not function_calls:
            text = response.output_text.strip()
            return text or "没有生成可显示的回答。", tool_results

        for item in function_calls:
            if item.name != TOOL_NAME:
                result: dict[str, Any] = {"error": f"未知工具：{item.name}"}
            else:
                try:
                    args = json.loads(item.arguments)
                    result = schedule_client.search_matches(**args)
                except (json.JSONDecodeError, TypeError, PandaScoreError) as exc:
                    result = {"error": str(exc)}
            tool_results.append(result)
            input_list.append(
                {
                    "type": "function_call_output",
                    "call_id": item.call_id,
                    "output": json.dumps(result, ensure_ascii=False),
                }
            )

    return "工具调用次数过多，请缩小查询范围后重试。", tool_results

st.set_page_config(
    page_title="ArenaSchedule 电竞赛程助手",
    page_icon="🎮",
    layout="wide",
)

st.markdown(
    """
<style>
.block-container {max-width: 1050px; padding-top: 2rem;}
[data-testid="stChatMessage"] {border: 1px solid rgba(128,128,128,.18); border-radius: 14px; padding: .35rem .65rem;}
.hero {padding: 1.2rem 1.4rem; border-radius: 18px; background: linear-gradient(135deg, rgba(97,78,228,.16), rgba(0,196,180,.10)); margin-bottom: 1rem;}
.small-note {opacity: .72; font-size: .9rem;}
</style>
""",
    unsafe_allow_html=True,
)

st.sidebar.caption("ArenaSchedule 2.0 · AI电竞赛事运营助手")

settings = Settings.from_env()

st.markdown(
    """
<div class="hero">
  <h1 style="margin:0">🎮 ArenaSchedule</h1>
  <p style="margin:.45rem 0 0">用中文查询 LOL、无畏契约和 CS2 的赛程、直播与比赛结果。</p>
</div>
""",
    unsafe_allow_html=True,
)

with st.sidebar:
    st.header("配置")
    openai_key = st.text_input(
        "OpenAI API Key",
        value=settings.openai_api_key,
        type="password",
        help="仅保存在当前运行进程中。推荐通过 .env 配置。",
    )
    pandascore_token = st.text_input(
        "PandaScore Token",
        value=settings.pandascore_token,
        type="password",
        help="赛程数据接口凭证。",
    )
    model = st.text_input("OpenAI 模型", value=settings.openai_model)
    timezone_name = st.selectbox(
        "默认时区",
        ["Asia/Shanghai", "Asia/Tokyo", "UTC"],
        index=["Asia/Shanghai", "Asia/Tokyo", "UTC"].index(
            settings.timezone_name
            if settings.timezone_name in {"Asia/Shanghai", "Asia/Tokyo", "UTC"}
            else "Asia/Shanghai"
        ),
    )
    st.divider()
    st.caption("密钥不会写入项目文件。不要把含真实密钥的 .env 上传到 GitHub。")

chat_tab, quick_tab, help_tab = st.tabs(["💬 智能体对话", "🔎 快捷查询", "📘 使用说明"])

with chat_tab:
    if "messages" not in st.session_state:
        st.session_state.messages = [
            {
                "role": "assistant",
                "content": "你好，我是 ArenaSchedule。你可以问：**BLG未来7天有什么比赛？** 或 **今晚有哪些无畏契约比赛？**",
            }
        ]

    top_cols = st.columns(4)
    examples = [
        "今晚有LPL比赛吗？",
        "BLG未来7天有什么比赛？",
        "现在有哪些无畏契约比赛？",
        "查询最近3天CS2比赛结果",
    ]
    for col, example in zip(top_cols, examples):
        if col.button(example, use_container_width=True):
            st.session_state.pending_prompt = example

    for message in st.session_state.messages:
        with st.chat_message(message["role"]):
            st.markdown(message["content"])

    prompt = st.chat_input("输入你的电竞赛程问题……")
    if not prompt and st.session_state.get("pending_prompt"):
        prompt = st.session_state.pop("pending_prompt")

    if prompt:
        st.session_state.messages.append({"role": "user", "content": prompt})
        with st.chat_message("user"):
            st.markdown(prompt)

        with st.chat_message("assistant"):
            if not openai_key or not pandascore_token:
                missing = []
                if not openai_key:
                    missing.append("OpenAI API Key")
                if not pandascore_token:
                    missing.append("PandaScore Token")
                answer = "请先在左侧配置：" + "、".join(missing) + "。"
                st.warning(answer)
            else:
                with st.spinner("正在理解问题并查询赛程……"):
                    try:
                        history = st.session_state.messages[:-1]
                        answer, tool_results = run_agent(
                            question=prompt,
                            openai_api_key=openai_key,
                            pandascore_token=pandascore_token,
                            model=model,
                            timezone_name=timezone_name,
                            history=history,
                        )
                        st.markdown(answer)
                        if tool_results:
                            with st.expander("查看本次工具返回的数据"):
                                st.json(tool_results)
                    except Exception as exc:
                        answer = f"查询失败：{exc}"
                        st.error(answer)
        st.session_state.messages.append({"role": "assistant", "content": answer})

    if st.button("清空对话"):
        st.session_state.messages = []
        st.rerun()

with quick_tab:
    st.subheader("无需 OpenAI Key 的结构化查询")
    st.caption("此页直接访问 PandaScore，适合先测试 Token 和赛程数据。")
    with st.form("quick_search"):
        col1, col2, col3, col4 = st.columns([1.2, 1.2, 1.5, 1])
        game = col1.selectbox(
            "游戏", ["lol", "valorant", "csgo", "all"],
            format_func=lambda value: {
                "lol": "英雄联盟",
                "valorant": "无畏契约",
                "csgo": "CS2",
                "all": "全部项目",
            }[value],
        )
        status = col2.selectbox(
            "状态", ["upcoming", "running", "past"],
            format_func=lambda value: {
                "upcoming": "即将开始",
                "running": "正在进行",
                "past": "已经结束",
            }[value],
        )
        team = col3.text_input("战队（可留空）", placeholder="例如 BLG、GEN、EDG")
        days = col4.number_input("天数", min_value=1, max_value=30, value=7)
        submitted = st.form_submit_button("查询比赛", use_container_width=True)

    if submitted:
        if not pandascore_token:
            st.warning("请先在左侧填写 PandaScore Token。")
        else:
            with st.spinner("正在查询 PandaScore……"):
                try:
                    payload = PandaScoreClient(pandascore_token).search_matches(
                        game=game,
                        status=status,
                        team=team,
                        days=int(days),
                        timezone_name=timezone_name,
                    )
                    st.markdown(format_matches_markdown(payload))
                    with st.expander("查看原始整理数据"):
                        st.json(payload)
                except PandaScoreError as exc:
                    st.error(str(exc))

with help_tab:
    st.subheader("本地运行")
    st.code(
        """# 1. 安装 Python 3.11 或更高版本
# 2. 在项目目录执行
python -m venv .venv

# Windows
.venv\\Scripts\\activate

# macOS / Linux
source .venv/bin/activate

pip install -r requirements.txt
copy .env.example .env   # Windows
# cp .env.example .env   # macOS / Linux

# 编辑 .env，填入两个密钥
streamlit run app.py""",
        language="bash",
    )
    st.subheader("推荐问题")
    st.markdown(
        "- BLG 下一场比赛是什么时候？\n"
        "- 今晚有 LPL 比赛吗？\n"
        "- 本周有哪些 VCT 比赛？\n"
        "- 现在有哪些 CS2 比赛正在进行？\n"
        "- 查询 GEN 最近三天的比赛结果。"
    )
    st.info("第一版依赖 PandaScore 的数据覆盖；小型赛事、刚调整的赛程可能存在延迟。")
