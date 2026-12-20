"""Client of `llama-server` (docs/specs/llama-client.md)."""

from docassist.adapters.llm.llama import LlamaChatModel, create_client

__all__ = ["LlamaChatModel", "create_client"]
