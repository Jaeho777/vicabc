# VOCA: 전체 800단어 실제 녹음

> 과거 검토·배포 기록입니다. 아래 명령·화면·파일명은 당시 기준이며 현재 실행 지침은 [시작 안내](../START_HERE.md)를 따릅니다.

2026-12-14 최종 후속 변경. 범위는 VOCA 학습/인증시험/미리 듣기다. 앞선 `class`·`school` 두 단어만 교체한 조치는 전체 발음 문제를 해결하지 못했으므로 나머지 798단어도 교체했다.

## 현재 재생 규칙

- `speech-player.js`는 MP3 전용이다. 기기 TTS API·음성 목록·브라우저 저장 음성 설정을 읽거나 호출하지 않는다. 이전에 기기 음성을 골랐던 사용자도 같은 사이트 MP3를 듣는다.
- 음원 누락/재생 거절은 오류로 알리며 기기 음성으로 대체하거나 듣기를 완료 처리하지 않는다. 재생 종료 이벤트로만 듣기 횟수를 센다.
- 페이지에서 음원을 미리 로드하되 재생은 버튼 클릭으로만 시작한다. 미리 듣기는 학습 횟수와 별개이며 녹음 시작/이동 때 함께 중지한다.
- 재생 속도는 0.94, 음높이 유지. 새 스크립트 URL에 버전을 붙여 이전 브라우저 캐시를 피한다. 이미 열어 둔 학습 화면은 한 번 새로고침한다.

## 전체 교체 범위

기존 800개의 정규화된 단어 키를 모두 실제 사람의 영어 녹음으로 연결한다. 운영 DB의 단어·뜻·순서·성적은 변경하지 않는다. 미리 듣기도 실제 `hello` 녹음이다. 사이트의 VOCA 음원 매핑에는 Kokoro·Piper·기기 TTS가 없다.

728단어는 사용자가 수용한 두 단어와 같은 Grendelkhan의 녹음을 우선했다. 나머지는 Wikimedia Commons의 다른 영어 사전 녹음이다. 녹음자가 다르고 일부는 영국 영어이므로 **전체가 한 사람·한 억양이라는 뜻은 아니다.** 동일 단어는 어떤 기기에서도 같은 파일로 재생한다.

`class`·`school`은 사용자가 확인한 아래 녹음의 MP3 바이트와 URL을 그대로 유지한다.

| 단어 | 녹음자·출처 | 라이선스 |
| --- | --- | --- |
| class | [Grendelkhan / Lingua Libre](https://commons.wikimedia.org/wiki/File:LL-Q1860_(eng)-Grendelkhan-class.wav) | [CC0 1.0](https://creativecommons.org/publicdomain/zero/1.0/) |
| school | [Grendelkhan / Lingua Libre](https://commons.wikimedia.org/wiki/File:LL-Q1860_(eng)-Grendelkhan-school.wav) | [CC0 1.0](https://creativecommons.org/publicdomain/zero/1.0/) |

원본 WAV/OGG를 128kbps 모노 MP3로 변환했다. 앞 무음·음절을 추가하거나 발음 일부를 잘라내지 않았다. `app/data/voca_recorded_sources.json`에 각 단어의 원본 SHA-256·SHA-1·다운로드 URL·제목·출처·녹음자·라이선스를 고정한다. `recreation`은 여가라는 뜻의 녹음이며 ‘재창조’ 녹음과 구분했다. 최종 MP3는 내용 해시 기반 파일명으로 배포한다. 같은 파일명 내용을 덮어쓰면 안 된다.

## 라이선스·검사 범위

무료 재배포 가능한 CC0, PD-self, CC BY 4.0, CC BY-SA 3.0/4.0만 허용한다. 라이선스 ID·정확한 URL은 `app/data/voca_recording_licenses.json`에서 관리한다. 원본별로 지정된 라이선스를 MP3에도 유지하며, 이름·원본 제목·원본 링크·라이선스 링크·MP3 변환 사실을 학습 화면과 공개 전체 목록에 표시한다. 이 허락이 별도 교재·그림·프로젝트 전체에 대한 권리를 부여하는 것은 아니다.

전 단어의 출처·언어·파일 해시 대응, 디코딩·길이·유효 신호, 누락 없는 매핑을 검사한다. **800단어 전체를 사람이 청취 검수했다는 의미는 아니다.** 자동 음성인식도 자연스러운 발음의 보증으로 취급하지 않는다. 사용자가 직접 수용한 것은 `class`·`school`이다.

전체 단어 검색·발음·출처 확인: https://www.vicabc.kr/static/audio/voca/recorded-v2/credits.html

기존 두 단어 확인 페이지는 보존: https://www.vicabc.kr/static/audio/voca/recorded-cc0-v1/preview.html

## 후임자가 수정할 때

1. 새 녹음은 정확한 단어·뜻·재사용 조건을 먼저 확인하고 원본 SHA-256·SHA-1·제목·녹음자·출처·라이선스를 관리 JSON에 고정한다. 허용 목록에 없는 라이선스나 임의 호스트는 거부한다.
2. Python 3.12 빌드 환경에 `deploy/requirements-recorded-audio.txt`를 설치한다. 운영 서버에 빌드 라이브러리·모델을 설치할 필요는 없다.
3. `python scripts/fetch_voca_recordings.py --destination /비공개/원본폴더`로 고정된 원본을 내려받는다. 기존 파일도 두 해시를 검증하며, 잘못된 캐시를 조용히 덮어쓰지 않는다.
4. `python scripts/import_voca_recordings.py --source-directory /비공개/원본폴더` 실행. 전체 단어와 원본 목록이 같아야 진행하며, 각 입력 해시/신호를 검증한 뒤에만 매핑을 갱신한다. 해시 기반 새 MP3·전체 확인 페이지도 생성한다. 반복 빌드에서 같은 녹음의 URL은 유지한다.
5. JSON·새 MP3·공개 출처 페이지·관련 코드와 테스트를 함께 검증·안전 배포한다. 운영에서는 외부 사이트에 음성을 요청하지 않고 서버의 완성 MP3만 제공한다. DB에는 연결하지 않는다.
6. 과거 Kokoro 파일은 기존 릴리스/롤백 보존용으로 남아 있지만 현재 매핑에서 참조하지 않는다. 과거 생성기는 실제 녹음을 합성 파일로 덮어쓰는 작업을 거부한다.

검사: `python -B -m unittest discover -s tests`, `node --test tests/test_speech_player.mjs`, `python scripts/verify_media.py`. 실제 휴대폰/Windows 청취를 이 자동 검사만으로 대체하지 않는다.

Village/Bible의 음성 경로 전체를 MP3로 재구축한 변경은 아니다. 계정·성적·인증·학습 범위·DB 스키마는 이 작업에서 바꾸지 않는다.
