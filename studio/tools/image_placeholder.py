"""占位图 provider：两套生图通道都失败时，用本地 SVG 保住构建。"""

from __future__ import annotations

import re

from studio.tools.image import GeneratedImage


def _dimensions(size: str | None) -> tuple[int, int]:
    match = re.fullmatch(r"\s*(\d{2,5})\s*[x×]\s*(\d{2,5})\s*", str(size or ""))
    if not match:
        return 1024, 1024
    width, height = int(match.group(1)), int(match.group(2))
    width = max(256, min(width, 4096))
    height = max(256, min(height, 4096))
    return width, height


def placeholder_svg(size: str | None = None, *, label: str = "MISSING ASSET") -> bytes:
    width, height = _dimensions(size)
    safe_label = re.sub(r"[^A-Za-z0-9 _.-]", "", str(label or "MISSING ASSET"))[:40]
    svg = f"""<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}">
  <defs>
    <linearGradient id="g" x1="0" y1="0" x2="1" y2="1">
      <stop offset="0" stop-color="#1c1916"/>
      <stop offset="1" stop-color="#3a2a22"/>
    </linearGradient>
  </defs>
  <rect width="100%" height="100%" fill="url(#g)"/>
  <circle cx="{width / 2:.0f}" cy="{height / 2:.0f}" r="{min(width, height) // 8}" fill="none" stroke="#b8893b" stroke-opacity="0.45" stroke-width="2"/>
  <text x="50%" y="50%" fill="#d7b06a" fill-opacity="0.8" font-family="serif" font-size="{max(20, min(width, height) // 18)}" text-anchor="middle" dominant-baseline="middle">{safe_label}</text>
  <text x="50%" y="{height / 2 + max(34, min(width, height) // 8):.0f}" fill="#fffdf8" fill-opacity="0.35" font-family="sans-serif" font-size="{max(12, min(width, height) // 40)}" text-anchor="middle">{width} × {height}</text>
</svg>
"""
    return svg.encode("utf-8")


class PlaceholderImageProvider:
    def generate(
        self,
        prompt: str,
        *,
        size: str | None = None,
        quality: str | None = None,
        n: int = 1,
        output_format: str | None = None,
        timeout: float | None = None,
        background: str | None = None,
        watermark: bool | None = None,
        reference_images: list[str] | None = None,
    ) -> GeneratedImage:
        return GeneratedImage(
            data=placeholder_svg(size),
            extension=".svg",
            model="placeholder",
            revised_prompt=None,
            latency_ms=0,
            endpoint="local://placeholder",
            provider="placeholder",
            degraded=("placeholder",),
            status="placeholder",
        )
