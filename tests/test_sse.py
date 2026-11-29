import asyncio
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from news_normalizer.api import app, stream_queue_changes
from news_normalizer.storage import SQLiteStore


class ConnectedRequest:
    async def is_disconnected(self):
        return False


class QueueEventTests(unittest.TestCase):
    def test_first_event_has_current_snapshot(self):
        with tempfile.TemporaryDirectory() as directory:
            store = SQLiteStore(Path(directory) / "news.sqlite3")
            store.upsert_urls(["https://example.org/a"], mode="brave")

            async def read_initial_event():
                stream = stream_queue_changes(ConnectedRequest())
                try:
                    return await stream.__anext__()
                finally:
                    await stream.aclose()

            with patch.object(app.state, "store", store, create=True):
                event = asyncio.run(read_initial_event())
            self.assertTrue(event.startswith("event: queue\ndata: "))
            payload = json.loads(event.split("data: ", 1)[1].strip())
            self.assertEqual(payload["counts"]["waiting_brave"], 1)
            self.assertEqual(payload["items"][0]["url"], "https://example.org/a")


if __name__ == "__main__":
    unittest.main()
