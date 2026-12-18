# 경주월드 뉴스 트래커

'경주월드' 관련 뉴스를 GitHub Actions가 3시간마다 자동 수집해 `data/`에 쌓고,
GitHub Pages 대시보드(`index.html`)에서 추이·언론사별 통계·기사 목록을 보여줍니다.

- 수집 항목: 발행일시(KST), 기사명, 언론사, URL
- 출처: Google 뉴스 RSS (키 불필요), 네이버 뉴스 검색 API (선택, NAVER API HUB 또는 기존 개발자센터 키)
- 데이터: `data/news.csv`, `data/news.json`

## 설정
1. **Settings → Pages**: Source `Deploy from a branch`, Branch `master` / `(root)`
2. (선택) **Settings → Secrets and variables → Actions**에 `NAVER_CLIENT_ID`, `NAVER_CLIENT_SECRET` 등록 (네이버 클라우드 콘솔 → NAVER API HUB에서 발급)
3. **Actions → 뉴스 수집 → Run workflow**로 첫 수집 실행

## 기사 지우기 (제외 목록)
`data/exclude.csv`에 한 줄씩 규칙을 적고 저장하면, 해당 기사가 데이터에서 지워지고 다시 수집되지 않습니다.
저장하는 즉시 수집이 다시 돌아 대시보드에 반영됩니다.

| type | 뜻 | 예 |
|---|---|---|
| `url` | 그 주소의 기사 | `url,https://www.example.com/news/123,광고` |
| `title` | 기사명이 같은 기사 | `title,경주월드 할인 이벤트 안내,중복` |
| `press` | 그 언론사의 모든 기사 | `press,브런치,블로그` |
| `contains` | 기사명에 그 말이 들어간 기사 | `contains,서울랜드,무관` |

기사명·언론사를 고치려면 `data/news.csv`를 직접 수정해도 됩니다. URL이 같으면 같은 기사로 보므로 중복으로 다시 들어오지 않습니다.

## 수집 기준
기사명이나 기사 본문에 **'경주월드'**(띄어쓰기 없이)가 있는 기사만 저장합니다.
- 기사명에 있으면 바로 저장 (`match` = `title`)
- 기사명에 없으면 기사 원문 페이지를 열어 본문에 한 번이라도 있는지 확인 (`match` = `body`, `hits` = 본문 속 횟수).
  메뉴·사이드바·'많이 본 뉴스' 목록은 빼고 찾습니다.
- Google 뉴스 경유 주소는 먼저 언론사 원문 주소로 바꾸고(안 되면 네이버에서 기사명으로 찾음), 기사명에 있는 기사도 본문을 열어 횟수를 기록합니다.
- 원문 페이지를 열 수 없으면 네이버 요약문으로 임시 판단 (`match` = `summary`)하고, 다음 실행에서 다시 확인합니다.
