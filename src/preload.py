"""Keeps the next images ready. One worker thread, no GTK here."""
import threading


class Preloader:
    """key(source) returns (soft, hard). A changed hard part always drops a preload.
    A changed soft part (source, tags) drops it only when strict() is true."""

    def __init__(self, key, produce, count, strict):
        self.key, self.produce, self.count, self.strict = key, produce, count, strict
        self.items = []  # (key, image), oldest first
        self.source = None
        self._preparing, self._paused = None, False
        self._cond = threading.Condition()
        threading.Thread(target=self._run, daemon=True).start()

    def _purge(self, source):
        if source is None:
            return
        soft, hard = self.key(source)
        strict = self.strict()
        self.items = [(k, item) for k, item in self.items
                      if k[1] == hard and (not strict or k[0] == soft)][:self.count()]

    def take(self, source):
        """The next ready image, waiting if the wanted one is being prepared. Else None.

        Preloading pauses until refill(), so the caller never fetches alongside it."""
        with self._cond:
            self._paused = True
            while True:
                self._purge(source)
                if self.items:
                    return self.items.pop(0)[1]
                if self._preparing != self.key(source):
                    return None
                self._cond.wait()

    def refill(self, source=None):
        """Call after an image was shown or a setting changed."""
        with self._cond:
            self.source = source or self.source
            self._paused = False
            self._purge(self.source)
            self._cond.notify_all()

    def _wants_more(self):
        if self._paused or self.source is None:
            return False
        self._purge(self.source)
        return len(self.items) < self.count()

    def _run(self):
        while True:
            with self._cond:
                while not self._wants_more():
                    self._cond.wait()
                source, key = self.source, self.key(self.source)
                self._preparing = key
                queued = [item for _, item in self.items]
            try:
                item = self.produce(source, queued)
            except Exception as error:
                print(f"Preload failed: {type(error).__name__}")
                item = None
            with self._cond:
                self._preparing = None
                if item is None:
                    self.source = None  # wait for the next reload instead of retrying
                else:
                    self.items.append((key, item))
                self._cond.notify_all()
