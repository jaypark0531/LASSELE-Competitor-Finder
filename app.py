import re
import concurrent.futures
from urllib.parse import urljoin, urlparse

import pandas as pd
import requests
import streamlit as st
from bs4 import BeautifulSoup
from ddgs import DDGS

# ============================================================
# LASSELE Competitor Finder - 6 brands / official-site search
# No paid API. Specs are extracted only when explicitly supported
# by official product-page text. Photos are collected as references;
# this script does NOT pretend to run visual AI recognition.
# ============================================================

st.set_page_config(page_title="LASSELE Competitor Finder", page_icon="❄️", layout="wide")

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/124 Safari/537.36"
}
TIMEOUT = 18
MAX_RESULTS_PER_BRAND = 35

LASSELE_MODELS = {
    "LR-681PC":  {"type": "냉장", "shape": "수직형", "doors": 2, "style": "솔리드도어"},
    "LR-1381PC": {"type": "냉장", "shape": "수직형", "doors": 4, "style": "솔리드도어"},
    "LR-1981PC": {"type": "냉장", "shape": "수직형", "doors": 6, "style": "솔리드도어"},
    "LF-681PC":  {"type": "냉동", "shape": "수직형", "doors": 2, "style": "솔리드도어"},
    "LF-1381PC": {"type": "냉동", "shape": "수직형", "doors": 4, "style": "솔리드도어"},
    "LRF-1382PC":{"type": "냉장·냉동 겸용", "shape": "수직형", "doors": 4, "style": "솔리드도어"},
}

# Manufacturer-owned domains only. NEIXER was previously entered as neixer.com;
# the identifiable manufacturer brand is NAIXER (naixer.com / naixercn.com).
BRANDS = {
    "HOSHIZAKI": {
        "domains": ["hoshizaki.com.ph", "hoshizaki-sea.com", "hoshizaki.com"],
        "queries": ["site:hoshizaki-sea.com/product upright refrigerator freezer",
                    "site:hoshizaki.com.ph/product refrigeration refrigerator freezer"],
        "seed": [
            ("https://www.hoshizaki-sea.com/product/hr-78mc-sld-premier-upright-long-solid-door-refrigerator/", "HR-78MC-SLD"),
            ("https://www.hoshizaki-sea.com/product/hr-148ma-s-a-fit-upright-long-solid-door-refrigerator/", "HR-148MA-S"),
            ("https://www.hoshizaki-sea.com/product/hr-128ma-s-a-fit-upright-long-solid-door-refrigerator/", "HR-128MA-S"),
            ("https://www.hoshizaki-sea.com/product/hf-128ma-s-a-fit-upright-long-solid-door-freezer/", "HF-128MA-S"),
        ],
    },
    "ATOSA": {
        "domains": ["atosausa.com"],
        "queries": ["site:atosausa.com/product reach-in refrigerator",
                    "site:atosausa.com/product reach-in freezer"],
        "seed": [
            ("https://atosausa.com/product/mbf8005gr-top-mount-two-2-door-reach-in-refrigerator/", "MBF8005GR"),
            ("https://atosausa.com/product/mbf8006gr-top-mount-three-3-door-reach-in-refrigerator/", "MBF8006GR"),
            ("https://atosausa.com/product/mbf8011gr-top-mount-four-4-divided-door-reach-in-refrigerator/", "MBF8011GR"),
        ],
    },
    "DUKERS": {
        "domains": ["dukersusa.com"],
        "queries": ["site:dukersusa.com reach-in refrigerator solid door",
                    "site:dukersusa.com reach-in freezer solid door",
                    "site:dukersusa.com/pages/refrigeration reach-in"],
        "seed": [
            ("https://dukersusa.com/pages/refrigeration", "Dukers Reach-In Refrigeration"),
        ],
    },
    "NEIXER / NAIXER": {
        "domains": ["naixer.com", "naixercn.com"],
        "queries": ["site:naixer.com refrigerator freezer commercial refrigeration",
                    "site:naixercn.com refrigerator freezer commercial refrigeration"],
        "seed": [],
    },
    "TRUE": {
        "domains": ["truemfg.com"],
        "queries": ["site:truemfg.com/product reach-in solid door refrigerator",
                    "site:truemfg.com/product reach-in solid door freezer",
                    "site:truemfg.com/product reach-in dual temperature refrigerator freezer"],
        "seed": [
            ("https://www.truemfg.com/product-category/reach-in-refrigeration/", "True Reach-In Refrigeration"),
            ("https://www.truemfg.com/product-subcategory/reach-in-refrigerators/", "True Reach-In Refrigerators"),
        ],
    },
    "TURBO AIR": {
        "domains": ["turboairinc.com"],
        "queries": ["site:turboairinc.com/product reach-in refrigerator solid door",
                    "site:turboairinc.com/product reach-in freezer solid door",
                    "site:turboairinc.com/product dual temperature reach-in"],
        "seed": [
            ("https://www.turboairinc.com/products/", "Turbo Air Products"),
            ("https://www.turboairinc.com/product-category/product-category/reach-ins/refrigerators/solid-door/", "Turbo Air Solid Door Refrigerators"),
            ("https://www.turboairinc.com/product-category/product-category/reach-ins/freezers/solid-door-freezers/", "Turbo Air Solid Door Freezers"),
        ],
    },
}

def clean(s):
    return re.sub(r"\s+", " ", s or "").strip()

def allowed(url, domains):
    try:
        host = urlparse(url).netloc.lower().split(":")[0]
        return any(host == d or host.endswith("." + d) for d in domains)
    except Exception:
        return False

@st.cache_data(ttl=1800, show_spinner=False)
def get_html(url):
    try:
        r = requests.get(url, headers=HEADERS, timeout=TIMEOUT)
        r.raise_for_status()
        if "html" not in r.headers.get("content-type", "").lower():
            return ""
        return r.text
    except requests.RequestException:
        return ""

def extract_images(soup, base_url):
    found = []
    for tag in soup.select('meta[property="og:image"], meta[name="twitter:image"]'):
        src = tag.get("content")
        if src:
            found.append(urljoin(base_url, src))
    for img in soup.find_all("img"):
        src = img.get("data-src") or img.get("data-lazy-src") or img.get("src")
        if not src:
            continue
        full = urljoin(base_url, src)
        low = full.lower()
        if any(x in low for x in ["logo", "icon", "flag", "payment", "banner", "avatar"]):
            continue
        if full not in found:
            found.append(full)
    return found[:5]

def get_page_data(url):
    html = get_html(url)
    if not html:
        return None
    soup = BeautifulSoup(html, "html.parser")
    for x in soup(["script", "style", "noscript", "svg", "header", "footer", "nav"]):
        x.decompose()
    title = clean(soup.title.get_text(" ", strip=True)) if soup.title else ""
    h1 = clean(" ".join(x.get_text(" ", strip=True) for x in soup.find_all(["h1", "h2"])[:4]))
    text = clean(soup.get_text(" ", strip=True))
    images = extract_images(soup, url)
    return {"title": title, "heading": h1, "text": text[:30000], "images": images, "html": html}

def find_urls(brand, cfg):
    urls = {u: label for u, label in cfg["seed"]}
    # Follow product links found on manufacturer category pages.
    for base, label in list(cfg["seed"]):
        if not base.rstrip("/").endswith((".pdf", ".jpg", ".png")):
            html = get_html(base)
            if html:
                soup = BeautifulSoup(html, "html.parser")
                for a in soup.find_all("a", href=True):
                    u = urljoin(base, a["href"]).split("#")[0]
                    anchor = clean(a.get_text(" ", strip=True))
                    if allowed(u, cfg["domains"]) and any(k in (u + " " + anchor).lower()
                        for k in ["product", "refriger", "freezer", "reach-in", "model"]):
                        urls.setdefault(u, anchor or label)
    # Search each brand's own domain. Search results are accepted only if
    # the destination hostname belongs to the manufacturer.
    for query in cfg["queries"]:
        try:
            with DDGS() as ddgs:
                for item in ddgs.text(query, max_results=12):
                    u = item.get("href") or item.get("url") or ""
                    title = clean(item.get("title", ""))
                    if u and allowed(u, cfg["domains"]):
                        urls.setdefault(u, title)
        except Exception:
            pass
    return list(urls.items())[:MAX_RESULTS_PER_BRAND]

def product_type(text):
    t = text.lower()
    # Explicit dual-temperature / combination language takes priority.
    dual = ["dual temperature", "dual-temp", "refrigerator/freezer",
            "refrigerator and freezer", "combination refrigerator", "convertible refrigerator/freezer"]
    if any(x in t for x in dual):
        return "냉장·냉동 겸용"
    has_r = any(x in t for x in ["refrigerator", "refrigeration", "chiller"])
    has_f = any(x in t for x in ["freezer", "freezing"])
    if has_r and not has_f:
        return "냉장"
    if has_f and not has_r:
        return "냉동"
    return "확인 필요"

def door_count(text):
    t = text.lower()
    # Use explicit door count phrases; do not count generic occurrences of doors.
    pats = [
        r"\b([1-8])\s*(?:solid\s+|glass\s+|hinged\s+|swing\s+|full\s+|half\s+)*(?:doors?|door)\b",
        r"\b(one|two|three|four|five|six|seven|eight)\s*\(\s*([1-8])\s*\)\s*door",
        r"\b(one|two|three|four|five|six|seven|eight)[ -](?:section|door)",
    ]
    word = {"one":1,"two":2,"three":3,"four":4,"five":5,"six":6,"seven":7,"eight":8}
    for p in pats:
        m = re.search(p, t)
        if m:
            if m.lastindex and m.lastindex >= 2 and m.group(2).isdigit():
                return int(m.group(2))
            g = m.group(1)
            return int(g) if g.isdigit() else word.get(g, "확인 필요")
    return "확인 필요"

def door_style(text):
    t = text.lower()
    solid = any(x in t for x in ["solid door", "solid doors", "stainless steel door"])
    glass = any(x in t for x in ["glass door", "glass doors"])
    if solid and glass:
        return "혼합(솔리드+유리)"
    if solid:
        return "솔리드도어"
    if glass:
        return "유리도어"
    return "확인 필요"

def shape(text, url):
    t = (text + " " + url).lower()
    upright = any(x in t for x in ["reach-in", "upright", "vertical"])
    tabletop = any(x in t for x in ["countertop", "table top", "undercounter", "worktop", "prep table"])
    if upright and not tabletop:
        return "수직형"
    if tabletop and not upright:
        return "테이블형"
    return "확인 필요"

def extract_model(text, url):
    # Prefer model-like codes from page title/text, avoiding common refrigerant codes.
    patterns = [r"\b[A-Z]{1,5}\d{1,4}[A-Z0-9-]*\b", r"\b[A-Z]{1,5}-\d{2,5}[A-Z0-9-]*\b"]
    for p in patterns:
        for m in re.findall(p, text.upper()):
            if len(m) >= 4 and not m.startswith(("R290", "R600", "R134")):
                return m
    return urlparse(url).path.rstrip("/").split("/")[-1][:70] or "모델명 확인 필요"

def inspect_product(brand, url, label):
    data = get_page_data(url)
    if not data:
        return None
    text = clean(data["title"] + " " + data["heading"] + " " + data["text"])
    # Ignore generic corporate pages with no refrigeration product evidence.
    if not any(x in text.lower() for x in ["refrigerator", "refrigeration", "freezer", "reach-in", "chiller"]):
        return None
    typ = product_type(text)
    doors = door_count(text)
    style = door_style(text)
    shp = shape(text, url)
    return {
        "브랜드": brand,
        "모델명": extract_model(data["title"] + " " + data["heading"] + " " + text[:5000], url),
        "제품 종류": typ,
        "제품 형태": shp,
        "도어 수": doors,
        "도어 형태": style,
        "공식 제품 페이지": url,
        "제품 사진 링크": " | ".join(data["images"][:3]),
        "_url": url,
        "_text": text[:5000],
    }

def is_match(row, ref):
    # Product type is mandatory. Shape must match; unknowns are never silently accepted.
    return (row["제품 종류"] == ref["type"] and
            row["제품 형태"] == ref["shape"] and
            row["도어 수"] == ref["doors"] and
            row["도어 형태"] == ref["style"])

st.title("❄️ LASSELE Competitor Finder")
st.caption("6개 경쟁사 공식 사이트 검색 · 제품 사양 근거가 확인되는 항목만 표시 · 유료 API 미사용")

col1, col2 = st.columns(2)
with col1:
    selected_model = st.selectbox("LASSELE 기준 모델", list(LASSELE_MODELS.keys()), index=1)
with col2:
    selected_brands = st.multiselect("검색할 경쟁사 브랜드", list(BRANDS.keys()), default=list(BRANDS.keys()))

ref = LASSELE_MODELS[selected_model]
st.subheader(f"{selected_model} 비교 기준")
m = st.columns(4)
m[0].metric("제품 종류", ref["type"])
m[1].metric("형태", ref["shape"])
m[2].metric("도어 수", f'{ref["doors"]}도어')
m[3].metric("도어 형태", ref["style"])

if st.button("선택 브랜드 전체 검색", type="primary", use_container_width=True, disabled=not selected_brands):
    all_rows = []
    diagnostics = {}
    progress = st.progress(0)
    status = st.empty()
    for i, brand in enumerate(selected_brands, start=1):
        cfg = BRANDS[brand]
        candidates = find_urls(brand, cfg)
        rows = []
        with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
            futures = [pool.submit(inspect_product, brand, u, label) for u, label in candidates]
            for f in concurrent.futures.as_completed(futures):
                try:
                    row = f.result()
                    if row:
                        rows.append(row)
                except Exception:
                    pass
        # Remove duplicate URLs.
        rows = list({r["_url"]: r for r in rows}.values())
        all_rows.extend(rows)
        diagnostics[brand] = {"후보 URL": len(candidates), "제품 페이지 분석 성공": len(rows)}
        status.write(f"{brand}: 후보 {len(candidates)}개 / 제품 페이지 확인 {len(rows)}개")
        progress.progress(i / len(selected_brands))
    st.session_state["all_rows"] = all_rows
    st.session_state["diagnostics"] = diagnostics
    st.session_state["search_model"] = selected_model

if "all_rows" in st.session_state:
    if st.session_state.get("search_model") != selected_model:
        st.warning("비교 기준 모델이 변경되었습니다. 새 기준으로 다시 검색해 주세요.")
    else:
        rows = st.session_state["all_rows"]
        st.subheader("검색 결과")
        if not rows:
            st.warning("공식 제품 페이지를 찾지 못했습니다. 제품이 없다는 뜻은 아니며, 검색엔진 색인 또는 사이트 접근 제한일 수 있습니다.")
        else:
            df = pd.DataFrame(rows)
            df["매칭 결과"] = df.apply(lambda r: "조건 일치" if is_match(r, ref) else "조건 불일치/사양 미확인", axis=1)
            view_cols = ["브랜드", "모델명", "제품 종류", "제품 형태", "도어 수", "도어 형태", "매칭 결과", "공식 제품 페이지", "제품 사진 링크"]
            st.dataframe(
                df[view_cols],
                use_container_width=True,
                hide_index=True,
                column_config={
                    "공식 제품 페이지": st.column_config.LinkColumn("공식 제품 페이지", display_text="공식 페이지"),
                    "제품 사진 링크": st.column_config.TextColumn("제품 사진 링크", width="large"),
                },
            )
            st.caption("주의: 제품 사진은 참고 링크로 수집합니다. 이 프로그램 자체에는 사진을 보는 AI 기능이 없으므로, 사진만으로 판별해야 하는 사양을 자동 확정하지 않습니다.")
        st.subheader("브랜드별 검색 진단")
        diag = st.session_state.get("diagnostics", {})
        if diag:
            st.dataframe(pd.DataFrame([{"브랜드": k, **v} for k, v in diag.items()]), hide_index=True, use_container_width=True)

st.divider()
st.markdown("""
**브랜드 범위 안내**
- HOSHIZAKI / ATOSA / DUKERS / TRUE / TURBO AIR: 제조사 공식 도메인에서 제품 후보를 찾습니다.
- NEIXER는 기존 입력 도메인 `neixer.com`에서 공식 제품 카탈로그를 확인하지 못했습니다. 검색상 제조사 브랜드는 **NAIXER**로 확인되어 `naixer.com`, `naixercn.com`을 검색 대상으로 설정했습니다. 현재 공식 웹사이트에서 상업용 수직형 냉장·냉동고 제품군이 확인되지 않으면 결과가 없을 수 있습니다.
- 검색엔진이 색인하지 않은 제품, 국가별 사이트에만 있는 제품, 차단된 페이지는 누락될 수 있습니다.
""")
