"""文本模型协议适配层。"""

from .client import LLMError, TextClient, TextResult
from .mock import MockTextClient
from .protocols import Protocol, detect_protocol

__all__ = [
    "LLMError",
    "MockTextClient",
    "Protocol",
    "TextClient",
    "TextResult",
    "detect_protocol",
]
