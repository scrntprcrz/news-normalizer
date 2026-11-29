import tempfile
import unittest
from pathlib import Path

from news_normalizer.storage import SQLiteStore
from news_normalizer.worker import JobWorker


def sample_data(title):
    return {
        "newsArticle": {"@type": "NewsArticle", "headline": title},
        "trafilatura": {"title": title, "text": "Contenido"},
        "newspaper": {"keywords": ["economía"]},
        "pageMetadata": {"openGraph": {"og:title": title}},
    }


class StorageTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.store = SQLiteStore(Path(self.temp.name) / "articles.sqlite3")

    def tearDown(self):
        self.temp.cleanup()

    def test_url_is_unique_and_retry_restarts(self):
        url = "https://example.org/a"
        self.assertEqual(self.store.upsert_urls([url, url])["accepted"], 1)
        self.assertEqual(self.store.upsert_urls([url])["existing"], 1)
        self.assertEqual(self.store.upsert_urls([url], retry=True)["accepted"], 1)
        self.assertEqual(self.store.list_articles()["total"], 1)

    def test_fallback_preserves_separate_json(self):
        url = "https://example.org/a"
        self.store.upsert_urls([url], mode="fallback")
        self.store.claim_lightpanda()
        self.store.record_failure(url, "lightpanda", "HTTP 403")
        self.assertEqual(self.store.get_article(url)["status"], "waiting_brave")
        claim = self.store.claim_brave()
        self.assertEqual(claim["url"], url)
        self.assertTrue(self.store.validate_brave_claim(url, claim["leaseToken"]))
        self.store.save_extraction(url, "brave", sample_data("Brave"), claim["leaseToken"])
        result = self.store.get_article(url)
        self.assertEqual(result["status"], "completed")
        self.assertEqual(result["sources"]["brave"]["newsArticle"]["headline"], "Brave")
        self.assertNotIn("lightpanda", result["sources"])

    def test_both_keeps_complementary_outputs(self):
        url = "https://example.org/b"
        self.store.upsert_urls([url], mode="both")
        self.store.claim_lightpanda()
        self.store.save_extraction(url, "lightpanda", sample_data("Lightpanda"))
        self.assertEqual(self.store.get_article(url)["status"], "waiting_brave")
        claim = self.store.claim_brave()
        self.store.save_extraction(url, "brave", sample_data("Brave"), claim["leaseToken"])
        result = self.store.get_article(url)
        self.assertEqual(result["status"], "completed")
        self.assertEqual(set(result["sources"]), {"lightpanda", "brave"})
        self.assertEqual(result["sources"]["brave"]["newsArticle"]["headline"], "Brave")
        self.assertEqual(result["sources"]["lightpanda"]["newsArticle"]["headline"], "Lightpanda")
        self.assertEqual(result["sources"]["brave"]["newspaper"]["keywords"], ["economía"])

    def test_failed_brave_leaves_lightpanda_partial(self):
        url = "https://example.org/c"
        self.store.upsert_urls([url], mode="both")
        self.store.claim_lightpanda()
        self.store.save_extraction(url, "lightpanda", sample_data("Existe"))
        claim = self.store.claim_brave()
        self.store.record_failure(url, "brave", "Sin permisos", claim["leaseToken"])
        result = self.store.get_article(url)
        self.assertEqual(result["status"], "partial")
        self.assertIn("lightpanda", result["sources"])

    def test_stale_brave_claim_cannot_overwrite(self):
        url = "https://example.org/d"
        self.store.upsert_urls([url], mode="brave")
        claim = self.store.claim_brave()
        with self.assertRaises(ValueError):
            self.store.save_extraction(url, "brave", sample_data("No"), "invalid-token")
        self.store.save_extraction(url, "brave", sample_data("Sí"), claim["leaseToken"])
        self.assertFalse(self.store.validate_brave_claim(url, claim["leaseToken"]))

    def test_worker_advances_in_fifo_and_on_error(self):
        urls = ["https://example.org/1", "https://example.org/2"]
        self.store.upsert_urls(urls)

        def extract(url):
            if url.endswith("/1"):
                raise RuntimeError("HTTP 403")
            return sample_data("Segunda")

        worker = JobWorker(self.store, extractor=extract)
        self.assertTrue(worker.run_once())
        self.assertTrue(worker.run_once())
        self.assertFalse(worker.run_once())
        self.assertEqual(self.store.get_article(urls[0])["status"], "waiting_brave")
        self.assertEqual(self.store.get_article(urls[1])["status"], "completed")

    def test_recovery_returns_incomplete_jobs_to_queue(self):
        url = "https://example.org/unfinished"
        self.store.upsert_urls([url])
        self.store.claim_lightpanda()
        self.store.recover_interrupted()
        self.assertEqual(self.store.get_article(url)["status"], "pending_lightpanda")

    def test_list_filter_and_pagination(self):
        self.store.upsert_urls(["https://example.org/1", "https://example.org/2"], mode="brave")
        self.assertEqual(self.store.list_articles(limit=1)["total"], 2)
        self.assertEqual(len(self.store.list_articles(limit=1)["items"]), 1)
        self.assertEqual(self.store.list_articles(status="failed")["total"], 0)


if __name__ == "__main__":
    unittest.main()

class QueueSnapshotTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.store = SQLiteStore(Path(self.temp.name) / "queue.sqlite3")

    def tearDown(self):
        self.temp.cleanup()

    def test_empty_snapshot(self):
        snapshot = self.store.queue_snapshot()
        self.assertEqual(snapshot["total"], 0)
        self.assertEqual(snapshot["progress"], 0)
        self.assertEqual(snapshot["items"], [])

    def test_snapshot_follows_fallback_and_brave(self):
        first = "https://example.org/uno"
        second = "https://example.org/dos"
        self.store.upsert_urls([first, second], mode="fallback")
        self.assertEqual(self.store.queue_snapshot()["waiting"], 2)
        self.store.claim_lightpanda()
        self.assertEqual(self.store.queue_snapshot()["active"], 1)
        self.store.record_failure(first, "lightpanda", "HTTP 403")
        self.assertEqual(self.store.queue_snapshot()["counts"]["waiting_brave"], 1)
        self.store.claim_lightpanda()
        self.store.save_extraction(second, "lightpanda", sample_data("Dos"))
        self.assertEqual(self.store.queue_snapshot()["progress"], 50)
        claim = self.store.claim_brave()
        self.store.save_extraction(first, "brave", sample_data("Uno"), claim["leaseToken"])
        snapshot = self.store.queue_snapshot()
        self.assertEqual(snapshot["completed"], 2)
        self.assertEqual(snapshot["progress"], 100)
        self.assertTrue(next(item for item in snapshot["items"] if item["url"] == first)["has_brave"])

    def test_snapshot_marks_failures_final(self):
        url = "https://example.org/fallo"
        self.store.upsert_urls([url], mode="lightpanda")
        self.store.claim_lightpanda()
        self.store.record_failure(url, "lightpanda", "403")
        snapshot = self.store.queue_snapshot()
        self.assertEqual(snapshot["completed"], 1)
        self.assertEqual(snapshot["counts"]["failed"], 1)
        self.assertEqual(snapshot["progress"], 100)
