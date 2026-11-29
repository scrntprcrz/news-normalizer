import json
import logging
from datetime import date, datetime
from types import SimpleNamespace

from .browser import BrowserError, fetch_html
from .metadata import extract_page_metadata
from .schema import build_news_article
from .enrichment import enrich_article
from .url_validation import validate_url

logger = logging.getLogger(__name__)
MAX_HTML_BYTES = 8 * 1024 * 1024


class ExtractionError(Exception):
    pass


def parse_newspaper(url, html):
    from newspaper import Article

    try:
        article = Article(url=url, fetch_images=False, timeout=15)
        article.download(input_html=html, ignore_read_more=True)
    except Exception as error:
        raise ExtractionError(f"Newspaper4k no pudo cargar el HTML: {error}") from error

    try:
        article.parse()
    except Exception as error:
        logger.warning("Newspaper4k no pudo interpretar el artículo: %s", error)

    if getattr(article, "text", None):
        try:
            article.nlp()
        except Exception as error:
            logger.info("NLP opcional de Newspaper4k no disponible: %s", error)
    return article


def parse_trafilatura(html, url):
    import trafilatura

    try:
        result = trafilatura.extract(
            html,
            url=url,
            output_format="json",
            with_metadata=True,
            include_comments=False,
            include_tables=True,
        )
        data = json.loads(result) if result else {}
        return data if isinstance(data, dict) else {}
    except Exception as error:
        logger.warning("Trafilatura no pudo extraer datos: %s", error)
        return {}


def serializable_value(value):
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, (str, int, float, bool)) or value is None:
        return value
    if isinstance(value, (set, list, tuple)):
        return [serializable_value(item) for item in value]
    if isinstance(value, dict):
        return {str(key): serializable_value(item) for key, item in value.items()}
    return str(value)


def newspaper_fields(article):
    fields = (
        "title", "text", "authors", "publish_date", "top_image", "images",
        "movies", "keywords", "summary", "meta_description", "meta_keywords",
        "meta_lang", "meta_site_name", "canonical_link", "tags", "source_url",
        "url", "article_html",
    )
    return {
        field: serializable_value(getattr(article, field, None))
        for field in fields
        if getattr(article, field, None) is not None
    }


def extract_from_html_detailed(url, html):
    validated_url = validate_url(url)
    if not isinstance(html, str) or not html.strip():
        raise ExtractionError("El HTML está vacío.")
    if len(html.encode("utf-8")) > MAX_HTML_BYTES:
        raise ExtractionError("El HTML supera el límite de 8 MiB.")

    try:
        article = parse_newspaper(validated_url, html)
    except ExtractionError as error:
        logger.warning("Newspaper4k no pudo procesar el HTML: %s", error)
        article = SimpleNamespace()
    trafilatura_data = parse_trafilatura(html, validated_url)
    news_article = build_news_article(article, trafilatura_data, validated_url)
    if not news_article.get("articleBody"):
        raise ExtractionError("No se pudo identificar el texto principal de la noticia.")

    return {
        "newsArticle": news_article,
        "trafilatura": trafilatura_data,
        "newspaper": newspaper_fields(article),
        "pageMetadata": extract_page_metadata(html),
        "nlp": enrich_article(news_article, trafilatura_data),
    }


def extract_from_html(url, html):
    result = extract_from_html_detailed(url, html)
    return {"newsArticle": result["newsArticle"], "trafilatura": result["trafilatura"], "nlp": result["nlp"]}


def extract_news_detailed(url):
    validated_url = validate_url(url)
    try:
        html, resolved_url = fetch_html(validated_url)
    except BrowserError as error:
        raise ExtractionError(str(error)) from error
    return extract_from_html_detailed(resolved_url, html)


def extract_news(url):
    result = extract_news_detailed(url)
    return {"newsArticle": result["newsArticle"], "trafilatura": result["trafilatura"], "nlp": result["nlp"]}
