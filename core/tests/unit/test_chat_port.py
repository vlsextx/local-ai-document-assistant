"""Types of the chat-model port (ADR-0009, docs/specs/llama-client.md)."""

from docassist.domain.chat import Finished, FinishReason, ModelError, ModelErrorReason


def test_finished_has_no_usage_unless_the_server_reports_it() -> None:
    assert Finished(FinishReason.STOP).usage is None


def test_model_error_message_is_the_reason() -> None:
    error = ModelError(ModelErrorReason.UNAVAILABLE)

    assert str(error) == "unavailable"
    assert error.status is None


def test_model_error_message_has_the_http_status() -> None:
    error = ModelError(ModelErrorReason.REJECTED, status=401)

    assert str(error) == "rejected (HTTP 401)"
    assert error.reason is ModelErrorReason.REJECTED
    assert error.status == 401
