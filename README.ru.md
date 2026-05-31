# PDF в Markdown на русском

`pdf_to_md.py` конвертирует любой текстовый PDF в Markdown и при необходимости переводит результат на русский через OpenAI-compatible LLM API.

## Установка

```bash
python3 -m pip install PyMuPDF
```

## API-ключ

Укажите ключ в начале файла `pdf_to_md.py`:

```python
API_KEY = "your_api_key_here"
```

Или оставьте файл без изменений и задайте переменную окружения:

```bash
export OPENAI_API_KEY="your_api_key_here"
```

## Использование

Сконвертировать PDF в Markdown без перевода:

```bash
python3 pdf_to_md.py input.pdf -o output.md
```

Сконвертировать PDF в Markdown и перевести на русский:

```bash
python3 pdf_to_md.py input.pdf -o output.ru.md --translate-ru
```

Сохранить и исходный извлеченный Markdown, и русский перевод:

```bash
python3 pdf_to_md.py input.pdf \
  --source-output output.source.md \
  -o output.ru.md \
  --translate-ru
```

Использовать другой OpenAI-compatible endpoint или модель:

```bash
python3 pdf_to_md.py input.pdf \
  -o output.ru.md \
  --translate-ru \
  --api-base-url https://api.openai.com/v1 \
  --model gpt-4o-mini
```

## Блоки для перевода

По умолчанию скрипт отправляет извлеченный Markdown в LLM блоками примерно по `50000` исходных токенов. Если у модели меньшее контекстное окно, уменьшите размер блока:

```bash
python3 pdf_to_md.py input.pdf -o output.ru.md --translate-ru --chunk-tokens 20000
```

Промпт для перевода:

```text
Переведи на русский.
```

Скрипт также просит модель сохранить Markdown-разметку и не добавлять комментарии от себя.

## Диапазон страниц

Сконвертировать только выбранные страницы:

```bash
python3 pdf_to_md.py input.pdf -o output.ru.md --translate-ru --start 10 --end 50
```

Добавить разделители страниц в извлеченный Markdown:

```bash
python3 pdf_to_md.py input.pdf -o output.md --page-breaks
```

## Примечания

- В PDF должен быть текст, который можно выделить курсором. Если это просто скан-изображение, сначала выполните распознавание текста.
- Разбиение на токены приблизительное и не требует дополнительных зависимостей.
- Очень большие блоки требуют модель с достаточно большим контекстным окном.
- API-вызов использует стандартный endpoint `/chat/completions`.
