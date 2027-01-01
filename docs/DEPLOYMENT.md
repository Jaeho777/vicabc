# 일반 코드 배포와 롤백

대상은 **기존 VICABC 서버 한 곳**이다. 앱/DB 이전·OS 설치·스키마 변경·패키지 업그레이드는 별도 작업이다. `main` push는 자동 배포가 아니다.

## 안전장치

- `prepare_release.py`: 운영을 건드리지 않고 staging의 Python 회귀·미디어 검사, 변경 파일 해시와 원본 해시를 기록한다. JS 검사는 로컬/CI에서 수행한다.
- `release_code.py`: 기본은 **dry-run**. `--apply`만 변경한다. DB 접속·스키마 보정·환경 파일 변경을 하지 않는다.
- 같은 maintenance lock으로 백업/다른 배포와 겹치지 않는다. 검사 뒤 운영 파일이 달라지면 거부한다.
- 기존 파일 백업 → 앱 정지 → 파일별 원자적 교체 → 미디어 검사 → 시작·로그인 health check. 실패 시 이전 코드 복원. 짧은 접속 중단이 있으므로 수업 외 시간에 수행한다.
- 모델/시작 설정 변경은 거부한다. 파일 삭제는 아래의 **명시적 해시 목록**이 있을 때만 백업 후 처리한다. 의존성 설치·Nginx·렌더러 별도 설치는 자동 처리하지 않는다.

## 1. 개발 컴퓨터에서

```sh
git status --short
python scripts/check_project.py
git rev-parse HEAD
```

변경을 검토·커밋·push하고 해당 커밋의 GitHub Actions가 **모두 success**인지 확인한다. 작업 폴더 전체를 업로드하지 않는다.

전체 압축 파일은 음원 때문에 900MB가 넘는다. 느리면 바뀐 파일만 올리고 나머지는 운영 폴더에서 staging으로 복사해도 된다. 이때는 `git ls-tree -r`의 해시와 staging의 모든 파일이 같은지 확인한 뒤 다음 단계로 간다.

```sh
git archive --format=tar.gz --output=../vicabc-release.tar.gz HEAD
scp ../vicabc-release.tar.gz SERVER_USER@SERVER_HOST:/tmp/vicabc-release-UNIQUE.tar.gz
```

`SERVER_USER`, `SERVER_HOST`, `UNIQUE`는 인계받은 값과 이번 릴리스 식별자로 바꾼다. 개인 SSH 키를 사용한다. 압축 파일은 공개 소스만 담지만 기존 파일을 덮어쓰지 않게 고유 이름을 사용한다.

### 이름 변경·폐기 파일이 있을 때만

GitHub에서 검토한 **직전 운영 커밋**을 `DEPLOYED_COMMIT`에 넣고 실행한다:

```sh
python deploy/retire_manifest.py DEPLOYED_COMMIT HEAD > ../retire-manifest.json
scp ../retire-manifest.json SERVER_USER@SERVER_HOST:/tmp/vicabc-retire-UNIQUE.json
```

출력의 파일명·이전 해시를 검토한다. 아래 staging을 만든 뒤 **prepare 실행 전에** 해당 JSON을 staging의 `retire-manifest.json`으로 복사한다. 현재 서버 파일이 검토 당시 해시와 다르거나 후보에도 같은 파일이 있으면 배포를 거부한다. 단순히 디렉터리를 비교해 운영 파일을 지우지 않는다. `instance/`, 환경 파일, 미추적 운영 데이터는 삭제 대상이 아니다. 삭제 파일도 코드 백업/롤백에 포함한다.

## 2. 서버의 새 staging에서

예시의 `20261221-01`을 매번 **새 ID**로 바꾼다. 이미 있는 staging을 재사용하지 않는다.

```sh
sudo mkdir -m 700 /opt/vicabc-staging/20261221-01
sudo tar -xzf /tmp/vicabc-release-UNIQUE.tar.gz -C /opt/vicabc-staging/20261221-01
sudo /var/www/voca_app/venv/bin/python /opt/vicabc-staging/20261221-01/deploy/prepare_release.py /opt/vicabc-staging/20261221-01
sudo /var/www/voca_app/venv/bin/python /opt/vicabc-staging/20261221-01/deploy/release_code.py /opt/vicabc-staging/20261221-01
```

**`prepare_release.py`를 실행하기 전에 Git에 없는 책 자료를 staging에 넣는다.** 서버에 이미 있는 파일과 같으면 배포 목록에서 저절로 빠진다. 이 자료를 바꾸지 않은 배포라면 운영 폴더의 것을 복사한다.

```sh
sudo cp -r /var/www/voca_app/app/static/site/img /opt/vicabc-staging/20261221-01/app/static/site/
sudo cp /var/www/voca_app/app/data/bible_story_lessons.json /opt/vicabc-staging/20261221-01/app/data/
```

새로 바꾼 자료라면 개발 컴퓨터에서 `scp`로 올린다. Mac에서 `tar`로 묶을 때는 `COPYFILE_DISABLE=1`을 붙여 `._` 파일이 섞이지 않게 한다.

마지막 출력은 `dry_run: true`와 변경/폐기 파일 목록이다. 필요한 파일만 있는지, 테스트/CI/미디어 검사가 성공했는지 확인한다. 새 모델 컬럼이나 `requirements*` 변경이 있다면 **이 절차를 그대로 실행하면 안 된다**. 자동 설치/마이그레이션을 해주지 않는다.

기존 `deploy/release_school.py`는 과거의 명시적 스키마 보정용이다. 일반 디자인/JS/라우트 수정 때 실행하지 않는다. VOCA 전용 `release_voca_audio.py`도 과거 릴리스 도구로 보존되어 있다.

## 3. 실제 반영과 확인

```sh
sudo /var/www/voca_app/venv/bin/python /opt/vicabc-staging/20261221-01/deploy/release_code.py /opt/vicabc-staging/20261221-01 --apply
sudo systemctl is-active voca_app nginx mysql
curl -I https://www.vicabc.kr/auth/login
```

출력의 `backup` 경로와 Git 커밋을 릴리스 기록에 적는다. 코드 백업은 `/opt/vicabc-backups/code-...`이며 **DB 백업이 아니다**. 로그인 200 외에 변경된 화면·관리 권한·검색·공통 MP3·PPT를 확인한다. 학생의 실제 시험을 대신 제출하지 않는다. 필요하면 권한이 있는 담당자의 정상 로그인을 사용한다.

매일 생성되는 전체 암호화 백업과 별도로 코드 롤백 자료가 남는다. 배포 도구가 `scripts/`나 `deploy/`를 복사해도 systemd unit/설치된 PPT 렌더러를 자동으로 갱신하지 않는다.

### PPT 변환기를 고쳤을 때

`scripts/render_notice_preview.py`는 `/opt/vicabc-preview/`에 따로 설치된 사본이 실제로 쓰인다. 이 파일이 배포 목록에 있으면 **배포 직후 바로** 사본도 바꾼다. 두 파일이 다르면 다음 03:10 백업의 복원 시험이 실패한다.

```sh
sudo cp -p /opt/vicabc-preview/render_notice_preview.py /opt/vicabc-backups/render_notice_preview.before-UNIQUE.py
sudo install -o root -g root -m 0644 /var/www/voca_app/scripts/render_notice_preview.py /opt/vicabc-preview/render_notice_preview.py
sha256sum /var/www/voca_app/scripts/render_notice_preview.py /opt/vicabc-preview/render_notice_preview.py
```

두 해시가 같아야 한다. 코드를 롤백하면 이 사본도 이전 파일로 되돌린다.

### 배포 기록

| 날짜(KST) | 커밋 | 내용 | 코드 백업 |
| --- | --- | --- | --- |
| 2026-12-21 | `f7a20f2` | 코드 정리 | `code-20261221T044533Z-xpt6zsdp` |
| 2026-12-31 09:22 | `dfec07b` | [새 디자인](history/2026-12-31-site-redesign.md). 변경 406개, 폐기 9개. PPT 변환기도 교체 | `code-20261231T002218Z-csc_g4bt` |
| 2027-01-01 15:46 | `00f5b30` | 교회·교사·학생 관리(`/school/`) 새 디자인, 옛 메뉴의 “인증” 제거. 변경 35개, 폐기 6개 | `code-20270101T064607Z-m9ahzuhi` |

## 4. 수동 코드 롤백

배포 실패 시 자동 복원이 먼저 실행된다. 나중에 기능 이상을 발견하면 **해당 배포의 `code-...` 경로**로 아래를 실행한다. 후속 배포나 수동 수정으로 파일이 달라졌으면 덮어쓰지 않고 거부한다.

```sh
sudo /var/www/voca_app/venv/bin/python /var/www/voca_app/deploy/release_code.py /opt/vicabc-backups/code-실제경로 --rollback
sudo /var/www/voca_app/venv/bin/python /var/www/voca_app/deploy/release_code.py /opt/vicabc-backups/code-실제경로 --rollback --apply
```

`result.json`의 `rolled-back`과 로그인 화면을 확인한다. 코드 문제를 해결하려고 전체 DB를 이전 시점으로 복원하면 새 학생 기록이 사라질 수 있다. **코드 롤백과 데이터 복원은 별개**이며 데이터 복원은 [RECOVERY](RECOVERY.md)를 따른다.

`rollback-failed`이면 반복 적용하지 말고 해당 백업/로그를 보존한 뒤 `systemctl status`, 디스크, 파일 권한을 점검한다. 운영 데이터를 초기화하지 않는다.
