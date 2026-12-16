"""Small OpenAI-compatible chat client for grounded RFQ extraction.

Configuration comes from environment variables:

- ``INDUSTRIAL_RFQ_LLM_BASE_URL``: base URL of an OpenAI-compatible API,
  for example ``http://127.0.0.1:8000/v1`` (required)
- ``INDUSTRIAL_RFQ_LLM_MODEL``: model name sent with each request (required)
- ``INDUSTRIAL_RFQ_LLM_API_KEY``: bearer token, if the endpoint needs one
- ``INDUSTRIAL_RFQ_LLM_TIMEOUT``: request timeout in seconds (default 120)

The client only sends a prompt and returns the reply text. Validation of the
reply is done by the caller (see ``extract_rfq_with_llm``).
"""

from __future__ import annotations

import json
import os
import urllib.error
import urllib.request
from collections.abc import Mapping
from dataclasses import dataclass

DEFAULT_TIMEOUT_SECONDS = 120.0


class LLMConfigError(ValueError):
    """Raised when the LLM endpoint is not configured."""


@dataclass(frozen=True)
class LLMClient:
    base_url: str
    model: str
    api_key: str | None = None
    timeout: float = DEFAULT_TIMEOUT_SECONDS

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> LLMClient:
        source = os.environ if env is None else env
        base_url = source.get("INDUSTRIAL_RFQ_LLM_BASE_URL", "").strip()
        model = source.get("INDUSTRIAL_RFQ_LLM_MODEL", "").strip()
        if not base_url or not model:
            raise LLMConfigError(
                "LLM extraction needs INDUSTRIAL_RFQ_LLM_BASE_URL and INDUSTRIAL_RFQ_LLM_MODEL"
            )
        if not base_url.startswith(("http://", "https://")):
            raise LLMConfigError("INDUSTRIAL_RFQ_LLM_BASE_URL must start with http:// or https://")
        api_key = source.get("INDUSTRIAL_RFQ_LLM_API_KEY", "").strip() or None
        raw_timeout = source.get("INDUSTRIAL_RFQ_LLM_TIMEOUT", "").strip()
        try:
            timeout = float(raw_timeout) if raw_timeout else DEFAULT_TIMEOUT_SECONDS
        except ValueError as exc:
            raise LLMConfigError("INDUSTRIAL_RFQ_LLM_TIMEOUT must be a number") from exc
        if timeout <= 0:
            raise LLMConfigError("INDUSTRIAL_RFQ_LLM_TIMEOUT must be positive")
        return cls(base_url=base_url.rstrip("/"), model=model, api_key=api_key, timeout=timeout)

    def ask(self, prompt: str) -> str:
        body = json.dumps(
            {
                "model": self.model,
                "messages": [{"role": "user", "content": prompt}],
                "temperature": 0,
            }
        ).encode("utf-8")
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        request = urllib.request.Request(
            self.base_url + "/chat/completions", data=body, headers=headers, method="POST"
        )
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:  # noqa: S310
                payload = json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            raise ValueError(f"LLM endpoint returned HTTP {exc.code}") from exc
        except (urllib.error.URLError, TimeoutError) as exc:
            raise ValueError(f"LLM endpoint could not be reached: {exc}") from exc
        except json.JSONDecodeError as exc:
            raise ValueError("LLM endpoint returned a non-JSON response") from exc
        try:
            content = payload["choices"][0]["message"]["content"]
        except (KeyError, IndexError, TypeError) as exc:
            raise ValueError("LLM endpoint response has no choices[0].message.content") from exc
        if not isinstance(content, str):
            raise ValueError("LLM endpoint returned non-text content")
        return content
