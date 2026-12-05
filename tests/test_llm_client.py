import json
from pathlib import Path

import httpx
import pytest
from openai import InternalServerError, OpenAI

import research_automation.clients.llm_client as llm_module


@pytest.mark.parametrize("model", ["gpt-6-luna", "gpt-6-sol", "gpt-4.1-mini"])
@pytest.mark.parametrize("json_output", [True, False])
def test_generation_preserves_output_contract_and_model_parameters(
    monkeypatch, model: str, json_output: bool
) -> None:
    requests = []
    content = '{"summary": "Supported fact"}' if json_output else "Newsletter draft"

    def respond(request: httpx.Request) -> httpx.Response:
        payload = json.loads(request.content)
        requests.append(payload)
        if model in {"gpt-6-luna", "gpt-6-sol"}:
            assert "temperature" not in payload
            assert payload["reasoning_effort"] == "medium"
        else:
            assert payload["temperature"] == (0.2 if json_output else 0.4)
            assert "reasoning_effort" not in payload
        return httpx.Response(
            200,
            json={
                "id": "offline-completion",
                "object": "chat.completion",
                "created": 0,
                "model": model,
                "choices": [
                    {
                        "index": 0,
                        "finish_reason": "stop",
                        "message": {"role": "assistant", "content": content},
                    }
                ],
            },
        )

    with OpenAI(
        api_key="offline-test-key",
        http_client=httpx.Client(transport=httpx.MockTransport(respond)),
        max_retries=0,
    ) as api:
        monkeypatch.setattr(llm_module, "OpenAI", lambda **kwargs: api)
        client = llm_module.LlmClient(
            provider="openai",
            model=model,
            api_key="offline-test-key",
            prompt_directory=Path("unused"),
        )
        if json_output:
            assert client._generate_json("Reference facts") == {
                "summary": "Supported fact"
            }
        else:
            assert client._generate_text("Reference facts") == content

    assert len(requests) == 1
    request = requests[0]
    assert request["model"] == model
    assert request["messages"][-1] == {"role": "user", "content": "Reference facts"}
    if json_output:
        assert request["response_format"] == {"type": "json_object"}
    else:
        assert "response_format" not in request


@pytest.mark.parametrize(
    "operation", ["review_newsletter_editorial", "correct_newsletter_editorial"]
)
@pytest.mark.parametrize("failure", [False, True])
def test_editorial_requests_obey_limits_model_usage_and_no_retries(
    monkeypatch, operation, failure
):
    requests = []

    def respond(request):
        requests.append(json.loads(request.content))
        if failure:
            return httpx.Response(
                500, json={"error": {"message": "Temporary provider failure"}}
            )
        return httpx.Response(
            200,
            json={
                "id": "offline-review",
                "object": "chat.completion",
                "created": 0,
                "model": "gpt-4.1",
                "choices": [
                    {
                        "index": 0,
                        "finish_reason": "stop",
                        "message": {"role": "assistant", "content": "{}"},
                    }
                ],
                "usage": {
                    "prompt_tokens": 100,
                    "completion_tokens": 20,
                    "total_tokens": 120,
                },
            },
        )

    with OpenAI(
        api_key="offline-test-key",
        max_retries=2,
        http_client=httpx.Client(transport=httpx.MockTransport(respond)),
    ) as api:
        monkeypatch.setattr(llm_module, "OpenAI", lambda **kwargs: api)
        client = llm_module.LlmClient(
            "openai",
            "gpt-6-sol",
            "offline-test-key",
            Path("src/research_automation/prompts"),
        )
        client.last_usage = {"prompt_tokens": 999}
        method = getattr(client, operation)
        if failure:
            with pytest.raises(InternalServerError):
                method({"evidence": []}, max_tokens=700, timeout=12, model="gpt-4.1")
            assert client.last_usage == {}
        else:
            assert (
                method({"evidence": []}, max_tokens=700, timeout=12, model="gpt-4.1")
                == {}
            )
            assert client.last_usage["total_tokens"] == 120
    assert len(requests) == 1
    assert requests[0]["model"] == "gpt-4.1"
    assert requests[0]["max_completion_tokens"] == 700
    assert requests[0]["temperature"] == 0
    assert "reasoning_effort" not in requests[0]
