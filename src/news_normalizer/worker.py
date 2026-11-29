import logging
import threading

from .pipeline import extract_news_detailed

logger = logging.getLogger(__name__)


class JobWorker:
    def __init__(self, store, extractor=extract_news_detailed):
        self.store = store
        self.extractor = extractor
        self.stop_event = threading.Event()
        self.wakeup_event = threading.Event()
        self.thread = None

    def start(self):
        if self.thread and self.thread.is_alive():
            return
        self.store.recover_interrupted()
        self.thread = threading.Thread(target=self.run, name="news-lightpanda-worker", daemon=True)
        self.thread.start()

    def wake(self):
        self.wakeup_event.set()

    def stop(self):
        self.stop_event.set()
        self.wakeup_event.set()
        if self.thread:
            self.thread.join(timeout=5)

    def run_once(self):
        job = self.store.claim_lightpanda()
        if not job:
            return False
        try:
            self.store.save_extraction(job["url"], "lightpanda", self.extractor(job["url"]))
        except Exception as error:
            logger.warning("Falló Lightpanda para %s: %s", job["url"], error)
            self.store.record_failure(job["url"], "lightpanda", error)
        return True

    def run(self):
        while not self.stop_event.is_set():
            if not self.run_once():
                self.wakeup_event.wait()
                self.wakeup_event.clear()
