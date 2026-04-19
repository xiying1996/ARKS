"""Base LLM client interface."""

from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Dict, List, Optional


@dataclass
class LLMResponse:
    """
    Standard response from an LLM client.

    Attributes:
        content: The generated text content
        usage: Token usage information
        latency_ms: Time taken to generate in milliseconds
    """

    content: str
    usage: Dict[str, int]
    latency_ms: float

    @property
    def prompt_tokens(self) -> int:
        return self.usage.get("prompt_tokens", 0)

    @property
    def completion_tokens(self) -> int:
        return self.usage.get("completion_tokens", 0)

    @property
    def total_tokens(self) -> int:
        return self.usage.get("total_tokens", 0)


class BaseLLMClient(ABC):
    """
    Abstract base class for LLM clients.

    All model wrappers should implement this interface
    for consistent API calls across different providers.
    """

    @property
    @abstractmethod
    def model_name(self) -> str:
        """Return the model name."""
        pass

    @abstractmethod
    def generate(self, prompt: str, system_prompt: Optional[str] = None, **kwargs) -> LLMResponse:
        """
        Generate a response from the model.

        Args:
            prompt: The user prompt
            system_prompt: Optional system prompt
            **kwargs: Additional model-specific parameters

        Returns:
            LLMResponse with content and metadata
        """
        pass

    def generate_messages(self, messages: List[Dict[str, str]], **kwargs) -> LLMResponse:
        """
        Generate a response from a list of messages.

        Args:
            messages: List of message dicts with 'role' and 'content'
            **kwargs: Additional model-specific parameters

        Returns:
            LLMResponse with content and metadata
        """
        # Default implementation: concatenate messages
        if messages:
            system_prompt = None
            user_prompt = ""
            for msg in messages:
                role = msg.get("role", "user")
                content = msg.get("content", "")
                if role == "system":
                    system_prompt = content
                else:
                    user_prompt = content
            return self.generate(user_prompt, system_prompt=system_prompt, **kwargs)
        return LLMResponse(content="", usage={}, latency_ms=0)

    def classify(self, query: str) -> int:
        """
        Classify query into L1 (1), L2 (2), or L3 (3).

        Default implementation returns L2. Override in subclasses
        that support classification.

        Returns:
            Integer level: 1, 2, or 3
        """
        return 2
