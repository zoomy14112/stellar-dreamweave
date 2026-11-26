"""配置层：读取 .env、校验关键数值、生成不含密钥的公开摘要。

P0 只做“读取 + 展示 + 探针”所需的部分；设置页的写回与导入在 P4 接入。
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, MutableMapping

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_ENV_FILE = ROOT / ".env"

_ENV_LINE = re.compile(r"^(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.*)$")


class ConfigError(ValueError):
    """配置缺失或非法。"""


def parse_env_text(text: str) -> dict[str, str]:
    """解析简单 KEY=VALUE；支持注释、export、单双引号与行尾注释。"""
    values: dict[str, str] = {}
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        match = _ENV_LINE.match(line)
        if not match:
            continue
        key, raw_value = match.group(1), match.group(2).strip()
        if len(raw_value) >= 2 and raw_value[0] == raw_value[-1] and raw_value[0] in {"'", '"'}:
            value = raw_value[1:-1]
        else:
            # 未加引号时支持 `VALUE  # 注释`；URL 里的 # 通常不会以空格开头。
            value = raw_value.split(" #", 1)[0].strip() if " #" in raw_value else raw_value
        values[key] = value
    return values


def load_env_file(
    path: Path,
    *,
    environ: MutableMapping[str, str] | None = None,
    override: bool = False,
) -> dict[str, str]:
    """读取 .env；默认不覆盖已存在的环境变量，返回文件里解析到的键值。"""
    env = os.environ if environ is None else environ
    loaded: dict[str, str] = {}
    if not path.is_file():
        return loaded
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        raise ConfigError(f"读取 {path} 失败：{exc}") from exc

    for key, value in parse_env_text(text).items():
        loaded[key] = value
        if override or key not in env:
            env[key] = value
    return loaded


def mask_secret(value: str) -> str:
    """只用于将来的设置页展示；P0 的 /api/health 不返回任何密钥提示。"""
    if not value:
        return ""
    if len(value) <= 8:
        return "****"
    return "****" + value[-4:]


def _as_int(env: MutableMapping[str, str], name: str, default: int) -> int:
    raw = str(env.get(name, "")).strip()
    if not raw:
        return default
    try:
        return int(raw)
    except ValueError as exc:
        raise ConfigError(f"{name} 必须是整数，当前为 {raw!r}") from exc


def _as_choice(env: MutableMapping[str, str], name: str, default: str, choices: set[str]) -> str:
    value = str(env.get(name, default)).strip().lower() or default
    if value not in choices:
        raise ConfigError(f"{name} 只能是 {'/'.join(sorted(choices))}，当前为 {value!r}")
    return value


@dataclass(frozen=True)
class Settings:
    """一次进程启动时的配置快照。密钥字段不进入 repr。"""

    root: Path = ROOT
    env_file: Path = DEFAULT_ENV_FILE

    main_api_url: str = ""
    main_api_key: str = field(default="", repr=False)
    main_model: str = ""
    main_protocol: str = "auto"
    main_thinking: str = "off"
    main_timeout: int = 180
    main_max_tokens: int = 6000

    image_api_url: str = ""
    image_api_key: str = field(default="", repr=False)
    image_model: str = ""
    image_size: str = "1024x1024"
    image_quality: str = "medium"
    image_timeout: int = 240

    voice_api_url: str = ""
    voice_api_key: str = field(default="", repr=False)
    voice_model_1: str = ""
    voice_model_2: str = ""
    voice_timeout: int = 180

    search_api_url: str = ""
    search_api_key: str = field(default="", repr=False)
    search_count: int = 5
    search_freshness: str = "noLimit"
    search_timeout: int = 30

    host: str = "127.0.0.1"
    port: int = 14112
    mock: bool = False

    web_root: Path = ROOT / "web"
    data_root: Path = ROOT / "data"
    docs_root: Path = ROOT / "docs"

    @classmethod
    def load(
        cls,
        env_file: Path | None = None,
        *,
        environ: MutableMapping[str, str] | None = None,
        mock: bool = False,
    ) -> "Settings":
        env = os.environ if environ is None else environ
        path = Path(env_file) if env_file is not None else DEFAULT_ENV_FILE
        load_env_file(path, environ=env)

        def get(name: str, default: str = "") -> str:
            return str(env.get(name, default)).strip()

        def get_key(name: str) -> str:
            """模板里的 * 不是密钥；按未配置处理，避免“看起来已配置”。"""
            value = get(name)
            return "" if value == "*" else value

        port = _as_int(env, "APP_PORT", 14112)
        if not 1 <= port <= 65535:
            raise ConfigError("APP_PORT 必须在 1–65535 之间")

        main_timeout = _as_int(env, "MAIN_TIMEOUT", 180)
        image_timeout = _as_int(env, "IMAGE_TIMEOUT", 240)
        voice_timeout = _as_int(env, "VOICE_TIMEOUT", 180)
        search_timeout = _as_int(env, "SEARCH_TIMEOUT", 30)
        for name, value in (
            ("MAIN_TIMEOUT", main_timeout),
            ("IMAGE_TIMEOUT", image_timeout),
            ("VOICE_TIMEOUT", voice_timeout),
            ("SEARCH_TIMEOUT", search_timeout),
        ):
            if value <= 0:
                raise ConfigError(f"{name} 必须大于 0")

        return cls(
            env_file=path,
            main_api_url=get("MAIN_API_URL").rstrip("/"),
            main_api_key=get_key("MAIN_API_KEY"),
            main_model=get("MAIN_MODEL"),
            main_protocol=_as_choice(env, "MAIN_PROTOCOL", "auto", {"auto", "anthropic", "openai"}),
            main_thinking=_as_choice(env, "MAIN_THINKING", "off", {"auto", "on", "off"}),
            main_timeout=main_timeout,
            main_max_tokens=_as_int(env, "MAIN_MAX_TOKENS", 6000),
            image_api_url=get("IMAGE_API_URL").rstrip("/"),
            image_api_key=get_key("IMAGE_API_KEY"),
            image_model=get("IMAGE_MODEL"),
            image_size=get("IMAGE_SIZE", "1024x1024"),
            image_quality=get("IMAGE_QUALITY", "medium"),
            image_timeout=image_timeout,
            voice_api_url=get("VOICE_API_URL").rstrip("/"),
            voice_api_key=get_key("VOICE_API_KEY"),
            voice_model_1=get("VOICE_MODEL_1"),
            voice_model_2=get("VOICE_MODEL_2"),
            voice_timeout=voice_timeout,
            search_api_url=get("SEARCH_API_URL", "https://api.bochaai.com/v1").rstrip("/"),
            search_api_key=get_key("SEARCH_API_KEY"),
            search_count=_as_int(env, "SEARCH_COUNT", 5),
            search_freshness=get("SEARCH_FRESHNESS", "noLimit"),
            search_timeout=search_timeout,
            host=get("APP_HOST", "127.0.0.1"),
            port=port,
            mock=mock,
        )

    def _service(self, name: str, *, configured: bool, **extra: Any) -> dict[str, Any]:
        return {"name": name, "configured": bool(configured), **extra}

    def public(self) -> dict[str, Any]:
        """给 /api/health 与前端用的配置摘要：只有“是否配置”，没有密钥。"""
        return {
            "main": self._service(
                "主模型",
                configured=bool(self.main_api_url and self.main_api_key and self.main_model),
                api_url=self.main_api_url,
                model=self.main_model or None,
                protocol=self.main_protocol,
                thinking=self.main_thinking,
            ),
            "image": self._service(
                "图像模型",
                configured=bool(self.image_api_url and self.image_api_key and self.image_model),
                api_url=self.image_api_url,
                model=self.image_model or None,
                size=self.image_size,
                quality=self.image_quality,
            ),
            "voice": self._service(
                "语音模型",
                configured=bool(self.voice_api_url and self.voice_api_key and self.voice_model_1),
                api_url=self.voice_api_url,
                model=self.voice_model_1 or None,
                backup_model=self.voice_model_2 or None,
            ),
            "search": self._service(
                "网络搜索",
                configured=bool(self.search_api_url and self.search_api_key),
                api_url=self.search_api_url,
                count=self.search_count,
                freshness=self.search_freshness,
            ),
            "app": {
                "host": self.host,
                "port": self.port,
                "mock": self.mock,
            },
        }

    def missing(self) -> list[str]:
        missing: list[str] = []
        if not self.main_api_url:
            missing.append("MAIN_API_URL")
        if not self.main_api_key:
            missing.append("MAIN_API_KEY")
        if not self.main_model:
            missing.append("MAIN_MODEL")
        if not self.image_api_url:
            missing.append("IMAGE_API_URL")
        if not self.image_api_key:
            missing.append("IMAGE_API_KEY")
        if not self.image_model:
            missing.append("IMAGE_MODEL")
        if not self.voice_api_url:
            missing.append("VOICE_API_URL")
        if not self.voice_api_key:
            missing.append("VOICE_API_KEY")
        if not self.voice_model_1:
            missing.append("VOICE_MODEL_1")
        return missing
