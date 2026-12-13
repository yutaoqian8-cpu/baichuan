"""Exercise the real Streamlit entry point without credentials or network access."""

from datetime import timedelta
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from core.domain import Match
from core.pandascore import EsportsDataClient
from core.sync import DataSourceError, Feed

APP = Path(__file__).resolve().parents[1] / "app.py"


@pytest.fixture
def app(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("PANDASCORE_TOKEN", raising=False)

    def offline(self, *, now):
        raise DataSourceError("offline", code="network")

    monkeypatch.setattr(EsportsDataClient, "fetch", offline)
    return AppTest.from_file(str(APP), default_timeout=15)


def fixture_feed(self, *, now):
    return Feed(
        tuple(
            Match(str(i), "英雄联盟", league, "BLG", "TES", now + timedelta(hours=i), "not_started")
            for i, league in enumerate(("LPL", "LDL"), start=1)
        ),
        "fixture",
    )


def test_without_token_or_cache(app):
    app.run()
    assert not app.exception
    assert "Token" in app.warning[0].value


def test_server_schedule_and_queries(app, monkeypatch):
    monkeypatch.setattr(EsportsDataClient, "fetch", fixture_feed)
    app.secrets["PANDASCORE_TOKEN"] = "fixture-global"
    app.run()
    assert not app.exception
    assert app.metric[0].value == "1"
    app.radio[0].set_value("全部已收录").run()
    assert app.metric[0].value == "2"
    app.button(key="quick-1").click().run()
    assert app.metric[0].value == "1"
    assert app.session_state.conversation.queries == 1
    next(b for b in app.button if b.label == "返回赛历").click().run()
    assert not app.exception and app.metric[0].value == "2"
    assert app.session_state.conversation.history == ["BLG 下一场比赛"]
    assert Path(".cache/matches.json").is_file()
    assert "fixture-global" not in Path(".cache/matches.json").read_text()


def test_personal_token_does_not_share_snapshots(app, monkeypatch):
    def personal(self, *, now):
        if self.token == "fixture-personal":
            return fixture_feed(self, now=now)
        raise DataSourceError("offline", code="network")

    monkeypatch.setattr(EsportsDataClient, "fetch", personal)
    app.run()
    app.text_input[0].set_value("fixture-personal").run()
    assert not app.exception and app.metric[0].value == "1"
    assert not Path(".cache/matches.json").exists()
    next(t for t in app.text_input if t.label == "PandaScore Token").set_value("different").run()
    assert not app.exception and app.warning[0].value == "offline"
    assert not app.metric
