# Google TTS: 3단어 청취 확인 / 전체 교체 전

기준일: 2026-12-15. 사용자는 비용 발생을 허용하지 않았다. 기존 프로젝트의 결제 연결·요금제·DB·학습 음원은 변경하지 않는다. BigQuery 내보내기/쿼리, 유료 크레딧 구매, Gemini-TTS는 사용하지 않는다.

## 현재 결과

- [새 Google 발음 확인 페이지](https://www.vicabc.kr/static/audio/voca/google-neural2-preview-20261215-v1/index.html): **class / school / book 3개**. `en-US-Neural2-F`, 미국 영어 여성, 생성 속도 0.94, MP3 재생 속도 1.0.
- 순수 입력은 **15글자**, 합성 요청 **3회**, 자동 재시도 **0회**. 기기 음성·단어 앞 공백·SSML·발음을 바꾸는 후처리를 쓰지 않는다.
- 별도 새 프로젝트에서만 일시적으로 API와 기존 활성 결제계정을 연결했다. 완료 직후 **TTS API를 비활성화하고 해당 프로젝트의 결제 연결을 해제**했다. 다른 프로젝트의 연결은 바꾸지 않았다.
- 서버에는 새 정적 파일 5개만 추가했다. 로그인 없이 확인 가능하며 재생 시 Google API 호출이 없다. 서비스 재시작·DB 변경·기존 800단어 음원 교체는 없다.
- Google 발음에 대한 사용자의 청취 승인은 아직 없다. 전체 800단어 본문은 총 **3,889글자**지만 아직 생성하지 않았다.

## 공개 페이지 검사

- 운영 도메인 HTTP 200, MP3 3개 내용 SHA-256·MIME·파일 크기 일치.
- Chrome 데스크톱(1280px)·WebKit 모바일 모드(390px)에서 각 3개 재생 종료 확인. JavaScript 오류·가로 넘침·외부 HTTP 요청 없음. 기기 음성 접근을 차단한 상태로 검사했다.
- 길이: class 1.008초, school 0.936초, book 0.720초. 브라우저 검사이며 실제 모든 휴대폰의 스피커·음소거 상태까지 검증한 것은 아니다.
- 생성기/시범 회귀 14개, 기존 음원 회귀 20개, 재생기 JavaScript 21개 통과. 기존 800단어·Bible 212그림 무결성 유지.
- 생성 후 읽기 전용 조회로 전용 프로젝트의 `billingEnabled=false`, TTS `DISABLED`를 재확인했다.

## 확인 결과

- 공식 Cloud Billing/Service Usage의 읽기 전용 조회로, 현재 로그인에 조회 가능한 결제계정 2개 중 1개가 활성 상태임을 확인했다.
- 그 활성 결제계정에 현재 연결된 프로젝트 4개는 모두 TTS API `DISABLED`다. API가 꺼져 있다는 사실은 과거 사용량이 0이라는 증거가 아니다.
- 원래 콘솔에서 선택된 프로젝트는 결제가 비활성 상태이며, 연결된 결제계정의 사용량 조회 권한도 없다. 임의로 다른 결제계정에 연결하지 않는다.
- 사용자가 제공한 이번 달 SKU별 CSV에는 TTS/Neural2 사용 내역이 없었다. 실제 CSV·다른 서비스 금액은 공개 저장소에 넣지 않는다.
- 추가로 기존 접근 가능한 9개 프로젝트의 11월 30일 이후 필수 관리자 감사 로그를 조회했다. TTS 활성화/비활성화·결제 연결 변경·프로젝트 삭제와 일치하는 기록은 없었다. 현재 비활성 상태와 함께 이번 달 사용 이력을 검토한 뒤 15글자 한정 시범을 진행했다.
- 관리 API나 CSV의 빈 행을 정확한 실시간 잔여 글자수로 표시하지 않는다. 보고 지연과 다른 프로젝트 사용을 고려해야 한다. **정확히 100만 글자가 남았다고 보증한 것이 아니다.**
- 프로젝트·결제계정 식별자, OAuth 토큰, 비공개 사용 원장은 Git에 저장하지 않는다. 장기 API 키나 서비스계정 키도 만들지 않았다.

## 다음 생성 전 지켜야 할 조건

활성 결제계정의 **결제 보고서**에서 이번 달 전체 프로젝트의 서비스 Text-to-Speech, SKU Neural2 사용량과 최근 API 상태·사용 이력을 함께 확인한다. 금액 0원을 사용 글자수 0으로 해석하지 않는다. 이번 작업의 15글자도 사용량에 포함한다. 결제계정 전체의 다른 사용이 있거나 자료가 모호하면 생성하지 않는다.

무료 한도는 [Neural2 공식 요금](https://cloud.google.com/text-to-speech/pricing) 기준 월 100만 글자다. 가입 크레딧과 다르며, SSML 태그·공백도 청구 글자수에 포함될 수 있다. [무료 한도는 결제계정 단위](https://docs.cloud.google.com/free/docs/free-cloud-features)이며 초과 사용은 과금된다. [예산 알림은 지출을 차단하지 않는다](https://docs.cloud.google.com/billing/docs/how-to/budgets).

`scripts/build_google_tts_preview.py`는 기본 실행이 **오프라인 계획 확인**이다. 실행 옵션은 별도로 확인한 전용 프로젝트·인증·비공개 원장을 요구한다. 요청 전에 단어를 원장에 예약하므로 시간 초과도 자동 재시도하지 않는다. 이 원장은 이 스크립트의 15글자만 제한하며 **Google 계정 전체의 무료 한도를 차단하는 장치가 아니다.** API·결제 설정은 스크립트가 자동으로 활성화하지 않는다.

```sh
python scripts/build_google_tts_preview.py
python -B -m unittest discover -s tests -p test_google_tts_preview.py
```

이미 만들어진 MP3는 다시 생성하지 않고 `app/static/audio/voca/google-neural2-preview-20261215-v1/`에서 사용한다. 결과의 글자수·해시·생성 설정은 `preview.json`에 있다. 실제 발음 청취 승인 전에는 운영 음원을 교체하지 않는다.

## 지금 비용 없이 들을 수 있는 음성

[Google 공식 en-US-Neural2-F 공개 샘플](https://docs.cloud.google.com/static/text-to-speech/docs/audio/en-US-Neural2-F.wav)은 [공식 음성 목록](https://docs.cloud.google.com/text-to-speech/docs/list-voices-and-types)에 게시된 기존 파일이다. 사용자 프로젝트로 합성 요청을 보내지 않고 이 링크에서 청취만 할 수 있다. 이것은 VOCA 세 단어를 새로 생성하거나 배포했다는 뜻이 아니다. 공개 데모를 긁어모아 학습 음원으로 재배포하지 않는다.

다음 단계는 **사이트의 새 3단어 청취 확인**이다. 승인 후에도 전체 교체 전 무료 한도를 다시 점검하고, 기존 녹음과 manifest를 보존한 뒤 별도 버전으로 생성·검사·배포한다.
