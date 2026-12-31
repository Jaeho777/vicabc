# 백업·복원 인수인계

기준: 2026-12-31. 대상은 Flask 영어 사이트 `/var/www/voca_app`와 MySQL `voca_app`이다. 같은 서버의 다른 사이트/DB는 대상이 아니다. **이 문서의 복원 검사는 운영 DB를 덮어쓰지 않는다.**

정리된 코드 `f7a20f2` 배포 후 **12/21 13:46 KST 전체 백업**의 실제 복원 성공을 확인했다. 25테이블·50계정·4,847파일, 로그인/권한·Whisper·PPT 4장 변환 통과. 웹 쓰기 중단은 **2.314초**였으며, 앞선 03:10 정기 백업은 **31.729초**였다. 고정 중단 시간으로 보장하지 않는다. [최신 점검](VERIFICATION.md).

## 자동 백업

| 항목 | 설정 |
| --- | --- |
| 일정 | 매일 한국 시간 03:10, `vicabc-backup.timer`, 서버가 꺼져 있었으면 catch-up |
| 위치 | `/opt/vicabc-backups/scheduled-v1/`, root 전용 디렉터리 0700/파일 0600 |
| 파일 | `daily-v1-UTC시각.tar.gz.age`, 해당 `.json`, `last-success.json` |
| 암호화 | age 1.4.0 공개 수신자 암호화. 서버에는 공개키만 있고 복호화 개인키는 없음 |
| 보관 | 성공한 자체 형식 백업 최근 7개. 기존 수동/원본 백업은 삭제하지 않음 |
| 포함 | 전체 DB, 소스·교육 미디어·공지 원본/캐시, 환경·관련 systemd/Nginx/AppArmor 설정, 원본 교재, Whisper 모델, PPT 복구 시험 자료 |
| 제외 | 가상환경, Git 내부, 로그, TLS 개인키, 복호화 개인키. TLS는 새 서버에서 재발급 |
| 일관성 | 사전 파일 복사 → 웹 쓰기 일시 중지 → 전체 DB 지문/덤프/최종 파일 동기화 → 지문 재확인 → 웹 복귀 |
| 승인 조건 | 격리 MySQL에 **실제 복원**, 전체 테이블 지문·파일 해시·로그인/권한·Whisper 추론·PPT 변환 검사를 통과한 원본 묶음만 암호화·성공 처리 |
| 실패 | 이전 성공 백업 유지. 15분 뒤 재시도, 2시간 내 최대 3회 시작. 성공으로 오인하지 말고 로그 확인 |
| 보호 | 배포와 같은 maintenance lock, 여유 공간 16GiB 미만 중단, 종료 시 웹 복귀용 `ExecStopPost` |

백업 중에는 짧은 웹 중단이 있다. 웹 복귀 후 압축·복원 시험을 진행하므로 전체 작업 시간과 중단 시간은 다르다. 보관 기준은 ‘7일 보장’이 아니라 **최근 성공 7개**다. 백업 실패를 휴대폰/이메일로 자동 통보하는 외부 알림은 아직 없다.

첫 정기 서비스 실제 실행도 성공했다. 쓰기 중단 2.353초, 25테이블·49계정·3,119파일 복원 확인, Whisper 추론·PPT 4장 변환 통과. [검사 JSON](verification/recovery-daily-20261214.json)은 생성 당시 상태이며 이후 외부 복사 여부는 별도 전달 기록을 확인한다.

```sh
sudo systemctl is-active vicabc-backup.timer
sudo systemctl list-timers vicabc-backup.timer --no-pager
sudo systemctl status vicabc-backup.service --no-pager
sudo journalctl -u vicabc-backup.service -n 60 --no-pager
sudo cat /opt/vicabc-backups/scheduled-v1/last-success.json
```

`Type=oneshot`이므로 정상 종료 후 서비스 자체가 `inactive/dead`인 것은 정상이다. `Result=success`, 최근 성공 시각, `restore_tested: true`, `restore.success: true`를 함께 확인한다. 운영자가 수동 실행하면 웹 중단이 발생하므로 수업 중에는 실행하지 않는다.

## 수동 백업 정리

가입 화면의 개인정보 안내문은 **백업 사본을 최대 30일 안에 파기한다**고 알린다. 매일 백업은 최근 7개만 남아 저절로 지켜진다. 아래는 사람이 정리해야 한다.

- 작업 전에 만든 DB 덤프: `/opt/vicabc-backups/*/database.sql` 등. 한 달에 한 번 30일이 지난 것을 찾아 지운다. 같은 폴더의 코드·설정 백업은 남겨도 되지만 비밀값이 있을 수 있으니 서버 밖으로 옮기지 않는다.
- 실패한 복원 시험 폴더: `/opt/vicabc-restore-drills/drill-*`. 성공하면 저절로 지워지고 **실패한 날에만** 남는다. 암호화되지 않은 회원 정보가 있으니 원인을 본 뒤 지운다.
- 개인 컴퓨터에 받아 둔 암호화 백업도 같은 기준으로 지운다.

목록만 보는 명령:

```sh
sudo find /opt/vicabc-backups /opt/vicabc-staging \( -name '*.sql' -o -name '*.sql.gz' \) -mtime +30 -ls
sudo ls -la /opt/vicabc-restore-drills
```

삭제는 되돌릴 수 없다. 목록과 내용을 확인하고 한 파일씩 이름을 적어 지운다. `scheduled-v1/`은 건드리지 않는다. 마지막 정리: 2026-12-31(덤프 11개, 실패한 시험 폴더 3개).

## 복구용 키·외부 사본

이 개발 컴퓨터의 비공개 전달 폴더는 `~/Documents/VICABC-private-handoff/`다. 암호화 백업, `recovery.agekey`, 도구, 체크섬/검사 기록을 포함한다. 폴더 0700·파일 0600이며 GitHub/공개 ZIP에 포함하지 않는다. **개인키를 잃으면 서버의 공개키만으로는 복호화할 수 없다.** 암호화 백업과 키를 독립된 안전 장소에도 나누어 전달한다.

2026-12-14에 서버 밖 이 컴퓨터로 암호화 사본을 복사하고, 체크섬 일치 → 실제 복호화 → 서버의 별도 시험 공간으로 재전송 → 복원 검사를 수행했다. 이는 **한 번의 외부 사본 확인**이며 클라우드 자동 외부 백업이 아니다. 매일 서버 내부에 생기는 새 백업은 자동으로 이 컴퓨터에 내려오지 않는다. 후임자의 기존 외부 저장소/접근 권한이 정해져야 외부 자동 복사를 연결할 수 있다.

12/21에는 정리 코드 반영 후 **13:46 백업 `daily-v1-20261221T044652Z.tar.gz.age`**을 외부 복사하고 실제 복호화했다. 암호화 파일 크기·해시와 평문 tar.gz 해시가 각각 서버 원본·실제 복원 시험 원본과 일치했고 gzip 검사도 통과했다. 시험용 평문은 삭제했다. 비공개 폴더의 `00-비공개자료-읽어주세요.md`, `RESTORE_PROOF-20261221.json`이 최신 전달 안내다. 이 추가 확인을 별도 VM 전환이나 자동 외부 백업 구축으로 설명하지 않는다. 백업 이후의 증빙 문서 변경은 최종 ZIP/Git 커밋을 함께 보관한다.

서버 백업 영수증의 `off_host_copy_verified: false`는 생성 당시 값이다. 이후 외부 복사·복호화 성공은 별도 `LATEST_OFFHOST_RECEIPT.json`으로 증명하며 원래 서버 영수증을 고쳐 쓰지 않는다. 최근 성공 7개 정책으로 서버에서 순환 삭제된 12/14 사본은 이번 노트북 비공개 폴더에도 남아 있다.

비공개 전달 폴더의 **`LATEST_BACKUP.json`·`LATEST_OFFHOST_RECEIPT.json`·`RESTORE_PROOF-20261221.json`**을 먼저 확인한다. 기존 `SHA256SUMS`·`RESTORE_PROOF.json`은 12/14 과거 사본의 기록이다. 복호화 예시에서 파일명은 최신 전달 영수증에 나온 실제 파일명으로 대체한다. 복호화 결과는 개인정보와 비밀값을 포함하므로 공개 폴더에 두지 않는다.

```sh
umask 077
shasum -a 256 BACKUP.tar.gz.age
age --version  # 1.4.0 이상; 이번 키는 post-quantum 수신자 형식
age --decrypt -i recovery.agekey -o /비공개/새경로/restore.tar.gz BACKUP.tar.gz.age
```

복호화 개인키를 복원 시험 서버에 올릴 필요는 없다. 로컬에서 복호화한 묶음을 비공개 SSH로 시험 공간에 전달한다. 생성한 평문 사본은 검사 후 삭제하고 암호화 원본과 개인키는 보존한다.

## 격리 복원 재검사

현재 검증 대상은 **Ubuntu 22.04 / CPython 3.10 / Linux x86_64 / MySQL 8.0.46 / CPU 추론**이다. 새 Python 가상환경을 만들고 `deploy/requirements-recovery.txt`를 설치했다. 운영 venv를 복사하지 않았다. PyTorch CPU wheel 2.2.2는 공식 배포 URL과 SHA-256을 고정했다. `pip check`와 웹 회귀 검사를 수행한다.

현재 서버의 준비된 검사 환경:

```sh
sudo /opt/vicabc-recovery-runtime/venv/bin/python -m pip check
sudo /opt/vicabc-recovery-runtime/venv/bin/python -B /var/www/voca_app/scripts/restore_drill.py /비공개/restore.tar.gz
```

검사 스크립트는 `/opt/vicabc-restore-drills/drill-무작위/` 안에 새 MySQL datadir/socket을 만들고 TCP/mysqlx를 끈다. 실제 socket·datadir·networking 설정을 확인한 후 그 DB에만 덤프를 넣는다. 비밀번호 없는 시험 MySQL은 root/mysql만 접근 가능한 이 경로 안에서만 잠시 실행된다. 운영 `mysql.service`를 중지하거나 운영 DB를 초기화하지 않는다.

- 전체 테이블의 전체 행 지문, 계정 비밀번호 해시 보존, 묶음 전체 파일 SHA-256 확인.
- 복원된 실제 관리자/총관리자 교사/학생의 접근 범위 확인. 일반교사 실계정이 없는 경우 그 역할을 검사했다고 주장하지 않는다.
- 임시 복원 DB에만 시험 계정을 만들어 CSRF 포함 비밀번호 로그인 확인. 실사용자 비밀번호를 바꾸지 않는다.
- 복원 묶음의 Whisper `small` 모델과 고정 미리 듣기 문장으로 실제 음성인식 실행. 단일 단어 ASR을 발음 정확도의 판정 기준으로 쓰지 않는다.
- 복원 묶음의 샘플 PPTX를 비권한 격리 변환기로 실제 PNG 렌더링. 운영 공지/학생 기록에는 시험 데이터를 넣지 않는다.
- 성공 시 시험 MySQL을 종료하고 해당 임시 복원 폴더 삭제. 실패 시 비공개 진단 폴더를 보존한다. 공개해도 되는 요약 JSON은 `reports/`에 남긴다.

Ubuntu AppArmor는 끄지 않는다. `deploy/install_recovery_permissions.py`는 기존 MySQL local 규칙을 백업하고 **시험 폴더만** 허용하는 블록을 추가·reload한다. 기존 다른 규칙을 교체하거나 운영 MySQL을 재시작하지 않는다.

## 새 서버를 마련했을 때

이전 작업 전용 서버에서 먼저 수행하며 현재 운영 서버에 일괄 설치/복원하지 않는다.

1. Ubuntu 22.04 x86_64, Python 3.10/venv, MySQL 8/utf8mb4, FFmpeg, LibreOffice, Poppler, Nginx를 준비한다. 이 자료가 OS 전체 디스크 이미지나 무설정 원클릭 서버 생성기를 대신하지는 않는다.
2. GitHub에서 소스를 받고 새 venv에 `deploy/requirements-recovery.txt`를 설치한다. 기본 웹 전용 개발은 `requirements-web.txt`로 충분하지만 실제 음성인식에는 모델·FFmpeg가 필요하다.
3. [PPT 설치 절차](features/notice-attachments.md)에 따라 `vicpreview` 비권한 사용자/렌더러를 설치한다. 원래 서버의 root 웹 실행 구조를 검토하지 않고 다른 권한으로 바꾸면 PPT 변환이 실패할 수 있다.
4. age 1.4 이상을 공식 릴리스에서 검증·설치하고 개인키는 서버에 남기지 않는다. 비공개 복원 묶음을 먼저 위 격리 검사에 통과시킨다. AppArmor가 있으면 좁은 시험 경로 권한을 설치한다.
5. 새 운영 전용 DB/앱 계정을 별도로 준비한다. 승인된 점검 시간·손실 허용 시점을 합의한 뒤에만 그 새 DB에 데이터를 넣는다. 환경 파일·첨부 경로·모델 캐시·Nginx 도메인은 새 서버에 맞춘다.
6. 새 서버에서 로그인/권한/음성/PPT/진급/백업을 확인 → 원 서버 쓰기 중단·최종 동기화 → DNS/TLS 전환. 원 서버/이전 백업은 검증 완료 전 삭제하지 않는다.

**검증 한계:** 같은 물리 서버의 별도 MySQL + 새 venv에서 실제 데이터 복구를 시험한 것이다. 완전히 빈 별도 VM에서 DNS/TLS까지 옮긴 재해 전환, 20~50명 동시 녹음, Windows/iPhone/Android 실기기 검사는 별도다. 외부 저장소·후임자 GitHub/SSH·도메인 소유권 이전도 담당자의 정보와 권한이 필요하다.
