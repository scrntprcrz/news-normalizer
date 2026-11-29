import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from news_normalizer.api import app


def sample_data():
    return {
        "newsArticle": {"@context": "https://schema.org", "@type": "NewsArticle", "headline": "Noticia"},
        "trafilatura": {"title": "Noticia"},
        "newspaper": {"keywords": ["politica"]},
        "pageMetadata": {"jsonLd": []},
    }


class ApiTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.environment = patch.dict(os.environ, {"NEWS_DB_PATH": str(Path(self.temp.name) / "articles.sqlite3")})
        self.environment.start()
        self.worker_patch = patch("news_normalizer.api.JobWorker")
        self.worker_patch.start()
        self.client_context = TestClient(app)
        self.client = self.client_context.__enter__()

    def tearDown(self):
        self.client_context.__exit__(None, None, None)
        self.worker_patch.stop()
        self.environment.stop()
        self.temp.cleanup()

    def test_pages_are_available(self):
        self.assertIn('id="form"', self.client.get("/").text)
        self.assertIn('id="items"', self.client.get("/results").text)
        self.assertIn("NEWS_IMPORT_READY", self.client.get("/import").text)

    def test_batch_list_detail_and_brave_claim(self):
        url = "https://example.org/noticia"
        response = self.client.post("/jobs", json={"urls": [url], "mode": "brave"})
        self.assertEqual(response.status_code, 202)
        self.assertEqual(response.json()["accepted"], 1)
        self.assertEqual(self.client.get("/articles").json()["total"], 1)
        claim = self.client.get("/extension/next").json()["job"]
        self.assertEqual(claim["url"], url)
        with patch("news_normalizer.api.extract_from_html_detailed", return_value=sample_data()):
            saved = self.client.post("/extension/result", json={
                "url": url,
                "leaseToken": claim["leaseToken"],
                "html": "<html><article>Noticia</article></html>",
            })
        self.assertEqual(saved.status_code, 200)
        self.assertEqual(saved.json()["status"], "completed")
        detail = self.client.get("/article", params={"url": url}).json()
        self.assertEqual(detail["sources"]["brave"]["newsArticle"]["headline"], "Noticia")
        self.assertIsNone(self.client.get("/extension/next").json()["job"])

    def test_bad_lease_is_rejected(self):
        url = "https://example.org/a"
        self.client.post("/jobs", json={"urls": [url], "mode": "brave"})
        response = self.client.post("/extension/result", json={
            "url": url, "leaseToken": "fake", "error": "No se pudo",
        })
        self.assertEqual(response.status_code, 409)

    def test_http_manual_extract_returns_original_objects_plus_nlp(self):
        url = "https://example.org/abc"
        with patch("news_normalizer.api.extract_from_html_detailed", return_value=sample_data()):
            response = self.client.post("/extract/html", json={"url": url, "html": "<html>Noticia</html>"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(set(response.json()), {"newsArticle", "trafilatura", "nlp"})
        self.assertEqual(self.client.get("/article", params={"url": url}).status_code, 200)

    def test_http_lightpanda_returns_original_objects_plus_nlp(self):
        url = "https://example.org/a"
        with patch("news_normalizer.api.extract_news_detailed", return_value=sample_data()):
            response = self.client.post("/extract", json={"url": url})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(set(response.json()), {"newsArticle", "trafilatura", "nlp"})
        self.assertIn("lightpanda", self.client.get("/article", params={"url": url}).json()["sources"])

    def test_batch_rejects_local_and_oversized_input(self):
        self.assertEqual(self.client.post("/jobs", json={"urls": ["http://127.0.0.1/secret"]}).status_code, 422)
        self.assertEqual(self.client.post("/jobs", json={"urls": ["https://a.org"] * 101}).status_code, 422)

    def test_api_key_protects_queue_and_results(self):
        with patch.dict(os.environ, {"NEWS_NORMALIZER_API_KEY": "secreto"}):
            self.assertEqual(self.client.get("/articles").status_code, 401)
            self.assertEqual(self.client.post("/jobs", json={"urls": ["https://example.org"]}).status_code, 401)
            self.assertEqual(self.client.get("/articles", headers={"X-API-Key": "secreto"}).status_code, 200)

    def test_queue_state_contains_status_and_counts(self):
        self.client.post("/jobs", json={"urls": ["https://example.org/uno"], "mode": "brave"})
        response = self.client.get("/queue/state")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["total"], 1)
        self.assertEqual(response.json()["counts"]["waiting_brave"], 1)

    def test_form_includes_mode_radios_and_websocket(self):
        page = self.client.get("/").text
        self.assertEqual(page.count('type="radio" name="mode"'), 4)
        self.assertIn("/ws/queue", page)
        self.assertIn('id="diagram"', page)

    def test_websocket_queue_only_emits_on_change(self):
        with self.client.websocket_connect("/ws/queue") as socket:
            initial = socket.receive_json()
            self.assertEqual(initial["type"], "queue")
            self.assertEqual(initial["data"]["total"], 0)
            self.client.post("/jobs", json={"urls": ["https://example.org/websocket"], "mode": "brave"})
            updated = socket.receive_json()
            self.assertEqual(updated["data"]["counts"]["waiting_brave"], 1)

    def test_websocket_brave_push_job_and_ready(self):
        url = "https://example.org/ws-job"
        with self.client.websocket_connect("/ws/extension") as socket:
            socket.send_json({"type": "ready"})
            self.assertEqual(socket.receive_json()["type"], "idle")
            self.client.post("/jobs", json={"urls": [url], "mode": "brave"})
            received = socket.receive_json()
            self.assertEqual(received["type"], "job")
            self.assertEqual(received["job"]["url"], url)
            with patch("news_normalizer.api.extract_from_html_detailed", return_value=sample_data()):
                response = self.client.post("/extension/result", json={
                    "url": url,
                    "leaseToken": received["job"]["leaseToken"],
                    "html": "<html><article>Ejemplo</article></html>",
                })
            self.assertEqual(response.status_code, 200)
            socket.send_json({"type": "ready"})
            self.assertEqual(socket.receive_json()["type"], "idle")
            self.assertEqual(self.client.get("/article", params={"url": url}).json()["status"], "completed")

    def test_reprocess_nlp_does_not_revisit_page(self):
        url = "https://example.org/legacy"
        with patch("news_normalizer.api.extract_from_html_detailed", return_value=sample_data()):
            self.client.post("/extract/html", json={"url": url, "html": "<html>Ejemplo</html>"})
        enriched = {"topics": [{"label": "seguridad financiera", "score": 0.8, "provider": "keybert"}], "entities": []}
        with patch("news_normalizer.api.enrich_article", return_value=enriched):
            response = self.client.post("/nlp/reprocess", json={"url": url})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["updatedSources"], ["brave"])
        stored = self.client.get("/article", params={"url": url}).json()
        self.assertEqual(stored["sources"]["brave"]["nlp"]["topics"][0]["label"], "seguridad financiera")

    def test_missing_article_returns_404(self):
        response = self.client.get("/article", params={"url": "https://example.org/not-found"})
        self.assertEqual(response.status_code, 404)


if __name__ == "__main__":
    unittest.main()
