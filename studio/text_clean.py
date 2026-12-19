"""用户输入文本清洗：去除 HTML/Markdown/章节标记，修复不自然换行并补分段。"""

from __future__ import annotations

import re
from html import unescape

_HTML_BLOCK_RE = re.compile(r"(?is)<(script|style|noscript)\b.*?</\1>")
_HTML_COMMENT_RE = re.compile(r"(?is)<!--.*?-->")
_HTML_BR_RE = re.compile(r"(?i)<br\s*/?>")
_HTML_BLOCK_END_RE = re.compile(
    r"(?i)</(?:p|div|li|h[1-6]|tr|section|article|blockquote)\s*>"
)
_HTML_TAG_RE = re.compile(r"(?is)<[^>]*>")
_CHAPTER_RE = re.compile(
    r"(?i)^\s*(?:第\s*[0-9零一二三四五六七八九十百千万两]+\s*[章节回卷部篇]"
    r"|chapter\s+\d+\b|卷\s*[0-9一二三四五六七八九十百千万两]+)"
)
_PAGE_NUMBER_RE = re.compile(r"^\s*\d{1,4}\s*$")
_SENTENCE_RE = re.compile(r"[^。！？!?…]+[。！？!?…]+[”’」』\"']?|[^。！？!?…]+$")
_MARKDOWN_LINK_RE = re.compile(r"!\[([^\]]*)\]\([^)]*\)|\[([^\]]+)\]\([^)]*\)")


def _clean_line(line: str) -> str:
    line = line.strip()
    if not line:
        return ""
    line = re.sub(r"^\s{0,3}#{1,6}\s*", "", line)
    line = re.sub(r"^\s*>\s?", "", line)
    line = re.sub(r"^\s*(?:楔子|序章|尾声|后记|前言|目录)\s*[:：]?\s*", "", line)
    line = re.sub(r"^\s*其[一二三四五六七八九十百]+\s*[#＃]\s*", "", line)
    line = re.sub(r"^\s*(?:[-*+]|\d+[.)、])\s+", "", line)
    line = re.sub(r"^\s*[一二三四五六七八九十百]+[、.]\s+", "", line)
    line = re.sub(r"^\s*([-*_])\1{2,}\s*$", "", line)
    line = _MARKDOWN_LINK_RE.sub(lambda match: match.group(1) or match.group(2) or "", line)
    line = re.sub(r"`([^`]*)`", r"\1", line)
    line = re.sub(r"(\*\*|__|~~)(.*?)\1", r"\2", line)
    line = re.sub(r"(?<!\*)\*(?!\*)(.*?)(?<!\*)\*(?!\*)", r"\1", line)
    line = re.sub(r"\s+", " ", line)
    line = re.sub(r"(?<=[\u4e00-\u9fff])\s+(?=[\u4e00-\u9fff])", "", line)
    line = re.sub(r"\s+([，。！？；：、])", r"\1", line)
    line = re.sub(r"([（【])\s+", r"\1", line)
    line = line.strip()
    if not line or _PAGE_NUMBER_RE.match(line) or _CHAPTER_RE.match(line):
        return ""
    return line


def _join_lines(lines: list[str]) -> str:
    text = ""
    for line in lines:
        if not text:
            text = line
        elif re.search(r"[A-Za-z0-9]$", text) and re.match(r"[A-Za-z0-9]", line):
            text += " " + line
        else:
            text += line
    return text


def _paragraphize(text: str, *, target: int = 260) -> str:
    """把没有空行的连续文本按句号切成可读段落。"""
    sentences = [item.strip() for item in _SENTENCE_RE.findall(text) if item.strip()]
    if not sentences:
        return text.strip()
    paragraphs: list[str] = []
    current = ""
    for sentence in sentences:
        if current and len(current) + len(sentence) > target:
            paragraphs.append(current)
            current = sentence
        else:
            current += sentence
    if current:
        paragraphs.append(current)
    return "\n\n".join(paragraphs)


def clean_source_text(value: str) -> str:
    """清洗小说/文稿输入，不修改原始归档文件。

    - 删除 script/style/注释与 HTML 标签；
    - 去掉 Markdown 标题、列表、引用、链接和强调标记；
    - 删除章节号/页码等目录性行；
    - 同一段内的软换行合并；
    - 全文没有空行时按句子自动补段落。
    """
    text = str(value or "").replace("\r\n", "\n").replace("\r", "\n")
    text = text.replace("\u3000", " ").replace("\u200b", "").replace("\ufeff", "")
    text = _HTML_BLOCK_RE.sub("", text)
    text = _HTML_COMMENT_RE.sub("", text)
    text = _HTML_BR_RE.sub("\n", text)
    text = _HTML_BLOCK_END_RE.sub("\n\n", text)
    text = _HTML_TAG_RE.sub("", text)
    text = unescape(text)
    text = "".join(
        char for char in text if char == "\n" or char == "\t" or ord(char) >= 32
    )

    lines = [_clean_line(line) for line in text.split("\n")]
    while lines and not lines[0]:
        lines.pop(0)
    while lines and not lines[-1]:
        lines.pop()
    if not lines:
        return ""

    has_paragraph_break = any(
        not lines[index] and index + 1 < len(lines) and lines[index + 1]
        for index in range(len(lines))
    )
    if not has_paragraph_break:
        joined = _join_lines([line for line in lines if line])
        return _paragraphize(joined)

    paragraphs: list[str] = []
    buffer: list[str] = []
    for line in lines:
        if line:
            buffer.append(line)
        elif buffer:
            paragraphs.append(_join_lines(buffer))
            buffer = []
    if buffer:
        paragraphs.append(_join_lines(buffer))
    return "\n\n".join(part for part in paragraphs if part).strip()
