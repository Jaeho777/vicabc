# VOCA TTS 청취 비교 — 전체 적용 아님

## 2026-12-15 결정: 미채택

사용자가 두 목소리 모두 부자연스럽다고 평가했다. 이 Qwen 시범 음원을 운영 학습에 적용하지 않는다. 아래 내용은 실패한 비교 실험의 재현 기록이며, 사용자가 음성을 승인했다는 의미가 아니다. 12월 15일 후속 Google Cloud Neural2 **3단어만** 별도 생성·게시했고 전체 800단어 교체는 하지 않았다. 최신 상태와 안전 절차는 [GOOGLE_TTS_FREE_CHECK](GOOGLE_TTS_FREE_CHECK.md)를 따른다.

2026-12-14. 기존 실제 녹음은 단어별 음량·화자가 달라 초급 학습에 불편하다는 사용자 피드백을 받았다. 새 TTS를 곧바로 800단어에 적용하지 않고 20단어를 두 목소리로 비교한다.

- 공개 비교: https://www.vicabc.kr/static/audio/voca/tts-pilot-20261214-v1/index.html
- A: Aiden, B: Ryan. 둘 다 Qwen이 영어용으로 제공하는 고정 화자다. 사람의 목소리 복제나 기기 TTS를 쓰지 않는다.
- 운영 학습·인증·미리 듣기 음원과 DB는 변경하지 않는다. `app/data/voca_audio.json`의 전후 SHA-256 일치를 검사한다. 새 샘플은 독립 정적 경로만 사용한다.
- 생성: [Qwen3-TTS-12Hz-1.7B-CustomVoice](https://huggingface.co/Qwen/Qwen3-TTS-12Hz-1.7B-CustomVoice)의 [MLX 4bit 변환본](https://huggingface.co/mlx-community/Qwen3-TTS-12Hz-1.7B-CustomVoice-4bit). 모델 Apache 2.0, MLX-Audio MIT. 모델 버전·원본 가중치 SHA-256·생성 설정은 빌드 코드에 고정한다.
- 기존 Mac의 별도 Python 3.12/Apple Silicon 환경에서만 생성한다. 운영 서버에 모델·생성용 의존성·추가 상시 프로세스는 설치하지 않는다. 유료 API를 호출하지 않는다.
- 최종 MP3를 -19 LUFS 목표로 보정하고, 룩어헤드 리미터로 피크를 제한한다. 필터 지연을 보상하고 실제 인코딩된 MP3의 음량·true peak를 다시 측정한다. 재생 속도는 현재 학습과 같은 0.94다. 음높이와 단어의 타이밍을 임의로 바꾸지 않는다.
- 생성 상한까지 반복되는 음원·길이 이상·무음·과도한 음량 차이는 제외한다. 자동 음성인식은 추가 단어/오독의 보조 확인에만 쓰며, 발음 품질의 합격 판정으로 취급하지 않는다. 최종 자연스러움은 사용자의 청취 확인이 필요하다.
- 미해결: `book`의 자동 인식 결과가 일정하지 않아 비교 화면에 ‘추가 확인 필요’를 표시했다. 나머지 19단어는 두 화자 모두 목표 단어로 인식됐지만, 이는 학습용 발음 합격 판정이 아니다. 이 시범 생성 설정으로 800단어 품질이 검증됐다고 해석하면 안 된다.

## 재현

1. 별도 환경에 `deploy/requirements-tts-pilot.txt` 설치. Apple Silicon용 MLX 빌드 환경이며 Ubuntu 운영 웹 환경용이 아니다.
2. 모델을 revision `f35faf19b0cc2160865af64ecf0f22f83d335135`로 비공개 폴더에 다운로드한다. 모델 가중치를 GitHub/운영 서버에 올리지 않는다.
3. `python scripts/build_voca_tts_pilot.py --model-directory /비공개/모델 --raw-directory /비공개/생성캐시` 실행. 원본 생성 캐시는 recipe 해시별로 구분한다. 재생성 시 같은 모델·설정과 시드를 추적할 수 있다.
4. `python -B -m unittest discover -s tests -p test_voca_tts_pilot.py` 및 브라우저 검증. 최종 `pilot.json`이 참조하는 MP3 40개와 `pilot.json`, `index.html`만 별도 신규 경로로 배포한다. 중간 실패 산출물은 배포하지 않는다.

전체 800단어 전환은 사용자가 음성과 문제 단어를 확인한 뒤의 별도 작업이다. 기존 실제 녹음 소스/라이선스/백업은 보존한다.

## 공개 경로 검사

2026-12-14 운영 도메인에서 Chrome 및 모바일 화면의 WebKit으로 각각 확인했다.

- 비교 표 20행, TTS MP3 40개 내용 해시·길이·MIME, 기존 녹음 참조 20개가 일치한다.
- class·school·sky·speak·book의 A/B/현재 음원 총 15회씩 재생 종료를 확인했다. 재생 속도는 0.94이며 페이지 JavaScript 오류가 없다. 브라우저 기기 음성 접근을 차단한 상태에서도 동일하게 작동한다.
- 배포는 신규 정적 파일 42개만 추가했다. 서비스 재시작·DB 접근·운영 학습 음원 manifest 수정은 하지 않았다.
- 위 검사는 파일 제공과 재생의 검사다. 발음의 자연스러움이나 모든 기기의 실제 스피커 음질을 보증하지 않는다.
