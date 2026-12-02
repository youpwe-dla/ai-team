"""Audit log: every request leaves exactly one record, no request text by default,
and the privacy check catches client data that reached a cloud model."""

import json

import pytest

from ai_team import audit, cli
from ai_team.settings import Settings


@pytest.fixture
def settings(tmp_path, monkeypatch):
    s = Settings(audit_dir=str(tmp_path / "audit"), _env_file=None)
    monkeypatch.setattr(audit, "get_settings", lambda: s)
    return s


def lines(settings):
    path = audit.log_path(settings)
    return [json.loads(x) for x in path.read_text().splitlines()] if path.exists() else []


def test_record_keeps_hash_not_text(settings):
    rec = audit.new_record(
        "my client's bank export",
        settings,
        command="ask",
        via="router",
        outcome="ok",
        model="ollama:qwen3:8b",
    )
    assert rec.request_text is None
    assert rec.request_chars == len("my client's bank export")
    assert len(rec.request_sha256) == 64
    assert rec.left_network is False


def test_text_kept_only_when_switched_on(tmp_path):
    s = Settings(audit_dir=str(tmp_path), audit_store_text=True, _env_file=None)
    rec = audit.new_record("hello", s, command="ask", via="router", outcome="ok")
    assert rec.request_text == "hello"


def test_cloud_model_marks_left_network(settings):
    rec = audit.new_record(
        "x", settings, command="ask", via="router", outcome="ok", model="anthropic:claude-haiku-4-5"
    )
    assert rec.left_network is True


def test_shortcut_ask_writes_one_record(settings, capsys):
    assert cli.ask("@money is this a deal") == 0
    [rec] = lines(settings)
    assert rec["via"] == "shortcut" and rec["agent"] == "money_saver"
    assert rec["model"] is None and rec["left_network"] is False
    assert rec["request_text"] is None


def test_sqlite_summary_and_privacy_check(settings):
    ok = audit.new_record(
        "a",
        settings,
        command="ask",
        via="router",
        outcome="ok",
        agent="prioritizer",
        sensitivity="private",
        business="personal",
        model="ollama:qwen3:8b",
        duration_ms=900,
        model_requests=2,
    )
    leak = audit.new_record(
        "b",
        settings,
        command="ask",
        via="router",
        outcome="ok",
        agent="strategist",
        sensitivity="client",
        business="consulting",
        model="anthropic:claude-haiku-4-5",
        duration_ms=1200,
    )
    for rec in (ok, leak):
        audit.write(rec, settings)
    audit.write(ok, settings)  # same id twice: loaded once
    db = audit.load_sqlite(settings)
    report = audit.summary(db)
    assert report["requests"] == 2
    assert report["cloud_calls"] == 1
    assert report["retried"] == 1
    assert len(report["privacy_violations"]) == 1


def test_audit_command_fails_on_violation(settings, capsys):
    audit.write(
        audit.new_record(
            "c",
            settings,
            command="ask",
            via="router",
            outcome="ok",
            business="budget",
            model="anthropic:claude-haiku-4-5",
        ),
        settings,
    )
    assert cli.show_audit(cloud=False) == 1
    assert "FAIL" in capsys.readouterr().out


def test_audit_command_passes_when_clean(settings, capsys):
    cli.ask("@cmo rewrite my headline")
    assert cli.show_audit(cloud=False) == 0
    assert "OK" in capsys.readouterr().out
