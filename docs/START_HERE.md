# 인수자는 여기부터

대상: **VICABC 영어 학습 사이트** · 기준일: 2026-12-31

[운영 사이트](https://www.vicabc.kr/) · [GitHub](https://github.com/Jaeho777/vicabc)

## 미팅에서 전달할 설명

> 현재 서비스는 Moodle이 아니라 Python/Flask로 만든 영어 학습 사이트입니다. 외부 Ubuntu 서버에서 Nginx·Gunicorn·MySQL로 운영하므로 개발 노트북과 관계없이 접속됩니다. GitHub에는 코드·교육 미디어·테스트가 있고(책 그림과 책 자료 일부는 제외), 학생 계정과 학습 기록은 운영 MySQL에 있습니다. 개발은 아래의 더미 DB로 시작하고, 운영 반영은 테스트 후 별도 배포합니다. DB·공지 원본·환경 설정은 암호화 백업으로 별도 인계합니다.

## 받는 것과 여는 순서

| 받는 것 | 내용 | 먼저 할 일 |
| --- | --- | --- |
| GitHub 또는 `vicabc-source-커밋.zip` | 코드·테스트·완성 MP3/그림·문서. 운영 DB/비밀번호 없음 | VS Code에서 README와 `app/`가 함께 있는 폴더 열기 |
| 비공개 복구 폴더 | 암호화 DB/파일 백업·복구 증거·DB 조회 계정 | 지정 인수자에게만 전달. 공개 저장소/단체방 업로드 금지 |
| Git에 없는 책 자료 | 새 화면의 그림 200개, Story 새 기능의 책 자료 파일 1개 | 서버나 이전 담당자에게서 복사. [받는 방법](MEDIA.md#git에-없는-자료) |
| `recovery.agekey` | 백업 복호화 개인키 | 백업과 별도 안전 채널/저장소로 전달, 수령 확인 |
| 계정 권한 | GitHub 쓰기/소유권, SSH, 사이트 관리자, 호스팅·도메인 | 아래 수락표를 실제 담당자와 완료 |

ZIP은 `HANDOFF-MANIFEST.json`에 파일별 해시·Git 커밋을 포함하며 옆의 `.json`은 ZIP 전체 해시다. 버전 관리는 ZIP을 계속 주고받는 대신 GitHub를 사용한다.

## 로컬 개발 시작

새 웹 개발은 Python **3.12**, Node.js **22**, Git으로 시작한다. 3.10 검사는 기존 운영/복원 호환성 확인용이다. 개발은 macOS 또는 Linux에서 진행한다. **Windows는 WSL2 Ubuntu 안에서 실행한다.** 현재 코드에 Unix 전용 `fcntl`/`pwd` 의존성이 있어 Windows 네이티브 Python으로는 시작/전체 검사되지 않는다. 운영·복원 명령은 Ubuntu용이다.

```sh
git clone https://github.com/Jaeho777/vicabc.git
cd vicabc
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements-dev.txt
python scripts/preview_school.py
```

브라우저: **http://127.0.0.1:8097/__preview__/** → 학생/교사/교회 관리자/전체 관리자 선택.

- Windows는 [Microsoft WSL 설치 안내](https://learn.microsoft.com/windows/wsl/install)에 따라 Ubuntu를 설치한 후 **Ubuntu 터미널 안에서 위 명령**을 실행한다. VS Code도 WSL 원격 창에서 저장소를 연다. Ubuntu 22.04의 Python 3.10을 쓰면 `python3.12` 대신 `python3.10`을 입력한다. Windows 실물 환경에서의 실행 확인은 인수자가 수행한다.
- 임시 SQLite와 가상 사용자만 생성한다. 운영 DB·Google 키·결제 계정은 필요 없다.
- 더미 Bible 문장과 실제 운영 교재 DB는 다르다. 시연은 운영 데이터 복제본이 아니다.
- MP3 듣기는 된다. 마이크 채점은 기본으로 가짜 응답을 쓰며, Whisper를 따로 설치하면 Mac에서도 진짜로 채점한다([도구 안내](../scripts/README.md)). PPT 실제 변환은 Linux 환경이 필요하다.
- 새 화면의 그림이 비어 보이면 위 표의 "Git에 없는 책 자료"가 없는 것이다. 고장이 아니다.

다른 터미널에서 같은 가상환경을 켜고:

```sh
python scripts/check_project.py
```

의존성·Python·JavaScript·교육 미디어 검사가 모두 성공해야 한다. MySQL 동시성 2개는 기본 SQLite 검사에서 제외되며, 이 사실을 숨기지 않는다. 사이트 시연 포트와 운영 사이트를 혼동하지 않는다.

## 이후의 작업 안내

| 할 일 | 따라갈 문서 |
| --- | --- |
| 어디를 수정하는가 / DB 구조 / 기능 한계 | [DEVELOPMENT](DEVELOPMENT.md), [HANDOFF](HANDOFF.md) |
| 서버 접속·DB GUI 연결·장애 확인 | [OPERATIONS 1–3](OPERATIONS.md) |
| 일반 코드 배포·롤백 | [DEPLOYMENT](DEPLOYMENT.md) — 기본은 미리 검사, `--apply`만 실제 반영 |
| 백업 복호화·격리 복원·서버 이사 | [RECOVERY](RECOVERY.md) |
| 무엇을 확인했나 | [점검 기록](VERIFICATION.md) |
| 화면을 왜 이렇게 바꿨나 / 남은 일 | [리뉴얼 전 과정](history/2026-12-31-site-redesign.md) |

## 미팅 종료 전 수락표 — 문서만 넘기고 완료로 처리하지 않기

- [ ] 후임자가 자신의 컴퓨터에서 더미 사이트를 실행하고 4역할 화면을 확인했다.
- [ ] GitHub 초대를 수락하고 자신의 브랜치를 push할 수 있다. 완전 이관이면 기관/후임자 소유 저장소로 transfer를 완료한다.
- [ ] 후임자의 **개인 SSH 공개키**로 서버 로그인, `systemctl is-active voca_app nginx mysql`을 확인했다.
- [ ] DB 조회 계정으로 SSH 터널 연결·읽기 쿼리를 실행했다. 조회 비밀번호는 비공개 문서에 있다.
- [ ] 자신의 사이트 전체관리자 권한으로 로그인했다. 공용 시연 최고권한은 검토·회수했다.
- [ ] 암호화 백업 해시와 복구 키 수령을 확인하고 [격리 복원 절차](RECOVERY.md)를 수행할 담당자를 지정했다.
- [ ] 실제 서버 계약/요금·도메인 등록/갱신 계정·**현재 Cloudflare DNS 계정**의 소유자와 담당자 이름을 적었다. 과거 Cafe24 연결 설명만으로 관리처를 추정하지 않는다. SSH 접속만으로 계약 권한이 이전되지 않는다.
- [ ] 외부 자동 백업 저장소와 장애 알림 수신자를 지정했다. 현재는 서버 내 일일 백업 + 인계 시 외부 사본이다.
- [ ] 새 담당자 접속 확인 후 기존 공유 비밀번호 교체·개인 키 제거/회수 순서를 정했다. 접속 확보 전에 옛 계정을 막지 않는다.

새 담당자 GitHub 아이디·SSH 공개키·계약 소유자 정보가 없으면 그 권한 이전은 완료할 수 없다. 이 항목은 개발자가 다시 설명해 줄 일이 아니라 **미팅에서 소유자와 인수자가 결정·수락해야 할 업무**다.
