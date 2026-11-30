"""角色立绘背景移除：优先使用 Pillow；不可用时安全降级。"""

from __future__ import annotations

import io
from typing import Any


def remove_background_png(data: bytes, *, threshold: float = 34.0) -> tuple[bytes, bool]:
    """把与边缘连通、颜色接近背景色的像素变透明，返回 (PNG bytes, 是否成功处理)。

    只对“从边缘连通”的背景做透明，不会把人物内部与背景同色的浅色面部直接挖掉。
    仅用于提示词要求纯色底的立绘；失败时原样返回，不阻塞构建。
    """
    try:
        from PIL import Image, ImageDraw
        import numpy as np
    except Exception:  # noqa: BLE001 - Pillow 是可选依赖
        return bytes(data), False
    try:
        image = Image.open(io.BytesIO(data)).convert("RGBA")
        pixels = np.asarray(image).astype(np.float32)
        height, width = pixels.shape[:2]
        if width < 4 or height < 4:
            return bytes(data), False
        border = np.concatenate(
            [
                pixels[0, :, :3],
                pixels[-1, :, :3],
                pixels[:, 0, :3],
                pixels[:, -1, :3],
            ],
            axis=0,
        )
        background = np.median(border, axis=0)
        distance = np.sqrt(np.sum((pixels[:, :, :3] - background) ** 2, axis=2))
        # 先找颜色像背景的候选，再用从边框出发的连通填充区分“背景”和
        # “人物内部碰巧相似的浅色区域”。
        candidate = np.where(distance < threshold, 255, 0).astype(np.uint8)
        mask = Image.fromarray(candidate, mode="L").copy()
        step = max(1, min(width, height) // 32)
        seeds = []
        for x in range(0, width, step):
            seeds.append((x, 0))
            seeds.append((x, height - 1))
        for y in range(0, height, step):
            seeds.append((0, y))
            seeds.append((width - 1, y))
        for seed in seeds:
            if mask.getpixel(seed) == 255:
                ImageDraw.floodfill(mask, seed, 128, thresh=0)
        background_mask = np.asarray(mask) == 128
        fraction = float(background_mask.mean())
        # 背景太少通常意味着没有可识别的纯色底；全部都是背景则可能是空白图。
        if fraction < 0.01 or fraction > 0.98:
            return bytes(data), False
        pixels[:, :, 3] = np.where(background_mask, 0, 255)
        output = Image.fromarray(pixels.astype(np.uint8), "RGBA")
        buffer = io.BytesIO()
        output.save(buffer, format="PNG", optimize=True)
        return buffer.getvalue(), True
    except Exception:  # noqa: BLE001
        return bytes(data), False


def has_transparency(data: bytes) -> bool:
    try:
        from PIL import Image
    except Exception:  # noqa: BLE001
        return False
    try:
        image = Image.open(io.BytesIO(data))
        if image.mode not in {"RGBA", "LA", "PA"}:
            return False
        alpha = image.convert("RGBA").getchannel("A")
        return alpha.getextrema()[0] < 250
    except Exception:  # noqa: BLE001
        return False
