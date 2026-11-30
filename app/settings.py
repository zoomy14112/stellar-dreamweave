"""配置层：读取 .env、校验关键数值、生成不含密钥的公开摘要。

读取 `.env`、校验、公开摘要与白名单写回；设置页与 `.env` 导入已接入。
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable, Mapping, MutableMapping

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


def _as_bool(env: MutableMapping[str, str], name: str, default: bool) -> bool:
    raw = str(env.get(name, "")).strip().lower()
    if not raw:
        return default
    if raw in {"1", "true", "yes", "on"}:
        return True
    if raw in {"0", "false", "no", "off"}:
        return False
    raise ConfigError(f"{name} 必须是 true/false，当前为 {raw!r}")


SETTINGS_GROUPS: list[dict[str, Any]] = [
    {
        "id": "main",
        "label": "主模型",
        "fields": [
            {"key": "MAIN_API_URL", "label": "API URL", "type": "url"},
            {"key": "MAIN_API_KEY", "label": "API Key", "type": "password", "secret": True},
            {"key": "MAIN_MODEL", "label": "模型", "type": "text"},
            {"key": "MAIN_PROTOCOL", "label": "协议", "type": "select", "choices": ["auto", "anthropic", "openai"]},
            {"key": "MAIN_THINKING", "label": "thinking", "type": "select", "choices": ["off", "auto", "on"]},
            {"key": "MAIN_TIMEOUT", "label": "超时（秒）", "type": "number"},
            {"key": "MAIN_MAX_TOKENS", "label": "最大输出 token", "type": "number"},
        ],
    },
    {
        "id": "image",
        "label": "图像模型",
        "fields": [
            {"key": "IMAGE_PROVIDER", "label": "主 provider", "type": "select", "choices": ["gpt", "ark"]},
            {"key": "IMAGE_FALLBACK_PROVIDER", "label": "备用 provider", "type": "select", "choices": ["none", "gpt", "ark"]},
            {"key": "IMAGE_FALLBACK_POLICY", "label": "回退策略", "type": "select", "choices": ["availability", "none"]},
            {"key": "IMAGE_PLACEHOLDER_ON_FAILURE", "label": "失败用占位图", "type": "bool"},
            {"key": "IMAGE_API_URL", "label": "GPT API URL", "type": "url"},
            {"key": "IMAGE_API_KEY", "label": "GPT API Key", "type": "password", "secret": True},
            {"key": "IMAGE_MODEL", "label": "GPT 模型", "type": "text"},
            {"key": "IMAGE_SIZE", "label": "GPT 尺寸", "type": "text"},
            {"key": "IMAGE_QUALITY", "label": "GPT 质量", "type": "text"},
            {"key": "IMAGE_TIMEOUT", "label": "GPT 超时（秒）", "type": "number"},
            {"key": "ARK_API_URL", "label": "方舟 API URL", "type": "url"},
            {"key": "ARK_API_KEY", "label": "方舟 API Key", "type": "password", "secret": True},
            {"key": "ARK_MODEL", "label": "方舟模型/Endpoint", "type": "text"},
            {"key": "ARK_SIZE", "label": "方舟尺寸", "type": "text"},
            {"key": "ARK_TIMEOUT", "label": "方舟超时（秒）", "type": "number"},
            {"key": "ARK_WATERMARK", "label": "方舟水印", "type": "bool"},
            {"key": "ARK_OUTPUT_FORMAT", "label": "方舟输出格式", "type": "select", "choices": ["png", "jpeg"]},
            {"key": "ARK_BACKGROUND", "label": "方舟背景", "type": "select", "choices": ["auto", "transparent", "opaque"]},
        ],
    },
    {
        "id": "voice",
        "label": "语音模型",
        "fields": [
            {"key": "VOICE_API_URL", "label": "API URL", "type": "url"},
            {"key": "VOICE_API_KEY", "label": "API Key", "type": "password", "secret": True},
            {"key": "VOICE_MODEL_1", "label": "主模型", "type": "text"},
            {"key": "VOICE_MODEL_2", "label": "备用模型", "type": "text"},
            {"key": "VOICE_TIMEOUT", "label": "超时（秒）", "type": "number"},
        ],
    },
    {
        "id": "search",
        "label": "网络搜索",
        "fields": [
            {"key": "SEARCH_API_URL", "label": "API URL", "type": "url"},
            {"key": "SEARCH_API_KEY", "label": "API Key", "type": "password", "secret": True},
            {"key": "SEARCH_COUNT", "label": "每次条数", "type": "number"},
            {"key": "SEARCH_FRESHNESS", "label": "时间范围", "type": "text"},
            {"key": "SEARCH_TIMEOUT", "label": "超时（秒）", "type": "number"},
        ],
    },
    {
        "id": "app",
        "label": "应用",
        "fields": [
            {"key": "APP_HOST", "label": "监听地址", "type": "text"},
            {"key": "APP_PORT", "label": "端口", "type": "number"},
        ],
    },
]

WRITABLE_ENV_KEYS = {
    field["key"] for group in SETTINGS_GROUPS for field in group["fields"]
}


def _env_quote(value: str) -> str:
    text = str(value)
    if not text:
        return ""
    if any(char in text for char in " #\t\r\n\"'"):
        return '"' + text.replace("\\", "\\\\").replace('"', '\\"') + '"'
    return text


def write_env_file(
    path: Path,
    updates: Mapping[str, str],
    *,
    clear: Iterable[str] = (),
) -> dict[str, str]:
    """按白名单安全写回 `.env`，保留注释与未提交的键；密钥只落本地文件。"""
    unknown = sorted(set(updates) - WRITABLE_ENV_KEYS)
    clear_set = {key for key in clear if key in WRITABLE_ENV_KEYS}
    if unknown:
        raise ConfigError("不允许写入这些环境变量：" + ", ".join(unknown))
    clean: dict[str, str] = {}
    for key, value in updates.items():
        text = str(value if value is not None else "")
        if "\n" in text or "\r" in text or "\x00" in text:
            raise ConfigError(f"{key} 不能包含换行或空字节")
        clean[key] = text.strip()
    path = Path(path)
    lines = path.read_text(encoding="utf-8").splitlines() if path.is_file() else []
    replaced: set[str] = set()
    output: list[str] = []
    pattern = re.compile(r"^(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)\s*=")
    for line in lines:
        match = pattern.match(line.strip())
        if match:
            key = match.group(1)
            if key in clear_set:
                continue
            if key in clean:
                output.append(f"{key}={_env_quote(clean[key])}")
                replaced.add(key)
                continue
        output.append(line)
    for key, value in clean.items():
        if key not in replaced:
            output.append(f"{key}={_env_quote(value)}")
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    try:
        temp.write_text("\n".join(output).rstrip() + "\n", encoding="utf-8")
        try:
            temp.chmod(0o600)
        except OSError:
            pass
        os.replace(temp, path)
    finally:
        temp.unlink(missing_ok=True)
    return clean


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
    image_provider: str = "gpt"
    image_fallback_provider: str = "none"
    image_fallback_policy: str = "availability"
    image_placeholder_on_failure: bool = True

    ark_api_url: str = "https://ark.cn-beijing.volces.com/api/v3"
    ark_api_key: str = field(default="", repr=False)
    ark_model: str = "doubao-seedream-5-0-flash-260915"
    ark_size: str = "2048x1152"
    ark_timeout: int = 240
    ark_watermark: bool = False
    ark_output_format: str = "png"
    ark_background: str = "auto"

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
        ark_timeout = _as_int(env, "ARK_TIMEOUT", 240)
        voice_timeout = _as_int(env, "VOICE_TIMEOUT", 180)
        search_timeout = _as_int(env, "SEARCH_TIMEOUT", 30)
        for name, value in (
            ("MAIN_TIMEOUT", main_timeout),
            ("IMAGE_TIMEOUT", image_timeout),
            ("ARK_TIMEOUT", ark_timeout),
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
            image_provider=_as_choice(env, "IMAGE_PROVIDER", "gpt", {"gpt", "ark"}),
            image_fallback_provider=_as_choice(
                env, "IMAGE_FALLBACK_PROVIDER", "none", {"none", "gpt", "ark"}
            ),
            image_fallback_policy=_as_choice(
                env, "IMAGE_FALLBACK_POLICY", "availability", {"none", "availability"}
            ),
            image_placeholder_on_failure=_as_bool(env, "IMAGE_PLACEHOLDER_ON_FAILURE", True),
            ark_api_url=get("ARK_API_URL", "https://ark.cn-beijing.volces.com/api/v3").rstrip("/"),
            ark_api_key=get_key("ARK_API_KEY"),
            ark_model=get("ARK_MODEL", "doubao-seedream-5-0-flash-260915"),
            ark_size=get("ARK_SIZE", "2048x1152"),
            ark_timeout=ark_timeout,
            ark_watermark=_as_bool(env, "ARK_WATERMARK", False),
            ark_output_format=_as_choice(env, "ARK_OUTPUT_FORMAT", "png", {"png", "jpeg"}),
            ark_background=_as_choice(
                env, "ARK_BACKGROUND", "auto", {"auto", "transparent", "opaque"}
            ),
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
                configured=bool(
                    (self.image_api_url and self.image_api_key and self.image_model)
                    if self.image_provider == "gpt"
                    else (self.ark_api_url and self.ark_api_key and self.ark_model)
                ),
                api_url=(
                    self.image_api_url if self.image_provider == "gpt" else self.ark_api_url
                ),
                model=(
                    self.image_model if self.image_provider == "gpt" else self.ark_model
                ) or None,
                provider=self.image_provider,
                fallback_provider=self.image_fallback_provider,
                fallback_policy=self.image_fallback_policy,
                placeholder_on_failure=self.image_placeholder_on_failure,
                gpt_configured=bool(self.image_api_url and self.image_api_key and self.image_model),
                ark_configured=bool(self.ark_api_url and self.ark_api_key and self.ark_model),
                size=self.image_size if self.image_provider == "gpt" else self.ark_size,
                quality=self.image_quality if self.image_provider == "gpt" else None,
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

    def public_settings(self) -> dict[str, Any]:
        """设置页用：非密钥返回原值，密钥只返回掩码与是否已配置。"""
        groups: list[dict[str, Any]] = []
        values = {
            "MAIN_API_URL": self.main_api_url,
            "MAIN_API_KEY": self.main_api_key,
            "MAIN_MODEL": self.main_model,
            "MAIN_PROTOCOL": self.main_protocol,
            "MAIN_THINKING": self.main_thinking,
            "MAIN_TIMEOUT": self.main_timeout,
            "MAIN_MAX_TOKENS": self.main_max_tokens,
            "IMAGE_PROVIDER": self.image_provider,
            "IMAGE_FALLBACK_PROVIDER": self.image_fallback_provider,
            "IMAGE_FALLBACK_POLICY": self.image_fallback_policy,
            "IMAGE_PLACEHOLDER_ON_FAILURE": self.image_placeholder_on_failure,
            "IMAGE_API_URL": self.image_api_url,
            "IMAGE_API_KEY": self.image_api_key,
            "IMAGE_MODEL": self.image_model,
            "IMAGE_SIZE": self.image_size,
            "IMAGE_QUALITY": self.image_quality,
            "IMAGE_TIMEOUT": self.image_timeout,
            "ARK_API_URL": self.ark_api_url,
            "ARK_API_KEY": self.ark_api_key,
            "ARK_MODEL": self.ark_model,
            "ARK_SIZE": self.ark_size,
            "ARK_TIMEOUT": self.ark_timeout,
            "ARK_WATERMARK": self.ark_watermark,
            "ARK_OUTPUT_FORMAT": self.ark_output_format,
            "ARK_BACKGROUND": self.ark_background,
            "VOICE_API_URL": self.voice_api_url,
            "VOICE_API_KEY": self.voice_api_key,
            "VOICE_MODEL_1": self.voice_model_1,
            "VOICE_MODEL_2": self.voice_model_2,
            "VOICE_TIMEOUT": self.voice_timeout,
            "SEARCH_API_URL": self.search_api_url,
            "SEARCH_API_KEY": self.search_api_key,
            "SEARCH_COUNT": self.search_count,
            "SEARCH_FRESHNESS": self.search_freshness,
            "SEARCH_TIMEOUT": self.search_timeout,
            "APP_HOST": self.host,
            "APP_PORT": self.port,
        }
        for group in SETTINGS_GROUPS:
            fields = []
            for field in group["fields"]:
                key = field["key"]
                raw = values.get(key, "")
                secret = bool(field.get("secret"))
                fields.append(
                    {
                        **field,
                        "value": mask_secret(str(raw)) if secret else raw,
                        "configured": bool(str(raw).strip()),
                    }
                )
            groups.append({"id": group["id"], "label": group["label"], "fields": fields})
        return {"groups": groups, "missing": self.missing()}

    def missing(self) -> list[str]:
        missing: list[str] = []
        if not self.main_api_url:
            missing.append("MAIN_API_URL")
        if not self.main_api_key:
            missing.append("MAIN_API_KEY")
        if not self.main_model:
            missing.append("MAIN_MODEL")
        fallback_enabled = self.image_fallback_policy != "none"
        if self.image_provider == "gpt" or (
            fallback_enabled and self.image_fallback_provider == "gpt"
        ):
            if not self.image_api_url:
                missing.append("IMAGE_API_URL")
            if not self.image_api_key:
                missing.append("IMAGE_API_KEY")
            if not self.image_model:
                missing.append("IMAGE_MODEL")
        if self.image_provider == "ark" or (
            fallback_enabled and self.image_fallback_provider == "ark"
        ):
            if not self.ark_api_url:
                missing.append("ARK_API_URL")
            if not self.ark_api_key:
                missing.append("ARK_API_KEY")
            if not self.ark_model:
                missing.append("ARK_MODEL")
        if not self.voice_api_url:
            missing.append("VOICE_API_URL")
        if not self.voice_api_key:
            missing.append("VOICE_API_KEY")
        if not self.voice_model_1:
            missing.append("VOICE_MODEL_1")
        return missing
