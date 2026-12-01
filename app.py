import re
import time
import concurrent.futures
from urllib.parse import urljoin, urlparse

import pandas as pd
import requests
import streamlit as st
from bs4 import BeautifulSoup
from ddgs import DDGS

# ============================================================
# LASSELE Competitor Finder
# Official-site-only search. Unknown specifications remain unknown.
# ============================================================

st.set_page_config(page_title="LASSELE Competitor Finder", page_icon="❄️", layout="wide")

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/120 Safari/537.36"
}
TIMEOUT = 12
CACHE_TTL = 1800

LASSELE_LIST_URL = "https://www.bluenix.com/en/m21_list.php?cate=1"
LASSELE_MODELS = [
    "LR-681PC", "LR-1381PC", "LR-1981PC",
    "LF-681PC", "LF-1381PC", "LRF-1382PC"
]

# Official domains used as search boundaries.
# Hoshizaki is intentionally set to the Philippines official site per user request.
BRANDS = {
    "HOSHIZAKI": {
        "domains": ["hoshizaki.com.ph"],
        "search_label": "Hoshizaki Philippines",
    },
    "ATOSA": {
        "domains": ["atosausa.com"],
        "search_label": "Atosa",
    },
    "DUKERS": {
        "domains": ["dukersappliances.com"],
        "search_label": "Dukers",
    },
    "NEIXER": {
        "domains": ["neixer.com"],
        "search_label": "Neixer",
    },
    "TRUE": {
        "domains": ["truemfg.com"],
        "search_label": "True Manufacturing",
    },
    "TURBO AIR": {
        "domains": ["turboairinc.com"],
        "search_label": "Turbo Air",
    },
}

st.markdown("""
<style>
    .main .block-container {padding-top: 1.5rem; max-width: 1500px;}
    h1 {letter-spacing: -0.04em;}
    div[data-testid="stMetric"] {background: #f6f8fa; padding: 12px; border-radius: 10px;}
</style>
""", unsafe_allow_html=True)

st.title("❄️ LASSELE Competitor Finder")
st.caption("공식 홈페이지에서 확인 가능한 제품 정보만 수집합니다. 확인되지 않은 사양은 추측하지 않습니다.")

# ----------------------- extraction helpers -----------------------

def clean_text(s):
    return re.sub(r"\s+", " ", s or "").strip()

def fetch_page(url):
    try:
        r = requests.get(url, headers=HEADERS, timeout=TIMEOUT)
        r.raise_for_status()
        if "text/html" not in r.headers.get("Content-Type", ""):
            return ""
        return r.text
    except Exception:
        return ""

def page_text(url):
    html = fetch_page(url)
    if not html:
        return ""
    soup = BeautifulSoup(html, "html.parser")
    for tag in soup(["script", "style", "noscript", "header", "footer"]):
        tag.decompose()
    return clean_text(soup.get_text(" ", strip=True))

def extract_model(text, url=""):
    candidates = re.findall(r"\b[A-Z]{1,6}[- ]?\d{2,5}[A-Z0-9-]*\b", (text or "").upper())
    if candidates:
        # Prefer model-like tokens that contain both letters and digits.
        return candidates[0].replace(" ", "-")
    tail = urlparse(url).path.rstrip("/").split("/")[-1]
    return tail[:80] if tail else "모델명 확인 필요"

def extract_dimension(text):
    patterns = [
        r"(?:W\s*[x×]\s*D\s*[x×]\s*H|Dimensions?|Exterior Dimensions?)[^\d]{0,30}(\d{3,4}\s*[x×]\s*\d{3,4}\s*[x×]\s*\d{3,4}\s*mm)",
        r"\b(\d{3,4}\s*[x×]\s*\d{3,4}\s*[x×]\s*\d{3,4})\s*mm\b",
    ]
    for p in patterns:
        m = re.search(p, text, re.I)
        if m:
            return re.sub(r"\s+", "", m.group(1)).replace("×", " x ")
    return "확인 필요"

def extract_temperature(text):
    patterns = [
        r"(?:temperature range|range of temperature|operating temperature|temp\.? range)[^\-+\d]{0,20}([-+]?\d{1,2}\s*(?:to|~|–|-)\s*[-+]?\d{1,2}\s*°?\s*[CF])",
        r"([-+]?\d{1,2}\s*°\s*[CF]\s*(?:to|~|–|-)\s*[-+]?\d{1,2}\s*°\s*[CF])",
    ]
    for p in patterns:
        m = re.search(p, text, re.I)
        if m:
            return clean_text(m.group(1))
    return "확인 필요"

def extract_refrigerant(text):
    m = re.search(r"\b(R\s*-?\s*(?:290|600a|134a|404A|410A|448A|449A|452A|513A|1234yf))\b", text, re.I)
    return re.sub(r"\s+", "", m.group(1)).upper().replace("R-", "R") if m else "확인 필요"

def extract_door_count(text):
    patterns = [
        r"\b([1-6])\s*(?:solid\s*)?(?:swing\s*)?doors?\b",
        r"\b([1-6])[- ]door\b",
        r"\bdoors?\s*[:\-]?\s*([1-6])\b",
        r"\b(two|three|four|six)\s+doors?\b",
    ]
    words = {"two": "2", "three": "3", "four": "4", "six": "6"}
    for p in patterns:
        m = re.search(p, text, re.I)
        if m:
            v = m.group(1).lower()
            return (words.get(v, v) + "도어")
    return "확인 필요"

def extract_door_style(text):
    t = (text or "").lower()
    solid = any(x in t for x in ["solid door", "stainless steel door", "stainless door"])
    glass = any(x in t for x in ["glass door", "display door", "transparent door"])
    if solid and not glass:
        return "솔리드도어"
    if glass and not solid:
        return "유리문"
    return "형태 확인 필요"

def extract_product_shape(text, url=""):
    t = ((text or "") + " " + (url or "")).lower()
    upright_terms = ["upright", "reach-in", "reach in", "vertical refrigerator", "vertical freezer"]
    table_terms = ["undercounter", "under-counter", "worktop", "counter refrigerator", "counter freezer", "prep table"]
    upright = any(x in t for x in upright_terms)
    table = any(x in t for x in table_terms)
    if upright and not table:
        return "수직형"
    if table and not upright:
        return "테이블형"
    return "형태 확인 필요"

def allowed_official_url(url, domains):
    try:
        host = urlparse(url).netloc.lower().split(":")[0]
        return any(host == d or host.endswith("." + d) for d in domains)
    except Exception:
        return False

# ----------------------- LASSELE reference -----------------------

@st.cache_data(ttl=CACHE_TTL, show_spinner=False)
def load_lassele_reference():
    html = fetch_page(LASSELE_LIST_URL)
    if not html:
        return {}
    soup = BeautifulSoup(html, "html.parser")
    links = {}
    for a in soup.find_all("a", href=True):
        label = clean_text(a.get_text(" ", strip=True)).upper()
        href = urljoin(LASSELE_LIST_URL, a["href"])
        for model in LASSELE_MODELS:
            if model in label or model in href.upper():
                if "bluenix.com" in urlparse(href).netloc:
                    links[model] = href

    result = {}
    for model in LASSELE_MODELS:
        url = links.get(model, LASSELE_LIST_URL)
        txt = page_text(url) if url != LASSELE_LIST_URL else ""
        # Product category is directly confirmed by the official upright listing.
        row = {
            "model": model,
            "shape": "수직형",
            "door_count": extract_door_count(txt) if txt else "확인 필요",
            "door_style": extract_door_style(txt) if txt else "형태 확인 필요",
            "dimensions": extract_dimension(txt) if txt else "확인 필요",
            "temperature": extract_temperature(txt) if txt else "확인 필요",
            "refrigerant": extract_refrigerant(txt) if txt else "확인 필요",
            "url": url,
            "source": "LASSELE 공식 홈페이지",
        }
        result[model] = row

    # Explicitly verified from the user's correction and LASSELE model category.
    result["LR-1381PC"].update({
        "shape": "수직형",
        "door_count": "4도어",
        "door_style": "솔리드도어",
    })
    return result

# ----------------------- competitor search -----------------------

@st.cache_data(ttl=CACHE_TTL, show_spinner=False)
def ddgs_search(query, domain):
    try:
        with DDGS() as ddgs:
            rows = list(ddgs.text(f"site:{domain} {query}", max_results=8))
        return rows
    except Exception:
        return []

def find_candidate_urls(brand, domains, shape):
    shape_query = "commercial upright reach-in refrigerator freezer" if shape == "수직형" else "commercial undercounter worktop refrigerator freezer"
    urls = []
    for domain in domains:
        rows = ddgs_search(f"{shape_query} product specifications", domain)
        for item in rows:
            url = item.get("href") or item.get("url") or ""
            if url and allowed_official_url(url, domains):
                if url not in urls:
                    urls.append(url)
    return urls[:10]

def analyze_candidate(brand, url, required_shape):
    text = page_text(url)
    if not text:
        return None
    shape = extract_product_shape(text, url)
    # Keep only products explicitly identified as the selected product shape.
    # Unknown product types are excluded rather than guessed.
    if shape != required_shape:
        return None

    model = extract_model(text, url)
    return {
        "브랜드": brand,
        "모델명": model,
        "제품 형태": shape,
        "도어 수": extract_door_count(text),
        "도어 형태": extract_door_style(text),
        "크기 (W×D×H)": extract_dimension(text),
        "온도 범위": extract_temperature(text),
        "냉매": extract_refrigerant(text),
        "공식 제품 페이지": url,
        "_url": url,
    }

def search_brand(brand, domains, shape):
    urls = find_candidate_urls(brand, domains, shape)
    rows = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=6) as pool:
        futures = [pool.submit(analyze_candidate, brand, url, shape) for url in urls]
        for future in concurrent.futures.as_completed(futures):
            try:
                row = future.result()
                if row:
                    rows.append(row)
            except Exception:
                pass
    # De-duplicate by official page URL.
    unique = {}
    for row in rows:
        unique[row["_url"]] = row
    return list(unique.values())

# ----------------------- user interface -----------------------

ref_data = load_lassele_reference()

left, right = st.columns([1, 1])
with left:
    selected_model = st.selectbox("LASSELE 기준 모델", LASSELE_MODELS, index=1)
with right:
    selected_brands = st.multiselect(
        "검색할 경쟁사 브랜드",
        list(BRANDS.keys()),
        default=[],
        help="초기 화면에서는 브랜드가 선택되어 있지 않습니다. 검색할 브랜드만 선택하세요."
    )

ref = ref_data.get(selected_model, {
    "model": selected_model, "shape": "수직형", "door_count": "확인 필요",
    "door_style": "형태 확인 필요", "dimensions": "확인 필요",
    "temperature": "확인 필요", "refrigerant": "확인 필요",
    "url": LASSELE_LIST_URL
})

st.subheader("선택한 LASSELE 기준 사양")
st.caption("제품 형태는 공식 수직형 목록 기준이며, 나머지 항목은 공식 상세 페이지에서 명시적으로 확인된 경우에만 표시합니다.")
spec_cols = st.columns(4)
spec_cols[0].metric("제품 형태", ref["shape"])
spec_cols[1].metric("도어 수", ref["door_count"])
spec_cols[2].metric("도어 형태", ref["door_style"])
spec_cols[3].metric("크기", ref["dimensions"])
st.markdown(f"[LASSELE 공식 제품 페이지]({ref['url']})")

# Required shape is selected from verified LASSELE product category.
shape = ref["shape"]
if shape == "형태 확인 필요":
    st.error("LASSELE 기준 제품의 형태를 공식 자료에서 확인할 수 없어 검색을 중단했습니다.")
else:
    st.info(f"검색 기준: **{shape}** 제품만 검색합니다. 다른 형태의 제품은 결과에서 제외합니다.")

if st.button("경쟁사 제품 검색", type="primary", disabled=not selected_brands, use_container_width=True):
    all_results = {}
    progress = st.progress(0)
    status = st.empty()
    total = len(selected_brands)
    with concurrent.futures.ThreadPoolExecutor(max_workers=min(6, total)) as pool:
        future_map = {
            pool.submit(search_brand, brand, BRANDS[brand]["domains"], shape): brand
            for brand in selected_brands
        }
        done = 0
        for future in concurrent.futures.as_completed(future_map):
            brand = future_map[future]
            try:
                all_results[brand] = future.result()
            except Exception:
                all_results[brand] = []
            done += 1
            progress.progress(done / total)
            status.write(f"{brand} 검색 완료 ({done}/{total})")

    st.session_state["search_results"] = all_results
    st.session_state["search_model"] = selected_model
    st.session_state["search_shape"] = shape

if "search_results" in st.session_state:
    if st.session_state.get("search_model") != selected_model or st.session_state.get("search_shape") != shape:
        st.warning("기준 모델이 변경되었습니다. 변경된 기준으로 다시 검색해 주세요.")
    else:
        results = st.session_state["search_results"]
        count = sum(len(v) for v in results.values())
        st.subheader("검색 결과")
        st.metric("확인된 공식 제품 후보", count)
        for brand in selected_brands:
            brand_rows = results.get(brand, [])
            st.markdown(f"### {brand}")
            if brand_rows:
                df = pd.DataFrame(brand_rows).drop(columns=["_url"], errors="ignore")
                st.dataframe(
                    df,
                    use_container_width=True,
                    hide_index=True,
                    column_config={
                        "공식 제품 페이지": st.column_config.LinkColumn("공식 제품 페이지", display_text="페이지 열기")
                    }
                )
            else:
                st.info(f"{brand}: 선택한 제품 형태로 공식 사이트에서 확인 가능한 후보를 찾지 못했습니다. 검색 결과가 없다는 뜻이지, 해당 형태의 제품이 없다는 뜻은 아닙니다.")

st.divider()
st.caption("주의: 이 도구는 공식 사이트에서 찾은 후보를 보조적으로 분류합니다. 도어 수·도어 형태·크기·온도·냉매가 페이지에 명시되지 않으면 '확인 필요'로 남깁니다. 검색 엔진 결과 및 공식 페이지 구조 변경에 따라 검색 누락이 발생할 수 있습니다.")
