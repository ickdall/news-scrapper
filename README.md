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
