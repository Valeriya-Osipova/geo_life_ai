import os
import time
from contextlib import contextmanager
from pathlib import Path

import psycopg


def connect():
    return psycopg.connect(dbname="lifemap", user="lifemap_admin",
                           password=os.environ["POSTGRES_PASSWORD"], connect_timeout=5)


@contextmanager
def measured(step):
    start = time.monotonic()
    yield
    peak = int(Path("/sys/fs/cgroup/memory.peak").read_text())
    print(step, round(time.monotonic()-start, 2), "seconds", round(peak/2**20, 1),
          "MiB cgroup peak including cache", flush=True)
