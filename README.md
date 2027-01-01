# VICABC · 영어 학습 플랫폼

[운영 사이트](https://www.vicabc.kr/) · **[인수자 시작 안내](docs/START_HERE.md)** · [개발 구조](docs/DEVELOPMENT.md) · [서버·DB](docs/OPERATIONS.md) · [배포·롤백](docs/DEPLOYMENT.md) · [백업·복원](docs/RECOVERY.md) · [최종 점검](docs/VERIFICATION.md)

처음 받은 개발자는 **START_HERE → 로컬 시연 → 검사 → DEVELOPMENT** 순서로 읽는다. 소스 ZIP에는 운영 데이터·비밀번호가 없으며 별도 비공개 복구 자료와 실제 계정 권한까지 수령해야 인계가 끝난다.

현재 운영 제품은 **Python/Flask 기반 별도 웹 애플리케이션**이다. Moodle/PHP 프로젝트가 아니다. 같은 서버의 별도 Moodle 경로와 다른 사이트는 이 저장소의 관리 대상이 아니다.

## 구현 범위

- VOCA 단어 학습·인증, Village 회화 학습·과별 인증, English Bible Story 학습.
- Bible Story의 이야기 읽기·낱말·낱말 찾기·퀴즈·성경 말씀(연습용, 점수 저장 안 함), 튼튼수학 문제집·시험.
- 로그인 전 과목 고르기, 이어서 학습하기가 있는 학생 홈, 내 정보: 이름·학년·최근 접속·학년별 인증/학습 박스·이력·인쇄.
- 회원가입의 개인정보 안내문과 필수 동의. 독서탐험은 메뉴만 있고 준비 중이다.
- 전체관리자 → 총관리자 교사 → 일반교사 → 학생의 소속·배정 기반 관리·검색.
- 학생 등록, 학생/학부모 연락처, 담당 교사 설정, 비밀번호 조회가 아닌 재설정.
- 공지 PPT/PPTX 첨부와 로그인 사용자용 정적 슬라이드 미리보기.
- 3월 1일 학년 진급, 기기 공통 VOCA MP3, 원본 PPT 기반 Bible 그림 매핑.

학생 화면은 2026-12-31에 새 디자인으로 바꿨다([전 과정 기록](docs/history/2026-12-31-site-redesign.md)). 교회·교사·학생 관리 화면은 2027-01-01에 새 디자인으로 바꿨다. 콘텐츠·회원 관리와 공지 작성 화면은 기존 디자인이다.

전체 영어 통합 성적·70% 수료, 법정 생활기록부, 공인 어학 인증은 구현 완료 범위가 아니다. [정확한 기준과 한계](docs/HANDOFF.md)를 확인한다.

## 운영 기술

| 구분 | 현재 운영 |
| --- | --- |
| 언어·웹 | Python 3.10.12, Flask 3.1.0, HTML/Jinja2, CSS, JavaScript |
| 서버 | Ubuntu 22.04.5 LTS, Nginx 1.18 → Gunicorn 23.0.0 |
| DB | MySQL 8.0.46 / `voca_app` / utf8mb4 / SQLAlchemy 2.0.39 / PyMySQL |
| 음성 인식 | 서버 Whisper `small`, PyTorch, 시스템 FFmpeg |
| VOCA 듣기 | 승인된 Google Neural2 미국 영어 음성, 800단어 MP3 사전 생성. 재생 시 API 호출·기기 TTS 없음. [음원·복구](docs/VOCA_AUDIO.md) |
| PPT 보기 | LibreOffice + Poppler, 비권한 격리 변환 작업 |
| 운영 위치 | `/var/www/voca_app`, `voca_app.service`, 진입점 `wsgi:app` |

이미 외부 서버에서 실행하므로 노트북을 닫아도 운영된다. Docker·Netlify·Supabase로 운영 중인 서비스가 아니다. **GitHub push는 서버 자동 배포가 아니다.**

**VOCA 듣기·비용:** 휴대폰·Windows·Mac은 같은 MP3를 재생하며, 반복 재생으로 Google TTS 추가 요금이 발생하지 않는다. 기존 음원은 Google API·결제 연결 없이 운영·이전할 수 있다. 서버·트래픽 비용은 별도이고 새 음원 생성 전에는 무료 한도를 다시 확인한다. 후임자는 [인수인계의 VOCA 재생과 비용](docs/HANDOFF.md#voca-재생과-비용)을 먼저 읽는다.

## 개발 시작

VS Code에서 이 README와 `app/`, `tests/`가 있는 저장소 루트를 연다. 다른 컴퓨터의 가상환경을 복사하지 않는다. **새 웹 개발은 Python 3.12**를 사용한다. 3.10 검사는 기존 운영/복원 호환성 확인용이다. 개발 실행은 macOS/Linux, **Windows는 WSL2 Ubuntu 안에서** 진행한다(`fcntl`/`pwd` 의존성).

```sh
git clone https://github.com/Jaeho777/vicabc.git
cd vicabc
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements-dev.txt
python scripts/preview_school.py
```

열기: **http://127.0.0.1:8097/__preview__/** → 역할 선택. 임시 SQLite·더미 사용자만 사용한다. 역할 전환은 로컬 전용 시연 실행기에만 존재한다. `0.0.0.0`으로 바꿔 공개하지 않는다. Bible 시연 문장은 더미이며 운영 DB 복제본이 아니다.

웹 최소 설치만으로 실제 녹음 채점까지 되지는 않는다. 실제 음성 인식에는 FFmpeg·Whisper 모델이 필요하다. 복구 검증한 Python 3.10/Linux x86_64 CPU 설치는 `deploy/requirements-recovery.txt`와 [복원 절차](docs/RECOVERY.md)를 사용한다. 공통 MP3·그림은 저장소에 포함한다.

`.env.example`은 참고용이며 자동 로드되지 않는다. 실제 셸/systemd에서 환경변수를 주입한다. 운영 DB로 테스트하지 않는다. 폐기된 `init_db.py`·`create_admin.py`는 제거했다. 실데이터 복제는 승인된 비공개 백업을 별도 개발 DB에 복원한다.

**새로 clone하면 없는 자료가 있다.** `app/static/site/img/`(그림 200개)와 `app/data/bible_story_lessons.json`(책 자료)은 책 자료라 공개 저장소에 올리지 않는다. 없어도 실행과 검사는 되지만 새 화면의 그림과 Story 새 기능이 보이지 않는다. 받는 방법은 [교재·이미지 관리](docs/MEDIA.md#git에-없는-자료)에 있다.

## 검사

```sh
python scripts/check_project.py
```

Python 의존성·정적 검사·회귀, 모든 `tests/test_*.mjs`, 미디어 무결성을 검사한다. Node.js 22를 PATH에 준비한다. GitHub Actions는 Python 3.10/3.12와 Node 22의 같은 격리 검사를 실행하며 운영 서버에 연결하지 않는다. MySQL 전용 동시성 검사 2개는 기본 SQLite 검사에서 제외된다. 상세는 [개발 안내](docs/DEVELOPMENT.md)에 있다.

## 수정 위치

| 수정할 것 | 위치 |
| --- | --- |
| 학생 화면 공통 틀·메뉴·모양 | `app/templates/site/base.html`, `app/static/site/style.css`, `app.js` |
| 과목 고르기·홈 | `app/templates/start.html`, `index.html`, `app/services/home.py`, `app/routes/main.py` |
| 콘텐츠·회원 관리, 공지 작성의 기존 화면 틀 | `app/templates/base.html`, `app/static/css/` |
| 관리·검색 | `app/routes/school_views/`, `app/templates/school/`, `app/services/school_directory.py` |
| 소속·권한 | `app/models/school.py`, `school_accounts.py`, `school_security.py` |
| 학년·학습 상태 | `grade_curriculum.py`, `student_grades.py`, `school_activity.py` |
| Village 문항·평가 | `village_content*.py`, `village_assessment.py` |
| VOCA 음성 | `app/static/js/speech-player.js`, `app/data/voca_audio.json` |
| VOCA·Village 학습/시험 화면 동작 | `app/static/site/study.js` |
| Bible 그림 | `app/services/bible_images.py`, `app/data/bible_story_*.json` |
| Story 읽기·낱말·퀴즈·성경 말씀 | `app/services/story_lessons.py`, `app/templates/story/read_story.html`, `play_story.html` |
| Story 해석·녹음 연결(DB) | `scripts/apply_story_content.py` |
| 개인정보 안내문 | `app/templates/auth/_privacy.html` |
| 공지 뷰어 | `notice_attachments.py`, `notice_preview.py`, `scripts/render_notice_preview.py` |

파일명만 있는 서비스는 `app/services/` 아래에 있다. `routes/school.py`·`story.py`는 주소 등록만 담당하고, 실제 처리 코드는 `school_views/`·`story_views/`에 있다. 테스트 준비 코드는 `tests/support/`, 과거 문서는 `docs/history/`로 구분했다. [도구별 사용법](scripts/README.md)에서 로컬 웹·검사·캡처·ZIP 제작 명령을 확인한다.

일반 코드 반영은 [배포 안내](docs/DEPLOYMENT.md)의 `prepare_release.py` → `release_code.py`를 사용한다. 기본 미리 검사 후 `--apply`로만 실제 반영하며 DB를 수정하지 않는다. 이전 `release_school.py`는 일반 배포 명령이 아니다.

## 별도 인계가 필요한 것

GitHub에는 소스·테스트·완성 교육 미디어·문서만 올린다. **DB 덤프, 학생 개인정보, 운영 환경변수, 비밀번호, 공지 원본, 서버 키는 올리지 않는다.** 서버/도메인 권한과 비공개 백업은 별도 전달해야 한다.

원본 교재의 사용·재배포 권한은 운영자가 확인해야 한다. 프로젝트 전체 라이선스는 확정되지 않았으며 이 문서로 새 권리를 부여하지 않는다. 현재 VOCA 음성은 [Google 음원 안내](docs/VOCA_AUDIO.md)를 따른다. 보존된 이전 녹음의 개별 라이선스·출처는 [기존 음원 안내](docs/history/2026-12-14-recorded-audio.md), 과거 생성 도구 라이선스는 [third_party](docs/third_party)에 있다.
