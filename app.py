import re
import io
import time
from urllib.parse import urlparse, urljoin, parse_qs, unquote
from concurrent.futures import ThreadPoolExecutor, as_completed

import pandas as pd
import requests
import streamlit as st
from bs4 import BeautifulSoup

try:
    from pypdf import PdfReader
except Exception:
    PdfReader = None

try:
    from ddgs import DDGS
except Exception:
    DDGS = None

st.set_page_config(page_title="LASSELE Competitor Finder", page_icon="❄️", layout="wide")

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/124.0 Safari/537.36"
}
LASSELE_LIST = "https://www.bluenix.com/en/m21_list.php?cate=1"
LASSELE_MODELS = ["LR-681PC", "LR-1381PC", "LR-1981PC", "LF-681PC", "LF-1381PC", "LRF-1382PC"]

BRANDS = ["TURBO AIR", "TRUE", "HOSHIZAKI", "ATOSA", "DUKER", "NEIXER"]
OFFICIAL_DOMAINS = {
    "TURBO AIR": ["turboairinc.com"],
    "TRUE": ["truemfg.com"],
    "HOSHIZAKI": ["hoshizaki.com.ph", "hoshizaki-sea.com"],
    "ATOSA": ["atosausa.com"],
    "DUKER": ["dukersusa.com"],
    "NEIXER": [],
}
CATEGORY_URLS = {
    "TURBO AIR": ["https://www.turboairinc.com/product-category/product-category/reach-ins/refrigerators/solid-door/"],
    "TRUE": ["https://www.truemfg.com/product-category/reach-in-refrigeration/"],
    "HOSHIZAKI": ["https://hoshizaki.com.ph/product-category/refrigeration/"],
    "ATOSA": ["https://atosausa.com/products/reach-ins/"],
    "DUKER": ["https://dukersusa.com/product-category/reach-in-refrigerators/"],
    "NEIXER": [],
}
HOSHIZAKI_PDF = "https://hoshizaki.com.ph/wp-content/uploads/2025/02/Philippines_Hoshizaki-Full-CatalogueFA_S.pdf"

GLASS_TERMS = [
    "glass door", "glass-door", "glass swing", "glass hinged", "glass model",
    "glass refrigerator", "glass freezer", "glass merchandiser", "display cooler",
    "display refrigerator", "visi cooler", "vision door", "glass front"
]
SOLID_TERMS = [
    "solid door", "solid-door", "solid swing", "solid hinged", "solid model",
    "solid refrigerator", "solid freezer"
]
REFRIGERANT_RE = re.compile(r"\bR[- ]?(?:290|134a|404a|600a|452a|448a|449a|513a|22|507a)\b", re.I)
MODEL_RE = re.compile(r"\b[A-Z]{1,8}[-]?[A-Z0-9]{2,}(?:[-][A-Z0-9]+)*\b", re.I)

def get_url_host(url):
    return urlparse(url).netloc.lower().split(":")[0].removeprefix("www.")

def is_official(url, brand):
    host = get_url_host(url)
    return any(host == d or host.endswith("." + d) for d in OFFICIAL_DOMAINS.get(brand, []))

@st.cache_data(ttl=1800, show_spinner=False)
def get_page(url):
    try:
        r = requests.get(url, headers=HEADERS, timeout=15)
        r.raise_for_status()
        ctype = r.headers.get("Content-Type", "").lower()
        if "pdf" in ctype or url.lower().endswith(".pdf"):
            return "", [], r.content, "pdf"
        soup = BeautifulSoup(r.text, "html.parser")
        links = []
        for a in soup.find_all("a", href=True):
            href = urljoin(url, a["href"].split("#")[0])
            label = a.get_text(" ", strip=True)
            if href.startswith("http"):
                links.append((href, label))
        for tag in soup(["script", "style", "noscript", "svg", "header", "footer", "nav"]):
            tag.decompose()
        title = soup.title.get_text(" ", strip=True) if soup.title else ""
        meta = " ".join(m.get("content", "") for m in soup.find_all("meta")
                        if m.get("name", "").lower() in ("description", "twitter:description")
                        or m.get("property", "").lower() == "og:description")
        text = re.sub(r"\s+", " ", f"{title} {meta} {soup.get_text(' ', strip=True)}")
        return text, links, b"", "html"
    except Exception:
        return "", [], b"", "error"

def parse_pdf_text(data):
    if not PdfReader or not data:
        return ""
    try:
        reader = PdfReader(io.BytesIO(data))
        return "\n".join(page.extract_text() or "" for page in reader.pages)
    except Exception:
        return ""

def extract_model(text, link_label=""):
    # 우선 링크 제목/페이지 제목 주변의 모델 표기를 이용하고, 일반 부품번호는 배제
    candidates = MODEL_RE.findall((link_label or "") + " " + (text or "")[:5000])
    bad = {"HOSHIZAKI", "ATOSA", "TURBO", "TRUE", "MODEL", "REFRIGERATOR", "FREEZER"}
    for c in candidates:
        c = c.upper()
        if c not in bad and re.search(r"\d", c) and len(c) >= 4:
            return c
    return "확인 필요"

def extract_dimensions(text):
    patterns = [
        r"(\d{3,4})\s*[x×X]\s*(\d{3,4})\s*[x×X]\s*(\d{3,4})\s*(?:\(\+\d+\))?\s*mm",
        r"(\d{3,4})\s*[x×X]\s*(\d{3,4})\s*[x×X]\s*(\d{3,4})\s*mm",
    ]
    for p in patterns:
        m = re.search(p, text or "", re.I)
        if m:
            return " × ".join(m.groups()) + " mm"
    return "확인 필요"

def extract_temperature(text):
    t = text or ""
    # -6°C to 12°C, -6 ~ 12 °C, 0 to +7 °C
    pats = [
        r"([+-]?\d{1,2}(?:\.\d+)?)\s*°?\s*C\s*(?:to|~|–|—|-)\s*([+-]?\d{1,2}(?:\.\d+)?)\s*°?\s*C",
        r"([+-]?\d{1,2}(?:\.\d+)?)\s*(?:to|~|–|—)\s*([+-]?\d{1,2}(?:\.\d+)?)\s*°\s*C",
    ]
    for p in pats:
        m = re.search(p, t, re.I)
        if m:
            return f"{m.group(1)} to {m.group(2)} °C"
    return "확인 필요"

def extract_refrigerant(text):
    m = REFRIGERANT_RE.search(text or "")
    return m.group(0).upper().replace(" ", "-") if m else "확인 필요"

def extract_door_style(text):
    low = (text or "").lower()
    glass = any(x in low for x in GLASS_TERMS)
    solid = any(x in low for x in SOLID_TERMS)
    if glass and not solid:
        return "유리문"
    if solid and not glass:
        return "솔리드도어"
    return "형태 확인 필요"

def extract_door_count(text):
    low = (text or "").lower()
    patterns = [
        (6, r"\b(?:six|6)\s*(?:full\s*)?doors?\b|\b6[- ]door\b"),
        (4, r"\b(?:four|4)\s*(?:full\s*)?doors?\b|\b4[- ]door\b"),
        (3, r"\b(?:three|3)\s*(?:full\s*)?doors?\b|\b3[- ]door\b"),
        (2, r"\b(?:two|2)\s*(?:full\s*)?doors?\b|\b2[- ]door\b"),
        (1, r"\b(?:one|1)\s*(?:full\s*)?doors?\b|\b1[- ]door\b"),
    ]
    for n, p in patterns:
        if re.search(p, low):
            return f"{n}도어"
    return "확인 필요"

def product_type_for_model(model):
    if model.startswith("LRF"):
        return "냉장·냉동 겸용"
    if model.startswith("LF"):
        return "냉동고"
    return "냉장고"

@st.cache_data(ttl=1800, show_spinner=False)
def get_lassele_specs(model):
    text, links, _, _ = get_page(LASSELE_LIST)
    detail_urls = []
    for url, label in links:
        if model.lower() in (label or "").lower() or model.lower() in url.lower():
            if "m21_view.php" in url:
                detail_urls.append(url)
    # 검색결과에 링크가 안 실린 경우 모델명으로 공식 사이트 검색
    if not detail_urls and DDGS:
        try:
            for item in DDGS().text(f'site:bluenix.com/en/m21_view.php "{model}"', max_results=5):
                u = item.get("href", "")
                if "bluenix.com" in u and "m21_view.php" in u:
                    detail_urls.append(u)
        except Exception:
            pass
    for url in dict.fromkeys(detail_urls):
        detail, _, _, kind = get_page(url)
        if model.lower() in detail.lower():
            return {
                "model": model, "type": product_type_for_model(model),
                "dimensions": extract_dimensions(detail),
                "temperature": extract_temperature(detail),
                "refrigerant": extract_refrigerant(detail),
                "door_count": extract_door_count(detail),
                "door_style": extract_door_style(detail),
                "url": url,
            }
    return {
        "model": model, "type": product_type_for_model(model),
        "dimensions": "공식 상세 페이지에서 확인 필요",
        "temperature": "공식 상세 페이지에서 확인 필요",
        "refrigerant": "공식 상세 페이지에서 확인 필요",
        "door_count": "공식 상세 페이지에서 확인 필요",
        "door_style": "공식 상세 페이지에서 확인 필요",
        "url": LASSELE_LIST,
    }

def candidate_links(brand, max_links=40):
    found = []
    for cat in CATEGORY_URLS.get(brand, []):
        _, links, _, _ = get_page(cat)
        for url, label in links:
            if not is_official(url, brand):
                continue
            path = urlparse(url).path.lower()
            # Atosa, Hoshizaki product detail links can be nested under /product/
            if ("/product/" in path or "/products/" in path) and "category" not in path:
                found.append((url, label))
    # Hoshizaki Philippines category pages link to the official SEA product detail pages.
    # Their Philippines PDF is also the authoritative fallback source.
    if brand == "HOSHIZAKI":
        pdf_text = ""
        _, _, pdf_bytes, _ = get_page(HOSHIZAKI_PDF)
        pdf_text = parse_pdf_text(pdf_bytes)
        # Add catalog as one official source item; handled separately in search_brand.
    if len(found) < 5 and DDGS and OFFICIAL_DOMAINS.get(brand):
        domain = OFFICIAL_DOMAINS[brand][0]
        queries = [
            f"site:{domain} reach in refrigerator product",
            f"site:{domain} reach in freezer product",
        ]
        for q in queries:
            try:
                for item in DDGS().text(q, max_results=10):
                    url = item.get("href", "")
                    if is_official(url, brand):
                        found.append((url, item.get("title", "")))
            except Exception:
                pass
    unique = []
    seen = set()
    for u, label in found:
        if u not in seen:
            seen.add(u)
            unique.append((u, label))
    return unique[:max_links]

def inspect_candidate(item, brand):
    url, label = item
    if not is_official(url, brand):
        return None
    text, _, pdf_bytes, kind = get_page(url)
    if kind == "pdf":
        text = parse_pdf_text(pdf_bytes)
    if not text:
        return None
    low = text.lower()
    if not any(k in low for k in ["refrigerator", "refrigeration", "freezer", "reach-in", "reach in"]):
        return None
    model = extract_model(text, label)
    if model == "확인 필요":
        return None
    return {
        "브랜드": brand,
        "모델명": model,
        "도어 수": extract_door_count(text),
        "도어 형태": extract_door_style((label or "") + " " + text),
        "제품 크기 (W×D×H)": extract_dimensions(text),
        "온도 범위": extract_temperature(text),
        "냉매": extract_refrigerant(text),
        "제품 페이지": url,
        "출처": "공식 제품 페이지" if kind == "html" else "공식 PDF",
    }

@st.cache_data(ttl=1800, show_spinner=False)
def search_brand(brand):
    candidates = candidate_links(brand)
    results = []
    with ThreadPoolExecutor(max_workers=8) as pool:
        futures = [pool.submit(inspect_candidate, item, brand) for item in candidates]
        for f in as_completed(futures):
            try:
                row = f.result()
                if row:
                    results.append(row)
            except Exception:
                pass

    # Hoshizaki Philippines PDF is parsed directly to prevent product-page-only misses.
    if brand == "HOSHIZAKI":
        _, _, pdf_bytes, _ = get_page(HOSHIZAKI_PDF)
        pdf_text = parse_pdf_text(pdf_bytes)
        if pdf_text:
            # PDF includes specification tables; split into model-specific blocks.
            model_positions = list(re.finditer(r"\b(?:HR|HRF|HF|FT|RT)-[A-Z0-9-]{3,}\b", pdf_text, re.I))
            for i, m in enumerate(model_positions):
                model = m.group(0).upper()
                block = pdf_text[m.start(): model_positions[i+1].start() if i+1 < len(model_positions) else min(len(pdf_text), m.start()+1400)]
                if not any(k in block.lower() for k in ["upright", "refrigerator", "freezer", "glass door", "solid door"]):
                    continue
                row = {
                    "브랜드": "HOSHIZAKI",
                    "모델명": model,
                    "도어 수": extract_door_count(block),
                    "도어 형태": extract_door_style(block),
                    "제품 크기 (W×D×H)": extract_dimensions(block),
                    "온도 범위": extract_temperature(block),
                    "냉매": extract_refrigerant(block),
                    "제품 페이지": HOSHIZAKI_PDF,
                    "출처": "Hoshizaki Philippines 공식 카탈로그 PDF",
                }
                results.append(row)

    # Deduplicate model and keep the record with the most populated specs.
    def score(r):
        fields = ["도어 수", "도어 형태", "제품 크기 (W×D×H)", "온도 범위", "냉매"]
        return sum(r[k] not in ("확인 필요", "형태 확인 필요") for k in fields)
    best = {}
    for row in results:
        key = row["모델명"]
        if key not in best or score(row) > score(best[key]):
            best[key] = row
    return list(best.values())

st.title("❄️ LASSELE Competitor Finder")
st.caption("LASSELE 공식 제품 정보와 경쟁사 제조사 공식 페이지·카탈로그를 기준으로 비교합니다.")

with st.sidebar:
    st.header("검색 설정")
    selected_model = st.selectbox("LASSELE 기준 모델", LASSELE_MODELS, index=1)
    st.divider()
    selected_brands = st.multiselect("검색할 브랜드", BRANDS, default=[])
    st.caption("검색 결과는 30분간 캐시됩니다.")

ref = get_lassele_specs(selected_model)
st.subheader(f"기준 제품: LASSELE · {selected_model}")
c1, c2, c3 = st.columns(3)
c1.metric("제품 유형", ref["type"])
c2.metric("도어 수", ref["door_count"])
c3.metric("도어 형태", ref["door_style"])
st.write(f"크기: **{ref['dimensions']}**  |  온도: **{ref['temperature']}**  |  냉매: **{ref['refrigerant']}**")
st.caption(f"LASSELE 공식 출처: {ref['url']}")

with st.expander("공식 카테고리 페이지"):
    st.markdown(
        "- HOSHIZAKI Philippines: [Refrigeration](https://hoshizaki.com.ph/product-category/refrigeration/) · "
        "[공식 카탈로그 PDF](https://hoshizaki.com.ph/wp-content/uploads/2025/02/Philippines_Hoshizaki-Full-CatalogueFA_S.pdf)\n"
        "- ATOSA: [Reach-ins](https://atosausa.com/products/reach-ins/)\n"
        "- TURBO AIR: [Solid Door Reach-Ins](https://www.turboairinc.com/product-category/product-category/reach-ins/refrigerators/solid-door/)\n"
        "- TRUE: [Reach-In Refrigeration](https://www.truemfg.com/product-category/reach-in-refrigeration/)"
    )

if st.button("🔎 경쟁사 제품 검색 시작", type="primary"):
    if not selected_brands:
        st.warning("검색할 브랜드를 선택해 주세요.")
    else:
        progress = st.progress(0)
        status = st.empty()
        by_brand = {}
        with ThreadPoolExecutor(max_workers=min(len(selected_brands), 6)) as pool:
            fmap = {pool.submit(search_brand, b): b for b in selected_brands}
            for i, f in enumerate(as_completed(fmap), start=1):
                brand = fmap[f]
                status.write(f"공식 자료 확인 중: **{brand}**")
                try:
                    by_brand[brand] = f.result()
                except Exception as e:
                    by_brand[brand] = []
                    st.warning(f"{brand}: 검색 중 오류 - {e}")
                progress.progress(i / len(selected_brands))
        st.session_state["by_brand"] = by_brand
        st.session_state["search_brands"] = selected_brands
        st.session_state["search_model"] = selected_model
        progress.empty()
        status.empty()

by_brand = st.session_state.get("by_brand", {})
brands_to_show = st.session_state.get("search_brands", [])
if by_brand:
    cols = ["모델명", "도어 수", "도어 형태", "제품 크기 (W×D×H)", "온도 범위", "냉매", "제품 페이지"]
    all_rows = []
    for brand in brands_to_show:
        rows = by_brand.get(brand, [])
        st.markdown(f"### {brand}")
        if not rows:
            st.info(f"{brand}: 공식 사이트에서 제품 후보를 찾지 못했습니다. 검색 실패를 제품 부재로 단정하지 않습니다.")
            continue
        df = pd.DataFrame(rows)
        all_rows.extend(rows)
        glass = df[df["도어 형태"] == "유리문"]
        solid = df[df["도어 형태"] == "솔리드도어"]
        unclear = df[~df["도어 형태"].isin(["유리문", "솔리드도어"])]
        if not solid.empty:
            st.markdown("**솔리드도어 제품**")
            st.dataframe(solid[cols], use_container_width=True, hide_index=True,
                         column_config={"제품 페이지": st.column_config.LinkColumn("제품 페이지", display_text="공식 페이지")})
        if not glass.empty:
            st.markdown("**유리문 제품 (별도 분류)**")
            st.dataframe(glass[cols], use_container_width=True, hide_index=True,
                         column_config={"제품 페이지": st.column_config.LinkColumn("제품 페이지", display_text="공식 페이지")})
        if not unclear.empty:
            st.markdown("**도어 형태 확인 필요**")
            st.dataframe(unclear[cols], use_container_width=True, hide_index=True,
                         column_config={"제품 페이지": st.column_config.LinkColumn("제품 페이지", display_text="공식 페이지")})
        st.caption("사양을 확인하지 못한 칸만 '확인 필요'로 표시합니다. 브랜드별 표를 따로 유지합니다.")
    if all_rows:
        export = pd.DataFrame(all_rows)
        st.download_button("📥 전체 검색 결과 CSV 다운로드",
                           export.to_csv(index=False).encode("utf-8-sig"),
                           file_name=f"{selected_model}_competitors.csv",
                           mime="text/csv")
elif not by_brand:
    st.info("왼쪽에서 경쟁사 브랜드를 선택한 뒤 검색을 시작해 주세요.")

st.caption("공식 페이지 또는 제조사 공식 카탈로그에서 확인된 정보만 표시합니다. 검색 실패는 제품이 없다는 뜻이 아닙니다.")
