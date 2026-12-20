# 문서 안내

현재 기준일: 2026-12-21. **새 인수자는 START_HERE부터** 읽는다. 아래 현재 문서와 날짜별 과거 기록을 구분한다.

| 목적 | 먼저 읽을 문서 |
| --- | --- |
| 인계 미팅·수락표·첫 실행 | [START_HERE](START_HERE.md) |
| 코드 구조·DB 관계·개발 규칙·기술 부채 | [DEVELOPMENT](DEVELOPMENT.md) |
| 일반 코드 배포·롤백 명령 | [DEPLOYMENT](DEPLOYMENT.md) |
| 이번 실제 서버·개발·복구 검사 | [HANDOFF_REVIEW_20261221](HANDOFF_REVIEW_20261221.md) |
| 처음 개발 시작 | [루트 README](../README.md) |
| 기능·권한·한계·인계 체크리스트 | [HANDOFF](HANDOFF.md) |
| VOCA 기기 공통 음성·반복 재생 비용·새 음원 생성 시 주의 | [HANDOFF — VOCA 재생과 비용](HANDOFF.md#voca-재생과-비용) |
| SSH·DB·백업·배포·복구 | [OPERATIONS](OPERATIONS.md) |
| 일일 암호화 백업·외부 사본·실제 복원 검사 | [RECOVERY](RECOVERY.md) |
| 과거 점검 결과·당시 잔여 위험 | [AUDIT_20261214](AUDIT_20261214.md) — 최신 점검과 구분 |
| MP3·Bible 그림 변경/재생성 | [MEDIA_1208_RELEASE](MEDIA_1208_RELEASE.md) |
| 최신 VOCA Google Neural2 전체 800단어·운영·재생성·복구 | [VOCA_GOOGLE_20261215](VOCA_GOOGLE_20261215.md) |
| 보존된 이전 실제 녹음·출처·재빌드 | [VOCA_AUDIO_20261214](VOCA_AUDIO_20261214.md) |
| Qwen TTS 시범 — 사용자 평가 미채택, 운영 적용 금지 | [VOCA_TTS_PILOT_20261214](VOCA_TTS_PILOT_20261214.md) |
| Google Neural2 무료 사용 검토·최초 3단어 승인 이력 | [GOOGLE_TTS_FREE_CHECK](GOOGLE_TTS_FREE_CHECK.md) |
| PPT 첨부·격리 뷰어 | [NOTICE_ATTACHMENTS](NOTICE_ATTACHMENTS.md) |
| 이름 변경 | [PROFILE_AND_NAVIGATION](PROFILE_AND_NAVIGATION.md) |

## 과거 기록 — 최신 사용 설명서 아님

학습 UI는 잔디형 → 퍼센트 바 → 학년별 과 박스로 변경됐다. 예전 문서의 ‘진행률’·‘설정 탭’·‘아이디 검색 등록’·‘운영 미반영’은 해당 날짜의 상태다.

- [10/30 기획](SCHOOL_1030.md), [11/02 첫 배포](SCHOOL_1030_DEPLOYMENT.md)
- [11/09 시안](SCHOOL_1109_LOCAL_REVIEW.md), [11/16 검토](SCHOOL_1116_LOCAL_REVIEW.md), [당시 진행률](SCHOOL_1116_PROGRESS_UI.md)
- [11/19 요청](SCHOOL_1119_LOCAL_REVIEW.md), [11/23 진급·평가 배포](SCHOOL_1123_RELEASE.md)
- [11/24 계정 등록·표시명](SCHOOL_1124_RELEASE.md), [12/07 검색·학년 조회·관리 UI](SCHOOL_1207_RELEASE.md)

과거 `../outputs/...` 캡처 링크는 개발 컴퓨터 외부 폴더를 가리키므로 clone에 포함되지 않는다. 최신 화면은 로컬 시연으로 재현한다. 캡처 스크립트의 Playwright 경로는 해당 개발 환경용이며 현재 운영의 필수 의존성이 아니다.
