"""The installed version's helpers that need no PostgreSQL binaries: .env generation, port and
netstat parsing, and the desktop app's single-instance lock file."""
import json

from cn_job_agent import bundle, desktop

EXAMPLE = """POSTGRES_USER=cn_agent
POSTGRES_PASSWORD=change-me
CN_DATABASE_URL=postgresql+psycopg://cn_agent:change-me@127.0.0.1:5433/cn_job_agent
CN_JOB_RAG_HOME=E:/CV/job_rag_starter
CN_LLM_PROVIDER=local
"""


def test_env_text_sets_password_port_and_drops_the_external_core(tmp_path):
    text = bundle.env_text(EXAMPLE, "s3cret", 5435)
    (tmp_path / ".env").write_text(text, encoding="utf-8")
    values = bundle.read_env(tmp_path / ".env")
    assert values["POSTGRES_PASSWORD"] == "s3cret"
    assert values["CN_DATABASE_URL"] == "postgresql+psycopg://cn_agent:s3cret@127.0.0.1:5435/cn_job_agent"
    assert "CN_JOB_RAG_HOME" not in values and values["CN_LLM_PROVIDER"] == "local"
    assert bundle.db_port(values) == 5435
    assert bundle.db_port({}) == bundle.PORTS[0]


def test_parse_netstat_finds_listeners_in_any_language():
    text = """
活动连接

  协议  本地地址          外部地址        状态           PID
  TCP    0.0.0.0:135            0.0.0.0:0              侦听           1200
  TCP    127.0.0.1:8100         0.0.0.0:0              侦听           4242
  TCP    127.0.0.1:8100         127.0.0.1:52000        ESTABLISHED     4242
  TCP    127.0.0.1:52000        127.0.0.1:8100         ESTABLISHED     777
  TCP    [::]:8100              [::]:0                 LISTENING       4242
"""
    assert bundle.parse_netstat(text, 8100) == [4242]
    assert bundle.parse_netstat(text, 9999) == []


def test_running_instance_needs_a_live_server(tmp_path, monkeypatch):
    lock = tmp_path / "app.json"
    monkeypatch.setattr(desktop, "LOCK", lock)
    assert desktop.running_instance() is None
    lock.write_text(json.dumps({"port": 8111, "pid": 1}), encoding="utf-8")
    monkeypatch.setattr(desktop, "answers", lambda port, timeout=2.0: port == 8111)
    assert desktop.running_instance() == 8111
    monkeypatch.setattr(desktop, "answers", lambda port, timeout=2.0: False)
    assert desktop.running_instance() is None


def test_bundle_commands_refuse_outside_the_installed_version(monkeypatch, tmp_path):
    monkeypatch.setattr(bundle, "PG_BIN", tmp_path)
    assert not bundle.is_bundled()
    assert bundle.main(["init"]) == 2
