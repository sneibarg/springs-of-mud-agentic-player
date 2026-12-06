from concurrent.futures import ThreadPoolExecutor, TimeoutError


class KeepaliveCompletion:
    """Wait for model HTTP work while game exchanges stay on the caller thread."""

    def __init__(self, client, keepalive, *, poll_s: float = 0.5):
        self.client = client
        self.keepalive = keepalive
        self.poll_s = poll_s

    def complete(self, request):
        self.keepalive.tick()
        executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="BootstrapModel")
        future = executor.submit(self.client.complete, request)
        try:
            while True:
                try:
                    return future.result(timeout=self.poll_s)
                except TimeoutError:
                    if future.done():
                        return future.result()
                    self.keepalive.tick()
        finally:
            # An in-flight HTTP request still has its client's transport timeout;
            # it never receives the channel or permission to mutate memory.
            executor.shutdown(wait=False, cancel_futures=True)
