"""防止正文混入元数据、类型宽松转换及失真的网络汇总。"""

import json

import pytest


@pytest.mark.parametrize(
    "kind",
    [
        "batch_started",
        "batch_finished",
        "generation_started",
        "generation_finished",
        "content_attempt_started",
        "content_attempt_finished",
        "logical_call_started",
        "logical_call_finished",
        "response_recorded",
        "author_operation_started",
        "author_operation_finished",
        "recording_gap",
    ],
)
def test_supported_event_roundtrip(api, event_data, kind):
    data = event_data(kind)
    parsed = api.models.parse_event(data)
    result = json.loads(api.models.encode_event(parsed))
    assert all(result[key] == value for key, value in data.items())
    assert api.models.parse_event(result) == parsed


@pytest.mark.parametrize(
    "field",
    [
        "prompt",
        "messages",
        "novel",
        "reply",
        "exception",
        "baseUrl",
        "apiKey",
        "headers",
        "metadata",
        "extra",
        "networkAttempts",
        "changedFieldCount",
    ],
)
def test_body_secret_and_extensions_rejected(api, event_data, field):
    data = event_data(**{field: {"text": "禁止保存的正文和虚构密钥"}})
    with pytest.raises(ValueError):
        api.models.parse_event(data)


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("schemaVersion", 2),
        ("schemaVersion", True),
        ("schemaVersion", "1"),
        ("eventType", "network_attempt_started"),
        ("eventType", "network_attempt_finished"),
        ("eventId", "../outside"),
        ("projectId", "/tmp/outside"),
        ("recordingSessionId", "虚构密钥"),
        ("producerVersion", "https://example.invalid"),
        ("source", "cli"),
        ("source", "任意文本"),
        ("occurredAt", "2026-11-28T10:00:00+08:00"),
        ("occurredAt", "2026-02-30T02:00:00Z"),
        ("requestCount", True),
        ("requestCount", "3"),
        ("requestCount", -1),
        ("networkRetryCount", 1),
        ("elapsedMs", float("nan")),
        ("elapsedMs", float("inf")),
        ("elapsedMs", -1),
        ("outcome", "小说正文"),
    ],
)
def test_invalid_envelope_or_summary_rejected(api, event_data, field, value):
    with pytest.raises(ValueError):
        api.models.parse_event(event_data(**{field: value}))


def test_failed_call_summary_is_preserved(api, event_data):
    parsed = api.models.parse_event(event_data(outcome="failed"))
    assert parsed.request_count == 3 and parsed.network_retry_count == 2
    assert parsed.outcome == "failed" and parsed.elapsed_ms == 1000.0


def test_zero_request_failure_allowed_but_success_rejected(api, event_data):
    data = event_data(requestCount=0, networkRetryCount=0, outcome="failed")
    assert api.models.parse_event(data).request_count == 0
    with pytest.raises(ValueError):
        api.models.parse_event({**data, "outcome": "returned"})


def test_clock_rollback_does_not_replace_monotonic_elapsed(api, event_data):
    parsed = api.models.parse_event(event_data(finishedAt="2026-11-28T01:59:00Z"))
    assert parsed.elapsed_ms == 1000.0


@pytest.mark.parametrize(
    ("kind", "patch"),
    [
        (
            "response_recorded",
            {
                "priceSnapshot": {
                    "inputPerMillion": 2.0,
                    "outputPerMillion": 8.0,
                    "secret": "虚构密钥",
                }
            },
        ),
        ("response_recorded", {"legacyCall": "../../secret.json"}),
        ("response_recorded", {"model": "任意模型正文"}),
        ("response_recorded", {"inputTokens": -1}),
        ("response_recorded", {"usageAvailable": False}),
        ("content_attempt_finished", {"problemCodes": ["用户输入的异常全文"]}),
        ("content_attempt_started", {"unitKey": "n5/../../key"}),
        ("content_attempt_started", {"node": "n4"}),
        ("author_operation_finished", {"targetId": "小说正文"}),
        ("author_operation_finished", {"targetKind": "character"}),
        ("author_operation_finished", {"outcome": "failed"}),
        ("response_recorded", {"executionMode": "real"}),
        ("generation_finished", {"fallbackShotCount": 3}),
        ("generation_finished", {"artifactSaved": False}),
    ],
)
def test_nested_fields_are_typed_whitelists(api, event_data, kind, patch):
    with pytest.raises(ValueError):
        api.models.parse_event(event_data(kind, **patch))


def test_missing_usage_remains_unknown(api, event_data):
    event = api.models.parse_event(
        event_data(
            "response_recorded",
            usageAvailable=False,
            inputTokens=None,
            outputTokens=None,
            estimatedCost=None,
            priceSnapshot=None,
        )
    )
    assert event.input_tokens is None and event.estimated_cost is None


def test_model_instance_cannot_bypass_whitelist(api, event_data):
    event = api.models.parse_event(event_data("content_attempt_finished"))
    event.problem_codes.append("不得序列化的异常全文")
    with pytest.raises(ValueError):
        api.models.encode_event(event)


def test_failed_author_operation_has_unknown_content_change(api, event_data):
    event = api.models.parse_event(
        event_data("author_operation_finished", outcome="failed", hasContentChange=None)
    )
    assert event.has_content_change is None


@pytest.mark.parametrize(
    ("kind", "patch"),
    [
        ("generation_finished", {"contentAttemptsStarted": 0, "contentAttemptsFinished": 0}),
        ("content_attempt_finished", {"problemCodes": ["schema"]}),
        ("batch_finished", {"outcome": "failed"}),
        ("batch_finished", {"failureReason": "unknown"}),
        ("batch_finished", {"outcome": "failed", "failureReason": "异常全文"}),
    ],
)
def test_local_contradictions_and_failure_text_rejected(api, event_data, kind, patch):
    with pytest.raises(ValueError):
        api.models.parse_event(event_data(kind, **patch))


def test_batch_failure_uses_fixed_category(api, event_data):
    parsed = api.models.parse_event(
        event_data("batch_finished", outcome="failed", failureReason="unknown")
    )
    assert parsed.failure_reason == "unknown"
