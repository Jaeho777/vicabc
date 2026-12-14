# 서버·DB·배포·백업·복구

2026-12-14 기준. 담당자의 승인·SSH 권한이 전제다. 실제 비밀번호는 이 문서에 없다. 아래 서버 명령은 `/var/www/voca_app`의 기존 영어 사이트 대상이며 다른 사이트를 지우거나 초기화하지 않는다.

## 1. 서버 상태와 장애 확인

운영 서버 주소는 도메인 소유자가 관리하는 DNS에서 확인한다. 개별 SSH 키/사용자를 발급받는 것을 원칙으로 한다. 기존 서버는 root 접속이 사용되고 있어 전환이 필요하다.

```sh
ssh <서버사용자>@<서버주소>
sudo systemctl is-active voca_app nginx mysql vicabc-promote-students.timer
sudo systemctl status voca_app --no-pager
sudo journalctl -u voca_app -n 100 --no-pager
sudo systemctl list-timers vicabc-promote-students.timer --no-pager
df -h /
free -h
curl -I https://www.vicabc.kr/auth/login
```

로그에는 요청/개인정보가 섞일 수 있다. 원문을 공개 issue에 붙이지 않는다. 비로그인 홈 `/`의 302 로그인 이동은 정상이며 로그인 페이지 200으로 판단한다.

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

서버 담당자가 조회 전용 계정을 별도로 만든다. 운영 DB는 현재 root 연결을 사용 중이므로 전용 앱 계정 전환도 남은 작업이다. 문서의 예시 계정이 이미 발급돼 있다고 간주하지 않는다.

로컬 터미널에서 SSH 터널:

```sh
ssh -N -L 127.0.0.1:3307:127.0.0.1:3306 <서버사용자>@<서버주소>
```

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
python -B -m unittest discover -s tests
node --test tests/test_speech_player.mjs
python scripts/verify_media.py
```

MySQL 동시성 검사는 **폐기 가능한 별도 DB** 이름이 `vicabc_test_`로 시작해야 한다. 새 DB를 만든 뒤 테스트 프로세스에만 `VICABC_TEST_DATABASE_URI`를 주입한다. 운영 `voca_app`에 연결하면 안 된다. 기본 SQLite 검사에서 해당 2개는 skip된다. 이번 최신 점검에서 MySQL 통합 검사를 새로 실행하지는 않았다.

### 운영 반영

GitHub push/Actions는 테스트만 수행한다. 서버에 `git pull`만 실행한다고 배포되는 구조가 아니다. 비밀값·DB·instance를 통째로 덮어쓰는 SFTP 업로드도 금지한다.

1. 변경을 검토·커밋하고 CI 통과를 확인한다. 의존성/스키마/환경변수 변경은 별도 계획한다.
2. 서버 root 전용 `/opt/vicabc-staging/RELEASE_ID`를 0700으로 만든다. **최신 Git commit의 전체 `git archive`**를 이 폴더에만 해제한다. 경로 `RELEASE_ID`는 매번 새로 정한다. 운영 폴더에는 해제하지 않는다.
3. 서버의 Python으로 신규 staging 트리의 격리 검사와 변경 패키지를 만든다.

```sh
sudo /var/www/voca_app/venv/bin/python /opt/vicabc-staging/RELEASE_ID/deploy/prepare_release.py /opt/vicabc-staging/RELEASE_ID
```

4. `server-manifest.json`의 **변경 경로·파일 수**를 검토한다. 전체 테스트 결과·미디어 무결성·원본 해시가 맞는지 확인한다. JS는 개발/CI에서 별도로 검사한다.
5. 공지한 점검 시간에 같은 staging의 최신 안전 배포기를 실행한다.

```sh
sudo /var/www/voca_app/venv/bin/python /opt/vicabc-staging/RELEASE_ID/deploy/release_school.py /opt/vicabc-staging/RELEASE_ID
```

배포기는 파일별 기존 SHA-256 또는 ‘없어야 함(null)’을 검증한다. 누락된 guard·사라진 원본·새 파일 충돌·패키지와 staging 내용 불일치를 거부한다. 코드/환경/DB 백업 → 짧은 서비스 중지 → 변경 파일 복사 → `init-school`/진급 dry-run → 기존 테이블 행 지문 보존 확인 → 재시작·로그인 상태 검사 → 진급 타이머 확인 순서다.

12/14 후속 음성·검색 안내 변경은 이 사전검사·guard 배포 절차로 운영 반영했다. 배포와 정기 백업은 같은 `/run/lock/vicabc-maintenance.lock`을 사용해 겹치지 않는다. `prepare_release.py`는 staging 준비만 하고 운영 파일·DB는 변경하지 않는다.

제약: 삭제·진입점 변경·pip 설치·Nginx 변경·기존 DB 데이터 보정은 자동 처리하지 않는다. 별도 검토한다. 의미 있는 데이터 변경이 있으면 기존 테이블 지문 보존 검사에서 거부하는 것이 정상이다. 이 검사를 끄는 대신 전용 보정 절차를 사용한다.

배포 후 로그인, 4역할 접근 범위, 부분 교회 검색, 공지, 학습상태, MP3, 그림, 서비스/타이머를 확인한다. 실제 학생의 성적을 만드는 테스트 제출은 하지 않는다. 정상 로그인 확인은 접속 기록을 남길 수 있다.

### 진급·DB 준비 명령

서비스 환경을 systemd가 안전하게 읽는 일회성 실행 예시(비밀값을 출력하지 않음):

```sh
sudo systemd-run --wait --pipe --collect -p WorkingDirectory=/var/www/voca_app -p EnvironmentFile=/etc/vicabc/school-1030.env -p Environment=VICABC_MAINTENANCE_ONLY=1 /var/www/voca_app/venv/bin/python -m flask --app wsgi promote-students --dry-run
```

학교 보조 테이블 준비가 필요할 때만 백업 후 같은 방식으로 `init-school`을 실행한다. 기존 학습 범위 재할당 옵션을 재배포 때 반복 적용하지 않는다. `promote-students`의 `--dry-run` 제거는 실제 쓰기다.

## 6. 복구와 서버 이전

- **코드 배포 실패**: 배포기가 이전 코드/환경을 자동 복원하고 서비스를 시작한다. 백업의 `release-files.json`, `files/`, `environment.before`, `result.json` 및 로그를 비공개로 확인한다. 신규 보조 테이블은 삭제하지 않는다.
- **수동 코드 롤백**: 점검 시간 확보 → 해당 배포 전 파일/환경만 복원 → 서비스 재시작 → 로그인/권한/미디어 확인. 새로 생긴 사용자 기록을 보존해야 하므로 예전 전체 DB로 덮어쓰지 않는다.
- **DB 손상**: 현재 DB도 먼저 격리 보존 → 별도 MySQL DB에 덤프 시험 복원 → 손상 범위·허용 손실 시점 합의 → 쓰기 중단 후 승인된 복구. `mysql ... voca_app < database.sql`을 시험 명령으로 실행하면 안 된다.
- **서버 이전**: Python 3.10/Linux, MySQL 8/utf8mb4, FFmpeg, Whisper `small`, Nginx/Gunicorn, PPT 변환 작업자 준비 → 새 전용 DB/앱 계정으로 비공개 덤프 복원 → 소스/미디어/instance 복사 → 새 환경 주입 → 격리 도메인에서 4역할·녹음·PPT·백업/진급 확인 → 쓰기 동결·최종 동기화 → DNS 전환·TLS 재발급 → 원 서버 보존.

사용자가 늘면 먼저 CPU/RAM/지연시간·실제 동시 녹음을 측정한다. 단순 읽기 트래픽과 Whisper 음성 추론 병목을 구분하고 앱/추론 작업 분리·큐를 검토한다. MySQL을 원격으로 옮기는 것만으로 음성 병목이 해결되지는 않는다. 용량 증설/DB 분리는 측정 후 결정한다.
