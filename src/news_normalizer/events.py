import asyncio


class ChangeBus:
    def __init__(self):
        self.loop = asyncio.get_running_loop()
        self.subscribers = set()

    def subscribe(self):
        queue = asyncio.Queue(maxsize=1)
        self.subscribers.add(queue)
        return queue

    def unsubscribe(self, queue):
        self.subscribers.discard(queue)

    def publish(self):
        self.loop.call_soon_threadsafe(self._deliver)

    def _deliver(self):
        for queue in tuple(self.subscribers):
            if queue.empty():
                queue.put_nowait(True)
