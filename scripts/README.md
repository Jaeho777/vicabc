# 개발·운영 도구

프로젝트 루트에서 실행한다. 새 개발자는 아래 **일상 도구 5개만 먼저** 사용한다. 운영 자격증명을 개발 셸에 넣지 않는다.

| 일상 작업 | 명령 / 역할 |
| --- | --- |
| 격리 로컬 웹 | `python scripts/preview_school.py` — 임시 SQLite, 합성 계정, 127.0.0.1 전용. `outputs/story-lessons.json`(Git 제외)이 있으면 Story에 실제 문장을 쓴다. Whisper가 있는 환경(예: `.venv-speech`, 서버와 같은 `openai-whisper==20240930`, `torch==2.2.2`, `numpy==1.26.4`와 `ffmpeg`)으로 실행하면 말하기를 진짜로 채점한다. 가짜 응답은 `/__preview__/`에서 고른다 |
| 회귀·정적 검사 | `python scripts/check_project.py` — Python/Node·미디어·Ruff 검사, 운영 DB 환경변수 제거 |
| 이전·새 화면 비교 | `python scripts/compare_previews.py` — 로컬 시연 두 개(8097 새 화면, 8098 이전 화면)를 역할별로 돌며 사라진 페이지·입력폼을 찾음. 이전 화면은 `VICABC_PREVIEW_APP_ROOT=<옛 코드 폴더>`와 `--port 8098`로 띄움. JavaScript 동작은 브라우저로 따로 확인 |
| 화면 캡처 | `npm ci` → `npx playwright install chromium webkit` → `npm run screens -- outputs/screens` |
| 소스 인계 ZIP | `python scripts/package_handoff.py /절대/출력/경로` — 커밋된 소스만, 운영 데이터 제외 |

캡처는 먼저 로컬 시연을 실행한다. 출력은 빈 폴더만 허용하고, 실제 서버/개인정보 캡처를 차단한다. 다른 로컬 포트는 `VICABC_PREVIEW_BASE=http://127.0.0.1:8099`로 지정한다. 생성물은 Git에 넣지 않는다. 과거 날짜별 캡처 도구 8개는 이 도구로 통합했으며 과거 버전은 Git 이력에 남는다.

## 운영·복구 — 먼저 문서를 읽는다

| 파일 | 목적 |
| --- | --- |
| `runtime_status.py` | 서비스·DB 스키마 메타데이터 조회; 비밀번호·학생 행을 출력하지 않음 |
| `managed_backup.py` | 운영 타이머의 암호화 백업·복원 검증·보존 주기. **이름/경로 임의 변경 금지** |
| `server_backup.py`, `restore_drill.py` | 개별 백업·격리 MySQL 복원 검사; [복원 절차](../docs/RECOVERY.md) |
| `render_notice_preview.py` | 공지 PPT 격리 변환 작업; 웹 코드가 이 경로를 호출함 |
| `init_notice_attachments.py` | 기존 공지 첨부 테이블의 일회성 도입 도구; 새 배포마다 실행하지 않음 |

배포는 `deploy/prepare_release.py` → `deploy/release_code.py`. [배포 안내](../docs/DEPLOYMENT.md)를 따른다. 폐기된 루트 `init_db.py`·`create_admin.py`는 제거했다. 실데이터에서 옛 초기화·관리자 생성 스크립트를 복원해 실행하지 않는다.

## 교재·미디어 빌드 — 일반 웹 실행에 필요하지 않음

- 현재 VOCA: `build_google_voca_audio.py`, `build_google_tts_preview.py`. **기존 MP3 운영에는 실행 불필요. 새 생성은 비용 확인·별도 승인 필요**. [현재 음원 안내](../docs/VOCA_AUDIO.md).
- Bible: `import_bible_story_images.py`, `import_bible_story_markdown.py`, `apply_bible_content_corrections.py`. 원본 교재/문장과의 매핑 도구. [미디어 안내](../docs/MEDIA.md).
- Story 해석과 녹음 연결: `apply_story_content.py`. 검토한 JSON을 표준 입력으로 받아 `stories.korean_text`만, `--audio`이면 `stories.audio_filename`만 바꾼다. 기본은 되돌리는 시험 실행, `--apply`는 백업 후 저장, `--restore`는 저장해 둔 `before.json`으로 복구. 영어, 해석, 녹음 이름이 검토 뒤 바뀌었으면 전체를 거부한다. 학습 DB를 바꾸므로 운영에서는 승인 후에만 실행한다.
- 교재 동기화: `sync_vocabulary.py`. 학습 DB를 바꾸는 명령이므로 운영에서 무심코 실행하지 않는다.
- 보존된 과거 음원 도구: `build_voca_audio.py`, `build_voca_tts_pilot.py`, `fetch_voca_recordings.py`, `import_voca_recordings.py`. 기존 음원 출처·재현/회귀 검사용이며 현재 승인 음원을 교체하는 기본 도구가 아니다. `scripts/templates/`는 이 빌더의 실제 입력 템플릿이다.
- `verify_media.py`는 현재 MP3·Bible 그림·이전 녹음 복구용 출처를 함께 검증한다. 이력·라이선스나 복구 시험용 음원을 파일명만 보고 지우지 않는다.
