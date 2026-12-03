"""Builds the chat model from BDA_MODEL ("provider:model")."""

import os

from langchain.chat_models import init_chat_model
from langchain_core.language_models import BaseChatModel

DEFAULT_MODEL = "openai:gpt-6-luna"

# Provider-specific settings. Kept separate because other providers reject unknown kwargs.
# OpenAI reasoning models think before answering; "low" effort keeps cost and latency down.
PROVIDER_KWARGS = {"openai": {"reasoning_effort": "low"}}


def build_llm() -> BaseChatModel:
    model = os.environ.get("BDA_MODEL") or DEFAULT_MODEL
    provider = model.split(":", 1)[0]
    return init_chat_model(
        model,
        max_tokens=2000,  # caps output, including any reasoning tokens
        timeout=30,  # seconds per request
        max_retries=1,  # at most one client-level retry on transient API errors
        **PROVIDER_KWARGS.get(provider, {}),
    )
