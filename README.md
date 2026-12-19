# Wrocław 노선 변경 알림 봇

브로츠와프 시청(wroclaw.pl) 교통 공지를 30분마다 확인하고, 구독한 노선이 바뀌면 **영어 또는 한국어 이메일**로 알려줍니다.
GitHub Actions에서 돌아가므로 서버와 비용이 없고, 노트북을 꺼도 계속 작동합니다.

## 동작 방식

```
wroclaw.pl RSS ──► 새 공지 본문 수집 ──► 노선 번호·적용일 추출(정규식) ──► 구독 노선과 대조
                                                                          │
                     구독자 이메일 ◄── DeepL 번역 + 원문 링크 ◄──────────────┘
```

- **알림 시점:** 기본은 공지가 올라오고 30분 안에 1회입니다. `"evening": true`로 설정한 사람은 적용 전날 저녁 6시에 한 번 더 받습니다. 설문에서 10명 중 4명이 "2회는 많다"고 답해서 전날 알림은 선택 사항으로 두었습니다.
- **AI 사용 범위:** 노선 번호와 날짜는 정규식으로 원문에서 뽑고, 언어 모델은 쓰지 않습니다. 번역만 DeepL이 하며, 메일마다 원문 링크와 "자동 추출·기계 번역" 안내가 붙습니다.
- **번역 키가 없을 때:** 폴란드어 원문과 "번역해서 보기" 링크를 보냅니다.
- **데이터 기록:** 교통 공지마다 `state/notices.csv`에 공지일, 적용일, 사전 공지 일수, 노선이 쌓입니다. 원인 분석(공지일과 적용일 차이)에 그대로 쓸 수 있습니다.

## 설치 (약 20분)

### 1. GitHub 저장소 만들기
1. github.com에서 **New repository**를 만듭니다. 이름은 예를 들어 `wroclaw-alert-bot`으로 하고 **Public**을 고르세요. 공개 저장소는 Actions를 무료로 무제한 쓸 수 있고, 구독자 이메일은 아래 Secret에 넣기 때문에 공개되지 않습니다.
2. 이 폴더의 파일을 모두 올립니다. `.github` 폴더처럼 점(.)으로 시작하는 폴더도 꼭 포함해야 합니다. 터미널에서는 다음과 같이 합니다.
   ```bash
   cd wroclaw-alert-bot
   git init && git add . && git commit -m "first version"
   git branch -M main
   git remote add origin https://github.com/<내아이디>/wroclaw-alert-bot.git
   git push -u origin main
   ```
   웹에서 올릴 때는 **Add file → Upload files**에 폴더째 끌어다 놓으세요.

### 2. 메일 보낼 Gmail 준비
1. 봇 전용 Gmail 계정을 하나 만드는 것을 권장합니다(예: `wroclaw.alerts@gmail.com`).
2. Google 계정 → 보안에서 **2단계 인증**을 켭니다.
3. https://myaccount.google.com/apppasswords 에서 **앱 비밀번호**를 만듭니다. 16자리가 나오는데, 이것이 `SMTP_PASSWORD`입니다.

### 3. DeepL 번역 키 (선택이지만 권장)
1. https://www.deepl.com/pro-api 에서 **DeepL API Free**에 가입합니다. 월 50만 자까지 무료이고, 가입할 때 카드 인증이 필요합니다.
2. 계정의 API Keys에서 키를 복사합니다. 끝이 `:fx`로 끝납니다.

### 4. 저장소에 비밀값 넣기
저장소 **Settings → Secrets and variables → Actions → New repository secret**에서 추가합니다.

| 이름 | 값 |
|---|---|
| `SMTP_USER` | 봇 Gmail 주소 |
| `SMTP_PASSWORD` | 앱 비밀번호 16자리 |
| `DEEPL_API_KEY` | DeepL 키 (`...:fx`) |
| `SUBSCRIBERS_JSON` | 구독자 목록 (아래 형식) |

구독자 목록 형식은 `subscribers.example.json`을 참고하세요.

```json
[
  {"email": "friend1@gmail.com", "lines": ["12", "13", "17"], "lang": "en"},
  {"email": "friend2@gmail.com", "lines": ["6", "24", "N"], "lang": "ko", "evening": true},
  {"email": "나@gmail.com", "lines": ["*"], "lang": "ko"}
]
```
- `lines`: 노선 번호입니다. 트램 `12`, 버스 `150`, 야간·급행 `N`, `A`, `D` 등을 넣고, `"*"`는 모든 교통 공지를 받습니다(관리자 확인용).
- `lang`: `"en"` 또는 `"ko"`.
- `evening`: `true`면 적용 전날 저녁 알림도 받습니다.

구독자가 답장한 메일의 `Reply-To`를 본인 메일로 받으려면 **Variables** 탭에서 `REPLY_TO`를 추가하세요.

### 5. 시험 실행 → 실제 운영
1. 저장소 **Actions** 탭에서 워크플로를 사용 설정합니다.
2. **Route-change alerts → Run workflow**에서 `backfill = 5`, `dry_run = 1`로 실행합니다. 최근 공지 5개로 메일을 만들어 보기만 하고, 실제로 보내지는 않습니다.
3. 실행이 끝나면 화면 아래의 **email-preview**를 내려받아 `.html` 파일을 열어 보세요. 노선과 날짜가 맞는지 원문과 비교합니다.
4. 문제가 없으면 `backfill = 0`, `dry_run = 0`으로 한 번 실행합니다. 이후에는 30분마다 자동으로 돌아갑니다.

## 운영 중 알아둘 것
- **수집이 실패하면:** 워크플로가 실패로 표시되고, GitHub가 저장소 주인에게 이메일로 알려줍니다.
- **구독자 추가·변경:** `SUBSCRIBERS_JSON` Secret을 수정하면 다음 실행부터 반영됩니다. 신청은 Google Form 등으로 받으면 됩니다.
- **같은 공지가 수정된 경우:** 제목에 `[AKTUALIZACJA]`가 붙어도 주소가 같으면 다시 보내지 않습니다.
- **GitHub 스케줄 중지 방지:** 봇이 매일 저녁 `state/`를 커밋하므로 60일 비활성으로 멈추는 일은 없습니다.
- **알려진 한계:**
  - 대체 노선으로 언급된 번호도 해당 노선으로 칩니다. 예를 들어 "17번을 이용하세요"라고 나오면 17번 구독자에게도 메일이 갑니다.
  - 정류장 이름으로는 아직 구독할 수 없습니다.
  - 노선 번호를 문장으로 쓴 공지(예: "dwunastka")는 놓칠 수 있습니다.

## 개발
```bash
pip install -r requirements.txt pytest
python -m pytest -q                       # 테스트 18개
DRY_RUN=1 python -m alertbot.main         # 로컬에서 실행 (메일은 outbox/에 저장)
```

| 파일 | 역할 |
|---|---|
| `alertbot/sources.py` | RSS와 공지 본문 수집 |
| `alertbot/extract.py` | 노선 번호·적용일·관련 문단 추출 |
| `alertbot/translate.py` | DeepL 번역 |
| `alertbot/mailer.py` | 메일 작성(영어/한국어)·발송 |
| `alertbot/main.py` | 한 번 실행 흐름, 상태 저장, 전날 저녁 알림 |
| `.github/workflows/alerts.yml` | 30분마다 자동 실행 |
