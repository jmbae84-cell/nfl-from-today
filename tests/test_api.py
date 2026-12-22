#!/usr/bin/env python3
"""질문 게시판 API 로컬 테스트 (Flask test client + 임시 SQLite).

실행: python3 tests/test_api.py
"""

import json
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

TMP = tempfile.mkdtemp(prefix="nfthub-")
os.environ["DATA_DIR"] = TMP
os.environ["ADMIN_TOKEN"] = "test-admin-token"
DSN = os.environ.get("NFTHUB_TEST_DSN", "").strip()
if DSN:
    os.environ["DATABASE_URL"] = DSN
else:
    os.environ.pop("DATABASE_URL", None)
EXPECT_DB = "postgres" if DSN else "sqlite"

import server  # noqa: E402

client = server.app.test_client()
ok_count = 0


def check(label, cond, extra=""):
    global ok_count
    if not cond:
        print("FAIL  %s %s" % (label, extra))
        raise SystemExit(1)
    ok_count += 1
    print("ok    %s" % label)


def post(payload, headers=None):
    return client.post("/api/questions", data=json.dumps(payload),
                       content_type="application/json", headers=headers or {})


# 1. 빈 목록
r = client.get("/api/questions")
check("GET 빈 목록", r.status_code == 200 and r.get_json()["total"] == 0, r.data[:120])

# 2. 정상 작성
r = post({"name": "축구초보", "body": "블리츠가 뭐예요?", "website": "", "elapsed": 5})
check("POST 정상 작성 201", r.status_code == 201, r.data[:160])
item = r.get_json()["item"]
check("작성 응답 필드", item["id"] > 0 and item["name"] == "축구초보" and item["reply"] is None, item)

# 3. 목록 반영
r = client.get("/api/questions")
d = r.get_json()
check("GET 목록 1건", d["total"] == 1 and d["items"][0]["body"] == "블리츠가 뭐예요?", d)

# 4. 닉네임 없으면 익명
r = post({"body": "쿼터백은 왜 뛰어요?", "elapsed": 5})
check("닉네임 없음 → 익명", r.status_code == 201 and r.get_json()["item"]["name"] == "익명", r.data[:160])

# 5. 빈 글 / 짧은 글
r = post({"body": "   ", "elapsed": 5})
check("빈 글 거부", r.status_code == 400 and r.get_json()["code"] == "short", r.data[:160])
r = post({"body": "a", "elapsed": 5})
check("1자 거부", r.status_code == 400, r.data[:160])

# 6. 500자 경계
r = post({"body": "가" * 500, "elapsed": 5})
check("500자 허용", r.status_code == 201, r.data[:120])
r = post({"body": "가" * 501, "elapsed": 5})
check("501자 거부", r.status_code == 400 and r.get_json()["code"] == "long", r.data[:160])

# 7. 허니팟 / 너무 빠른 제출
r = post({"body": "정상 질문입니다", "website": "http://spam.example", "elapsed": 5})
check("허니팟 거부", r.status_code == 400 and r.get_json()["code"] == "hp", r.data[:160])
r = post({"body": "정상 질문입니다", "elapsed": 0.2})
check("빠른 제출 거부", r.status_code == 429 and r.get_json()["code"] == "fast", r.data[:160])

# 8. 링크 도배 / 금지어
r = post({"body": "http://a.com 그리고 http://b.com 확인", "elapsed": 5})
check("링크 2개 거부", r.status_code == 400 and r.get_json()["code"] == "links", r.data[:160])
r = post({"body": "카지노 추천 좀", "elapsed": 5})
check("금지어 거부", r.status_code == 400 and r.get_json()["code"] == "blocked", r.data[:160])

# 9. 10분 3건 도배 제한 (위에서 3건 성공: 정상/익명/500자)
r = post({"body": "네 번째 질문이에요", "elapsed": 5})
check("10분 3건 초과 429", r.status_code == 429 and r.get_json()["code"] == "rate", r.data[:160])

# 10. 관리자 답글
qid = item["id"]
r = client.post("/api/questions/%d/reply" % qid, data=json.dumps({"reply": "블리츠는 수비진 전원 돌진이에요"}),
                content_type="application/json")
check("토큰 없이 답글 403", r.status_code == 403, r.data[:160])
r = client.post("/api/questions/%d/reply" % qid, data=json.dumps({"reply": "블리츠는 수비진 전원 돌진이에요"}),
                content_type="application/json", headers={"X-Admin-Token": "wrong"})
check("틀린 토큰 403", r.status_code == 403, r.data[:160])
r = client.post("/api/questions/%d/reply" % qid, data=json.dumps({"reply": "블리츠는 수비진 전원 돌진이에요"}),
                content_type="application/json", headers={"X-Admin-Token": "test-admin-token"})
check("관리자 답글 저장", r.status_code == 200 and r.get_json()["item"]["reply"].startswith("블리츠"), r.data[:160])
r = client.get("/api/questions")
_check_item = [i for i in r.get_json()["items"] if i["id"] == qid][0]
check("목록에 답글 노출", _check_item["reply"].startswith("블리츠"), _check_item)

# 11. 숨김 / 복구
r = client.post("/api/questions/%d/status" % qid, data=json.dumps({"status": "hidden"}),
                content_type="application/json", headers={"X-Admin-Token": "test-admin-token"})
check("숨김 처리", r.status_code == 200, r.data[:120])
r = client.get("/api/questions")
check("숨긴 글 목록 제외", all(i["id"] != qid for i in r.get_json()["items"]), r.data[:200])
r = client.get("/api/admin/questions", headers={"X-Admin-Token": "test-admin-token"})
check("관리자 목록엔 포함", any(i["id"] == qid and i["status"] == "hidden" for i in r.get_json()["items"]), r.data[:200])
client.post("/api/questions/%d/status" % qid, data=json.dumps({"status": "ok"}),
            content_type="application/json", headers={"X-Admin-Token": "test-admin-token"})
check("복구 후 다시 노출", any(i["id"] == qid for i in client.get("/api/questions").get_json()["items"]))

# 12. XSS 문자는 그대로 저장되지만(렌더링은 textContent), 제어문자는 제거
def age_rows():
    """도배 제한 검사를 위해 기존 글 시간을 과거로 옮긴다."""
    conn = server.store._conn()
    try:
        if server.store.is_pg:
            with conn, conn.cursor() as cur:
                cur.execute("UPDATE questions SET created_at = '2000-01-01T00:00:00+00:00'")
        else:
            with conn:
                conn.execute("UPDATE questions SET created_at = '2000-01-01T00:00:00+00:00'")
    finally:
        conn.close()


age_rows()
r = post({"body": "<script>alert(1)</script>\x00 질문", "elapsed": 5})
check("제어문자 제거", "\x00" not in r.get_json()["item"]["body"], r.data[:160])

# 13. 없는 id
r = client.post("/api/questions/99999/reply", data=json.dumps({"reply": "x"}),
                content_type="application/json", headers={"X-Admin-Token": "test-admin-token"})
check("없는 질문 404", r.status_code == 404, r.data[:120])

# 13-1. 관리자 내보내기
r = client.get("/api/admin/questions")
check("관리자 목록 토큰 없이 403", r.status_code == 403, r.status_code)
r = client.get("/api/admin/export", headers={"X-Admin-Token": "test-admin-token"})
check("내보내기 JSON", r.status_code == 200 and r.get_json()["count"] == len(r.get_json()["items"]) and r.get_json()["count"] >= 1, r.data[:160])

# 13-2. 관리자 삭제
r = client.delete("/api/questions/%d" % qid)
check("토큰 없이 삭제 403", r.status_code == 403, r.status_code)
r = client.delete("/api/questions/%d" % qid, headers={"X-Admin-Token": "test-admin-token"})
_admin_items = client.get("/api/admin/questions", headers={"X-Admin-Token": "test-admin-token"}).get_json()["items"]
check("관리자 삭제", r.status_code == 200 and all(i["id"] != qid for i in _admin_items), r.data[:120])
r = client.delete("/api/questions/%d" % qid, headers={"X-Admin-Token": "test-admin-token"})
check("없는 글 삭제 404", r.status_code == 404, r.status_code)

# 14. 페이지/정적/헬스
r = client.get("/")
check("index.html 200", r.status_code == 200 and b"\xec\xa7\x88\xeb\xac\xb8 \xea\xb2\x8c\xec\x8b\x9c\xed\x8c\x90" in r.data, r.status_code)
r = client.get("/admin")
check("admin.html 200 + noindex", r.status_code == 200 and "noindex" in r.headers.get("X-Robots-Tag", ""), r.status_code)
r = client.get("/assets/thumb_ep4.jpg")
check("4화 썸네일 200", r.status_code == 200 and r.mimetype == "image/jpeg", r.status_code)
for _ep in ("5", "6", "7", "8", "9", "10"):
    r = client.get("/assets/thumb_ep%s.jpg" % _ep)
    check(_ep + "화 썸네일 200", r.status_code == 200 and r.mimetype == "image/jpeg", r.status_code)
r = client.get("/assets/thumb_marathon.jpg")
check("몰아보기 썸네일 200", r.status_code == 200 and r.mimetype == "image/jpeg", r.status_code)
r = client.get("/assets/thumb_short1.jpg")
check("쇼츠 썸네일 제거됨", r.status_code == 404, r.status_code)
r = client.get("/robots.txt")
check("robots.txt 200", r.status_code == 200, r.status_code)
r = client.get("/healthz")
check("healthz", r.status_code == 200 and r.get_json()["ok"] is True and r.get_json()["db"] == EXPECT_DB, r.data[:160])

# 15. index.html에 옛 흐름(복사 후 댓글)이 남아 있지 않은지
html = client.get("/").data.decode("utf-8")
check("클립보드 복사 흐름 제거", "복사하고" not in html and "jmbae84@gmail.com" not in html)
check("4화 카드 포함", "kK-wn4J7cnU" in html and "thumb_ep4.jpg" in html)
check("11화 카드 포함", "6fvpCnONIoU" in html and "thumb_ep11.jpg" in html and "본편 1~11화" in html)
check("10화 카드 포함", "BUG8Ap-Wo8Q" in html and "thumb_ep10.jpg" in html)
check("5~11화 카드 포함", all(v in html and ("thumb_ep%s.jpg" % e) in html for v, e in (("bJKEN4rNhSU", "5"), ("ZAgtaoI6UUU", "6"), ("ZHFLszhF0ls", "7"), ("8jzlPelsZZ8", "8"), ("uFQy6uqoO4M", "9"), ("BUG8Ap-Wo8Q", "10"), ("6fvpCnONIoU", "11"))))
check("쇼츠 카드 제거", "KbFmk-H62Xk" not in html and "패대기" not in html)
check("1~11화 순서", html.index("6fvpCnONIoU") < html.index("BUG8Ap-Wo8Q") < html.index("uFQy6uqoO4M") < html.index("8jzlPelsZZ8") < html.index("ZHFLszhF0ls") < html.index("ZAgtaoI6UUU") < html.index("bJKEN4rNhSU") < html.index("kK-wn4J7cnU") < html.index("m7k88-pFPwU") < html.index("vjZ7Nis7L6E") < html.index("GDDlZQdJf24"))
check("NEW 배지는 11화에만", html.count('class="card__badge card__badge--new"') == 1 and html.count('tag-new">NEW') == 1 and html.index('class="card__badge card__badge--new"') > html.index('6fvpCnONIoU') and html.index('class="card__badge card__badge--new"') < html.index('BUG8Ap-Wo8Q'))
check("상단 티커 11화·데비토·링크", "토미 데비토" in html and "255야드" in html and html.count("watch?v=6fvpCnONIoU") >= 2)
check("몰아보기 카드 포함·본편 앞배치", "adWorlni4Us" in html and "thumb_marathon.jpg" in html and "1~8화 몰아보기" in html and html.index("thumb_marathon.jpg") < html.index("thumb_ep11.jpg"))
check("공식 문의 이메일만 노출", "nflfromtoday@outlook.com" in html and "jmbae84@gmail.com" not in html and "010-8797" not in html)

# 15-1. 인스타그램(@nfl_from_today)·500명 기념 퀴즈 링크
import re  # noqa: E402


def anchors_to(page, href):
    return re.findall(r'<a\b[^>]*href="' + re.escape(href) + r'"[^>]*>', page)


_IG = "https://www.instagram.com/nfl_from_today/"
_ig_links = anchors_to(html, _IG)
check("인스타그램 링크 상단·푸터", len(_ig_links) >= 2 and all('target="_blank"' in a and 'rel="noopener noreferrer"' in a for a in _ig_links), _ig_links)
check("인스타그램 아이콘·아이디 문구", "@nfl_from_today" in html and "인스타그램" in html)
_QUIZ = "https://jmbae84-cell.github.io/nfl-hometown-quiz/"
_quiz_links = anchors_to(html, _QUIZ)
check("퀴즈 링크 카드", len(_quiz_links) == 1 and 'target="_blank"' in _quiz_links[0] and 'rel="noopener noreferrer"' in _quiz_links[0], _quiz_links)
check("퀴즈 카드 문구", "나의 NFL 마음의 고향 찾기" in html and "500명 기념" in html and "10문항" in html)

# 16. IP 솔트가 DB에 한 번만 만들어지고 유지되는지 (재기동해도 같은 값)
_salt1 = server.store.ip_salt
_salt2 = server.Store().ip_salt
check("IP 솔트 DB 저장·유지", _salt1 == _salt2 and len(_salt1) >= 16, (_salt1, _salt2))

# 17. 관리자 토큰 해시 모드 (공개 저장소에 해시만 두고 토큰은 금고에 보관)
import hashlib  # noqa: E402
age_rows()
_hq = post({"body": "해시 모드 확인용 질문", "elapsed": 5}).get_json()["item"]["id"]
_saved = (server.ADMIN_TOKEN, server.ADMIN_TOKEN_SHA256)
server.ADMIN_TOKEN = ""
server.ADMIN_TOKEN_SHA256 = hashlib.sha256(b"hash-mode-token").hexdigest()
r = client.post("/api/questions/%d/reply" % _hq, data=json.dumps({"reply": "해시 모드 답글"}),
                content_type="application/json", headers={"X-Admin-Token": "hash-mode-token"})
check("해시 모드 토큰 통과", r.status_code == 200 and r.get_json()["item"]["reply"] == "해시 모드 답글", r.data[:160])
r = client.post("/api/questions/%d/reply" % _hq, data=json.dumps({"reply": "x"}),
                content_type="application/json", headers={"X-Admin-Token": "wrong"})
check("해시 모드 틀린 토큰 403", r.status_code == 403, r.data[:120])
server.ADMIN_TOKEN, server.ADMIN_TOKEN_SHA256 = _saved
r = client.post("/api/questions/%d/reply" % _hq, data=json.dumps({"reply": ""}),
                content_type="application/json", headers={"X-Admin-Token": "test-admin-token"})
check("답글 비우면 삭제", r.status_code == 200 and r.get_json()["item"]["reply"] is None, r.data[:160])

# ───────── 18. 익명 퀴즈 카운터 (/api/quiz/event, /api/quiz/stats) ─────────
ORIGIN = "https://jmbae84-cell.github.io"


def quiz_post(payload, headers=None):
    h = {"Origin": ORIGIN}
    h.update(headers or {})
    if isinstance(payload, str):
        return client.post("/api/quiz/event", data=payload, content_type="application/json", headers=h)
    return client.post("/api/quiz/event", data=json.dumps(payload),
                       content_type="application/json", headers=h)


r = client.get("/api/quiz/stats")
d = r.get_json()
check("퀴즈 통계 초기값 0 (토큰 없이 공개 읽기)",
      r.status_code == 200 and d == {"ok": True, "views": 0, "starts": 0, "completes": 0, "top_teams": []}, d)

r = quiz_post({"event": "view"})
check("view 기록 200", r.status_code == 200 and r.get_json() == {"ok": True}, r.data[:160])
r = quiz_post({"event": "start"})
check("start 기록 200", r.status_code == 200 and r.get_json()["ok"] is True, r.data[:160])
r = quiz_post({"event": "complete", "team": "buf"})
check("complete+팀 코드 기록 200", r.status_code == 200 and r.get_json()["ok"] is True, r.data[:160])
r = quiz_post({"event": "complete", "team": "bills"})
check("complete+영문 별명(bills→buf) 기록 200", r.status_code == 200, r.data[:160])
r = quiz_post({"event": "complete"})
check("complete 팀 생략 허용", r.status_code == 200, r.data[:160])
r = quiz_post({"event": "view", "team": "buf"})
check("view에 팀이 와도 팀 집계엔 넣지 않음", r.status_code == 200, r.data[:160])

r = quiz_post({"event": "complete", "team": "not-a-team"})
check("모르는 팀 400 bad_team", r.status_code == 400 and r.get_json()["code"] == "bad_team", r.data[:160])
r = quiz_post({"event": "complete", "team": "a" * 40})
check("긴 팀 값 400 bad_team", r.status_code == 400 and r.get_json()["code"] == "bad_team", r.data[:160])
r = quiz_post({"event": "hack"})
check("허용되지 않은 이벤트 400 bad_event", r.status_code == 400 and r.get_json()["code"] == "bad_event", r.data[:160])
r = quiz_post({})
check("이벤트 없음 400 bad_event", r.status_code == 400 and r.get_json()["code"] == "bad_event", r.data[:160])
r = quiz_post(["view"])
check("객체 아닌 본문 400 bad_json", r.status_code == 400 and r.get_json()["code"] == "bad_json", r.data[:160])
r = quiz_post("{not json")
check("깨진 JSON 400 bad_json", r.status_code == 400 and r.get_json()["code"] == "bad_json", r.data[:160])

r = client.get("/api/quiz/stats")
d = r.get_json()
check("퀴즈 집계 views/starts/completes", r.status_code == 200 and d["views"] == 2 and d["starts"] == 1 and d["completes"] == 3, d)
check("퀴즈 집계 top_teams", d["top_teams"] == [{"team": "buf", "name": "버펄로 빌스", "count": 2}], d)

# 저장되는 건 event·team·n 세 컬럼뿐 (IP·쿠키·기기 정보 없음)
_conn = server.store._conn()
try:
    if server.store.is_pg:
        with _conn.cursor() as _cur:
            _cur.execute("SELECT * FROM quiz_counts LIMIT 1")
            _cols = tuple(col.name for col in _cur.description)
    else:
        _cur = _conn.execute("SELECT * FROM quiz_counts LIMIT 1")
        _cols = tuple(col[0] for col in _cur.description)
        _cur.fetchall()
        _cur.close()
finally:
    _conn.close()
check("quiz_counts 컬럼은 event·team·n 뿐", set(_cols) == {"event", "team", "n"}, _cols)

# CORS: 퀴즈 출처(GitHub Pages)만 허용, preflight OPTIONS 포함
r = client.options("/api/quiz/event", headers={"Origin": ORIGIN, "Access-Control-Request-Method": "POST",
                                                  "Access-Control-Request-Headers": "content-type"})
check("preflight OPTIONS 200 + CORS", r.status_code in (200, 204) and r.headers.get("Access-Control-Allow-Origin") == ORIGIN
      and "POST" in r.headers.get("Access-Control-Allow-Methods", "")
      and "content-type" in r.headers.get("Access-Control-Allow-Headers", "").lower(), (r.status_code, dict(r.headers)))
r = quiz_post({"event": "view"})
check("POST 응답 CORS 허용 출처", r.headers.get("Access-Control-Allow-Origin") == ORIGIN, dict(r.headers))
r = client.get("/api/quiz/stats", headers={"Origin": ORIGIN})
check("GET 통계 응답 CORS 허용 출처", r.headers.get("Access-Control-Allow-Origin") == ORIGIN, dict(r.headers))
r = quiz_post({"event": "view"}, headers={"Origin": "https://evil.example"})
check("다른 출처엔 CORS 헤더 없음", "Access-Control-Allow-Origin" not in r.headers, dict(r.headers))

r = quiz_post({"event": "view", "pad": "x" * 1100})
check("1024바이트 초과 본문 413 too_large", r.status_code == 413 and r.get_json()["code"] == "too_large", r.data[:160])

# 도배 방지(메모리에서만 IP당 1분 120건): 넘으면 429
server._quiz_hits.clear()
_all_ok = True
for _ in range(server.QUIZ_RATE_MAX):
    if quiz_post({"event": "view"}).status_code != 200:
        _all_ok = False
        break
r = quiz_post({"event": "view"})
check("분당 한도까지 200 / 초과 429", _all_ok and r.status_code == 429 and r.get_json()["code"] == "rate", r.data[:160])
server._quiz_hits.clear()

print("\nALL %d CHECKS PASSED" % ok_count)
