# Love_wins_all - GitHub Actions 배포용

이 폴더는 `Love_wins_all`을 GitHub Actions에서 5분마다 한 번 실행하도록 변환한 버전입니다.

## 포함 파일

- `bot.py`: 실행할 때 한 번 재생목록을 확인하고 종료하는 코드
- `requirements.txt`: Python 패키지 목록
- `.github/workflows/monitor.yml`: 5분마다 자동 실행하는 워크플로
- `.gitignore`: `.env`와 SQLite 데이터베이스가 Git에 올라가지 않도록 하는 설정

## 중요: 비밀값을 코드에 넣지 마세요

GitHub 저장소의 **Settings → Secrets and variables → Actions → New repository secret**에서 아래 세 개를 각각 등록하세요.

- `DISCORD_BOT_TOKEN`: Discord 봇 토큰
- `DISCORD_CHANNEL_ID`: 알림을 받을 채널 ID
- `YOUTUBE_API_KEY`: YouTube Data API 키

`.env` 파일은 GitHub에 업로드하지 마세요. 토큰이나 API 키를 README, 코드, 커밋 메시지, 공개 이슈에 붙여 넣지 마세요.

## 무료 운영과 공개 저장소

GitHub Free에서 표준 GitHub-hosted runner는 공개 저장소에서 무료로 사용할 수 있습니다. 이 설정은 공개 저장소를 전제로 합니다. 저장소를 공개하면 코드와 재생목록 ID는 누구나 볼 수 있지만, 위 비밀값은 GitHub Secrets에만 보관하면 코드에 노출되지 않습니다.

비공개 저장소에서 실행하면 GitHub Free의 포함 사용량이 적용되며, 5분마다 실행하는 방식은 월 사용량 한도를 넘을 수 있습니다.

## 동작 방식

- `monitor.yml`이 5분마다 실행됩니다.
- 매 실행은 YouTube 재생목록을 확인한 뒤 종료됩니다.
- SQLite 데이터베이스는 GitHub Actions 캐시를 통해 다음 실행으로 전달됩니다.
- 첫 실행은 현재 상태를 기준 데이터로 저장합니다. 따라서 첫 실행 전에 이미 공개 상태인 영상은 새 공개 알림으로 보내지 않습니다.
- 예약 실행은 GitHub 측 부하에 따라 지연될 수 있으므로 정확히 5분마다 실행된다고 보장되지는 않습니다.

## GitHub에서 설정할 순서

1. 새 저장소를 만들고 **Public**으로 설정합니다.
2. 이 폴더 안의 파일을 저장소에 업로드합니다. `.env`와 `love_wins_all.db`는 업로드하지 않습니다.
3. 저장소의 `Settings → Secrets and variables → Actions`에서 위 Secrets 세 개를 등록합니다.
4. `Actions` 탭에서 워크플로가 활성화되어 있는지 확인합니다.
5. `Love_wins_all monitor` 워크플로를 선택하고 `Run workflow`를 눌러 수동 테스트합니다.
6. 실행 결과가 초록색으로 완료되는지, Discord 알림이 필요한 경우 도착하는지 확인합니다.

저장소의 기본 브랜치(보통 `main`)에 워크플로 파일이 있어야 예약 실행됩니다.
