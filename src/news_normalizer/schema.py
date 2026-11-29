from datetime import date, datetime
from urllib.parse import urljoin, urlsplit


def first_text(*values):
    for value in values:
        if isinstance(value, str) and value.strip():
            return value.strip()
    return None


def distinct_strings(*values):
    result = []
    seen = set()
    for value in values:
        if isinstance(value, str):
            candidates = value.split(",")
        elif isinstance(value, (list, tuple, set)):
            candidates = sorted(value) if isinstance(value, set) else value
        else:
            continue
        for candidate in candidates:
            if not isinstance(candidate, str):
                continue
            text = candidate.strip()
            if text and text.casefold() not in seen:
                result.append(text)
                seen.add(text.casefold())
    return result


def iso_date(value):
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, str) and value.strip():
        text = value.strip()
        try:
            if len(text) == 10:
                return date.fromisoformat(text).isoformat()
            return datetime.fromisoformat(text.replace("Z", "+00:00")).isoformat()
        except ValueError:
            return None
    return None


def article_url(source_url, canonical_url):
    canonical = first_text(canonical_url)
    if not canonical:
        return source_url
    resolved = urljoin(source_url, canonical)
    if urlsplit(resolved).scheme not in {"http", "https"}:
        return source_url
    return resolved


def build_news_article(article, trafilatura_data, source_url):
    page_url = article_url(source_url, getattr(article, "canonical_link", None))
    title = first_text(getattr(article, "title", None), trafilatura_data.get("title"))
    body = first_text(trafilatura_data.get("text"), getattr(article, "text", None))
    description = first_text(
        getattr(article, "meta_description", None),
        trafilatura_data.get("description"),
    )
    summary = first_text(getattr(article, "summary", None))
    publisher = first_text(
        getattr(article, "meta_site_name", None),
        trafilatura_data.get("sitename"),
    )
    authors = distinct_strings(getattr(article, "authors", []))
    if not authors:
        author = first_text(trafilatura_data.get("author"))
        authors = [author] if author else []
    keywords = distinct_strings(
        getattr(article, "keywords", []),
        getattr(article, "meta_keywords", []),
        getattr(article, "tags", []),
        trafilatura_data.get("tags", []),
    )
    categories = distinct_strings(trafilatura_data.get("categories", []))
    published_at = iso_date(getattr(article, "publish_date", None)) or iso_date(
        trafilatura_data.get("date")
    )
    language = first_text(
        trafilatura_data.get("language"),
        getattr(article, "meta_lang", None),
    )
    image = first_text(getattr(article, "top_image", None), trafilatura_data.get("image"))

    result = {
        "@context": "https://schema.org",
        "@type": "NewsArticle",
        "url": page_url,
        "mainEntityOfPage": {"@type": "WebPage", "@id": page_url},
    }
    if title:
        result["headline"] = title
    if body:
        result["articleBody"] = body
    if description:
        result["description"] = description
    if summary:
        result["abstract"] = summary
    if publisher:
        result["publisher"] = {"@type": "Organization", "name": publisher}
    if authors:
        result["author"] = [{"@type": "Person", "name": name} for name in authors]
    if published_at:
        result["datePublished"] = published_at
    if language:
        result["inLanguage"] = language
    if image:
        result["image"] = urljoin(page_url, image)
    if keywords:
        result["keywords"] = keywords
    if categories:
        result["articleSection"] = categories
    return result
