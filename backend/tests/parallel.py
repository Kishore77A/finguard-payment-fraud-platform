import threading
from concurrent.futures import ThreadPoolExecutor

from fastapi.testclient import TestClient

from app.main import app


def run_parallel(worker, count):
    """Run worker(client, index) in `count` threads released at the same instant."""
    barrier = threading.Barrier(count)

    def task(index):
        local_client = TestClient(app)
        barrier.wait(timeout=30)
        return worker(local_client, index)

    with ThreadPoolExecutor(max_workers=count) as pool:
        futures = [pool.submit(task, i) for i in range(count)]
        return [future.result(timeout=120) for future in futures]
