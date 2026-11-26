"""外部工具客户端：生图、语音、搜索。"""

from .image import GeneratedImage, ImageClient, ImageError, image_extension
from .image_ark import ArkImageClient
from .image_placeholder import PlaceholderImageProvider
from .image_router import ImageRouter, build_image_router
from .search import SearchClient, SearchError, SearchResult
from .tts import SpeechResult, TTSClient, TTSError, is_mp3

__all__ = [
    "ArkImageClient",
    "GeneratedImage",
    "ImageClient",
    "ImageError",
    "ImageRouter",
    "PlaceholderImageProvider",
    "SearchClient",
    "SearchError",
    "SearchResult",
    "SpeechResult",
    "TTSClient",
    "TTSError",
    "build_image_router",
    "image_extension",
    "is_mp3",
]
