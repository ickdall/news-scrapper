#!/usr/bin/env python3
"""'경주월드' 관련 뉴스를 수집해 data/news.csv 와 data/news.json 에 누적 저장한다.

수집 출처
  1. Google 뉴스 RSS  - API 키 없이 항상 사용
  2. 네이버 뉴스 검색 API - 환경변수 NAVER_CLIENT_ID / NAVER_CLIENT_SECRET 이 있으면 사용

표준 라이브러리만 사용하므로 별도 설치가 필요 없다.
"""
from __future__ import annotations

import csv
import html
import json
import os
import re
import sys
import time
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path

KEYWORD = os.environ.get("NEWS_KEYWORD", "경주월드")
ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "data"
CSV_PATH = DATA_DIR / "news.csv"
JSON_PATH = DATA_DIR / "news.json"
PRESS_MAP_PATH = DATA_DIR / "press_map.json"
EXCLUDE_PATH = DATA_DIR / "exclude.csv"

KST = timezone(timedelta(hours=9))
FIELDS = ["published_at", "title", "press", "url", "source", "collected_at"]
UA = "Mozilla/5.0 (compatible; news-tracker/1.0)"

# 네이버 API 는 언론사 이름을 주지 않으므로 원문 도메인으로 이름을 찾는다.
# Google 뉴스 RSS 에서 (도메인 → 언론사명)을 학습해 press_map.json 에 계속 추가한다.
SEED_PRESS_MAP = {
    "chosun.com": "조선일보", "joongang.co.kr": "중앙일보", "donga.com": "동아일보",
    "hani.co.kr": "한겨레", "khan.co.kr": "경향신문", "hankookilbo.com": "한국일보",
    "kmib.co.kr": "국민일보", "seoul.co.kr": "서울신문", "segye.com": "세계일보",
    "munhwa.com": "문화일보", "hankyung.com": "한국경제", "mk.co.kr": "매일경제",
    "sedaily.com": "서울경제", "edaily.co.kr": "이데일리", "mt.co.kr": "머니투데이",
    "fnnews.com": "파이낸셜뉴스", "asiae.co.kr": "아시아경제", "heraldcorp.com": "헤럴드경제",
    "news1.kr": "뉴스1", "newsis.com": "뉴시스", "yna.co.kr": "연합뉴스",
    "yonhapnewstv.co.kr": "연합뉴스TV", "kbs.co.kr": "KBS", "imbc.com": "MBC",
    "sbs.co.kr": "SBS", "ytn.co.kr": "YTN", "jtbc.co.kr": "JTBC", "ichannela.com": "채널A",
    "mbn.co.kr": "MBN", "tvchosun.com": "TV조선", "nocutnews.co.kr": "노컷뉴스",
    "ohmynews.com": "오마이뉴스", "pressian.com": "프레시안", "dt.co.kr": "디지털타임스",
    "etnews.com": "전자신문", "zdnet.co.kr": "지디넷코리아", "inews24.com": "아이뉴스24",
    "newspim.com": "뉴스핌", "ajunews.com": "아주경제", "busan.com": "부산일보",
    "kookje.co.kr": "국제신문", "imaeil.com": "매일신문", "idaegu.com": "대구신문",
    "yeongnam.com": "영남일보", "kyongbuk.co.kr": "경북일보", "kbmaeil.com": "경북매일",
    "ksmnews.co.kr": "경상매일신문", "idomin.com": "경남도민일보", "ulsanpress.net": "울산신문",
    "ksilbo.co.kr": "경상일보", "gjnews.com": "경주신문", "xportsnews.com": "엑스포츠뉴스",
    "starnewskorea.com": "스타뉴스", "sportschosun.com": "스포츠조선", "osen.co.kr": "OSEN",
    "dailian.co.kr": "데일리안", "biz.chosun.com": "조선비즈",
    "travelnbike.com": "트래블바이크뉴스", "traveltimes.co.kr": "여행신문",
    "seoulilbo.co.kr": "서울일보", "mydaily.co.kr": "마이데일리", "insight.co.kr": "인사이트",
    "newdaily.co.kr": "뉴데일리", "breaknews.com": "브레이크뉴스", "bbsi.co.kr": "BBS뉴스",
    "getnews.co.kr": "글로벌경제신문", "weeklytoday.com": "위클리오늘", "thebigdata.co.kr": "빅데이터뉴스",
    "tournews21.com": "투어코리아", "thedailypost.kr": "데일리포스트", "hansbiz.co.kr": "한스경제",
    "dizzo.com": "디지틀조선일보", "dtnews24.com": "디트뉴스24",
}


# --------------------------------------------------------------------------- utils
def http_get(url: str, headers: dict | None = None, retries: int = 3) -> bytes:
    h = {"User-Agent": UA}
    h.update(headers or {})
    last = None
    for i in range(retries):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=h), timeout=30) as r:
                return r.read()
        except Exception as e:  # noqa: BLE001
            last = e
            time.sleep(2 * (i + 1))
    raise RuntimeError(f"GET 실패: {url} ({last})")


def clean_text(s: str) -> str:
    s = re.sub(r"<[^>]+>", "", s or "")
    return re.sub(r"\s+", " ", html.unescape(s)).strip()


def norm_title(s: str) -> str:
    """중복 판별용 제목 키: 기호·공백을 지운다."""
    return re.sub(r"[^0-9a-zA-Z가-힣]", "", s).lower()


def domain_of(url: str) -> str:
    host = urllib.parse.urlparse(url).netloc.lower().split(":")[0]
    return host[4:] if host.startswith("www.") else host


def to_kst(dt_str: str) -> str:
    try:
        dt = parsedate_to_datetime(dt_str)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(KST).strftime("%Y-%m-%d %H:%M")
    except Exception:  # noqa: BLE001
        return ""


def mentions_keyword(*texts: str) -> bool:
    k = KEYWORD.replace(" ", "")
    return any(k in (t or "").replace(" ", "") for t in texts)


def lookup_press(domain: str, press_map: dict) -> str:
    if "://" in domain:
        domain = domain_of(domain)
    parts = domain.split(".")
    for i in range(len(parts) - 1):  # news.chosun.com → chosun.com 순으로 찾음
        cand = ".".join(parts[i:])
        if cand in press_map:
            return press_map[cand]
    return domain


# ---------------------------------------------------------------------- sources
def fetch_google(press_map: dict) -> list[dict]:
    q = urllib.parse.quote(f'"{KEYWORD}"')
    url = f"https://news.google.com/rss/search?q={q}&hl=ko&gl=KR&ceid=KR:ko"
    root = ET.fromstring(http_get(url))
    out = []
    for it in root.iter("item"):
        title = clean_text(it.findtext("title", ""))
        src = it.find("source")
        press = clean_text(src.text) if src is not None and src.text else ""
        if src is not None and src.get("url") and press and "." not in press:
            press_map.setdefault(domain_of(src.get("url")), press)
        if press and title.endswith(f" - {press}"):
            title = title[: -len(press) - 3].strip()
        if "." in press:  # 언론사명 대신 도메인이 오는 경우 이름으로 바꿈
            press = lookup_press(press.lower(), press_map)
        desc = clean_text(it.findtext("description", ""))
        if not mentions_keyword(title, desc):
            continue
        out.append({
            "published_at": to_kst(it.findtext("pubDate", "")),
            "title": title,
            "press": press or "알 수 없음",
            "url": it.findtext("link", "").strip(),
            "source": "google",
        })
    return out


def fetch_naver(press_map: dict, known_keys: set) -> list[dict]:
    cid, secret = os.environ.get("NAVER_CLIENT_ID"), os.environ.get("NAVER_CLIENT_SECRET")
    if not (cid and secret):
        print("· 네이버 API 키가 없어 네이버 수집은 건너뜀")
        return []
    q = urllib.parse.quote(KEYWORD)
    # 2026-07 이후 새 키는 NAVER API HUB(네이버 클라우드)에서만 발급된다.
    # 예전 개발자센터 키(2027-06-30까지 동작)도 쓸 수 있게 두 주소를 차례로 시도한다.
    endpoints = [
        ("https://naverapihub.apigw.ntruss.com/search/v1/news?format=json&",
         {"X-NCP-APIGW-API-KEY-ID": cid, "X-NCP-APIGW-API-KEY": secret}),
        ("https://openapi.naver.com/v1/search/news.json?",
         {"X-Naver-Client-Id": cid, "X-Naver-Client-Secret": secret}),
    ]
    base = headers = None
    errors = []
    for b, h in endpoints:
        try:
            first = json.loads(http_get(f"{b}query={q}&display=100&start=1&sort=date", h, retries=1))
            base, headers = b, h
            print(f"· 네이버 API 사용: {b.split('/')[2]}")
            break
        except Exception as e:  # noqa: BLE001
            errors.append(str(e))
    if base is None:
        raise RuntimeError("네이버 API 인증 실패 (키 또는 사용 API 설정 확인): " + " | ".join(errors))

    out = []
    for start in range(1, 1001, 100):  # API 한도: start ≤ 1000
        data = first if start == 1 else json.loads(
            http_get(f"{base}query={q}&display=100&start={start}&sort=date", headers))
        items = data.get("items", [])
        new_in_page = 0
        for it in items:
            title, desc = clean_text(it.get("title")), clean_text(it.get("description"))
            if not mentions_keyword(title, desc):
                continue
            link = it.get("originallink") or it.get("link")
            press = lookup_press(domain_of(link), press_map)
            row = {"published_at": to_kst(it.get("pubDate", "")), "title": title,
                   "press": press, "url": link, "source": "naver"}
            if (norm_title(title), press) not in known_keys:
                new_in_page += 1
            out.append(row)
        if len(items) < 100 or new_in_page == 0:  # 더 이상 새 기사가 없으면 중단
            break
        time.sleep(0.3)
    return out


# ------------------------------------------------------------------------ store
def load_excludes() -> list[tuple[str, str]]:
    """data/exclude.csv 의 (종류, 값) 목록. '#'으로 시작하는 줄은 무시한다.

    종류: url(그 주소의 기사) / title(기사명이 정확히 같은 기사)
          press(그 언론사의 모든 기사) / contains(기사명에 그 말이 들어간 기사)
    """
    if not EXCLUDE_PATH.exists():
        return []
    rules = []
    with EXCLUDE_PATH.open(encoding="utf-8-sig", newline="") as f:
        lines = [l for l in f if l.strip() and not l.lstrip().startswith("#")]
    for r in csv.DictReader(lines):
        kind = (r.get("type") or "").strip().lower()
        value = (r.get("value") or "").strip()
        if kind in ("url", "title", "press", "contains") and value:
            rules.append((kind, value))
        elif kind or value:
            print(f"! exclude.csv 규칙을 이해하지 못함: {kind},{value}", file=sys.stderr)
    return rules


def is_excluded(row: dict, rules: list[tuple[str, str]]) -> bool:
    for kind, value in rules:
        if kind == "url" and row.get("url", "").strip() == value:
            return True
        if kind == "title" and norm_title(row.get("title", "")) == norm_title(value):
            return True
        if kind == "press" and row.get("press", "").strip() == value:
            return True
        if kind == "contains" and value.replace(" ", "") in row.get("title", "").replace(" ", ""):
            return True
    return False


def load_rows() -> list[dict]:
    if not CSV_PATH.exists():
        return []
    with CSV_PATH.open(encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def save(rows: list[dict], press_map: dict, stats: dict) -> None:
    DATA_DIR.mkdir(exist_ok=True)
    rows.sort(key=lambda r: (r["published_at"], r["title"]), reverse=True)
    with CSV_PATH.open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=FIELDS)
        w.writeheader()
        w.writerows({k: r.get(k, "") for k in FIELDS} for r in rows)
    payload = {
        "keyword": KEYWORD,
        "updated_at": datetime.now(KST).strftime("%Y-%m-%d %H:%M"),
        "total": len(rows),
        "last_run": stats,
        "items": [{k: r.get(k, "") for k in FIELDS} for r in rows],
    }
    JSON_PATH.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
    PRESS_MAP_PATH.write_text(
        json.dumps(dict(sorted(press_map.items())), ensure_ascii=False, indent=1), encoding="utf-8")


def merge(rows: list[dict], new: list[dict], now: str) -> int:
    """제목+언론사가 같으면 같은 기사로 본다. 네이버 원문 URL 이 있으면 Google 링크를 대체."""
    index = {(norm_title(r["title"]), r["press"]): r for r in rows}
    urls = {r["url"] for r in rows}
    added = 0
    for n in new:
        if not n["title"] or not n["published_at"]:
            continue
        key = (norm_title(n["title"]), n["press"])
        if key in index:
            old = index[key]
            if n["source"] == "naver" and "news.google.com" in old["url"]:
                old["url"], old["source"] = n["url"], "google+naver"
            continue
        if n["url"] in urls:
            continue
        n["collected_at"] = now
        rows.append(n)
        index[key] = n
        urls.add(n["url"])
        added += 1
    return added


def main() -> int:
    press_map = dict(SEED_PRESS_MAP)
    if PRESS_MAP_PATH.exists():
        learned = json.loads(PRESS_MAP_PATH.read_text(encoding="utf-8"))
        press_map.update({k: v for k, v in learned.items() if "." not in v})
    rows = load_rows()
    excludes = load_excludes()
    before = len(rows)
    rows = [r for r in rows if not is_excluded(r, excludes)]
    removed = before - len(rows)
    for r in rows:  # 예전에 도메인으로 저장된 언론사명도 정리
        if "." in r["press"]:
            r["press"] = lookup_press(r["press"].lower(), press_map)
    known = {(norm_title(r["title"]), r["press"]) for r in rows}
    now = datetime.now(KST).strftime("%Y-%m-%d %H:%M")

    stats, errors, fetched = {"at": now}, [], []
    for name, fn in (("google", lambda: fetch_google(press_map)),
                     ("naver", lambda: fetch_naver(press_map, known))):
        try:
            got = fn()
            stats[name] = len(got)
            fetched += got
        except Exception as e:  # noqa: BLE001  한 출처가 실패해도 나머지는 저장
            errors.append(f"{name}: {e}")
            print(f"! {name} 수집 실패: {e}", file=sys.stderr)

    # Google 을 먼저 넣고 네이버로 원문 URL 을 보강
    fetched = [n for n in fetched if not is_excluded(n, excludes)]
    added = merge(rows, fetched, now)
    stats["added"] = added
    stats["excluded"] = removed
    if errors:
        stats["errors"] = errors
    save(rows, press_map, stats)
    print(f"✓ 새 기사 {added}건 추가, 제외 목록으로 {removed}건 삭제 (누적 {len(rows)}건)")
    return 1 if errors and not fetched else 0


if __name__ == "__main__":
    sys.exit(main())
