# PDF to Russian Markdown

`pdf_to_md.py` converts any text-based PDF into Markdown and can translate the result into Russian with an OpenAI-compatible LLM API.

## Install

```bash
python3 -m pip install PyMuPDF
```

## API Key

Add your key near the top of `pdf_to_md.py`:

```python
API_KEY = "your_api_key_here"
```

Or keep the file unchanged and set an environment variable:

```bash
export OPENAI_API_KEY="your_api_key_here"
```

## Usage

Convert a PDF to Markdown without translation:

```bash
python3 pdf_to_md.py input.pdf -o output.md
```

Convert a PDF to Russian Markdown:

```bash
python3 pdf_to_md.py input.pdf -o output.ru.md --translate-ru
```

Save both the extracted source Markdown and the Russian translation:

```bash
python3 pdf_to_md.py input.pdf \
  --source-output output.source.md \
  -o output.ru.md \
  --translate-ru
```

Use another OpenAI-compatible endpoint or model:

```bash
python3 pdf_to_md.py input.pdf \
  -o output.ru.md \
  --translate-ru \
  --api-base-url https://api.openai.com/v1 \
  --model gpt-4o-mini
```

## Translation Blocks

The script sends the extracted Markdown to the LLM in blocks of about `50000` source tokens by default. Change the block size if your model has a smaller context window:

```bash
python3 pdf_to_md.py input.pdf -o output.ru.md --translate-ru --chunk-tokens 20000
```

The translation prompt is:

```text
Переведи на русский.
```

The script also asks the model to preserve Markdown structure and not add its own comments.

## Page Range

Convert only selected pages:

```bash
python3 pdf_to_md.py input.pdf -o output.ru.md --translate-ru --start 10 --end 50
```

Add page separators to the extracted Markdown:

```bash
python3 pdf_to_md.py input.pdf -o output.md --page-breaks
```

## Notes

- The PDF must contain selectable text. Scanned PDFs need OCR first.
- Token splitting is approximate and dependency-free.
- Very large chunks require a model with a large enough context window.
- The API call uses the standard `/chat/completions` endpoint.
