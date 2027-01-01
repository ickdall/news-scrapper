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
# 경쟁 테마파크 같은 다른 키워드는 NEWS_DATA_DIR(예: data/rivals/everland)에 따로 저장.
# 제외 목록·주제 분류는 그 폴더에 없으면 기본 data/ 의 것을 같이 씀
DATA_DIR = ROOT / os.environ.get("NEWS_DATA_DIR", "data")
CSV_PATH = DATA_DIR / "news.csv"
JSON_PATH = DATA_DIR / "news.json"
PRESS_MAP_PATH = DATA_DIR / "press_map.json"
EXCLUDE_PATH = DATA_DIR / "exclude.csv" if (DATA_DIR / "exclude.csv").exists() else ROOT / "data" / "exclude.csv"
TOPICS_PATH = DATA_DIR / "topics.csv" if (DATA_DIR / "topics.csv").exists() else ROOT / "data" / "topics.csv"
PENDING_PATH = DATA_DIR / "pending.json"    # 원문 페이지가 안 열려 본문 확인을 기다리는 기사
REJECTED_PATH = DATA_DIR / "rejected.json"  # 본문에 키워드가 없어 걸러진 기사(다시 확인하지 않음)
PENDING_DAYS = 3  # 이 기간 동안 본문을 끝내 확인하지 못하면 버림

KST = timezone(timedelta(hours=9))
FIELDS = ["published_at", "title", "press", "url", "source", "collected_at", "match", "hits", "gnews_url", "time_src", "topic"]
MIN_BODY_HITS = 1  # 제목에 없을 때: 본문에 최소 이만큼 나와야 저장
# 한 번 실행에서 본문을 확인할 / Google 링크를 원문 주소로 바꿀 최대 기사 수 (남은 건 다음 실행에서)
MAX_BODY_CHECKS = int(os.environ.get("MAX_BODY_CHECKS") or 150)
MAX_URL_RESOLVES = int(os.environ.get("MAX_URL_RESOLVES") or 150)
# 과거 기사 채우기: 이 날짜(YYYY-MM-DD)부터 오늘까지 Google 뉴스를 기간별로 나눠 검색
BACKFILL_FROM = os.environ.get("BACKFILL_FROM", "").strip()
# 이 시간(분)이 지나면 본문 확인을 멈추고 저장 (남은 기사는 확인 대기로 다음 실행에서 처리)
TIME_LIMIT_MIN = float(os.environ.get("TIME_LIMIT_MIN") or 20)
STARTED = time.time()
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
    """'경주월드'가 그대로(띄어쓰기 없이) 들어 있는지."""
    return any(KEYWORD in (t or "") for t in texts)


def decode_html(raw: bytes, content_type: str) -> str:
    m = re.search(r"charset=([\w-]+)", content_type or "", re.I) or \
        re.search(rb'<meta[^>]+charset=["\']?([\w-]+)', raw[:4000], re.I)
    enc = m.group(1) if m else "utf-8"
    enc = enc.decode() if isinstance(enc, bytes) else enc
    for e in (enc, "utf-8", "cp949"):
        try:
            return raw.decode(e)
        except (LookupError, UnicodeDecodeError):
            continue
    return raw.decode("utf-8", "ignore")


_TIME_META = ("article:published_time", "og:article:published_time", "article:published",
              "pubdate", "publishdate", "publish-date", "date", "dc.date.issued", "parsely-pub-date")


def parse_page_time(raw_html: str) -> str:
    """기사 페이지에 언론사가 넣어 둔 발행 시각을 KST 'YYYY-MM-DD HH:MM'으로. 없으면 ''."""
    cands = []
    for tag in re.findall(r"(?is)<meta\b[^>]*>", raw_html):
        m = re.search(r"""(?:property|name|itemprop)\s*=\s*["']([^"']+)["']""", tag, re.I)
        if m and m.group(1).lower() in _TIME_META + ("datepublished",):
            c = re.search(r"""content\s*=\s*["']([^"']+)["']""", tag, re.I)
            if c:
                cands.append(c.group(1))
    cands += re.findall(r'"datePublished"\s*:\s*"([^"]+)"', raw_html)
    cands += re.findall(r'data-date-time="([^"]+)"', raw_html)  # 네이버 뉴스
    for c in cands:
        c = c.strip().replace("Z", "+00:00")
        m = re.match(r"(\d{4})[-./](\d{1,2})[-./](\d{1,2})[T ](\d{1,2}):(\d{2})(?::\d{2}(?:\.\d+)?)?\s*([+-]\d{2}:?\d{2})?", c)
        if not m:
            continue
        y, mo, d, h, mi, tz = m.groups()
        try:
            dt = datetime(int(y), int(mo), int(d), int(h), int(mi))
        except ValueError:
            continue
        if tz:
            tz = tz.replace(":", "")
            off = timedelta(hours=int(tz[1:3]), minutes=int(tz[3:5])) * (1 if tz[0] == "+" else -1)
            dt = dt.replace(tzinfo=timezone(off)).astimezone(KST)
        return dt.strftime("%Y-%m-%d %H:%M")  # 시간대 표기가 없으면 한국 시간으로 본다
    return ""


def body_mentions_keyword(url: str) -> tuple[int, bool, str] | None:
    """기사 페이지에서 (본문 속 키워드 횟수, 리드 문단에 있는지, 페이지에 적힌 발행 시각).
    페이지를 못 열면 None.

    리드 문단은 언론사가 페이지에 넣는 요약(meta description / og:description)으로 본다.

    메뉴·사이드바의 '많이 본 뉴스' 같은 다른 기사 제목에 걸리지 않도록
    script/style/nav/header/footer/aside 와 목록(ul/ol)을 빼고 찾는다.
    """
    if not url or "news.google.com" in url:
        return None
    try:
        req = urllib.request.Request(url, headers={"User-Agent": UA})
        with urllib.request.urlopen(req, timeout=20) as r:
            text = decode_html(r.read(3_000_000), r.headers.get("Content-Type", ""))
    except Exception:  # noqa: BLE001
        return None
    page_time = parse_page_time(text)
    lead = ""
    for tag in re.findall(r"(?is)<meta\b[^>]*>", text):
        if re.search(r"""(?:name|property)\s*=\s*["'](?:og:)?description["']""", tag, re.I):
            m = re.search(r"""content\s*=\s*(["'])(.*?)\1""", tag, re.S)
            if m:
                lead += " " + html.unescape(m.group(2))
    text = re.sub(r"(?is)<!--.*?-->", " ", text)
    for tag in ("script", "style", "noscript", "nav", "header", "footer", "aside", "ul", "ol", "select"):
        text = re.sub(rf"(?is)<{tag}\b.*?</{tag}>", " ", text)
    text = html.unescape(re.sub(r"<[^>]+>", " ", text))
    return text.count(KEYWORD), KEYWORD in lead, page_time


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
def fetch_google(press_map: dict, after: str = "", before: str = "") -> list[dict]:
    """after/before(YYYY-MM-DD)를 주면 그 기간에 나온 기사만 검색한다(before 당일은 제외)."""
    query = f'"{KEYWORD}"' + (f" after:{after}" if after else "") + (f" before:{before}" if before else "")
    q = urllib.parse.quote(query)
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
        # Google 이 "경주월드"로 찾아 준 기사는 제목에 없어도 모두 후보로 두고,
        # 저장 여부는 본문 확인(Verifier)에서 정한다.
        out.append({
            "published_at": to_kst(it.findtext("pubDate", "")),
            "title": title,
            "press": press or "알 수 없음",
            "url": it.findtext("link", "").strip(),
            "source": "google",
        })
    return out


def fetch_google_backfill(press_map: dict, start: str) -> list[dict]:
    """start 부터 오늘까지 1주 단위로 검색한다. 한 주에 결과가 너무 많으면(검색 한도 100건)
    하루 단위로 다시 나눠 검색해 빠지는 기사가 없게 한다."""
    day = timedelta(days=1)
    cur = datetime.strptime(start, "%Y-%m-%d").date()
    end = datetime.now(KST).date() + day
    out, windows = [], 0
    while cur < end:
        nxt = min(cur + 7 * day, end)
        got = fetch_google(press_map, cur.isoformat(), nxt.isoformat())
        windows += 1
        if len(got) >= 90:
            got = []
            d = cur
            while d < nxt:
                got += fetch_google(press_map, d.isoformat(), (d + day).isoformat())
                windows += 1
                d += day
                time.sleep(0.5)
        out += got
        print(f"  · 과거 기사 검색 {cur}~{nxt - day}: {len(got)}건")
        cur = nxt
        time.sleep(0.5)
    print(f"· 과거 기사 채우기: {start}부터 {windows}개 구간, {len(out)}건 찾음")
    return out


def fetch_naver(press_map: dict, known_keys: set) -> list[dict]:
    if not (os.environ.get("NAVER_CLIENT_ID") and os.environ.get("NAVER_CLIENT_SECRET")):
        print("· 네이버 API 키가 없어 네이버 수집은 건너뜀")
        return []
    ep = naver_endpoint()
    if ep is None:
        raise RuntimeError("네이버 API 인증 실패 (키 또는 사용 API 설정 확인): "
                           + " | ".join(_NAVER.get("errors", [])))
    base, headers = ep
    q = urllib.parse.quote(KEYWORD)
    out = []
    for start in range(1, 1001, 100):  # API 한도: start ≤ 1000
        data = json.loads(http_get(f"{base}query={q}&display=100&start={start}&sort=date", headers))
        items = data.get("items", [])
        new_in_page = 0
        for it in items:
            title, desc = clean_text(it.get("title")), clean_text(it.get("description"))
            if not mentions_keyword(title, desc):  # 제목·요약 어디에도 없으면 후보에서 제외
                continue
            link = it.get("originallink") or it.get("link")
            press = lookup_press(domain_of(link), press_map)
            row = {"published_at": to_kst(it.get("pubDate", "")), "title": title,
                   "press": press, "url": link, "source": "naver",
                   "_summary_hit": mentions_keyword(desc)}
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


def load_topics() -> list[tuple[str, list[str]]]:
    """data/topics.csv 의 (주제, [키워드…]) 목록. 위에 있는 주제가 우선."""
    if not TOPICS_PATH.exists():
        return []
    with TOPICS_PATH.open(encoding="utf-8-sig", newline="") as f:
        lines = [l for l in f if l.strip() and not l.lstrip().startswith("#")]
    out = []
    for r in csv.DictReader(lines):
        topic = (r.get("topic") or "").strip()
        kws = [k.strip() for k in (r.get("keywords") or "").split("|") if k.strip()]
        if topic and kws:
            out.append((topic, kws))
    return out


def classify(title: str, topics: list[tuple[str, list[str]]]) -> str:
    t = (title or "").replace(" ", "").lower()
    for topic, kws in topics:
        if any(k.replace(" ", "").lower() in t for k in kws):
            return topic
    return "기타"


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


def _write_if_changed(path: Path, text: str) -> bool:
    if path.exists() and path.read_text(encoding="utf-8") == text:
        return False
    path.write_text(text, encoding="utf-8")
    return True


def save(rows: list[dict], press_map: dict, stats: dict, pending: list[dict], rejected: dict,
         topic_order: list[str] | None = None) -> bool:
    """바뀐 내용이 있을 때만 파일을 쓴다(변화 없으면 커밋도 생기지 않음). 바뀌었으면 True."""
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    rows.sort(key=lambda r: (r["published_at"], r["title"]), reverse=True)
    items = [{k: r.get(k, "") for k in FIELDS} for r in rows]
    topic_order = topic_order or []
    old_items = old_topics = None
    if JSON_PATH.exists():
        try:
            old = json.loads(JSON_PATH.read_text(encoding="utf-8"))
            old_items, old_topics = old.get("items"), old.get("topics")
        except ValueError:
            pass
    changed = False
    if items != old_items or topic_order != old_topics:
        with CSV_PATH.open("w", encoding="utf-8-sig", newline="") as f:
            w = csv.DictWriter(f, fieldnames=FIELDS)
            w.writeheader()
            w.writerows(items)
        payload = {"keyword": KEYWORD, "updated_at": stats["at"], "total": len(rows),
                   "topics": topic_order,  # 대시보드 색 순서(규칙 파일 순서, 기타는 마지막)
                   "last_run": stats, "items": items}
        JSON_PATH.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
        changed = True
    pend = [{k: r.get(k, "") for k in FIELDS + ["first_seen"]} for r in pending]
    changed |= _write_if_changed(PENDING_PATH, json.dumps(pend, ensure_ascii=False, indent=1))
    changed |= _write_if_changed(REJECTED_PATH, json.dumps(rejected, ensure_ascii=False, indent=1))
    changed |= _write_if_changed(
        PRESS_MAP_PATH, json.dumps(dict(sorted(press_map.items())), ensure_ascii=False, indent=1))
    return changed


# ------------------------------------------------------------ 원문 주소 찾기
def decode_google_news_url(gurl: str) -> str | None:
    """Google 뉴스 경유 주소(news.google.com/rss/articles/…)를 언론사 원문 주소로 바꾼다.

    Google 이 공식 제공하는 기능이 아니라 뉴스 페이지 내부 요청을 쓰므로
    Google 이 방식을 바꾸면 실패할 수 있다. 실패하면 None.
    """
    m = re.search(r"/articles/([^/?#]+)", gurl or "")
    if not m:
        return None
    art_id = m.group(1)
    sig = ts = None
    for page in (f"https://news.google.com/articles/{art_id}",
                 f"https://news.google.com/rss/articles/{art_id}"):
        try:
            text = http_get(page, retries=1).decode("utf-8", "ignore")
        except Exception:  # noqa: BLE001
            continue
        s1 = re.search(r'data-n-a-sg="([^"]+)"', text)
        t1 = re.search(r'data-n-a-ts="([^"]+)"', text)
        if s1 and t1:
            sig, ts = s1.group(1), t1.group(1)
            break
    if not sig:
        return None
    inner = ('["garturlreq",[["X","X",["X","X"],null,null,1,1,"US:en",null,1,null,null,null,null,null,0,1],'
             f'"X","X",1,[1,1,1],1,1,null,0,0,null,0],"{art_id}",{ts},"{sig}"]')
    body = "f.req=" + urllib.parse.quote(json.dumps([[["Fbv4je", inner]]]))
    try:
        req = urllib.request.Request(
            "https://news.google.com/_/DotsSplashUi/data/batchexecute", data=body.encode(),
            headers={"Content-Type": "application/x-www-form-urlencoded;charset=UTF-8", "User-Agent": UA})
        with urllib.request.urlopen(req, timeout=20) as r:
            text = r.read().decode("utf-8", "ignore")
        chunk = json.loads(text.split("\n\n")[1])[:-2]
        url = json.loads(chunk[0][2])[1]
        return url if isinstance(url, str) and url.startswith("http") else None
    except Exception:  # noqa: BLE001
        return None


_NAVER = {}


def naver_endpoint() -> tuple[str, dict] | None:
    """사용 가능한 네이버 검색 API 주소와 인증 헤더. 키가 없거나 인증 실패면 None."""
    if "ep" in _NAVER:
        return _NAVER["ep"]
    cid, secret = os.environ.get("NAVER_CLIENT_ID"), os.environ.get("NAVER_CLIENT_SECRET")
    _NAVER["ep"] = None
    if not (cid and secret):
        return None
    # 2026-07 이후 새 키는 NAVER API HUB(네이버 클라우드)에서만 발급된다.
    # 예전 개발자센터 키(2027-06-30까지 동작)도 쓸 수 있게 두 주소를 차례로 시도한다.
    errors = []
    for b, h in (("https://naverapihub.apigw.ntruss.com/search/v1/news?format=json&",
                  {"X-NCP-APIGW-API-KEY-ID": cid, "X-NCP-APIGW-API-KEY": secret}),
                 ("https://openapi.naver.com/v1/search/news.json?",
                  {"X-Naver-Client-Id": cid, "X-Naver-Client-Secret": secret})):
        try:
            http_get(f"{b}query={urllib.parse.quote(KEYWORD)}&display=1", h, retries=1)
            _NAVER["ep"] = (b, h)
            print(f"· 네이버 API 사용: {b.split('/')[2]}")
            break
        except Exception as e:  # noqa: BLE001
            errors.append(str(e))
    if _NAVER["ep"] is None:
        _NAVER["errors"] = errors
    return _NAVER["ep"]


def naver_find_original(title: str, want_naver_page: bool = False) -> str | None:
    """기사명으로 네이버를 검색해 같은 제목 기사의 원문 주소를 찾는다.

    want_naver_page=True 이면 네이버 뉴스에 실린 같은 기사 페이지(n.news.naver.com) 주소를 준다.
    """
    ep = naver_endpoint()
    if not ep:
        return None
    base, headers = ep
    try:
        data = json.loads(http_get(f"{base}query={urllib.parse.quote(title)}&display=10&sort=sim", headers, retries=1))
    except Exception:  # noqa: BLE001
        return None
    want = norm_title(title)
    for it in data.get("items", []):
        if norm_title(clean_text(it.get("title"))) == want:
            if want_naver_page:
                link = it.get("link", "")
                return link if "news.naver.com" in link else None
            return it.get("originallink") or it.get("link")
    return None


STORE, PENDING, REJECT, LATER = "store", "pending", "reject", "later"  # LATER: 이번 실행 한도 초과


class Verifier:
    """본문에 키워드가 한 번이라도 있는 것이 확인된 기사만 저장한다.

    - Google 경유 주소는 먼저 언론사 원문 주소로 바꾼다(실패하면 네이버에서 기사명으로 찾음).
    - 원문을 열어 본문(메뉴·사이드바·기사 목록 제외)에서 키워드를 센다(hits).
    - hits ≥ MIN_BODY_HITS → 저장 / 0 → 버림 / 페이지를 못 열면 확인 대기(pending)

    match 값: title(제목과 본문 모두에 있음) / body(본문에만 있음)
    """

    def __init__(self) -> None:
        self.checks = 0
        self.rejected = 0
        self.resolves = 0
        self.resolved = 0

    def ensure_original(self, row: dict) -> None:
        if ("news.google.com" not in row.get("url", "") or self.resolves >= MAX_URL_RESOLVES
                or time.time() - STARTED > TIME_LIMIT_MIN * 60):
            return
        self.resolves += 1
        url = decode_google_news_url(row["url"]) or naver_find_original(row.get("title", ""))
        time.sleep(0.3)
        if url:
            row["gnews_url"] = row["url"]
            row["url"] = url
            self.resolved += 1

    def judge(self, row: dict) -> str:
        if self.checks >= MAX_BODY_CHECKS or time.time() - STARTED > TIME_LIMIT_MIN * 60:
            return LATER
        self.ensure_original(row)
        if "news.google.com" in row.get("url", ""):
            return PENDING
        self.checks += 1
        found = body_mentions_keyword(row.get("url", ""))
        time.sleep(0.2)
        if found is None:  # 언론사 페이지가 막혀 있으면 네이버 뉴스에 실린 같은 기사로 확인
            alt = naver_find_original(row.get("title", ""), want_naver_page=True)
            if alt:
                found = body_mentions_keyword(alt)
                time.sleep(0.2)
        if found is None:
            return PENDING
        row["hits"] = str(found[0])
        apply_page_time(row, found[2])
        if found[0] < MIN_BODY_HITS:
            return REJECT
        row["match"] = "title" if mentions_keyword(row.get("title")) else "body"
        return STORE


def apply_page_time(row: dict, page_time: str) -> None:
    """Google 뉴스는 날짜만 정확하므로, 기사 페이지의 발행 시각으로 바꾼다.
    (페이지 시각이 목록 날짜와 3일 넘게 다르면 수정 시각 등일 수 있어 쓰지 않음)"""
    if row.get("source", "").startswith("naver") and not row.get("source", "").startswith("google"):
        row["time_src"] = "naver"
        return
    if not page_time:
        row["time_src"] = row.get("time_src") or "feed"
        return
    try:
        a = datetime.strptime(page_time, "%Y-%m-%d %H:%M")
        b = datetime.strptime(row.get("published_at", ""), "%Y-%m-%d %H:%M")
    except ValueError:
        return
    if abs(a - b) <= timedelta(days=3):
        row["published_at"] = page_time
        row["time_src"] = "page"
    else:
        row["time_src"] = "feed"


MAX_TIME_FIXES = int(os.environ.get("MAX_TIME_FIXES") or 60)


def fix_times(rows: list[dict], v: "Verifier") -> int:
    """이미 저장된 Google 기사 중 발행 시각을 아직 못 고친 것을 페이지에서 읽어 고친다."""
    fixed = tried = 0
    for r in rows:
        if r.get("time_src") or "news.google.com" in r.get("url", ""):
            continue
        if tried >= MAX_TIME_FIXES or time.time() - STARTED > TIME_LIMIT_MIN * 60:
            break
        tried += 1
        found = body_mentions_keyword(r.get("url", ""))
        time.sleep(0.2)
        if found is None:
            continue  # 다음 실행에서 다시
        before = r["published_at"]
        apply_page_time(r, found[2])
        fixed += r["published_at"] != before
    return fixed


def row_keys(r: dict) -> set:
    keys = {("k", norm_title(r.get("title", "")), r.get("press", ""))}
    for f in ("url", "gnews_url"):
        if r.get(f):
            keys.add(("u", r[f]))
    return keys


def load_json(path: Path, default):
    if path.exists():
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except ValueError:
            pass
    return default


def main() -> int:
    press_map = dict(SEED_PRESS_MAP)
    learned = {**load_json(ROOT / "data" / "press_map.json", {}), **load_json(PRESS_MAP_PATH, {})}
    press_map.update({k: v for k, v in learned.items() if "." not in v})
    now_dt = datetime.now(KST)
    now = now_dt.strftime("%Y-%m-%d %H:%M")
    excludes = load_excludes()
    v = Verifier()
    log = []

    rows = load_rows()
    before = len(rows)
    rows = [r for r in rows if not is_excluded(r, excludes)]
    removed = before - len(rows)
    for r in rows:  # 예전에 도메인으로 저장된 언론사명도 정리
        if "." in r["press"]:
            r["press"] = lookup_press(r["press"].lower(), press_map)

    rejected = load_json(REJECTED_PATH, {})  # {url: 기사명}
    rejected_urls = set(rejected)

    # 1) 이미 저장된 기사 중 본문 확인이 안 된 것(이전 기준으로 저장된 것)을 다시 확인
    pending = load_json(PENDING_PATH, [])
    kept = []
    for r in rows:
        if r.get("hits") and int(r["hits"]) >= MIN_BODY_HITS:
            kept.append(r)
            continue
        r.setdefault("first_seen", r.get("collected_at") or now)
        pending.append(r)  # 확인될 때까지 목록에서 빼고 대기
        log.append(f"  · 본문 미확인 → 확인 대기: {r['press']} | {r['title'][:40]}")
    rows = kept

    # 2) 새 기사 수집
    known = set().union(*(row_keys(r) for r in rows + pending)) if rows or pending else set()
    known |= {("u", u) for u in rejected_urls}
    known_tp = {(k[1], k[2]) for k in known if k[0] == "k"}
    stats, errors, fetched = {"at": now}, [], []
    sources = [("google", lambda: fetch_google(press_map))]
    if BACKFILL_FROM:
        sources.append(("google_backfill", lambda: fetch_google_backfill(press_map, BACKFILL_FROM)))
    for name, fn in sources + [
                     ("naver", lambda: fetch_naver(press_map, known_tp))]:
        try:
            got = fn()
            stats[name] = len(got)
            fetched += got
        except Exception as e:  # noqa: BLE001  한 출처가 실패해도 나머지는 저장
            errors.append(f"{name}: {e}")
            print(f"! {name} 수집 실패: {e}", file=sys.stderr)

    index = {}
    for r in rows:
        for k in row_keys(r):
            index[k] = r
    for n in fetched:
        if not n["title"] or not n["published_at"] or is_excluded(n, excludes):
            continue
        hit = next((index[k] for k in row_keys(n) if k in index), None)
        if hit is not None:
            continue  # 이미 저장된 기사
        if row_keys(n) & known:
            continue  # 대기 중이거나 이미 걸러진 기사
        n["first_seen"] = now
        n["collected_at"] = now
        pending.append(n)
        known |= row_keys(n)

    # 3) 확인 대기 기사의 본문 확인 (새 기사 포함)
    added, still = 0, []
    for r in pending:
        r.pop("_summary_hit", None)
        if is_excluded(r, excludes):
            continue
        verdict = v.judge(r)
        if verdict == STORE:
            r.setdefault("collected_at", now)
            rows.append(r)
            for k in row_keys(r):
                index[k] = r
            added += 1
        elif verdict == REJECT:
            v.rejected += 1
            for f in ("url", "gnews_url"):
                if r.get(f):
                    rejected[r[f]] = r["title"][:80]
            log.append(f"  - 제외(본문에 '{KEYWORD}' 없음): {r['press']} | {r['title'][:40]}")
        elif verdict == LATER:
            still.append(r)
        else:
            try:
                age = now_dt - datetime.strptime(r["first_seen"], "%Y-%m-%d %H:%M").replace(tzinfo=KST)
            except (KeyError, ValueError):
                age = timedelta(0)
            if age > timedelta(days=PENDING_DAYS):
                log.append(f"  - 버림({PENDING_DAYS}일 동안 본문 확인 못 함): {r['press']} | {r['title'][:40]}")
            else:
                still.append(r)
    pending = still
    if len(rejected) > 5000:  # 너무 커지지 않게 오래된 것부터 정리
        rejected = dict(list(rejected.items())[-5000:])

    time_fixed = fix_times(rows, v)
    topics = load_topics()
    for r in rows:  # 규칙이 바뀌면 바로 반영되도록 매번 전체를 다시 분류
        r["topic"] = classify(r.get("title", ""), topics)
    stats.update({"time_fixed": time_fixed, "added": added, "excluded": removed, "no_keyword": v.rejected, "pending": len(pending),
                  "body_checks": v.checks, "url_resolved": f"{v.resolved}/{v.resolves}"})
    if errors:
        stats["errors"] = errors
    changed = save(rows, press_map, stats, pending, rejected, [t for t, _ in topics] + ["기타"])
    print("\n".join(log))
    print(f"✓ 새 기사 {added}건 저장, 본문에 없어 {v.rejected}건 제외, 확인 대기 {len(pending)}건, "
          f"제외 목록으로 {removed}건 삭제 (원문 주소 찾음 {v.resolved}/{v.resolves}건, "
          f"본문 확인 {v.checks}건, 발행 시각 보정 {time_fixed}건, 누적 {len(rows)}건){'' if changed else ' — 변경 없음'}")
    # 데이터는 저장한 뒤, 한 출처라도 실패했으면 실패 코드로 끝내 Actions 에 '실패'로 남긴다
    # (대시보드 상태 표시와 GitHub 실패 알림 메일에 쓰임)
    return 2 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
