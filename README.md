# 오늘부터 미식축구 — 링크 허브 + 질문 게시판

유튜브 채널 **오늘부터 미식축구**의 공식 링크 허브입니다. 미식축구(NFL)를 처음 보는 사람도
1화부터 순서대로 따라 볼 수 있게 본편 영상을 모았고, 방문자가 로그인 없이 질문을 남길 수 있는
**실제 게시판**이 함께 동작합니다.

- 운영 주소: https://nfl-from-today.onrender.com/
- 채널: https://www.youtube.com/channel/UCGKHR4LgNj5BNpAelfAnOxA

## 구성

| 위치 | 내용 |
| --- | --- |
| 상단 티커 | 새 영상(11화) · 토미 데비토 활약상 안내 · 클릭 시 11화로 이동 |
| 프로필 | 채널 프로필·소개, `유튜브 구독`, `인스타그램 @nfl_from_today`, `링크 공유` |
| 입문 추천 | `1~8화 몰아보기` 카드 (썸네일 클릭 시 몰아보기 영상 `adWorlni4Us`로 이동) |
| 500명 기념 이벤트 | `나의 NFL 마음의 고향 찾기` 퀴즈 카드 (500명 기념 · 10문항, 클릭 시 https://jmbae84-cell.github.io/nfl-hometown-quiz/ ) |
| 섹션 1 | 본편 11화 → 10화 → 9화 → 8화 → 7화 → 6화 → 5화 → 4화 → 3화 → 2화 → 1화 (2열 카드, 썸네일 클릭 시 해당 영상) |
| 섹션 2 | 질문 게시판 — 닉네임(선택) + 질문 작성 → 목록에 바로 노출, 관리자 답글 표시 |
| 하단 | 슬로건 · 소셜 링크(YouTube · Instagram @nfl_from_today) · 채널 문의 `nflfromtoday@outlook.com` (외부 광고 배너 없음) |

## 파일

```
index.html          링크 허브 + 게시판 화면 (CSS·JS 인라인, 외부 라이브러리 없음)
admin.html          질문 관리 화면 (/admin, 검색엔진 noindex)
server.py           Flask 서버 — 페이지 제공 + 질문 API
requirements.txt    Flask, gunicorn, psycopg2-binary
tests/test_api.py   API 테스트 (임시 SQLite로 81개 항목 검사)
assets/             프로필·썸네일(1~11화·몰아보기)·공유 이미지
data/               로컬 SQLite 저장 위치 (git 제외)
```

## API

| 메서드 | 주소 | 설명 |
| --- | --- | --- |
| GET | `/api/questions?limit=20&offset=0` | 최신순 질문 목록 (숨김 제외) |
| POST | `/api/questions` | 질문 작성. `{name, body, website(허니팟), elapsed}` |
| POST | `/api/questions/<id>/reply` | 관리자 답글. 헤더 `X-Admin-Token` |
| POST | `/api/questions/<id>/status` | `{"status":"hidden"|"ok"}` 숨김/복구 |
| GET | `/api/admin/questions` | 숨김 포함 목록 (관리자) |
| GET | `/api/admin/export` | 전체 질문 JSON 내보내기·백업 (관리자) |
| POST | `/api/quiz/event` | 익명 퀴즈 카운터 이벤트 `{"event":"view"\|"start"\|"complete", "team":"buf"(complete만, 선택)}` |
| GET | `/api/quiz/stats` | 익명 퀴즈 집계 `{ok, views, starts, completes, top_teams:[{team,name,count}]}` (공개 읽기) |
| GET | `/healthz` | 상태·DB 종류·질문 수 |

도배·빈 글 방지: 같은 IP 10분 3건 / 하루 15건, 허니팟 입력칸, 제출 시간 1.2초 미만 차단,
2~500자 제한, 링크 2개 이상·광고성 키워드 차단, 제어문자 제거. IP는 원문 대신
솔트 해시로만 저장합니다(솔트는 DB에 자동 생성·보관).

### 익명 퀴즈 카운터 (`quiz_counts` 테이블)

「나의 NFL 마음의 고향 찾기」 퀴즈(`https://jmbae84-cell.github.io/nfl-hometown-quiz/`)가
페이지 로드(`view`)·테스트 시작(`start`)·결과 완료(`complete` + 1순위 팀)를 보내면
`quiz_counts(event, team, n)`에 **횟수만 1씩** 더합니다. 개인정보(IP·쿠키·이메일·기기 ID)는
저장하지 않고, 저장되는 값은 이벤트 이름·팀 코드·숫자뿐입니다.

- `event`: `view` / `start` / `complete`만 허용(그 밖에는 400 `bad_event`).
- `team`: `complete`일 때만, 퀴즈의 팀 코드 32개(`ari, atl, … buf, … was`) 또는 영문 별명(`bills` 등)을
  팀 코드로 바꿔 저장. 모르는 값·32자를 넘는 값은 400 `bad_team`.
- 본문 1024바이트 초과 413, 도배 방지는 메모리에서만 IP당 1분 120건(저장 안 함).
- CORS: `https://jmbae84-cell.github.io` 출처에만 허용(preflight `OPTIONS` 포함).
- `GET /api/quiz/stats`는 개인정보가 없는 익명 숫자뿐이라 공개로 읽습니다(관리자 토큰 불필요).
- 테이블은 서버 시작 시 `CREATE TABLE IF NOT EXISTS`로 자동 생성됩니다(Postgres·SQLite 둘 다).

## 저장소

- `DATABASE_URL`(Postgres)이 있으면 Postgres, 없으면 `DATA_DIR/questions.db`(SQLite)를 씁니다.
- **Render 무료 웹서비스는 파일시스템이 휘발성**이라(spin-down·재배포마다 삭제) 운영에서는
  반드시 Postgres(`DATABASE_URL`)를 연결해야 질문이 남습니다. Render 무료 Postgres는 생성
  30일 뒤 만료되므로, 만료 없는 무료 Postgres(예: Neon)를 권장합니다.

## 환경변수

| 이름 | 필수 | 설명 |
| --- | --- | --- |
| `DATABASE_URL` | 운영 필수 | Postgres 연결 문자열 (`postgres://` 자동 변환) |
| `ADMIN_TOKEN_SHA256` | 선택 | 관리자 토큰의 SHA-256 해시. 코드 기본값으로도 들어 있어 없어도 됨 |
| `ADMIN_TOKEN` | 선택 | 관리자 토큰 평문(해시 대신 쓸 때). 없으면 해시 방식 |
| `IP_SALT` | 선택 | IP 해시 솔트. 없으면 DB에 한 번 만들어 계속 사용 |
| `DATA_DIR` | 선택 | SQLite 파일 위치 (기본 `./data`) |

관리자 토큰은 저장소에 평문으로 두지 않습니다. 저장소에는 **SHA-256 해시만** 있고
(`ADMIN_TOKEN_SHA256`), 실제 토큰은 금고에 `ADMIN_TOKEN` 이름으로 보관합니다.
토큰을 바꾸려면 새 토큰의 해시를 코드/환경변수에 넣으면 됩니다:

```bash
printf '%s' "$ADMIN_TOKEN" | sha256sum | cut -d' ' -f1
```

## 배포 (Render)

1. Render 대시보드 → **New → Web Service** → 저장소 `jmbae84-cell/nfl-from-today` 선택
2. Name `nfl-from-today` (Free 인스턴스), Runtime **Python**
3. Build `pip install -r requirements.txt` / Start `gunicorn --bind 0.0.0.0:$PORT server:app`
4. Environment에 `DATABASE_URL` 입력 후 배포
5. `https://nfl-from-today.onrender.com/healthz`가 `{"ok": true}`인지 확인

무료 인스턴스는 15분 무트래픽이면 잠들고, 첫 접속에 최대 1분 걸립니다(화면에 안내 문구 있음).

## 관리자 사용법

`https://nfl-from-today.onrender.com/admin` → 관리자 토큰 입력 → 질문마다 답글 작성/저장,
광고 글은 `숨기기`. 토큰은 그 브라우저에만 저장됩니다.

## 로컬 실행

```bash
pip install -r requirements.txt
ADMIN_TOKEN=dev-token python3 server.py     # http://localhost:8000
python3 tests/test_api.py                   # API 테스트
```

## 영상 추가 방법

1. 새 화가 공개되면 `https://i.ytimg.com/vi/<영상ID>/maxresdefault.jpg`를 800×450으로 줄여
   `assets/thumb_epN.jpg`로 저장
2. `index.html`의 카드 하나를 복사해 썸네일·제목·링크(`watch?v=...`)·화수를 바꾸고 맨 위에 배치
3. 상단 티커 문구·링크와 `og:description`의 화수 범위도 함께 수정
4. `main`에 커밋·푸시 후 Render에서 배포 (저장소 연결 시 자동 배포 가능)

## 테스트 메모

- `tests/test_api.py` — 임시 SQLite로 81개 항목 검사 (기본)
- `tests/test_postgres.py` — 임시 Postgres(pgserver)를 띄워 같은 검사를 Postgres 경로로 실행.
  컨테이너처럼 uid에 passwd 항목이 없는 환경에서는 `initdb`가 실패할 수 있음(일반 사용자 환경에서 실행).

## 저장소(DB) 이전 방법

`DATABASE_URL`만 바꾸면 다른 Postgres로 옮길 수 있습니다.

1. 기존 서버에서 `GET /api/admin/export` (헤더 `X-Admin-Token`)로 JSON을 받아 둡니다.
2. 새 DB의 `DATABASE_URL`을 Render 환경변수에 넣고 재배포합니다(표는 자동 생성).
3. 내보낸 JSON의 각 항목을 `POST /api/questions`로는 넣을 수 없으므로(작성 API는 검증·도배 제한),
   관리자용 복원 스크립트나 SQL로 `questions` 테이블에 직접 넣습니다. 컬럼은
   `created_at, name, body, reply, replied_at, status, ip_hash`입니다.

Render 무료 Postgres는 생성 30일 뒤 만료되므로, 만료 전에 위 방법으로 데이터를 옮기거나
만료 없는 무료 Postgres(Neon 등)로 바꿔 두는 편이 안전합니다.
