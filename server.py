#!/usr/bin/env python3
"""오늘부터 미식축구 — 링크 허브 + 질문 게시판 서버.

- 페이지: / (index.html), /admin (관리자용 답글 화면), /assets/*, /robots.txt
- API:  GET  /api/questions            질문 목록 (최신순)
        POST /api/questions            질문 작성 (로그인 없음)
        POST /api/questions/<id>/reply 관리자 답글 (X-Admin-Token)
        POST /api/questions/<id>/status 숨김/복구 (X-Admin-Token)
        GET  /api/admin/questions      숨김 포함 전체 목록 (X-Admin-Token)
        GET  /healthz                  상태 확인

저장소: 환경변수 DATABASE_URL(Postgres)이 있으면 Postgres,
없으면 로컬 SQLite(DATA_DIR). Render 무료 웹서비스는 파일시스템이
휘발성이라 운영에서는 Postgres를 쓴다.
"""

import hashlib
import hmac
import os
import re
import secrets
import sqlite3
import threading
from datetime import datetime, timedelta, timezone

from flask import Flask, jsonify, request, send_file, send_from_directory

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
ASSETS_DIR = os.path.join(BASE_DIR, "assets")
DATA_DIR = (os.environ.get("DATA_DIR") or os.path.join(BASE_DIR, "data")).strip()
SQLITE_PATH = os.path.join(DATA_DIR, "questions.db")
DATABASE_URL = (os.environ.get("DATABASE_URL") or "").strip()
ADMIN_TOKEN = (os.environ.get("ADMIN_TOKEN") or "").strip()
# 관리자 토큰의 SHA-256. 공개 저장소에는 해시만 두고, 실제 토큰은 비밀번호
# 관리자(금고)에 보관한다. 실제 토큰을 커밋하지 않기 위한 방식이다.
ADMIN_TOKEN_SHA256 = (os.environ.get("ADMIN_TOKEN_SHA256") or "6d3f7e7be25490e69625124ef77d3b386529bd4421b238ec02e68e99f81b1b4d").strip().lower()
IP_SALT = (os.environ.get("IP_SALT") or "").strip()

MIN_BODY, MAX_BODY, MAX_NAME, MAX_REPLY = 2, 500, 20, 1000
PAGE_DEFAULT, PAGE_MAX = 20, 50
RATE_SHORT_SEC, RATE_SHORT_MAX = 600, 3      # 10분에 3개
RATE_LONG_SEC, RATE_LONG_MAX = 86400, 15     # 하루 15개

URL_RE = re.compile(r"(https?://|www\.)", re.I)
CTRL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")

# 흔한 게시판 도배 키워드 (질문 내용과 무관한 것만)
BLOCK_WORDS = (
    "카지노", "바카라", "파워볼", "토토사이트", "먹튀", "조건만남", "출장마사지",
    "야동", "성인용품", "대출광고", "텔레그램문의", "구인광고", "부업알바",
)

app = Flask(__name__, static_folder=None)
app.config["JSON_AS_ASCII"] = False


# ─────────────────────────── 저장소 ───────────────────────────
class Store:
    def __init__(self):
        self.is_pg = bool(DATABASE_URL)
        if self.is_pg:
            import psycopg2  # Render에서 requirements.txt로 설치
            self._psycopg2 = psycopg2
            self.dsn = DATABASE_URL
            if self.dsn.startswith("postgres://"):
                self.dsn = "postgresql://" + self.dsn[len("postgres://"):]
        else:
            os.makedirs(DATA_DIR, exist_ok=True)
            self._lock = threading.Lock()
        self.init()

    # SQL 표기는 SQLite 기준('?')으로 쓰고 Postgres일 때 바꾼다.
    def _q(self, sql):
        return sql.replace("?", "%s") if self.is_pg else sql

    def _conn(self):
        if self.is_pg:
            conn = self._psycopg2.connect(self.dsn, connect_timeout=10)
            return conn
        conn = sqlite3.connect(SQLITE_PATH, timeout=10)
        conn.row_factory = sqlite3.Row
        return conn

    def init(self):
        schema = [
            """CREATE TABLE IF NOT EXISTS questions(
                   id {idtype} PRIMARY KEY,
                   created_at TEXT NOT NULL,
                   name TEXT NOT NULL DEFAULT '',
                   body TEXT NOT NULL,
                   reply TEXT,
                   replied_at TEXT,
                   status TEXT NOT NULL DEFAULT 'ok',
                   ip_hash TEXT NOT NULL DEFAULT ''
               )""".format(idtype="BIGSERIAL" if self.is_pg else "INTEGER"),
            "CREATE INDEX IF NOT EXISTS idx_questions_created ON questions(created_at)",
            "CREATE INDEX IF NOT EXISTS idx_questions_ip ON questions(ip_hash, created_at)",
            "CREATE TABLE IF NOT EXISTS settings(k TEXT PRIMARY KEY, v TEXT NOT NULL)",
        ]
        if self.is_pg:
            conn = self._conn()
            try:
                with conn, conn.cursor() as cur:
                    for stmt in schema:
                        cur.execute(stmt)
            finally:
                conn.close()
        else:
            with self._lock, self._conn() as conn:
                for stmt in schema:
                    conn.execute(stmt)
        self.ip_salt = IP_SALT or self._ensure_salt()

    def _ensure_salt(self):
        """IP 해시 솔트: 환경변수가 없으면 DB에 한 번 만들어 계속 쓴다."""
        sql_sel = "SELECT v FROM settings WHERE k = ?"
        conn = self._conn()
        try:
            if self.is_pg:
                with conn.cursor() as cur:
                    cur.execute(self._q(sql_sel), ("ip_salt",))
                    row = cur.fetchone()
                if row:
                    return row[0]
                value = secrets.token_hex(16)
                with conn, conn.cursor() as cur:
                    cur.execute(self._q("INSERT INTO settings(k, v) VALUES (?, ?)"), ("ip_salt", value))
                return value
            with self._lock:
                row = conn.execute(sql_sel, ("ip_salt",)).fetchone()
                if row:
                    return row[0]
                value = secrets.token_hex(16)
                with conn:
                    conn.execute("INSERT INTO settings(k, v) VALUES (?, ?)", ("ip_salt", value))
                return value
        finally:
            conn.close()

    @staticmethod
    def _row(row, cols):
        if row is None:
            return None
        return {c: row[i] for i, c in enumerate(cols)}

    COLS = ("id", "created_at", "name", "body", "reply", "replied_at", "status")

    def list(self, limit, offset, include_hidden=False):
        where = "" if include_hidden else "WHERE status = 'ok'"
        sql = "SELECT id, created_at, name, body, reply, replied_at, status FROM questions {} ORDER BY created_at DESC, id DESC LIMIT ? OFFSET ?".format(where)
        conn = self._conn()
        try:
            if self.is_pg:
                with conn.cursor() as cur:
                    cur.execute(self._q(sql), (limit, offset))
                    return [self._row(r, self.COLS) for r in cur.fetchall()]
            rows = conn.execute(sql, (limit, offset)).fetchall()
            return [self._row(r, self.COLS) for r in rows]
        finally:
            conn.close()

    def count(self, include_hidden=False):
        sql = "SELECT COUNT(*) FROM questions" + ("" if include_hidden else " WHERE status = 'ok'")
        conn = self._conn()
        try:
            if self.is_pg:
                with conn.cursor() as cur:
                    cur.execute(sql)
                    return int(cur.fetchone()[0])
            return int(conn.execute(sql).fetchone()[0])
        finally:
            conn.close()

    def create(self, name, body, ip_hash):
        now = datetime.now(timezone.utc).isoformat(timespec="seconds")
        sql = "INSERT INTO questions(created_at, name, body, ip_hash) VALUES (?, ?, ?, ?) RETURNING id"
        conn = self._conn()
        try:
            if self.is_pg:
                with conn, conn.cursor() as cur:
                    cur.execute(self._q(sql), (now, name, body, ip_hash))
                    qid = cur.fetchone()[0]
            else:
                with self._lock, conn:
                    cur = conn.execute(sql.replace(" RETURNING id", ""), (now, name, body, ip_hash))
                    qid = cur.lastrowid
            return {"id": qid, "created_at": now, "name": name, "body": body,
                    "reply": None, "replied_at": None, "status": "ok"}
        finally:
            conn.close()

    def get(self, qid):
        sql = "SELECT id, created_at, name, body, reply, replied_at, status FROM questions WHERE id = ?"
        conn = self._conn()
        try:
            if self.is_pg:
                with conn.cursor() as cur:
                    cur.execute(self._q(sql), (qid,))
                    return self._row(cur.fetchone(), self.COLS)
            return self._row(conn.execute(sql, (qid,)).fetchone(), self.COLS)
        finally:
            conn.close()

    def set_reply(self, qid, reply):
        now = datetime.now(timezone.utc).isoformat(timespec="seconds")
        sql = "UPDATE questions SET reply = ?, replied_at = ? WHERE id = ?"
        conn = self._conn()
        try:
            with conn:
                if self.is_pg:
                    with conn.cursor() as cur:
                        cur.execute(self._q(sql), (reply or None, now if reply else None, qid))
                else:
                    with self._lock:
                        conn.execute(sql, (reply or None, now if reply else None, qid))
        finally:
            conn.close()

    def set_status(self, qid, status):
        sql = "UPDATE questions SET status = ? WHERE id = ?"
        conn = self._conn()
        try:
            with conn:
                if self.is_pg:
                    with conn.cursor() as cur:
                        cur.execute(self._q(sql), (status, qid))
                else:
                    with self._lock:
                        conn.execute(sql, (status, qid))
        finally:
            conn.close()

    def delete(self, qid):
        sql = "DELETE FROM questions WHERE id = ?"
        conn = self._conn()
        try:
            with conn:
                if self.is_pg:
                    with conn.cursor() as cur:
                        cur.execute(self._q(sql), (qid,))
                else:
                    with self._lock:
                        conn.execute(sql, (qid,))
        finally:
            conn.close()

    def posts_since(self, ip_hash, seconds):
        cutoff = (datetime.now(timezone.utc) - timedelta(seconds=seconds)).isoformat(timespec="seconds")
        sql = "SELECT COUNT(*) FROM questions WHERE ip_hash = ? AND created_at >= ?"
        conn = self._conn()
        try:
            if self.is_pg:
                with conn.cursor() as cur:
                    cur.execute(self._q(sql), (ip_hash, cutoff))
                    return int(cur.fetchone()[0])
            return int(conn.execute(sql, (ip_hash, cutoff)).fetchone()[0])
        finally:
            conn.close()


store = Store()


# ─────────────────────────── 도우미 ───────────────────────────
def client_ip():
    fwd = request.headers.get("X-Forwarded-For", "")
    ip = fwd.split(",")[0].strip() if fwd else (request.remote_addr or "")
    return ip


def ip_hash_of(ip):
    return hmac.new(store.ip_salt.encode(), ip.encode(), "sha256").hexdigest()[:32]


def clean(text, limit):
    text = (text or "").replace("\r\n", "\n").replace("\r", "\n")
    text = CTRL_RE.sub("", text).strip()
    return text[:limit]


def fail(message, code, status=400):
    return jsonify({"ok": False, "code": code, "error": message}), status


def admin_enabled():
    return bool(ADMIN_TOKEN or ADMIN_TOKEN_SHA256)


def admin_ok():
    if not admin_enabled():
        return False
    token = (request.headers.get("X-Admin-Token", "") or request.args.get("token", "")).strip()
    if ADMIN_TOKEN:
        return hmac.compare_digest(token, ADMIN_TOKEN)
    return hmac.compare_digest(hashlib.sha256(token.encode()).hexdigest(), ADMIN_TOKEN_SHA256)


# ─────────────────────────── API ───────────────────────────
@app.get("/api/questions")
def api_list():
    try:
        limit = min(max(int(request.args.get("limit", PAGE_DEFAULT)), 1), PAGE_MAX)
        offset = max(int(request.args.get("offset", 0)), 0)
    except ValueError:
        limit, offset = PAGE_DEFAULT, 0
    items = store.list(limit, offset)
    total = store.count()
    return jsonify({"ok": True, "total": total, "limit": limit, "offset": offset, "items": items})


@app.post("/api/questions")
def api_create():
    data = request.get_json(silent=True) or {}
    # 봇 차단: 숨은 입력칸(honeypot)과 작성 시간
    if clean(data.get("website", ""), 50):
        return fail("질문을 남길 수 없어요.", "hp", 400)
    try:
        elapsed = float(data.get("elapsed", 99))
    except (TypeError, ValueError):
        elapsed = 99
    if elapsed < 1.2:
        return fail("조금 천천히 다시 눌러주세요.", "fast", 429)

    body = clean(data.get("body", ""), MAX_BODY + 1)
    name = clean(data.get("name", ""), MAX_NAME) or "익명"

    if len(body) < MIN_BODY:
        return fail("질문을 2자 이상 적어주세요.", "short", 400)
    if len(body) > MAX_BODY:
        return fail("질문은 500자까지 남길 수 있어요.", "long", 400)
    if len(URL_RE.findall(body)) >= 2:
        return fail("링크는 한 개까지만 넣을 수 있어요.", "links", 400)
    low = body.lower()
    if any(w in low for w in BLOCK_WORDS):
        return fail("광고성 글로 보여 남길 수 없어요.", "blocked", 400)

    iph = ip_hash_of(client_ip())
    if store.posts_since(iph, RATE_SHORT_SEC) >= RATE_SHORT_MAX:
        return fail("잠깐 쉬었다가 다시 남겨주세요. (10분에 3개까지)", "rate", 429)
    if store.posts_since(iph, RATE_LONG_SEC) >= RATE_LONG_MAX:
        return fail("오늘 남길 수 있는 질문 수를 넘었어요. 내일 다시 남겨주세요.", "daily", 429)

    item = store.create(name, body, iph)
    return jsonify({"ok": True, "item": item}), 201


@app.post("/api/questions/<int:qid>/reply")
def api_reply(qid):
    if not admin_enabled():
        return fail("관리자 기능이 꺼져 있어요.", "admin_off", 503)
    if not admin_ok():
        return fail("관리자 토큰이 맞지 않아요.", "forbidden", 403)
    data = request.get_json(silent=True) or {}
    reply = clean(data.get("reply", ""), MAX_REPLY)
    item = store.get(qid)
    if not item:
        return fail("그 질문을 찾을 수 없어요.", "not_found", 404)
    store.set_reply(qid, reply)
    return jsonify({"ok": True, "item": store.get(qid)})


@app.post("/api/questions/<int:qid>/status")
def api_status(qid):
    if not admin_enabled():
        return fail("관리자 기능이 꺼져 있어요.", "admin_off", 503)
    if not admin_ok():
        return fail("관리자 토큰이 맞지 않아요.", "forbidden", 403)
    data = request.get_json(silent=True) or {}
    status = data.get("status")
    if status not in ("ok", "hidden"):
        return fail("상태 값이 올바르지 않아요.", "bad_status", 400)
    if not store.get(qid):
        return fail("그 질문을 찾을 수 없어요.", "not_found", 404)
    store.set_status(qid, status)
    return jsonify({"ok": True})


@app.delete("/api/questions/<int:qid>")
def api_delete(qid):
    if not admin_enabled():
        return fail("관리자 기능이 꺼져 있어요.", "admin_off", 503)
    if not admin_ok():
        return fail("관리자 토큰이 맞지 않아요.", "forbidden", 403)
    if not store.get(qid):
        return fail("그 질문을 찾을 수 없어요.", "not_found", 404)
    store.delete(qid)
    return jsonify({"ok": True})


@app.get("/api/admin/questions")
def api_admin_list():
    if not admin_enabled():
        return fail("관리자 기능이 꺼져 있어요.", "admin_off", 503)
    if not admin_ok():
        return fail("관리자 토큰이 맞지 않아요.", "forbidden", 403)
    return jsonify({"ok": True, "items": store.list(100, 0, include_hidden=True)})


@app.get("/api/admin/export")
def api_admin_export():
    """전체 질문 JSON 내보내기 (저장소 이전·백업용)."""
    if not admin_enabled():
        return fail("관리자 기능이 꺼져 있어요.", "admin_off", 503)
    if not admin_ok():
        return fail("관리자 토큰이 맞지 않아요.", "forbidden", 403)
    items, offset = [], 0
    while True:
        chunk = store.list(200, offset, include_hidden=True)
        if not chunk:
            break
        items.extend(chunk)
        offset += len(chunk)
    return jsonify({"ok": True, "exported_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                    "count": len(items), "items": items})


@app.get("/healthz")
def healthz():
    try:
        total = store.count(include_hidden=True)
        return jsonify({"ok": True, "db": "postgres" if store.is_pg else "sqlite", "questions": total})
    except Exception as exc:  # noqa: BLE001
        return jsonify({"ok": False, "error": str(exc)[:200]}), 500


# ─────────────────────────── 페이지 ───────────────────────────
@app.get("/")
def page_index():
    resp = send_file(os.path.join(BASE_DIR, "index.html"), mimetype="text/html")
    resp.headers["Cache-Control"] = "no-cache"
    return resp


@app.get("/admin")
def page_admin():
    resp = send_file(os.path.join(BASE_DIR, "admin.html"), mimetype="text/html")
    resp.headers["X-Robots-Tag"] = "noindex, nofollow"
    resp.headers["Cache-Control"] = "no-cache"
    return resp


@app.get("/robots.txt")
def page_robots():
    return send_from_directory(BASE_DIR, "robots.txt", mimetype="text/plain")


@app.get("/assets/<path:filename>")
def page_asset(filename):
    resp = send_from_directory(ASSETS_DIR, filename)
    resp.headers["Cache-Control"] = "public, max-age=604800"
    return resp


@app.after_request
def add_headers(resp):
    resp.headers.setdefault("X-Content-Type-Options", "nosniff")
    resp.headers.setdefault("Referrer-Policy", "same-origin")
    resp.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
    return resp


@app.errorhandler(404)
def not_found(_err):
    if request.path.startswith("/api/"):
        return jsonify({"ok": False, "code": "not_found", "error": "없는 주소예요."}), 404
    return jsonify({"ok": False, "error": "not found"}), 404


if __name__ == "__main__":
    port = int(os.environ.get("PORT", "8000"))
    app.run(host="0.0.0.0", port=port, debug=False)
