import unittest
from types import SimpleNamespace
from unittest.mock import patch

from news_normalizer.metadata import extract_page_metadata
from news_normalizer.pipeline import ExtractionError, extract_from_html, extract_from_html_detailed


class PipelineTests(unittest.TestCase):
    def test_metadata_includes_jsonld_and_open_graph(self):
        html = '<html lang="es"><head><meta property="og:title" content="Hola"><script type="application/ld+json">{"@type":"NewsArticle"}</script></head></html>'
        output = extract_page_metadata(html)
        self.assertEqual(output["language"], "es")
        self.assertEqual(output["jsonLd"][0]["@type"], "NewsArticle")
        self.assertEqual(output["openGraph"]["og:title"], "Hola")

    def test_additive_nlp_contract_and_enriched_payload(self):
        article = SimpleNamespace(
            title="Noticia", text="Texto de la noticia", authors=["Autor"],
            summary="Resumen", keywords=["Ecuador"], meta_site_name="Diario",
            publish_date=None, canonical_link=None, top_image=None,
        )
        html = '<html><head><title>Noticia</title></head><body><article>Texto de la noticia</article></body></html>'
        with patch("news_normalizer.pipeline.parse_newspaper", return_value=article), patch(
            "news_normalizer.pipeline.parse_trafilatura", return_value={"text": "Texto de la noticia"}
        ):
            detailed = extract_from_html_detailed("https://example.org/a", html)
            simple = extract_from_html("https://example.org/a", html)
        self.assertEqual(set(simple), {"newsArticle", "trafilatura", "nlp"})
        self.assertIn("newspaper", detailed)
        self.assertIn("pageMetadata", detailed)
        self.assertEqual(detailed["newsArticle"]["headline"], "Noticia")
        self.assertEqual(detailed["newspaper"]["keywords"], ["Ecuador"])


    def test_trafilatura_can_succeed_when_newspaper_fails(self):
        html = "<html><body><article><h1>Título</h1><p>Texto</p></article></body></html>"
        with patch("news_normalizer.pipeline.parse_newspaper", side_effect=ExtractionError("Error de Newspaper4k")), patch(
            "news_normalizer.pipeline.parse_trafilatura", return_value={"title": "Título", "text": "Texto"}
        ):
            data = extract_from_html_detailed("https://example.org/a", html)
        self.assertEqual(data["newsArticle"]["articleBody"], "Texto")
        self.assertEqual(data["newspaper"], {})


if __name__ == "__main__":
    unittest.main()
