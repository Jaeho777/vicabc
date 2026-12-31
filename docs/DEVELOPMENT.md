# 개발자 안내

`START_HERE`로 실행한 뒤 읽는다. 근거는 2026-12-31 코드와 2026-12-21 운영 메타데이터 점검이며, 학교 성적 시스템이나 Moodle 프로젝트로 해석하지 않는다.

## 실행 환경을 구분한다

| 환경 | DB·자료 | 목적 / 제한 |
| --- | --- | --- |
| 로컬 웹 시연 | 매 실행 새 임시 SQLite, 가상 계정·학습 기록 | UI·권한·업무 규칙 개발. 운영 DB 접속 안 함 |
| 로컬 음성 채점 | 위와 같음 + Whisper | 말하기를 진짜로 채점. 설치는 [도구 안내](../scripts/README.md) |
| 자동 검사 | 테스트별 격리 SQLite·임시 파일, 음성/변환 mock | 코드 회귀. 실기기·부하·운영 장애를 모두 보장하지 않음 |
| 전체 복원 시험 | 백업을 별도 socket-only MySQL·새 Python venv에 복원 | 실제 데이터 구조·로그인·Whisper·PPT 확인. 운영 DB 대체 안 함 |
| 운영 | `/var/www/voca_app`, MySQL `voca_app`, `instance/` | 실제 학생 데이터. 실험·디버그·초기화 금지 |

개발 설치는 `requirements-dev.txt`(웹 + Ruff), 웹 실행만은 `requirements-web.txt`다. 루트 `requirements.txt`도 웹 목록을 참조하며 기기별 ML 패키지를 무작정 설치하지 않는다. 옛 전체 환경 목록은 `docs/history/legacy-python-freeze.txt`에 참고용으로만 보존했다. 검증된 음성 포함 복원 환경은 Ubuntu 22.04 x86_64 / CPython 3.10 + `deploy/requirements-recovery.txt`다. 이 파일의 CPU PyTorch wheel은 Mac/Windows/ARM용이 아니다.

**3.10은 현재 운영 복구를 재현한 버전이지 장기 신규 운영 권장 버전이 아니다.** CPython upstream 3.10은 2026-10-01 지원 종료 상태다([공식 지원표](https://devguide.python.org/versions/)). Ubuntu 패키지 보안 패치는 배포판 지원 정책을 별도로 확인한다. 새 웹 개발/CI는 3.12를 이용하고, 운영 전환은 Whisper·PyTorch·FFmpeg·PPT까지 새 venv에서 검증한 뒤 진행한다. 이번에 운영 Python을 무검증 교체하지 않았다.

`notice_preview.py` 등의 `fcntl`/`pwd`는 Unix 전용이다. **Windows 네이티브 Python은 현재 지원하지 않으며 WSL2 Ubuntu를 사용한다.** 이는 휴대폰/Windows 브라우저로 운영 사이트를 이용하는 것과 다르다.

`.env.example`은 자동 로드되지 않는다. 운영 설정은 systemd의 `/etc/vicabc/school-1030.env`에서 주입한다. 로컬 시연은 자체 가상 설정을 사용한다. `run.py`의 debug 서버를 인터넷에 공개하지 않는다.

## 요청과 데이터의 경로

```text
wsgi.py → app.create_app → routes (요청·권한·입력)
                          ├─ services (업무 규칙·평가·미디어)
                          ├─ models + SQLAlchemy → MySQL
                          └─ templates + static (화면·JS·이미지·MP3)
```

| 기능 | 첫 진입점 | 핵심 규칙 / 검사 |
| --- | --- | --- |
| 로그인·가입·내 정보 | `app/routes/auth.py` | `school_security.py`, `profile.py`, `auth/_privacy.html`(개인정보 안내문); `test_profile.py`, `test_school_registration.py` |
| 과목 고르기·홈·공지·PPT·독서탐험 | `app/routes/main.py` | `home.py`(이어서 학습하기·과목별 진행), `notice_attachments.py`, `notice_preview.py`; `test_home.py`, `test_notice*.py` |
| 튼튼수학 | `app/routes/exam.py` | `math_exam/` 템플릿; `test_account_and_math_pages.py` |
| 교회/교사/학생 관리 | `app/routes/school.py` → `school_views/` | `school_accounts.py`, `account_search.py`, `school_security.py`; `test_school*.py`, `test_student_promotion.py`, `test_roster_search.py` |
| 학년별 학습현황 | `app/services/school_activity.py` | `grade_curriculum.py`, `student_grades.py`; `test_grade_curriculum.py`, `test_learning_map.py` |
| VOCA 학습 / 인증 | `app/routes/voca.py`, `exam.py` | `vocabulary_seed.py`, `voca_audio.py`, `voca_courses.py`(목록·단어 화면); `test_learning_media.py`, `test_voca_audio.py`, `test_study_pages.py` |
| Village 회화 / 과별 시험 | `app/routes/village.py` | `village_content*.py`, `village_assessment.py`, `village_courses.py`(목록·과 화면); `test_village_assessment.py`, `test_study_pages.py` |
| Bible 교재·그림·학습 | `app/routes/story.py` → `story_views/` | `bible_images.py`, `story_courses.py`, `story_lessons.py`(이야기 읽기·낱말·낱말 찾기·퀴즈·성경 말씀), `app/static/site/study.js`, `app/data/bible_story_*.json`; `test_bible_content_corrections.py`, `test_story_pages.py` |
| 듣기 / 결과 표시 | `app/static/js/speech-player.js`, `app/static/site/study.js` | `tests/test_speech_player.mjs`, `tests/test_study.mjs`; 기기 TTS로 바꾸지 않음 |
| DB 초기 보정·진급 CLI | `app/school_setup.py` | `init-school`, `promote-students --dry-run`. 일반 배포에 자동 실행하지 않음 |
| 배포 / 복구 | `deploy/release_code.py`, `release_guard.py` | `test_code_release.py`, `test_release_preflight.py`, `test_recovery.py` |

파일명만 적은 서비스는 `app/services/` 아래에 있다. 관리·Bible 라우트는 주소 등록과 실제 처리 코드를 분리했다. 공통 테스트 준비 코드도 실제 테스트에서 분리하여 테스트끼리 import하지 않는다.

```text
app/
  routes/
    school.py             # 기존 주소·endpoint 등록 (외부 호출 유지)
    school_views/         # dashboard / registration / students / passwords / context
    story.py              # Bible 주소·endpoint 등록
    story_views/          # learning / exams / catalog / state
  services/               # 업무 규칙·검색·평가·미디어
  models/                 # SQLAlchemy 구조
  templates/ + static/    # 화면과 교육 자산
tests/
  support/                # 격리 DB·가상 계정·PPTX·교육과정·기존 URL 계약
  test_<기능>.py           # 날짜 대신 기능별 검사
scripts/                  # 개발·미디어·백업 CLI; README에서 분류
deploy/                   # 검증·명시적 배포·롤백
docs/history/             # 과거 의사결정 기록; 현재 실행 지침 아님
```

### 새 화면과 기존 화면의 틀이 다르다

| 틀 | 쓰는 화면 | 모양과 동작 |
| --- | --- | --- |
| `templates/site/base.html` | 위쪽 메뉴가 있는 새 화면: 홈, 과목별 목록, 공지, 랭킹, 내 정보, 학습 기록 | `static/site/style.css`, `app.js` |
| `templates/site/form.html` | 과목 고르기·로그인·가입처럼 메뉴가 없는 화면 | 위와 같음 |
| `templates/site/study.html` | 학습·시험처럼 한 문제씩 보는 화면 | 위 + `static/site/study.js` |
| `templates/base.html` | 관리자 화면(`/admin/`, `/content/`), 공지 작성·수정 | Bootstrap + `static/css/` |
| `templates/school/` 안의 자체 틀 | 학생·교사·교회 관리(`/school/`) | `static/css/school*.css` |

새 틀과 기존 틀은 CSS 이름이 겹친다. **한 화면에서 섞지 않는다.** 새 디자인의 반복되는 조각은 `site/_parts.html`에 있다. `style.css`나 `app.js`를 고치면 `site/base.html`의 `?v=` 값도 바꿔야 방문자의 브라우저가 새 파일을 받는다.

시험 목록 화면은 없다. 시험은 각 과 안에서 시작하며 `/exam/voca`, `/story/exam` 같은 옛 주소는 새 목록으로 보낸다. 주소를 바꾸거나 없애면 `tests/support/route_contract.json` 검사가 알려 준다.

새 파일은 날짜/작성자 대신 기능으로 이름 짓는다. DB 저장 파일명·URL·systemd가 참조하는 스크립트명은 미관 때문에 바꾸지 않는다. 날짜는 변경 이력·복구 증거 파일에만 사용한다. 긴 학습 HTML의 세부 컴포넌트화는 아직 남아 있으므로 앞으로도 동작을 테스트로 고정한 후 분리한다.

## DB에서 무엇을 보는가

실제 DB는 MySQL 8, `voca_app`, utf8mb4, 25테이블이다. 로컬 SQLite 파일은 개발용이고 서버 데이터와 자동 동기화되지 않는다. 다음은 조인 방향이며 컬럼 전체 명세/외래키 강제 여부는 `runtime_status.py --schema` 결과가 기준이다.

| 데이터 | 연결·의미 |
| --- | --- |
| `users` | 계정·이름·학년·연락처. `username`은 로그인 아이디; 이메일 형태도 있음. `password_hash`는 비밀번호가 아님 |
| `school_organizations` | 교회·플랜·일반교사/학생 한도, `master_user_id → users.id` |
| `school_memberships` | `user_id → users.id`, `organization_id → school_organizations.id`, `teacher_id → users.id`; role=master/teacher/student |
| `school_account_security`, `school_login_throttle` | 비밀번호 변경 후 세션 버전·로그인 횟수 제한 |
| `school_login_records`, `school_learning_records` | 로그인 시각·영역·문항·단계·학습 이벤트 |
| `school_learning_scopes`, `school_learning_completions` | 학생별 고정 범위와 이미 관찰된 완료 상태. 새 교재 추가 시 기존 완료를 지우지 않음 |
| `school_student_academic_years` | 마지막 적용 학년도. 3/1 진급의 중복 방지 |
| `levels → vocabularies` | 레벨과 단어. `levels.deleted_at`은 소프트 삭제 |
| `user_progress`, `certifications` | VOCA 단어별 학습 / 레벨 인증 결과 |
| `chapters → stories` | Bible 챕터와 문장·원본 음성 파일명 |
| `story_progress`, `story_certifications` | Bible 문장별 학습 / 인증 결과 |
| `village_progress`, `village_course_attempts` | Village 과/레슨 학습 / 신규 과별 시험 응답·revision·판정 |
| `village_certifications` | 기존 회화 인증 기록. 과 번호 없는 과거 기록을 새 과별 합격으로 추정하지 않음 |
| `notices → notice_attachments` | 공지와 첨부 메타데이터. 실제 파일은 `instance/notice-attachments` |
| `school_teacher_applications`, `school_audit` | 신청·관리 변경 감사 기록 |

`users.church` 문자열만 바꿔서 소속 권한을 바꾸면 안 된다. 현재 권한은 소속/배정 서비스가 판정한다. `users.admin_type`의 예전 B/C 코드와 신규 master/teacher 역할을 혼용하지 않는다. 사용자 등록·배정은 UI 또는 검증된 서비스로 수행한다.

## 새 기능을 추가하는 순서

1. 이슈에 변경 전/후 화면, 허용 역할, 데이터 저장·삭제 범위를 적는다.
2. `git switch -c feature/짧은-이름`으로 작업한다. 운영에서 직접 편집하지 않는다.
3. 재현 테스트 추가 → 서비스/라우트/화면 수정 → `python scripts/check_project.py`.
4. 더미 데이터로 4역할·타 교회 차단·모바일 폭·검색·빈 목록·오류 응답 확인.
5. PR에서 코드/테스트/문서 함께 검토 → CI 성공 → [배포 절차](DEPLOYMENT.md).

유지할 규칙:

- 라우트는 권한·CSRF·입력 검증, 서비스는 업무 규칙, 모델은 데이터 구조를 담당한다. 변경 쓰기는 트랜잭션/경합을 고려한다.
- 브라우저가 보낸 사용자 ID·소속·점수를 그대로 신뢰하지 않는다. 본인/담당/소속 범위를 서버에서 다시 확인한다.
- SQL은 바인딩하고, 화면 텍스트는 Jinja 자동 이스케이프 또는 DOM `textContent`를 사용한다. 사용자 텍스트에 `innerHTML`을 쓰지 않는다.
- 비밀번호 조회 기능을 만들지 않는다. 재설정·해시 저장·세션 무효화를 함께 처리한다.
- 새 외부 서비스 호출은 요금·키·장애 대응을 먼저 합의한다. 기존 MP3 재생에는 TTS API가 필요 없다.
- 학생 연락처/이름·DB 덤프·환경 파일·실제 로그는 PR/issue/스크린샷에 붙이지 않는다.

## DB 변경과 실제 한계

완성된 Alembic migration 디렉터리는 없다. Flask-Migrate가 설치되었다는 이유로 운영에서 `flask db upgrade`만 하면 된다고 가정하지 않는다. 루트의 `init_db.py`·`create_admin.py`는 현행 소속 관리/개발 흐름과 맞지 않는 초기 도구여서 제거했다. Git 이력에서 복구 가능하지만 **운영 초기화/권한 부여 목적으로 임의 실행하지 않는다.**

스키마 변경은 현황 저장 → 백업 → 격리 복원본에서 멱등 마이그레이션 작성/검증 → 예상 컬럼/기존 행 보존/롤백 방법 검토 → 점검 시간 승인 순서다. `release_code.py`는 모델·시작 설정 변경을 거부한다. 이 보호를 끄는 대신 별도 계획을 세운다.

인수자가 반드시 알아야 할 기술 부채:

- **VOCA/Bible 기존 채점**에 브라우저에서 계산해 제출하는 점수가 남아 있다. VOCA는 제출된 결과 기준으로 합격을 집계하는 기존 흐름이다. 서버 검증형 시험으로 전환하기 전 공식 성적/공인 인증 근거로 사용하지 않는다. 이번 인계에서 평가 정책이나 과거 점수를 임의 변경하지 않았다.
- ‘발음 점수’는 Whisper 인식 텍스트와 교재의 문자열/단어 비교이며 음소 기반 전문 발음 평가가 아니다.
- 전체 영어 평균·70% 이수완료 기능은 구현 완료가 아니다. 발주자 기준 확정 후 별도 구현한다.
- 웹 프로세스·앱 DB가 아직 root다. 읽기 전용 조회 계정과는 별개다. 비root 전환 시 PPT 격리 실행·파일 권한까지 테스트해야 한다.
- CPython 3.10 upstream 지원 종료에 따른 운영 런타임·의존성 업그레이드를 보안 우선 작업에 포함한다. 웹 전용 3.12 통과가 음성 인식까지의 운영 전환 완료를 뜻하지 않는다.
- 구식 `get_or_404` 내부 경고, 일부 `datetime.utcnow`, 테스트 파일 ResourceWarning, 긴 템플릿, 완전한 의존성 잠금/취약점 점검은 남아 있다. 이번 검사 통과를 보안 인증으로 해석하지 않는다.
- 20–50명 동시 Whisper 추론, Windows/iOS/Android 실물 기기 전체 테스트, 빈 새 VM의 DNS/TLS까지 포함한 이사는 아직 검증 완료 범위가 아니다.
