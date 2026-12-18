#!/usr/bin/env python3
"""Postgres 경로 테스트: 임시 Postgres를 띄워 같은 API 테스트를 그대로 돌린다.

실행: python3 tests/test_postgres.py
필요: pip install pgserver psycopg2-binary
"""

import os
import subprocess
import sys
import tempfile

import pgserver

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = tempfile.mkdtemp(prefix="nfthub-pg-")

server = pgserver.get_server(DATA)
try:
    uri = server.get_uri()
    print("Postgres 임시 서버:", uri.split("@")[-1])
    env = dict(os.environ, NFTHUB_TEST_DSN=uri)
    proc = subprocess.run([sys.executable, os.path.join(HERE, "test_api.py")], env=env)
    sys.exit(proc.returncode)
finally:
    try:
        server.cleanup()
    except Exception as exc:  # noqa: BLE001
        print("cleanup:", exc)
