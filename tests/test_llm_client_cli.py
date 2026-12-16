from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest

from industrial_rfq.cli import build_parser, main
from industrial_rfq.shared.llm_client import LLMClient, LLMConfigError

ROOT = Path(__file__).resolve().parents[1]


def test_from_env_requires_base_url_and_model() -> None:
    with pytest.raises(LLMConfigError):
        LLMClient.from_env({})
    with pytest.raises(LLMConfigError):
        LLMClient.from_env({"INDUSTRIAL_RFQ_LLM_BASE_URL": "ftp://x", "INDUSTRIAL_RFQ_LLM_MODEL": "m"})
    client = LLMClient.from_env(
        {"INDUSTRIAL_RFQ_LLM_BASE_URL": "http://127.0.0.1:9/v1/", "INDUSTRIAL_RFQ_LLM_MODEL": "m"}
    )
    assert client.base_url == "http://127.0.0.1:9/v1"
    assert client.api_key is None


def test_ask_posts_openai_compatible_request() -> None:
    seen: dict[str, object] = {}

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self) -> None:  # noqa: N802
            length = int(self.headers["Content-Length"])
            seen["path"] = self.path
            seen["auth"] = self.headers.get("Authorization")
            seen["body"] = json.loads(self.rfile.read(length))
            reply = json.dumps({"choices": [{"message": {"content": "{\"ok\": true}"}}]}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(reply)))
            self.end_headers()
            self.wfile.write(reply)

        def log_message(self, *args: object) -> None:
            return

    server = HTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        client = LLMClient(
            base_url=f"http://127.0.0.1:{server.server_port}/v1", model="test-model", api_key="k"
        )
        assert client.ask("hello") == "{\"ok\": true}"
    finally:
        server.shutdown()
    assert seen["path"] == "/v1/chat/completions"
    assert seen["auth"] == "Bearer k"
    body = seen["body"]
    assert isinstance(body, dict)
    assert body["model"] == "test-model"
    assert body["messages"] == [{"role": "user", "content": "hello"}]


def test_cli_runs_sample_input(capsys: pytest.CaptureFixture[str]) -> None:
    sample = ROOT / "examples" / "industrial_rfq" / "sample_input.json"
    assert main(["industrial-rfq", "--input", str(sample), "--json"]) == 0
    report = json.loads(capsys.readouterr().out)
    assert isinstance(report, dict)


def test_cli_extract_without_llm_config_fails_cleanly(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.delenv("INDUSTRIAL_RFQ_LLM_BASE_URL", raising=False)
    monkeypatch.delenv("INDUSTRIAL_RFQ_LLM_MODEL", raising=False)
    raw = ROOT / "examples" / "industrial_rfq" / "raw_input.json"
    assert main(["industrial-rfq", "--extract", str(raw)]) == 2
    assert "INDUSTRIAL_RFQ_LLM_BASE_URL" in capsys.readouterr().err


def test_cli_requires_input_or_extract(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["industrial-rfq"]) == 2


def test_document_parser_options() -> None:
    args = build_parser().parse_args(["industrial-document", "a.pdf", "--ocr", "--ocr-min-text-chars", "10"])
    assert args.ocr is True
    assert args.ocr_min_text_chars == 10
