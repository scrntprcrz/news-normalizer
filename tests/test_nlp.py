import json
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from news_normalizer.enrichment import enrich_article, merge_enrichment
from news_normalizer.storage import SQLiteStore


class EnrichmentTests(unittest.TestCase):
    def test_article_enrichment_keeps_phrases_and_named_entities(self):
        news = {
            "headline": "Tarjetas de crédito en Ecuador cambian",
            "inLanguage": "es",
            "articleBody": "La Junta emitió la resolución JPRFM-2026-048-T y ordenó autenticación multifactor adaptativa.",
        }
        fake_entities = [
            {"text": "Junta de Regulación", "type": "organization", "label": "ORG", "confidence": None, "providers": ["spacy"]},
        ]
        fake_gliner = [
            {"text": "Junta de Regulación", "type": "organization", "label": "organization", "confidence": 0.93, "providers": ["gliner"]},
            {"text": "JPRFM-2026-048-T", "type": "regulation", "label": "regulation", "confidence": 0.85, "providers": ["gliner"]},
        ]
        fake_topics = [
            {"label": "autenticación multifactor adaptativa", "score": 0.76, "provider": "keybert"},
            {"label": "tarjetas de crédito", "score": 0.74, "provider": "keybert"},
        ]
        with patch("news_normalizer.enrichment.use_spacy", return_value=(fake_entities, [])), \
             patch("news_normalizer.enrichment.use_gliner", return_value=fake_gliner), \
             patch("news_normalizer.enrichment.use_keybert", return_value=fake_topics):
            result = enrich_article(news, {})
        self.assertEqual(len(result["topics"]), 2)
        self.assertEqual(result["topics"][0]["label"], "autenticación multifactor adaptativa")
        self.assertEqual(len(result["entities"]), 2)
        organization = next(entity for entity in result["entities"] if entity["type"] == "organization")
        self.assertEqual(organization["providers"], ["gliner", "spacy"])
        self.assertEqual(organization["confidence"], 0.93)

    def test_merged_nlp_retains_both_sources(self):
        entity = {"text": "Junta de Regulación", "type": "organization", "confidence": 0.9,
                  "label": "ORG", "providers": ["spacy"]}
        topic = {"label": "seguridad financiera", "score": 0.8, "provider": "keybert"}
        result = merge_enrichment({
            "brave": {"nlp": {"entities": [entity], "topics": [topic]}},
            "lightpanda": {"nlp": {"entities": [entity], "topics": [topic]}},
        })
        self.assertEqual(result["entities"][0]["articleSources"], ["brave", "lightpanda"])
        self.assertEqual(result["topics"][0]["articleSources"], ["brave", "lightpanda"])

    def test_v7_sqlite_migration_preserves_old_rows(self):
        with tempfile.TemporaryDirectory() as folder:
            db = Path(folder) / "old.sqlite3"
            with sqlite3.connect(db) as connection:
                connection.executescript("""
                    CREATE TABLE articles(url TEXT PRIMARY KEY, mode TEXT NOT NULL,
                      status TEXT NOT NULL, last_error TEXT, lease_token TEXT,
                      lease_expires_at TEXT, created_at TEXT NOT NULL, updated_at TEXT NOT NULL);
                    CREATE TABLE extractions(url TEXT NOT NULL, source TEXT NOT NULL,
                      news_article_json TEXT NOT NULL, trafilatura_json TEXT NOT NULL,
                      newspaper_json TEXT NOT NULL, metadata_json TEXT NOT NULL,
                      created_at TEXT NOT NULL, PRIMARY KEY(url, source));
                    INSERT INTO articles(url,mode,status,created_at,updated_at)
                      VALUES('https://example.org/old','brave','completed','2026-11-01','2026-11-01');
                    INSERT INTO extractions VALUES('https://example.org/old','brave',
                      '{"headline":"Antigua"}', '{}','{}','{}','2026-11-01');
                """)
            store = SQLiteStore(db)
            article = store.get_article("https://example.org/old")
            self.assertEqual(article["sources"]["brave"]["newsArticle"]["headline"], "Antigua")
            self.assertEqual(article["sources"]["brave"]["nlp"], {})
            store.save_extraction("https://example.org/old", "brave", {
                "newsArticle": {"headline": "Antigua"}, "trafilatura": {},
                "newspaper": {}, "pageMetadata": {}, "nlp": {"topics": [{"label": "noticia", "score": 0.3}]},
            })
            self.assertEqual(len(store.get_article("https://example.org/old")["sources"]["brave"]["nlp"]["topics"]), 1)


if __name__ == "__main__":
    unittest.main()
