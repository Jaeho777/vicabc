# 서버·DB·배포·백업·복구

2026-12-31 기준. 담당자의 승인·SSH 권한이 전제다. 실제 비밀번호는 이 문서에 없다. 아래 서버 명령은 `/var/www/voca_app`의 기존 영어 사이트 대상이며 다른 사이트를 지우거나 초기화하지 않는다.

## 1. 서버 상태와 장애 확인

운영 서버 주소는 도메인 소유자가 관리하는 DNS에서 확인한다. 개별 SSH 키/사용자를 발급받는 것을 원칙으로 한다. 기존 서버는 root 접속이 사용되고 있어 전환이 필요하다.

현재 실제 접속 주소·사용자는 비공개 인계 폴더에도 기록한다. 도메인의 A 레코드가 CDN 주소로 바뀔 수 있으므로 도메인 조회만으로 SSH 원본 IP를 계속 추정하지 않는다.

```sh
ssh <서버사용자>@<서버주소>
sudo systemctl is-active voca_app nginx mysql vicabc-promote-students.timer
sudo systemctl status voca_app --no-pager
sudo journalctl -u voca_app -n 100 --no-pager
sudo systemctl list-timers vicabc-promote-students.timer --no-pager
df -h /
free -h
curl -I https://www.vicabc.kr/auth/login
sudo /var/www/voca_app/venv/bin/python /var/www/voca_app/scripts/runtime_status.py
```

로그에는 요청/개인정보가 섞일 수 있다. 원문을 공개 issue에 붙이지 않는다. 비로그인 홈 `/`은 과목 고르기 화면(200)이다. 로그인이 필요한 주소는 302로 로그인 화면에 보낸다. 상태는 로그인 페이지 200으로 판단한다.

장애 시: 서버 접속 → 디스크/RAM 확인 → Nginx/Gunicorn/MySQL 상태·최근 로그 → 최근 배포 확인 순서다. 환경 파일 값을 출력하지 않는다. 단순 앱 장애로 DB를 복원하거나 `init_db.py`를 실행하지 않는다. 재시작이 필요하면 영향 시간을 알리고 `sudo systemctl restart voca_app` 후 로그인 화면을 확인한다.

## 2. 환경변수와 실행 파일

| 설정 | 의미 |
| --- | --- |
| `DATABASE_URL` | 실제 MySQL 연결 URL. 비밀번호 포함이므로 출력/커밋 금지 |
| `SECRET_KEY` | 32자 이상 무작위 세션 키. 교체하면 기존 세션 영향 |
| `VICABC_BOOTSTRAP_ON_START=0` | 재시작 때 자동 교재 동기화/DDL 금지 |
| `SESSION_COOKIE_SECURE=1` | HTTPS 쿠키 |
| `SCHOOL_ACTIVITY_STARTED_AT` | 최초 학습/접속 기록 수집 기준. 재배포 때 갱신 금지 |
| `VICABC_MAINTENANCE_ONLY=1` | 명시적 관리 명령 실행 시 부트스트랩 회피 |
| `NOTICE_UPLOAD_DIR`, `NOTICE_PREVIEW_DIR` | 미지정 시 아래 instance 경로 사용 |

설정 파일 `/etc/vicabc/school-1030.env`는 root 전용 0600. systemd가 읽어 프로세스에 주입한다. 셸 `source`로 무작정 읽거나 URL을 명령행 인수·터미널에 붙이지 않는다. `run.py`는 debug 개발 서버이며 운영용이 아니다.

## 3. DB 조회 — DBeaver/MySQL Workbench

**MySQL, 데이터베이스 이름 `voca_app`**. MariaDB/Supabase가 아니다. 실제 사용자·학습 결과는 DB에 있으며 Git clone만으로 가져오지 않는다.

12/21에 localhost에서만 접속 가능한 **SELECT·SHOW VIEW 전용 조회 계정**을 만들고 실제 접속·조회·권한을 확인했다. 자격증명은 비공개 인계 폴더의 `DB-READONLY-PRIVATE.json`에 있다. 공유 인계용이므로 인수 후 개인별 계정으로 교체한다. 조회 계정은 학생 데이터와 비밀번호 해시도 읽을 수 있어 지정 개발자에게만 준다. 운영 앱의 root DB 연결은 별개로 남아 있다.

로컬 터미널에서 SSH 터널:

```sh
ssh -N -L 127.0.0.1:3307:127.0.0.1:3306 <서버사용자>@<서버주소>
```

- 아무것도 나오지 않고 멈춰 있으면 정상이다. DB를 보는 동안 그 창을 켜 둔다.
- `Address already in use`가 나오면 같은 터널이 이미 켜져 있다는 뜻이다. 먼저 켠 것을 쓰거나 끄고 다시 연다.
- 서버 안(`root@…`)이나 `mysql>`이 아니라 **자기 컴퓨터의 터미널**에서 실행한다.
- VS Code 확장으로 볼 때는 왼쪽 아래에 `SSH:`가 없는 일반 창을 쓴다. SSH 창에서는 `127.0.0.1:3307`이 서버를 가리킨다.

| GUI 필드 | 입력 |
| --- | --- |
| DB 종류 | MySQL |
| Host / Port | `127.0.0.1` / `3307` |
| Database | `voca_app` |
| User / Password | 별도 발급받은 읽기 전용 계정 |
| SSH | 위 터널 사용 시 GUI 자체 SSH는 끔. GUI SSH 기능을 쓰면 별도 터널은 불필요 |

CLI는 `mysql -h 127.0.0.1 -P 3307 -u <조회계정> -p voca_app`로 비밀번호를 프롬프트에서 입력한다. `-p비밀번호`로 쓰지 않는다.

```sql
START TRANSACTION READ ONLY;
SHOW TABLES;
SELECT COUNT(*) FROM users;
SELECT COUNT(*) FROM school_organizations;
SELECT COUNT(*) FROM user_progress;
ROLLBACK;
```

| 데이터 | 테이블 |
| --- | --- |
| 계정/비밀번호 해시 | `users` — 해시는 열람·전달하지 않음 |
| 교회·소속·교사 배정 | `school_organizations`, `school_memberships` |
| 최근 로그인·학습 이력 | `school_login_records`, `school_learning_records` |
| 고정 학습 범위·완료 | `school_learning_scopes`, `school_learning_completions` |
| 진급 적용 학년도 | `school_student_academic_years` |
| VOCA 문항·학습·인증 | `levels`, `vocabularies`, `user_progress`, `certifications` |
| Bible | `chapters`, `stories`, `story_progress`, `story_certifications` |
| Village | `village_progress`, `village_certifications`, `village_course_attempts` |
| 공지·원본 메타 | `notices`, `notice_attachments` |
| 기타 보안·승인·감사 | `school_account_security`, `school_login_throttle`, `school_teacher_applications`, `school_audit` |

조회 프로그램의 자동 커밋·데이터 편집을 꺼두고 운영 개인정보를 개인 PC에 대량 내보내지 않는다. DB 3306을 공개하지 말고 SSH를 사용한다.

### 사이트 전체관리자 인계

현재 관리자 아이디 목록은 비공개 인계 폴더의 `SITE-ADMINS-PRIVATE.json`에서 확인한다. 비밀번호 원문/해시는 내보내지 않았다. 기존 소유자의 로그인과 권한을 확인한 뒤, 전체관리자 계정의 담당자를 미팅에서 확정한다.

기존 `/admin/change_admin` 화면은 신규 A 전체관리자 부여를 차단한다. 따라서 버튼만으로 새 최고관리자를 만들 수 있다고 안내하지 않는다. 소유자 승인 없이 최고권한 계정을 늘리거나 기존 관리자 비밀번호를 바꾸지 않는다. 옛 `create_admin.py`는 현행 권한 흐름에 맞지 않아 제거했다. 신규 담당자 지정/기존 담당자 권한 회수는 실제 계정 확인·백업·세션 무효화·정상 로그인 검사를 포함한 별도 승인 작업이다. 일반 교회 관리자/교사/학생 지정은 `/school/`의 정상 소속 관리 흐름을 쓴다.

서버 개발 권한, DB 조회 권한, 사이트 역할, GitHub 권한은 서로 다르다. GitHub 초대만으로 위 권한이 생기지 않는다.

## 4. 백업

**기본 운영 방식은 [일일 암호화 백업·복원 절차](RECOVERY.md)다.** 매일 03:10(KST)에 일관된 묶음을 만들고 실제 격리 복원 검사를 통과한 뒤 암호화·최근 성공 7개를 보관한다. 아래 `server_backup.py`는 추가 수동 온라인 백업용이며 대체재가 아니다.

반드시 함께 보관할 것:

1. MySQL `voca_app` 전체 덤프 — 스키마·문항·계정·학습·인증·소속.
2. 해당 릴리스 소스·교육 미디어 — Git commit + 완성 이미지/MP3.
3. `/var/www/voca_app/instance/notice-attachments` — 사용자 업로드 원본. `notice-previews`는 캐시지만 함께 보관 가능.
4. 환경변수·systemd·Nginx 설정 — 비밀값 포함, 비공개 암호화 보관.
5. 원본 교재 PPT·추출 원문·저작권 근거. 음성 모델은 재다운로드 가능하나 정확한 버전/해시는 유지.

서버 내 전체 백업(최신 스크립트가 서버에 있는지 먼저 확인):

```sh
cd /var/www/voca_app
sudo venv/bin/python scripts/server_backup.py
```

root 전용 `/opt/vicabc-backups/handoff-20261214-.../`에 `database.sql`, `project.tar.gz`, `configuration.tar.gz`, `manifest.json`을 만든다. 생성 폴더는 0700, 파일은 0600이다. 비밀번호를 명령행이나 출력에 쓰지 않는다. 덤프는 단일 DB의 `--single-transaction`을 사용한다.

이 스크립트는 서비스를 멈추지 않는 **온라인 백업**이다. DB와 파일을 하나의 원자적 시점으로 보장하지 않는다. 이사/중요 복구용은 점검 시간에 업로드·학습 쓰기를 중단하고 별도 일관된 백업을 만든다. 가상환경·Git 내부·로그는 제외하고 재설치한다. TLS 개인키·Whisper 캐시는 포함하지 않으므로 인증서는 재발급, 모델은 버전 확인 후 준비한다.

생성 성공과 SHA-256 일치가 실제 복원 성공을 뜻하지 않는다. 이 수동 온라인 백업 자체는 복원 검증을 수행하지 않는다. 현재 정기 백업·복원 증거와 외부 사본 범위는 [RECOVERY](RECOVERY.md)를 확인한다. cron의 시스템 점검이나 `dpkg-db-backup`은 `voca_app` 백업이 아니다.

## 5. 검사와 배포

### 로컬/CI 검사

```sh
python scripts/check_project.py
```

MySQL 동시성 검사는 **폐기 가능한 별도 DB** 이름이 `vicabc_test_`로 시작해야 한다. 새 DB를 만든 뒤 테스트 프로세스에만 `VICABC_TEST_DATABASE_URI`를 주입한다. 운영 `voca_app`에 연결하면 안 된다. 기본 SQLite 검사에서 해당 2개는 skip된다. 12/21에는 별도 socket-only MySQL로 진급 중복 방지·Village 중복 답안 2건을 실제 실행해 통과했다.

준비한 폐기용 DB에만 연결한 셸에서 선택 실행하는 테스트 이름은 다음과 같다. `check_project.py`는 안전한 기본 검사를 위해 이 DB 환경변수를 제거하므로, 아래 별도 명령을 쓴다.

```sh
PYTHONPATH=tests:. python -B -m unittest -v test_student_promotion.StudentPromotionTests.test_mysql_two_requests_do_not_promote_twice test_village_assessment.VillageAssessmentTests.test_mysql_parallel_answers_advance_only_once
```

이 테스트는 테스트 DB의 테이블을 생성/삭제한다. URL 이름만 바꿔 운영 DB에 연결하거나 운영 DB로 쓰기 권한을 주면 안 된다. 새 개인 테스트 DB/서버에서 수행한다.

### 운영 반영

GitHub push/Actions는 테스트만 수행한다. 서버에 `git pull`만 실행한다고 배포되는 구조가 아니다. 비밀값·DB·instance를 통째로 덮어쓰는 SFTP 업로드도 금지한다.

일반 코드 반영의 정확한 명령은 **[DEPLOYMENT](DEPLOYMENT.md)** 한 문서로 관리한다. `git archive` → 새 private staging → `prepare_release.py` → `release_code.py` dry-run → `--apply` 순서다. DB·설정은 수정하지 않고 코드만 백업/교체/롤백한다.

과거 `release_school.py`는 DB 보정·환경·진급 unit까지 다뤘던 도구다. 일반 코드 변경에는 사용하지 않는다. 스키마/의존성/환경변수/진입점 변경은 별도 계획한다. 파일 삭제, Git에 없는 책 자료, 설치된 PPT 변환기는 DEPLOYMENT의 해당 단계를 따른다.

배포 후 로그인, 4역할 접근 범위, 부분 교회 검색, 공지, 학습상태, MP3, 그림, 서비스/타이머를 확인한다. 실제 학생의 성적을 만드는 테스트 제출은 하지 않는다. 정상 로그인 확인은 접속 기록을 남길 수 있다.

### 진급·DB 준비 명령

서비스 환경을 systemd가 안전하게 읽는 일회성 실행 예시(비밀값을 출력하지 않음):

```sh
sudo systemd-run --wait --pipe --collect -p WorkingDirectory=/var/www/voca_app -p EnvironmentFile=/etc/vicabc/school-1030.env -p Environment=VICABC_MAINTENANCE_ONLY=1 /var/www/voca_app/venv/bin/python -m flask --app wsgi promote-students --dry-run
```

학교 보조 테이블 준비가 필요할 때만 백업 후 같은 방식으로 `init-school`을 실행한다. 기존 학습 범위 재할당 옵션을 재배포 때 반복 적용하지 않는다. `promote-students`의 `--dry-run` 제거는 실제 쓰기다.

## 6. 복구와 서버 이전

- **일반 코드 배포 실패**: 새 `release_code.py`는 이전 코드만 복원하고 서비스를 시작한다. `code-.../manifest.json`, `files/`, `result.json`을 확인한다. DB·환경을 바꾸지 않는다. 과거 `release_school.py` 백업과 혼동하지 않는다.
- **수동 코드 롤백**: 점검 시간 확보 → 해당 배포 전 파일/환경만 복원 → 서비스 재시작 → 로그인/권한/미디어 확인. 새로 생긴 사용자 기록을 보존해야 하므로 예전 전체 DB로 덮어쓰지 않는다.
- **DB 손상**: 현재 DB도 먼저 격리 보존 → 별도 MySQL DB에 덤프 시험 복원 → 손상 범위·허용 손실 시점 합의 → 쓰기 중단 후 승인된 복구. `mysql ... voca_app < database.sql`을 시험 명령으로 실행하면 안 된다.
- **서버 이전**: Python 3.10/Linux, MySQL 8/utf8mb4, FFmpeg, Whisper `small`, Nginx/Gunicorn, PPT 변환 작업자 준비 → 새 전용 DB/앱 계정으로 비공개 덤프 복원 → 소스/미디어/instance 복사 → 새 환경 주입 → 격리 도메인에서 4역할·녹음·PPT·백업/진급 확인 → 쓰기 동결·최종 동기화 → DNS 전환·TLS 재발급 → 원 서버 보존.

사용자가 늘면 먼저 CPU/RAM/지연시간·실제 동시 녹음을 측정한다. 단순 읽기 트래픽과 Whisper 음성 추론 병목을 구분하고 앱/추론 작업 분리·큐를 검토한다. MySQL을 원격으로 옮기는 것만으로 음성 병목이 해결되지는 않는다. 용량 증설/DB 분리는 측정 후 결정한다.
