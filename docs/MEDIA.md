# 교재·이미지·음원 관리

- 현재 VOCA 듣기와 비용: [VOCA_AUDIO](VOCA_AUDIO.md). 새 TTS 생성 없이 저장된 800단어 MP3를 제공한다.
- Bible 문장별 그림: `app/data/bible_story_images.json`이 원본 PPT 슬라이드·문장·그림 경로를 연결한다. 임의의 파일명 추측으로 그림을 배정하지 않는다.
- Bible 교재 쪽 구성·낱말·글자판·퀴즈·성경 말씀: `app/data/bible_story_lessons.json`. 교재 글이라 공개 저장소에 올리지 않는다. 파일이 없으면 이야기 읽기와 낱말 찾기·퀴즈가 화면에서 빠지고 문장 연습과 시험은 그대로 동작한다. 영어·해석·녹음은 항상 DB 값을 쓴다.
- 실제 원본 파일·공지 업로드는 Git에 없을 수 있으므로 [비공개 백업](RECOVERY.md)을 함께 인계한다. 교재 저작권/재배포 권한은 운영자 확인 대상이다.

## Git에 없는 자료

아래 두 가지는 책 자료다. 웹사이트에는 쓰지만 **공개 GitHub 저장소에는 올리지 않는다.** 저장소를 비공개로 바꾸면 다시 정한다.

| 자료 | 없으면 |
| --- | --- |
| `app/static/site/img/` (200개, 약 4MB) | 새 화면의 그림이 비어 보인다 |
| `app/data/bible_story_lessons.json` (약 270KB) | 이야기 읽기·낱말·낱말 찾기·퀴즈·성경 말씀이 빠진다. 문장 연습과 시험은 그대로 된다 |

새 컴퓨터에서 clone한 뒤 저장소 폴더에서 운영 서버의 파일을 복사한다. 2027-01-01 이후의 매일 백업에도 들어간다.

```sh
scp -r SERVER_USER@SERVER_HOST:/var/www/voca_app/app/static/site/img app/static/site/
scp SERVER_USER@SERVER_HOST:/var/www/voca_app/app/data/bible_story_lessons.json app/data/
printf '/app/static/site/img/\n/app/data/bible_story_lessons.json\n' >> .git/info/exclude
```

마지막 줄은 실수로 커밋하지 않게 막는 설정이다. **clone할 때마다 다시 해야 한다.** 배포할 때는 이 자료를 서버의 임시 폴더에 따로 넣는다([DEPLOYMENT 2번](DEPLOYMENT.md#2-서버의-새-staging에서)).

VOCA 단어 그림은 `app/static/site/img/`에 `단어-256.webp`와 `단어-640.webp`를 넣으면 화면에 나온다. 그림이 없는 단어는 번호로 나온다.

## Story 해석과 녹음 연결

한국어 해석과 녹음 파일 이름은 DB의 `stories`에 있다. 고칠 때는 `scripts/apply_story_content.py`를 쓴다. 기본은 되돌리는 시험 실행이고, `--apply`를 붙이면 백업한 뒤 저장한다. 이름이 `-fixed.mp3`로 끝나는 녹음 18개는 원본을 자르거나 이어 붙인 것이다. 원본도 지우지 않는다. [고친 이유](history/2026-12-31-site-redesign.md#5-story-자료-수정).

## Bible 원본 교체

1. 원본 ZIP과 교재 목록 JSON(`chapters`, `stories`; 학생·비밀번호·성적 제외)을 별도 개발 환경에 준비한다.
2. Pillow가 준비된 이미지 빌드 환경에서 `python scripts/import_bible_story_images.py --archive SOURCE.zip --inventory CONTENT.json`을 실행한다.
3. 생성된 그림·매핑 JSON을 함께 검토한다. 누락/모호한 문장은 자동 추정하지 않는다. `python scripts/check_project.py`로 매핑·무결성을 검사한다.
4. 변경 파일과 그에 맞는 DB 교재 변경을 구분하여 배포한다. **단순 코드 배포 도구가 교재 DB를 자동 갱신하지 않는다.**

공지 PPT 변환은 [별도 기능](features/notice-attachments.md)이다. 콘텐츠 관리의 Bible 엑셀 가져오기는 문장·기존 음원 파일명 저장용이다. 구현되지 않은 오디오 ZIP 업로드/저장 전 미리보기는 제공하지 않는다. 새 음원 파일은 검토한 미디어 배포로 전달한다.

## 보존하는 미디어

현재 교육용 이미지·MP3 외에 이전 사람 녹음의 출처·라이선스·롤백 manifest, 실제 Whisper 복원 검사용 한 문장 MP3를 보존한다. [과거 자료](history/2026-12-08-media-release.md)는 당시 구현 기록이며 현재 기기 TTS를 다시 켜라는 지침이 아니다. `scripts/verify_media.py`와 `scripts/restore_drill.py` 참조를 확인하지 않고 파일을 일괄 삭제하지 않는다.
