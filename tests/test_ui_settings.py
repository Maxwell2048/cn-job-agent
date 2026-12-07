"""Model choice saved from the setup page, and local model discovery (no database, no real model)."""
import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from cn_job_agent import llm, ui_settings
from cn_job_agent.config import Settings


class Models(BaseHTTPRequestHandler):
    payload = {"data": [{"id": "demo-35b", "status": {"value": "loaded"}},
                        {"id": "demo-small", "status": {"value": "unloaded"}}]}

    def do_GET(self):  # noqa: N802 - http.server API
        body = json.dumps(self.payload).encode() if self.path == "/v1/models" else b"{}"
        self.send_response(200 if self.path == "/v1/models" else 404)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


@pytest.fixture
def server():
    httpd = HTTPServer(("127.0.0.1", 0), Models)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{httpd.server_port}/v1"
    httpd.shutdown()


@pytest.fixture
def settings(tmp_path, monkeypatch):
    for name in ("CN_LLM_PROVIDER", "CN_LLM_MODEL", "CN_LLM_API_KEY", "CN_LLM_BASE_URL", "CN_LLM_CONFIG",
                 "CN_EXPERIENCES_DIR"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(ui_settings, "COMMON_PORTS", ())     # never touch real local servers
    return Settings(_env_file=None, state_dir=tmp_path / "state", job_rag_home=tmp_path / "core",
                    llm_provider="deepseek", llm_model="deepseek-chat")


def test_probe_reads_the_model_list_and_its_load_state(server):
    assert ui_settings.probe(server) == [{"id": "demo-35b", "loaded": True}, {"id": "demo-small", "loaded": False}]
    assert ui_settings.probe("http://127.0.0.1:9/v1", timeout=0.3) is None


def test_discover_finds_the_saved_endpoint(settings, server):
    ui_settings.save(settings.state_dir, {"local_base_url": server})
    found = ui_settings.discover(settings)
    assert found == [{"base_url": server, "models": ui_settings.probe(server)}]


def test_saved_local_choice_is_pinned_and_resolves(settings, server, job_rag_home):
    settings.job_rag_home = job_rag_home
    ui_settings.save(settings.state_dir, {"llm_provider": "local", "local_base_url": server, "local_model": "demo-35b"})
    ui_settings.apply(settings)
    assert settings.llm_provider == "local"
    pinned = json.loads(settings.llm_config.read_text(encoding="utf-8"))
    assert pinned["model"] == "demo-35b" and pinned["local_model_endpoints"] == [{"base_url": server, "model": "demo-35b"}]
    resolved = llm.resolve(settings)
    assert (resolved.model, resolved.cloud) == ("demo-35b", False)


def test_environment_variables_win_over_the_saved_choice(settings, server, monkeypatch):
    ui_settings.save(settings.state_dir, {"llm_provider": "local", "local_base_url": server, "local_model": "demo-35b"})
    monkeypatch.setenv("CN_LLM_PROVIDER", "deepseek")
    ui_settings.apply(settings)
    assert settings.llm_provider == "deepseek" and settings.llm_config is None


def test_save_merges_and_removes(settings):
    ui_settings.save(settings.state_dir, {"llm_provider": "qwen", "llm_model": "qwen-plus", "unknown": "x"})
    ui_settings.save(settings.state_dir, {"llm_model": "", "experiences_dir": "D:/经历"})
    assert ui_settings.load(settings.state_dir) == {"llm_provider": "qwen", "experiences_dir": "D:/经历"}


def test_only_loopback_endpoints_are_candidates(settings):
    settings.llm_base_url = "https://api.example.com/v1"
    ui_settings.save(settings.state_dir, {"local_base_url": "http://10.0.0.5:8080/v1"})
    assert ui_settings.candidates(settings) == []
    assert ui_settings.is_loopback("http://127.0.0.1:18081/v1") and not ui_settings.is_loopback("https://127.0.0.1:1/v1")
