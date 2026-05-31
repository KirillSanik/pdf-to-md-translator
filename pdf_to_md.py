#!/usr/bin/env python3
"""
Convert a PDF into Markdown and optionally translate it into Russian with an LLM.

Uses PyMuPDF (fitz) for text extraction with basic formatting:
paragraphs, bold/italic, and larger-font headings.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

import fitz

# Put your API key here, or leave it empty and set OPENAI_API_KEY in the shell.
API_KEY = ""

DEFAULT_MODEL = "gpt-4o-mini"
DEFAULT_API_BASE_URL = "https://api.openai.com/v1"
DEFAULT_CHUNK_TOKENS = 50_000
TRANSLATION_PROMPT = "Переведи на русский."

# PyMuPDF span flags (see fitz.TEXT_FONT_*)
FONT_BOLD = 16
FONT_ITALIC = 2

# Generic running headers / footers. Keep this intentionally conservative so
# arbitrary PDFs do not lose real content.
FOOTER_PATTERNS = (
    re.compile(r"^\d{1,3}$"),
)


def escape_md(text: str) -> str:
    """Escape characters that would break inline Markdown."""
    for ch in ("\\", "`", "[", "]"):
        text = text.replace(ch, "\\" + ch)
    return text


def _span_style(flags: int) -> str:
    if flags & FONT_BOLD:
        return "bold"
    if flags & FONT_ITALIC:
        return "italic"
    return "plain"


def spans_to_markdown(spans: list[dict]) -> str:
    """Merge adjacent spans with the same style into single bold/italic runs."""
    parts: list[str] = []
    buf = ""
    style = ""

    def flush() -> None:
        nonlocal buf, style
        if not buf:
            return
        t = escape_md(buf)
        if style == "bold":
            parts.append(f"**{t}**")
        elif style == "italic":
            parts.append(f"*{t}*")
        else:
            parts.append(t)
        buf = ""

    for span in spans:
        raw = span["text"]
        if not raw:
            continue
        st = _span_style(span["flags"])
        if not buf:
            style = st
            buf = raw
        elif st == style:
            buf += raw
        else:
            flush()
            style = st
            buf = raw
    flush()
    return "".join(parts)


def block_lines_raw(block: dict) -> list[str]:
    if block.get("type") != 0:
        return []
    lines: list[str] = []
    for line in block["lines"]:
        line_text = spans_to_markdown(line["spans"]).strip()
        if line_text:
            lines.append(line_text)
    return lines


def block_text(block: dict, body_size: float = 11.0) -> str:
    lines = block_lines_raw(block)
    if not lines:
        return ""
    avg = block_avg_font_size(block)
    while len(lines) > 1 and is_footer_or_header(lines[0], body_size, avg):
        lines.pop(0)
    while len(lines) > 1 and is_footer_or_header(lines[-1], body_size, avg):
        lines.pop()
    if not lines:
        return ""
    merged = " ".join(lines)
    return re.sub(r"\s+", " ", merged).strip()


def block_avg_font_size(block: dict) -> float:
    sizes: list[float] = []
    for line in block["lines"]:
        for span in line["spans"]:
            if span["text"].strip():
                sizes.append(span["size"])
    return sum(sizes) / len(sizes) if sizes else 0.0


def is_footer_or_header(text: str, body_size: float, avg_size: float) -> bool:
    t = text.strip()
    if not t:
        return True
    for pat in FOOTER_PATTERNS:
        if pat.match(t):
            return True
    # Isolated page numbers often use a slightly smaller font
    if avg_size < body_size - 0.5 and re.fullmatch(r"\d{1,3}", t):
        return True
    return False


def detect_body_font_size(doc: fitz.Document, sample_pages: int = 15) -> float:
    """Most common span size on the first pages."""
    from collections import Counter

    counts: Counter[float] = Counter()
    n = min(sample_pages, doc.page_count)
    for i in range(n):
        for block in doc[i].get_text("dict")["blocks"]:
            if block.get("type") != 0:
                continue
            for line in block["lines"]:
                for span in line["spans"]:
                    t = span["text"].strip()
                    if len(t) > 20:
                        counts[round(span["size"], 1)] += 1
    if not counts:
        return 11.0
    return counts.most_common(1)[0][0]


def page_to_markdown(page: fitz.Page, body_size: float, page_breaks: bool) -> list[str]:
    blocks = page.get_text("dict")["blocks"]
    out: list[str] = []
    page_w = page.rect.width

    for block in blocks:
        text = block_text(block, body_size)
        if not text or is_footer_or_header(text, body_size, block_avg_font_size(block)):
            continue

        avg = block_avg_font_size(block)
        # Title page / section titles (much larger than body)
        if avg >= body_size + 4:
            level = 1 if avg >= body_size + 10 else 2
            hashes = "#" * level
            out.append(f"{hashes} {text}\n")
            continue

        # Chapter-style subheadings
        if avg >= body_size + 1.5 and len(text) < 120:
            out.append(f"### {text}\n")
            continue

        # Speech bubbles: narrow column, short wrapped lines
        bbox = block.get("bbox", (0, 0, 0, 0))
        col_width = (bbox[2] - bbox[0]) / page_w if page_w else 1.0
        line_texts = [
            spans_to_markdown(line["spans"]).strip()
            for line in block["lines"]
            if spans_to_markdown(line["spans"]).strip()
        ]
        if (
            line_texts
            and col_width < 0.35
            and len(line_texts) >= 3
            and max(len(t) for t in line_texts) < 25
        ):
            for lt in line_texts:
                if not is_footer_or_header(lt, body_size, avg):
                    out.append(f"> {lt}\n")
            out.append("")
            continue

        out.append(f"{text}\n")

    if page_breaks and out:
        out.append("\n---\n")

    return out


def extract_pdf_markdown(
    pdf_path: Path,
    *,
    page_breaks: bool = False,
    start_page: int = 1,
    end_page: int | None = None,
) -> tuple[str, int]:
    doc = fitz.open(pdf_path)
    body_size = detect_body_font_size(doc)

    first = max(1, start_page) - 1
    last = (end_page if end_page is not None else doc.page_count) - 1
    last = min(last, doc.page_count - 1)
    if first > last:
        doc.close()
        raise ValueError("page range is empty")

    sections: list[str] = []
    title = pdf_path.stem
    sections.append(f"# {title}\n\n")

    for i in range(first, last + 1):
        sections.extend(page_to_markdown(doc[i], body_size, page_breaks))

    doc.close()

    content = "\n".join(sections)
    content = re.sub(r"\n{3,}", "\n\n", content).strip() + "\n"
    return content, last - first + 1


def pdf_to_markdown(
    pdf_path: Path,
    md_path: Path,
    *,
    page_breaks: bool = False,
    start_page: int = 1,
    end_page: int | None = None,
) -> int:
    content, pages = extract_pdf_markdown(
        pdf_path,
        page_breaks=page_breaks,
        start_page=start_page,
        end_page=end_page,
    )
    md_path.parent.mkdir(parents=True, exist_ok=True)
    md_path.write_text(content, encoding="utf-8")
    return pages


def estimate_tokens(text: str) -> int:
    """Fast dependency-free token estimate for chunking LLM requests."""
    if not text:
        return 0
    words = len(re.findall(r"\S+", text))
    by_chars = len(text) // 4
    return max(words, by_chars, 1)


def split_text_by_chars(text: str, max_chars: int) -> list[str]:
    chunks: list[str] = []
    start = 0
    while start < len(text):
        end = min(start + max_chars, len(text))
        if end < len(text):
            boundary = max(text.rfind(". ", start, end), text.rfind("\n", start, end))
            if boundary > start + max_chars // 2:
                end = boundary + 1
        chunks.append(text[start:end].strip())
        start = end
    return [chunk for chunk in chunks if chunk]


def split_markdown_by_token_estimate(text: str, max_tokens: int) -> list[str]:
    max_tokens = max(1_000, max_tokens)
    max_chars = max_tokens * 4
    chunks: list[str] = []
    current: list[str] = []
    current_tokens = 0

    for paragraph in re.split(r"(\n{2,})", text):
        if not paragraph:
            continue
        paragraph_tokens = estimate_tokens(paragraph)
        if paragraph_tokens > max_tokens:
            if current:
                chunks.append("".join(current).strip())
                current = []
                current_tokens = 0
            chunks.extend(split_text_by_chars(paragraph, max_chars))
            continue
        if current and current_tokens + paragraph_tokens > max_tokens:
            chunks.append("".join(current).strip())
            current = []
            current_tokens = 0
        current.append(paragraph)
        current_tokens += paragraph_tokens

    if current:
        chunks.append("".join(current).strip())
    return [chunk for chunk in chunks if chunk]


def request_chat_completion(
    *,
    api_key: str,
    api_base_url: str,
    model: str,
    messages: list[dict[str, str]],
    timeout: int,
    max_retries: int = 3,
) -> str:
    endpoint = api_base_url.rstrip("/") + "/chat/completions"
    payload = {
        "model": model,
        "messages": messages,
        "temperature": 0.2,
    }
    data = json.dumps(payload).encode("utf-8")
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
    }

    for attempt in range(1, max_retries + 1):
        request = Request(endpoint, data=data, headers=headers, method="POST")
        try:
            with urlopen(request, timeout=timeout) as response:
                raw = response.read().decode("utf-8")
            body = json.loads(raw)
            return body["choices"][0]["message"]["content"].strip()
        except HTTPError as exc:
            error_body = exc.read().decode("utf-8", errors="replace")
            if exc.code not in {429, 500, 502, 503, 504} or attempt == max_retries:
                raise RuntimeError(f"LLM API error {exc.code}: {error_body}") from exc
        except (KeyError, json.JSONDecodeError, URLError) as exc:
            if attempt == max_retries:
                raise RuntimeError(f"LLM API request failed: {exc}") from exc
        time.sleep(2**attempt)

    raise RuntimeError("LLM API request failed")


def translate_markdown_to_russian(
    markdown: str,
    *,
    api_key: str,
    api_base_url: str,
    model: str,
    chunk_tokens: int,
    timeout: int,
) -> str:
    chunks = split_markdown_by_token_estimate(markdown, chunk_tokens)
    translated: list[str] = []

    for index, chunk in enumerate(chunks, start=1):
        print(f"Translating chunk {index}/{len(chunks)}...", file=sys.stderr)
        messages = [
            {
                "role": "system",
                "content": (
                    "You translate Markdown documents into natural Russian. "
                    "Preserve Markdown structure, headings, lists, blockquotes, "
                    "links, code blocks, and formatting."
                ),
            },
            {
                "role": "user",
                "content": (
                    f"{TRANSLATION_PROMPT}\n\n"
                    "Сохрани Markdown-разметку и не добавляй комментарии от себя.\n\n"
                    f"{chunk}"
                ),
            },
        ]
        translated.append(
            request_chat_completion(
                api_key=api_key,
                api_base_url=api_base_url,
                model=model,
                messages=messages,
                timeout=timeout,
            )
        )

    return "\n\n".join(translated).strip() + "\n"


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Convert PDF text to Markdown and optionally translate it to Russian.",
    )
    parser.add_argument(
        "pdf",
        type=Path,
        help="Path to the input PDF",
    )
    parser.add_argument(
        "-o",
        "--output",
        type=Path,
        default=None,
        help="Output .md path (default: same name as PDF with .md extension)",
    )
    parser.add_argument(
        "--page-breaks",
        action="store_true",
        help="Insert horizontal rules between PDF pages",
    )
    parser.add_argument(
        "--start",
        type=int,
        default=1,
        metavar="N",
        help="First page to convert (1-based, default: 1)",
    )
    parser.add_argument(
        "--end",
        type=int,
        default=None,
        metavar="N",
        help="Last page to convert (1-based, default: last page)",
    )
    parser.add_argument(
        "--translate-ru",
        action="store_true",
        help="Translate extracted Markdown to Russian with an LLM",
    )
    parser.add_argument(
        "--source-output",
        type=Path,
        default=None,
        help="Optional path for the untranslated Markdown extracted from the PDF",
    )
    parser.add_argument(
        "--api-key",
        default=None,
        help="LLM API key (default: API_KEY in this file or OPENAI_API_KEY)",
    )
    parser.add_argument(
        "--api-base-url",
        default=DEFAULT_API_BASE_URL,
        help=f"OpenAI-compatible API base URL (default: {DEFAULT_API_BASE_URL})",
    )
    parser.add_argument(
        "--model",
        default=DEFAULT_MODEL,
        help=f"LLM model name (default: {DEFAULT_MODEL})",
    )
    parser.add_argument(
        "--chunk-tokens",
        type=int,
        default=DEFAULT_CHUNK_TOKENS,
        help=f"Approximate source tokens per translation block (default: {DEFAULT_CHUNK_TOKENS})",
    )
    parser.add_argument(
        "--timeout",
        type=int,
        default=180,
        help="HTTP timeout per LLM request in seconds (default: 180)",
    )
    args = parser.parse_args()

    pdf_path = args.pdf.expanduser().resolve()
    if not pdf_path.is_file():
        print(f"Error: file not found: {pdf_path}", file=sys.stderr)
        return 1

    md_path = args.output
    if md_path is None:
        md_path = pdf_path.with_suffix(".md")
    else:
        md_path = md_path.expanduser().resolve()

    try:
        content, pages = extract_pdf_markdown(
            pdf_path,
            page_breaks=args.page_breaks,
            start_page=args.start,
            end_page=args.end,
        )

        if args.source_output is not None:
            source_path = args.source_output.expanduser().resolve()
            source_path.parent.mkdir(parents=True, exist_ok=True)
            source_path.write_text(content, encoding="utf-8")

        if args.translate_ru:
            api_key = args.api_key or API_KEY or os.environ.get("OPENAI_API_KEY", "")
            if not api_key:
                print(
                    "Error: set API_KEY in pdf_to_md.py, pass --api-key, "
                    "or set OPENAI_API_KEY.",
                    file=sys.stderr,
                )
                return 1
            content = translate_markdown_to_russian(
                content,
                api_key=api_key,
                api_base_url=args.api_base_url,
                model=args.model,
                chunk_tokens=args.chunk_tokens,
                timeout=args.timeout,
            )

        md_path.parent.mkdir(parents=True, exist_ok=True)
        md_path.write_text(content, encoding="utf-8")
    except Exception as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1

    mode = "translated Russian Markdown" if args.translate_ru else "Markdown"
    print(f"Wrote {mode}: {md_path} ({pages} page(s))")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
