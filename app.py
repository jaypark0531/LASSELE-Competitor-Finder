import re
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
TIMEOUT = 15
CACHE_TTL = 1800

LASSELE_LIST_URL = "https://www.bluenix.com/en/m21_list.php?cate=1"
LASSELE_MODELS = [
    "LR-681PC", "LR-1381PC", "LR-1981PC",
    "LF-681PC", "LF-1381PC", "LRF-1382PC"
]

LASSELE_REFERENCE = {
    "LR-681PC":   {"product_type": "냉장", "door_count": "2도어", "door_style": "솔리드도어", "shape": "수직형"},
    "LR-1381PC":  {"product_type": "냉장", "door_count": "4도어", "door_style": "솔리드도어", "shape": "수직형"},
    "LR-1981PC":  {"product_type": "냉장", "door_count": "6도어", "door_style": "솔리드도어", "shape": "수직형"},
    "LF-681PC":   {"product_type": "냉동", "door_count": "2도어", "door_style": "솔리드도어", "shape": "수직형"},
    "LF-1381PC":  {"product_type": "냉동", "door_count": "4도어", "door_style": "솔리드도어", "shape": "수직형"},
    "LRF-1382PC": {"product_type": "냉장·냉동 겸용", "door_count": "4도어", "door_style": "솔리드도어", "shape": "수직형"},
}


# Hoshizaki's Philippines site links its product detail pages to the
# official Hoshizaki Southeast Asia domain. Both are accepted as official.
BRANDS = {
    "HOSHIZAKI": {
        "domains": ["hoshizaki.com.ph", "hoshizaki-sea.com"],
        "search_label": "Hoshizaki Philippines",
        "listing_urls": [
            "https://hoshizaki.com.ph/product-category/refrigeration/",
        ],
        "verified_products": [
            ("https://www.hoshizaki-sea.com/product/hr-146mc-sg-premier-upright-glass-door-refrigerator-copy/", "HR-146MC-SG PREMIER UPRIGHT GLASS DOOR REFRIGERATOR"),
            ("https://www.hoshizaki-sea.com/product/hr-78mc-sld-premier-upright-long-solid-door-refrigerator/", "HR-78MC-SLD PREMIER UPRIGHT LONG SOLID DOOR REFRIGERATOR"),
            ("https://www.hoshizaki-sea.com/product/hr-148ma-s-a-fit-upright-long-solid-door-refrigerator/", "HR-148MA-S A-FIT UPRIGHT LONG SOLID DOOR REFRIGERATOR"),
            ("https://www.hoshizaki-sea.com/product/hr-128ma-s-a-fit-upright-long-solid-door-refrigerator/", "HR-128MA-S A-FIT UPRIGHT LONG SOLID DOOR REFRIGERATOR"),
            ("https://www.hoshizaki-sea.com/product/hf-128ma-s-a-fit-upright-long-solid-door-freezer/", "HF-128MA-S A-FIT UPRIGHT LONG SOLID DOOR FREEZER"),
            ("https://www.hoshizaki-sea.com/product/hr-78ma-s-a-fit-upright-long-solid-door-refrigerator/", "HR-78MA-S A-FIT UPRIGHT LONG SOLID DOOR REFRIGERATOR"),
            ("https://www.hoshizaki-sea.com/product/hf-78ma-s-a-fit-upright-long-solid-door-freezer/", "HF-78MA-S A-FIT UPRIGHT LONG SOLID DOOR FREEZER"),
        ],
        "search_terms": [
            "upright refrigerator freezer",
            "upright solid door refrigerator freezer",
            "upright glass door refrigerator freezer",
        ],
    },
    "ATOSA": {
        "domains": ["atosausa.com", "www.atosausa.com"],
        "search_label": "Atosa",
        "listing_urls": [
            "https://atosausa.com/products/reach-ins/",
        ],
        "verified_products": [
            ("https://atosausa.com/product/mbf8005gr-top-mount-two-2-door-reach-in-refrigerator/", "MBF8005GR Top Mount Two (2) Door Reach-in Refrigerator"),
            ("https://atosausa.com/product/mbf8006gr-top-mount-three-3-door-reach-in-refrigerator/", "MBF8006GR Top Mount Three (3) Door Reach-in Refrigerator"),
            ("https://atosausa.com/product/mbf8011gr-top-mount-four-4-divided-door-reach-in-refrigerator/", "MBF8011GR Top Mount Four (4) Divided Door Reach-in Refrigerator"),
        ],
        "search_terms": [
            "commercial upright reach-in refrigerator",
            "commercial upright reach-in freezer",
            "solid door reach-in refrigerator freezer",
            "glass door reach-in refrigerator freezer",
        ],
    },
    "DUKERS": {
        "domains": ["dukersappliances.com"],
        "search_label": "Dukers",
        "listing_urls": [],
        "search_terms": ["commercial upright refrigerator freezer solid door"],
    },
    "NEIXER": {
        "domains": ["neixer.com"],
        "search_label": "Neixer",
        "listing_urls": [],
        "search_terms": ["commercial upright refrigerator freezer"],
    },
    "TRUE": {
        "domains": ["truemfg.com"],
        "search_label": "True Manufacturing",
        "listing_urls": [],
        "search_terms": ["commercial reach-in refrigerator freezer solid door"],
    },
    "TURBO AIR": {
        "domains": ["turboairinc.com"],
        "search_label": "Turbo Air",
        "listing_urls": [],
        "search_terms": ["commercial upright refrigerator freezer solid door"],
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


# ----------------------- common helpers -----------------------

def clean_text(value):
    return re.sub(r"\s+", " ", value or "").strip()


def fetch_response(url):
    try:
        response = requests.get(url, headers=HEADERS, timeout=TIMEOUT)
        response.raise_for_status()
        return response
    except requests.RequestException:
        return None


def fetch_page(url):
    response = fetch_response(url)
    if not response:
        return ""
    content_type = response.headers.get("Content-Type", "").lower()
    if "text/html" not in content_type:
        return ""
    return response.text


def page_text(url):
    html = fetch_page(url)
    if not html:
        return ""
    soup = BeautifulSoup(html, "html.parser")
    for tag in soup(["script", "style", "noscript", "header", "footer"]):
        tag.decompose()
    return clean_text(soup.get_text(" ", strip=True))


def extract_product_images(url, limit=4):
    """Collect official product-page images for manual visual verification."""
    html = fetch_page(url)
    if not html:
        return []
    soup = BeautifulSoup(html, "html.parser")
    found = []
    for tag in soup.select("meta[property='og:image'], meta[name='twitter:image']"):
        value = tag.get("content", "")
        if value:
            found.append(urljoin(url, value))
    for image in soup.find_all("img"):
        value = (image.get("data-src") or image.get("data-lazy-src")
                 or image.get("data-original") or image.get("src") or "")
        if not value or value.startswith("data:"):
            continue
        alt = clean_text(image.get("alt", "")).lower()
        if any(term in alt for term in ("logo", "icon", "flag", "payment")):
            continue
        value = urljoin(url, value)
        if value not in found:
            found.append(value)
        if len(found) >= limit:
            break
    return found[:limit]


def extract_product_type(text):
    """Use explicit official product wording only; photos do not determine type."""
    t = (text or "").lower()
    combo = [
        r"refrigerator\s*[/&-]\s*freezer",
        r"refrigerator\s+and\s+freezer",
        r"refrigerator-freezer",
        r"dual[- ]temperature",
        r"refrigerator\s+freezer\s+combination",
    ]
    if any(re.search(pattern, t) for pattern in combo):
        return "냉장·냉동 겸용"
    has_freezer = bool(re.search(r"\b(freezer|freezing cabinet)\b", t))
    has_refrigerator = bool(re.search(r"\b(refrigerator|refrigeration cabinet)\b", t))
    if has_freezer and not has_refrigerator:
        return "냉동"
    if has_refrigerator and not has_freezer:
        return "냉장"
    return "확인 필요"


def allowed_official_url(url, domains):
    try:
        host = urlparse(url).netloc.lower().split(":")[0]
        return any(host == domain or host.endswith("." + domain) for domain in domains)
    except Exception:
        return False


def extract_model(text, url=""):
    text = (text or "").upper()
    patterns = [
        r"\b[A-Z]{1,6}-[A-Z0-9]{2,}(?:-[A-Z0-9]+)*\b",
        r"\b[A-Z]{1,5}\d{2,5}[A-Z0-9-]*\b",
    ]
    for pattern in patterns:
        matches = re.findall(pattern, text)
        if matches:
            # Avoid generic electrical/refrigerant strings.
            for candidate in matches:
                if re.search(r"[A-Z]", candidate) and re.search(r"\d", candidate):
                    return candidate
    tail = urlparse(url).path.rstrip("/").split("/")[-1]
    return tail[:80] if tail else "모델명 확인 필요"


def extract_dimension(text):
    patterns = [
        r"(?:outside dimensions?|exterior dimensions?|dimensions?|w\s*[x×]\s*d\s*[x×]\s*h)[^\d]{0,35}(\d{3,4}\s*[x×]\s*\d{3,4}\s*[x×]\s*\d{3,4}(?:\s*\([^)]*\))?\s*mm)",
        r"\b(\d{3,4}\s*[x×]\s*\d{3,4}\s*[x×]\s*\d{3,4})\s*mm\b",
    ]
    for pattern in patterns:
        match = re.search(pattern, text or "", re.I)
        if match:
            return re.sub(r"\s+", " ", match.group(1)).replace("×", " x ")
    return "확인 필요"


def extract_temperature(text):
    patterns = [
        r"(?:temperature setting|temperature range|range of temperature|operating temperature|temp\.?\s*range)[^+\-\d]{0,25}([-+]?\d{1,2}\s*°?\s*[CF]?\s*(?:to|~|–|-)\s*[-+]?\d{1,2}\s*°?\s*[CF])",
        r"([-+]?\d{1,2}\s*°\s*[CF]\s*(?:to|~|–|-)\s*[-+]?\d{1,2}\s*°\s*[CF])",
    ]
    for pattern in patterns:
        match = re.search(pattern, text or "", re.I)
        if match:
            return clean_text(match.group(1))
    return "확인 필요"


def extract_refrigerant(text):
    match = re.search(
        r"\b(R\s*-?\s*(?:290|600a|134a|404A|410A|448A|449A|452A|513A|1234yf))\b",
        text or "", re.I
    )
    return re.sub(r"\s+", "", match.group(1)).upper().replace("R-", "R") if match else "확인 필요"


def extract_door_count(text):
    t = (text or "").lower()
    # Handles formats such as "Two (2) Door", "4-door", "4 doors".
    patterns = [
        r"\b(one|two|three|four|five|six)\s*\(\s*([1-6])\s*\)\s*(?:full\s*)?(?:half\s*)?doors?\b",
        r"\b([1-6])\s*(?:full\s*)?(?:half\s*)?(?:solid\s*)?(?:swing\s*)?doors?\b",
        r"\b([1-6])[- ]door\b",
        r"\bdoors?\s*[:\-]?\s*([1-6])\b",
        r"\b(one|two|three|four|five|six)\s+doors?\b",
    ]
    words = {"one": "1", "two": "2", "three": "3", "four": "4", "five": "5", "six": "6"}
    for index, pattern in enumerate(patterns):
        match = re.search(pattern, t, re.I)
        if match:
            value = match.group(2) if index == 0 else match.group(1)
            value = words.get(value.lower(), value)
            return value + "도어"
    return "확인 필요"


def extract_door_style(text):
    t = (text or "").lower()
    solid_terms = ["solid door", "solid-door", "long solid door", "stainless steel door", "stainless door"]
    glass_terms = ["glass door", "glass-door", "glazed door", "display door", "transparent door"]
    solid = any(term in t for term in solid_terms)
    glass = any(term in t for term in glass_terms)
    if solid and not glass:
        return "솔리드도어"
    if glass and not solid:
        return "유리문"
    return "형태 확인 필요"


def extract_product_shape(text, url=""):
    # Listing title / product heading is stronger evidence than the full
    # description. Some Hoshizaki descriptions contain generic "undercounter"
    # wording even on products whose official title/category is UPRIGHT.
    leading = (text or "")[:350].lower()
    address = (url or "").lower()
    upright_terms = ["upright", "reach-in", "reach in", "vertical refrigerator", "vertical freezer"]
    table_terms = ["undercounter", "under-counter", "worktop", "prep table"]

    leading_upright = any(term in leading for term in upright_terms)
    leading_table = any(term in leading for term in table_terms)
    if leading_upright and not leading_table:
        return "수직형"
    if leading_table and not leading_upright:
        return "테이블형"

    # Use URL path as a second explicit signal.
    path_upright = any(term in address for term in ["upright", "reach-in", "reach-in"])
    path_table = any(term in address for term in ["undercounter", "under-counter", "worktop", "prep-table"])
    if path_upright and not path_table:
        return "수직형"
    if path_table and not path_upright:
        return "테이블형"
    return "형태 확인 필요"


# ----------------------- LASSELE reference -----------------------

@st.cache_data(ttl=CACHE_TTL, show_spinner=False)
def load_lassele_reference():
    html = fetch_page(LASSELE_LIST_URL)
    if not html:
        return {}
    soup = BeautifulSoup(html, "html.parser")
    links = {}
    for anchor in soup.find_all("a", href=True):
        label = clean_text(anchor.get_text(" ", strip=True)).upper()
        href = urljoin(LASSELE_LIST_URL, anchor["href"])
        for model in LASSELE_MODELS:
            if model in label or model in href.upper():
                if "bluenix.com" in urlparse(href).netloc:
                    links[model] = href

    result = {}
    for model in LASSELE_MODELS:
        url = links.get(model, LASSELE_LIST_URL)
        txt = page_text(url) if url != LASSELE_LIST_URL else ""
        result[model] = {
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

    # User-confirmed reference specification.
    result["LR-1381PC"].update({
        "shape": "수직형",
        "door_count": "4도어",
        "door_style": "솔리드도어",
    })
    return result


# ----------------------- official listing crawlers -----------------------

def extract_listing_links(listing_url, domains, shape):
    html = fetch_page(listing_url)
    if not html:
        return []
    soup = BeautifulSoup(html, "html.parser")
    found = []
    for anchor in soup.find_all("a", href=True):
        url = urljoin(listing_url, anchor["href"]).split("#")[0]
        if not allowed_official_url(url, domains):
            continue
        label = clean_text(anchor.get_text(" ", strip=True))
        image_alt = ""
        image = anchor.find("img")
        if image:
            image_alt = clean_text(image.get("alt", ""))
        context = clean_text(label + " " + image_alt)

        if not context or url.rstrip("/") == listing_url.rstrip("/"):
            continue
        if any(skip in url.lower() for skip in ["/tag/", "/category/", "/author/", "/cart", "/checkout", "/my-account"]):
            continue

        # Product listing context is useful for shape classification.
        if shape == "수직형":
            if not re.search(r"upright|reach[\s-]?in|vertical", context, re.I):
                continue
        elif shape == "테이블형":
            if not re.search(r"undercounter|under[\s-]?counter|worktop|prep[\s-]?table", context, re.I):
                continue

        if url not in [item[0] for item in found]:
            found.append((url, context))
    return found


@st.cache_data(ttl=CACHE_TTL, show_spinner=False)
def ddgs_search(query, domain):
    try:
        with DDGS() as ddgs:
            return list(ddgs.text(f"site:{domain} {query}", max_results=10))
    except Exception:
        return []


def find_candidate_urls(brand, config, shape):
    domains = config["domains"]
    candidates = {}

    # Seed pages that have been checked on the brand's official website.
    # This prevents search-engine indexing gaps from producing an empty result.
    for url, label in config.get("verified_products", []):
        if allowed_official_url(url, domains):
            candidates[url] = label

    # First use the brand's own product listing pages, not only search engines.
    for listing_url in config.get("listing_urls", []):
        for url, label in extract_listing_links(listing_url, domains, shape):
            candidates[url] = label

    # Search-engine discovery supplements official category crawling.
    for domain in domains:
        for term in config.get("search_terms", []):
            shape_term = "upright reach-in" if shape == "수직형" else "undercounter worktop"
            query = f"commercial {shape_term} {term} product specifications"
            for item in ddgs_search(query, domain):
                url = item.get("href") or item.get("url") or ""
                if url and allowed_official_url(url, domains):
                    label = clean_text((item.get("title") or "") + " " + (item.get("body") or ""))
                    candidates.setdefault(url, label)

    return list(candidates.items())[:35]


def analyze_candidate(brand, url, listing_context, required_shape):
    text = page_text(url)
    if not text:
        return None
    return {
        "브랜드": brand,
        "모델명": extract_model(text + " " + (listing_context or ""), url),
        "제품 종류": extract_product_type(text),
        "제품 형태": "사진 확인 필요",
        "도어 수": "사진 확인 필요",
        "도어 형태": "사진 확인 필요",
        "제품 사진": extract_product_images(url),
        "크기 (W×D×H)": extract_dimension(text),
        "온도 범위": extract_temperature(text),
        "냉매": extract_refrigerant(text),
        "공식 제품 페이지": url,
        "_url": url,
    }



def search_brand(brand, config, shape):
    candidates = find_candidate_urls(brand, config, shape)
    rows = []
    fetched_pages = 0

    with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
        futures = [
            pool.submit(analyze_candidate, brand, url, label, shape)
            for url, label in candidates
        ]
        for future in concurrent.futures.as_completed(futures):
            try:
                row = future.result()
                if row:
                    fetched_pages += 1
                    rows.append(row)
            except Exception:
                pass

    unique = {row["_url"]: row for row in rows}
    return list(unique.values()), {
        "후보 주소": len(candidates),
        "상세 페이지 읽기 성공": fetched_pages,
        "사진 확인 대상": len(unique),
    }


# ----------------------- user interface -----------------------

ref_data = load_lassele_reference()
for _model, _spec in LASSELE_REFERENCE.items():
    ref_data.setdefault(_model, {"model": _model, "url": LASSELE_LIST_URL})
    ref_data[_model].update({
        "shape": _spec["shape"],
        "door_count": _spec["door_count"],
        "door_style": _spec["door_style"],
        "product_type": _spec["product_type"],
    })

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

shape = ref["shape"]
st.info(f"검색 기준: **{shape}** 제품만 검색합니다. 다른 형태의 제품은 결과에서 제외합니다.")

if st.button("경쟁사 제품 검색", type="primary", disabled=not selected_brands, use_container_width=True):
    all_results = {}
    all_diagnostics = {}
    progress = st.progress(0)
    status = st.empty()
    total = len(selected_brands)
    with concurrent.futures.ThreadPoolExecutor(max_workers=min(6, total)) as pool:
        future_map = {
            pool.submit(search_brand, brand, BRANDS[brand], shape): brand
            for brand in selected_brands
        }
        done = 0
        for future in concurrent.futures.as_completed(future_map):
            brand = future_map[future]
            try:
                all_results[brand], all_diagnostics[brand] = future.result()
            except Exception:
                all_results[brand] = []
                all_diagnostics[brand] = {"후보 주소": 0, "상세 페이지 읽기 성공": 0, "형태 일치": 0}
            done += 1
            progress.progress(done / total)
            status.write(f"{brand} 검색 완료 ({done}/{total})")

    st.session_state["search_results"] = all_results
    st.session_state["search_diagnostics"] = all_diagnostics
    st.session_state["search_model"] = selected_model
    st.session_state["search_shape"] = shape
    st.session_state["searched_brands"] = selected_brands

if "search_results" in st.session_state:
    if st.session_state.get("search_model") != selected_model or st.session_state.get("search_shape") != shape:
        st.warning("기준 모델이 변경되었습니다. 변경된 기준으로 다시 검색해 주세요.")
    else:
        results = st.session_state["search_results"]
        shown_brands = st.session_state.get("searched_brands", selected_brands)
        count = sum(len(rows) for rows in results.values())
        st.subheader("검색 결과")
        st.metric("확인된 공식 제품 후보", count)
        for brand in shown_brands:
            brand_rows = results.get(brand, [])
            st.markdown(f"### {brand}")
            diagnostic = st.session_state.get("search_diagnostics", {}).get(brand, {})
            if diagnostic:
                st.caption(
                    f"후보 주소 {diagnostic.get('후보 주소', 0)}개 · "
                    f"상세 페이지 읽기 성공 {diagnostic.get('상세 페이지 읽기 성공', 0)}개 · "
                    f"사진 확인 대상 {diagnostic.get('사진 확인 대상', 0)}개"
                )
            if brand_rows:
                df = pd.DataFrame(brand_rows).drop(columns=["_url"], errors="ignore")
                st.dataframe(
                    df,
                    use_container_width=True,
                    hide_index=True,
                    column_config={
                        "공식 제품 페이지": st.column_config.LinkColumn(
                            "공식 제품 페이지", display_text="페이지 열기"
                        )
                    }
                )
            else:
                st.info(
                    f"{brand}: 공식 사이트에서 선택한 제품 형태의 후보를 자동 수집하지 못했습니다. "
                    "제품이 없다는 의미는 아닙니다."
                )


if "search_results" in st.session_state and st.session_state.get("search_model") == selected_model:
    st.subheader("제품 사진 및 사양 확인")
    st.caption("사진을 보고 제품 형태·도어 수·도어 형태를 직접 확인하세요. 확인 전에는 확정 매칭으로 표시하지 않습니다.")
    reference = LASSELE_REFERENCE[selected_model]
    st.write(
        f"기준: {reference['product_type']} · {reference['shape']} · "
        f"{reference['door_count']} · {reference['door_style']}"
    )
    for brand in st.session_state.get("searched_brands", []):
        for row_index, row in enumerate(st.session_state["search_results"].get(brand, [])):
            with st.expander(f"{brand} | {row['모델명']} — 사진 확인"):
                image_urls = row.get("제품 사진", [])
                if image_urls:
                    cols = st.columns(min(4, len(image_urls)))
                    for i, image_url in enumerate(image_urls):
                        with cols[i % len(cols)]:
                            st.image(image_url, use_container_width=True)
                else:
                    st.warning("공식 제품 페이지에서 사진을 수집하지 못했습니다. 공식 페이지에서 직접 확인해 주세요.")
                st.markdown(f"[공식 제품 페이지 열기]({row['공식 제품 페이지']})")
                key = f"visual_{brand}_{row_index}_{selected_model}"
                c1, c2, c3 = st.columns(3)
                with c1:
                    shape_value = st.selectbox("제품 형태", ["확인 필요", "수직형", "테이블형"], key=key+"_shape")
                with c2:
                    door_value = st.selectbox("도어 수", ["확인 필요", "1도어", "2도어", "3도어", "4도어", "5도어", "6도어"], key=key+"_door")
                with c3:
                    style_value = st.selectbox("도어 형태", ["확인 필요", "솔리드도어", "유리문", "혼합형"], key=key+"_style")
                type_options = ["확인 필요", "냉장", "냉동", "냉장·냉동 겸용"]
                detected_type = row.get("제품 종류", "확인 필요")
                default_type = detected_type if detected_type in type_options else "확인 필요"
                type_value = st.selectbox("제품 종류 (공식 설명 확인)", type_options,
                                          index=type_options.index(default_type), key=key+"_type")
                if st.button("확인 결과 저장", key=key+"_save"):
                    st.session_state.setdefault("visual_checks", {})[row["_url"]] = {
                        "제품 형태": shape_value, "도어 수": door_value,
                        "도어 형태": style_value, "제품 종류": type_value
                    }
                    st.success("확인 결과를 저장했습니다.")
                saved = st.session_state.get("visual_checks", {}).get(row["_url"])
                if saved:
                    checks = [
                        saved["제품 형태"] == reference["shape"],
                        saved["도어 수"] == reference["door_count"],
                        saved["도어 형태"] == reference["door_style"],
                        saved["제품 종류"] == reference["product_type"],
                    ]
                    if all(checks):
                        st.success("LASSELE 기준 4개 항목이 모두 일치합니다.")
                    elif all(value != "확인 필요" for value in saved.values()):
                        st.info("확인 완료: LASSELE 기준과 일부 사양이 다릅니다.")
                    else:
                        st.warning("아직 확인되지 않은 항목이 있습니다.")
                    st.json(saved)

st.divider()
st.caption(
    "주의: 공식 제품 목록과 상세 페이지의 공개 텍스트를 수집합니다. "
    "페이지 구조 변경, 국가별 사이트 차이, 검색엔진 색인 상태에 따라 일부 제품이 누락될 수 있습니다. "
    "명시적으로 확인되지 않은 사양은 '확인 필요'로 표시합니다."
)
