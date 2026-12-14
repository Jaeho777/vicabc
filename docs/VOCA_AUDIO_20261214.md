# VOCA: 기기 음성 제거·실제 녹음 보정

2026-12-14 후속 변경. 범위는 VOCA 학습/인증시험/미리 듣기다.

## 현재 재생 규칙

- `speech-player.js`는 MP3 전용이다. 기기 TTS API·음성 목록·브라우저 저장 음성 설정을 읽거나 호출하지 않는다. 이전에 기기 음성을 골랐던 사용자도 같은 사이트 MP3를 듣는다.
- 음원 누락/재생 거절은 오류로 알리며 기기 음성으로 대체하거나 듣기를 완료 처리하지 않는다. 재생 종료 이벤트로만 듣기 횟수를 센다.
- 페이지에서 음원을 미리 로드하되 재생은 버튼 클릭으로만 시작한다. 미리 듣기는 학습 횟수와 별개이며 녹음 시작/이동 때 함께 중지한다.
- 재생 속도는 0.94, 음높이 유지. 새 스크립트 URL에 버전을 붙여 이전 브라우저 캐시를 피한다. 이미 열어 둔 학습 화면은 한 번 새로고침한다.

## 발음 파일 보정

`class`, `school`만 사용자가 웹 확인 페이지에서 듣고 수용한 실제 사람 녹음으로 바꿨다. 다른 798단어와 미리 듣기 파일은 그대로다. **전체 800단어를 사람이 청취 검수했다는 의미는 아니다.**

| 단어 | 녹음자·출처 | 라이선스 |
| --- | --- | --- |
| class | [Grendelkhan / Lingua Libre](https://commons.wikimedia.org/wiki/File:LL-Q1860_(eng)-Grendelkhan-class.wav) | [CC0 1.0](https://creativecommons.org/publicdomain/zero/1.0/) |
| school | [Grendelkhan / Lingua Libre](https://commons.wikimedia.org/wiki/File:LL-Q1860_(eng)-Grendelkhan-school.wav) | [CC0 1.0](https://creativecommons.org/publicdomain/zero/1.0/) |

원본 WAV를 128kbps MP3로 변환했다. 앞 무음·음절을 추가하거나 발음 일부를 잘라내지 않았다. `app/data/voca_recorded_sources.json`에 원본 SHA-256·SHA-1·출처·녹음자·라이선스를 고정한다. 최종 MP3는 내용 해시 기반 파일명으로 배포한다. 파일명은 바꾸지 않고 내용을 덮어쓰면 안 된다.

초기 Piper 합성 후보는 채택하지 않았고 운영 서버에 Piper 라이브러리/모델을 설치하지 않았다. 음성인식 결과가 단어와 같거나 신호 검사를 통과해도 사람에게 발음이 자연스럽다는 보증은 아니다. 이번 실제 녹음은 사용자가 공개 웹에서 직접 확인했다.

확인 페이지: https://www.vicabc.kr/static/audio/voca/recorded-cc0-v1/preview.html

## 후임자가 수정할 때

1. 새 녹음의 재사용 조건과 실제 발음을 먼저 확인한다. 원본 파일·정확한 단어·SHA-256·라이선스·출처를 관리 JSON에 추가한다. 현재 importer는 CC0 입력만 허용한다.
2. Python 3.12 빌드 환경에 `deploy/requirements-recorded-audio.txt`를 설치한다. 원본은 JSON의 `input_filename` 이름으로 비공개 입력 폴더에 둔다.
3. `python scripts/import_voca_recordings.py --source-directory /비공개/원본폴더` 실행. 입력 해시/신호를 검증한 뒤 지정 단어만 바꾼다. DB에는 연결하지 않는다.
4. JSON·새 MP3·관련 코드와 테스트를 함께 검증·안전 배포한다. 원본 WAV와 개인/학생 데이터는 공개 GitHub에 올릴 필요가 없다.
5. 기존 Kokoro 생성기는 검수한 실제 녹음을 합성 파일로 덮어쓰는 작업을 거부한다. 다른 단어 재생성 시 해당 단어들을 제외한다.

검사: `python -B -m unittest discover -s tests`, `node --test tests/test_speech_player.mjs`, `python scripts/verify_media.py`. 실제 휴대폰/Windows 청취를 이 자동 검사만으로 대체하지 않는다.

Village/Bible의 음성 경로 전체를 MP3로 재구축한 변경은 아니다. 계정·성적·인증·학습 범위·DB 스키마는 이 작업에서 바꾸지 않는다.
