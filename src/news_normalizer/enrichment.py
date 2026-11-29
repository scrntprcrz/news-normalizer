import logging
import os
import re
import unicodedata
from functools import lru_cache

logger = logging.getLogger(__name__)

GLINER_LABELS = [
    "person", "organization", "location", "date", "regulation", "law",
    "financial product", "technology", "security measure", "event",
]
ENTITY_TYPES = {
    "PER": "person", "PERSON": "person", "ORG": "organization",
    "LOC": "location", "GPE": "location", "DATE": "date",
    "LAW": "law", "EVENT": "event", "MISC": "other",
}
MAX_TEXT = 12000
MAX_GLINER_TEXT = 7500


def enabled(variable):
    return os.getenv(variable, "1").strip().lower() not in {"0", "false", "no"}


def cleaned(text):
    return re.sub(r"\s+", " ", str(text or "")).strip()


def identity(text):
    text = unicodedata.normalize("NFKD", cleaned(text).casefold())
    return "".join(character for character in text if not unicodedata.combining(character))


@lru_cache(maxsize=2)
def load_spacy(language):
    import spacy

    model = os.getenv("NEWS_NLP_SPACY_MODEL", "es_core_news_sm" if language == "es" else "en_core_web_sm")
    return spacy.load(model)


@lru_cache(maxsize=1)
def load_gliner():
    from gliner import GLiNER

    model = os.getenv("NEWS_NLP_GLINER_MODEL", "urchade/gliner_multi-v2.1")
    return GLiNER.from_pretrained(model)


@lru_cache(maxsize=1)
def load_keybert():
    from keybert import KeyBERT

    model = os.getenv("NEWS_NLP_EMBEDDING_MODEL", "paraphrase-multilingual-MiniLM-L12-v2")
    return KeyBERT(model=model)


def use_spacy(text, language):
    nlp = load_spacy(language)
    doc = nlp(text)
    entities = [
        {
            "text": entity.text.strip(),
            "type": ENTITY_TYPES.get(entity.label_, entity.label_.lower()),
            "label": entity.label_,
            "confidence": None,
            "providers": ["spacy"],
        }
        for entity in doc.ents if len(entity.text.strip()) > 1
    ]
    phrases = [
        cleaned(chunk.text)
        for chunk in doc.noun_chunks
        if 2 <= len(chunk.text.split()) <= 6 and len(chunk.text.strip()) >= 9
    ] if doc.has_annotation("DEP") else []
    return entities, list(dict.fromkeys(phrases))[:250]


def text_chunks(text, max_chars=850):
    pieces = re.split(r"(?<=[.!?])\s+|\n+", text)
    chunk = ""
    for piece in pieces:
        if len(piece) > max_chars:
            if chunk:
                yield chunk
                chunk = ""
            for start in range(0, len(piece), max_chars):
                yield piece[start:start + max_chars]
        elif len(chunk) + len(piece) + 1 <= max_chars:
            chunk = f"{chunk} {piece}".strip()
        else:
            if chunk:
                yield chunk
            chunk = piece
    if chunk:
        yield chunk


def use_gliner(text):
    model = load_gliner()
    detected = []
    for chunk in text_chunks(text[:MAX_GLINER_TEXT]):
        result = model.predict_entities(chunk, GLINER_LABELS, threshold=0.45)
        for entry in result:
            if entry.get("text"):
                detected.append({
                    "text": cleaned(entry["text"]),
                    "type": entry["label"],
                    "label": entry["label"],
                    "confidence": round(float(entry.get("score", 0)), 4),
                    "providers": ["gliner"],
                })
    return detected


def use_keybert(text, candidates):
    model = load_keybert()
    kwargs = {"top_n": 18, "use_mmr": True, "diversity": 0.3, "keyphrase_ngram_range": (2, 4), "stop_words": None}
    if len(candidates) >= 8:
        kwargs["candidates"] = candidates[:250]
    raw = model.extract_keywords(text[:MAX_TEXT], **kwargs)
    return [
        {"label": cleaned(label), "score": round(float(score), 4), "provider": "keybert"}
        for label, score in raw
        if len(cleaned(label).split()) >= 2 and float(score) > 0
    ]


def deduplicate_entities(entities):
    try:
        from rapidfuzz import fuzz
        similarity = fuzz.ratio
        provider = "rapidfuzz"
    except ImportError:
        similarity = lambda a, b: 100 if a == b else 0
        provider = "exact"
    output = []
    for entity in entities:
        target = identity(entity["text"])
        if not target or len(target) < 2:
            continue
        matching = next((
            existing for existing in output
            if existing["type"] == entity["type"]
            and similarity(identity(existing["text"]), target) >= 94
        ), None)
        if matching:
            matching["providers"] = sorted(set(matching["providers"] + entity["providers"]))
            score = entity.get("confidence")
            if score is not None and (matching["confidence"] is None or score > matching["confidence"]):
                matching["confidence"] = score
                matching["text"] = entity["text"]
        else:
            output.append(dict(entity))
    return output[:120], provider


def deduplicate_topics(topics):
    try:
        from rapidfuzz import fuzz
        similarity = fuzz.token_sort_ratio
    except ImportError:
        similarity = lambda a, b: 100 if a == b else 0
    result = []
    for item in sorted(topics, key=lambda entry: entry["score"], reverse=True):
        label = identity(item["label"])
        if any(similarity(label, identity(other["label"])) > 90 for other in result):
            continue
        result.append(item)
    return result[:15]


def enrich_article(news_article, trafilatura):
    title = cleaned(news_article.get("headline") or trafilatura.get("title"))
    summary = cleaned(news_article.get("description") or trafilatura.get("excerpt"))
    body = cleaned(news_article.get("articleBody") or trafilatura.get("text"))
    language = cleaned(news_article.get("inLanguage") or trafilatura.get("language") or "es").split("-")[0].lower()
    text = "\n".join(filter(None, (title, summary, body)))[:MAX_TEXT]
    output = {
        "version": 1,
        "language": language,
        "inputCharacters": len(text),
        "topics": [],
        "entities": [],
        "datesMentioned": [],
        "models": {},
        "warnings": [],
    }
    if not text:
        output["warnings"].append("No se encontró contenido para enriquecer.")
        return output

    candidates = []
    entities = []
    if enabled("NEWS_NLP_SPACY"):
        try:
            extracted, candidates = use_spacy(text, language)
            entities.extend(extracted)
            output["models"]["spacy"] = "ok"
        except Exception as error:
            output["models"]["spacy"] = "unavailable"
            output["warnings"].append(f"spaCy: {type(error).__name__}: {error}"[:280])
    else:
        output["models"]["spacy"] = "disabled"

    if enabled("NEWS_NLP_GLINER"):
        try:
            entities.extend(use_gliner(text))
            output["models"]["gliner"] = "ok"
        except Exception as error:
            output["models"]["gliner"] = "unavailable"
            output["warnings"].append(f"GLiNER: {type(error).__name__}: {error}"[:280])
    else:
        output["models"]["gliner"] = "disabled"

    output["entities"], output["models"]["rapidfuzz"] = deduplicate_entities(entities)
    output["datesMentioned"] = [
        {"text": entity["text"], "confidence": entity["confidence"], "providers": entity["providers"]}
        for entity in output["entities"] if entity["type"] == "date"
    ]
    if enabled("NEWS_NLP_KEYBERT"):
        try:
            output["topics"] = deduplicate_topics(use_keybert(text, candidates))
            output["models"]["keybert"] = "ok"
        except Exception as error:
            output["models"]["keybert"] = "unavailable"
            output["warnings"].append(f"KeyBERT: {type(error).__name__}: {error}"[:280])
    else:
        output["models"]["keybert"] = "disabled"

    return output


def merge_enrichment(sources):
    all_entities = []
    all_topics = []
    for source_name, extraction in sources.items():
        enriched = extraction.get("nlp", {})
        for entity in enriched.get("entities", []):
            all_entities.append({**entity, "articleSources": [source_name]})
        for topic in enriched.get("topics", []):
            all_topics.append({**topic, "articleSources": [source_name]})

    try:
        from rapidfuzz import fuzz
        similarity = fuzz.token_sort_ratio
    except ImportError:
        similarity = lambda a, b: 100 if a == b else 0

    entities, _ = deduplicate_entities(all_entities)
    for merged in entities:
        matches = [
            entry for entry in all_entities
            if entry["type"] == merged["type"]
            and similarity(identity(merged["text"]), identity(entry["text"])) >= 94
        ]
        merged["articleSources"] = sorted({
            source for entry in matches for source in entry["articleSources"]
        })

    topics = deduplicate_topics(all_topics)
    for merged in topics:
        matches = [
            entry for entry in all_topics
            if similarity(identity(merged["label"]), identity(entry["label"])) >= 90
        ]
        merged["articleSources"] = sorted({
            source for entry in matches for source in entry["articleSources"]
        })

    dates = [
        {"text": entity["text"], "confidence": entity["confidence"], "articleSources": entity["articleSources"]}
        for entity in entities if entity["type"] == "date"
    ]
    return {"topics": topics, "entities": entities, "datesMentioned": dates}
