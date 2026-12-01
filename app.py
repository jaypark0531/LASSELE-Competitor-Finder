import re
from urllib.parse import urlparse, parse_qs, unquote, urljoin
from concurrent.futures import ThreadPoolExecutor, as_completed

import pandas as pd
import requests
import streamlit as st
from bs4 import BeautifulSoup
from ddgs import DDGS

st.set_page_config(page_title="LASSELE Competitor Finder", page_icon="❄️", layout="wide")

# LASSELE 공식 제품 목록 및 2026-2027 제품 카탈로그를 기준으로 등록
# 높이는 기존 LR-1381PC 기준 데이터와 동일하게 제품 외형 기준 1830mm로 통일.
PRODUCTS = {
    "LR-681PC": {
        "brand": "LASSELE", "model": "LR-681PC",
        "product_type": "Refrigerator", "capacity_liter": 505,
        "width_mm": 640, "depth_mm": 800, "height_mm": 1830,
        "door_count": 2, "door_style": "Solid Door",
        "temperature_range": "0 to +7 °C", "refrigerant": "R-134a",
    },
    "LR-1381PC": {
        "brand": "LASSELE", "model": "LR-1381PC",
        "product_type": "Refrigerator", "capacity_liter": 1081,
        "width_mm": 1260, "depth_mm": 800, "height_mm": 1830,
        "door_count": 4, "door_style": "Solid Door",
        "temperature_range": "0 to +7 °C", "refrigerant": "R-134a",
    },
    "LR-1981PC": {
        "brand": "LASSELE", "model": "LR-1981PC",
        "product_type": "Refrigerator", "capacity_liter": 1667,
        "width_mm": 1900, "depth_mm": 800, "height_mm": 1830,
        "door_count": 6, "door_style": "Solid Door",
        "temperature_range": "0 to +7 °C", "refrigerant": "R-134a",
    },
    "LF-681PC": {
        "brand": "LASSELE", "model": "LF-681PC",
        "product_type": "Freezer", "capacity_liter": 500,
        "width_mm": 640, "depth_mm": 800, "height_mm": 1830,
        "door_count": 2, "door_style": "Solid Door",
        "temperature_range": "-24 to -3 °C", "refrigerant": "R-134a",
    },
    "LF-1381PC": {
        "brand": "LASSELE", "model": "LF-1381PC",
        "product_type": "Freezer", "capacity_liter": 1053,
        "width_mm": 1260, "depth_mm": 800, "height_mm": 1830,
        "door_count": 4, "door_style": "Solid Door",
        "temperature_range": "-24 to -3 °C", "refrigerant": "R-134a",
    },
    "LRF-1382PC": {
        "brand": "LASSELE", "model": "LRF-1382PC",
        "product_type": "Refrigerator + Freezer", "capacity_liter": 1014,
        "width_mm": 1260, "depth_mm": 800, "height_mm": 1830,
        "door_count": 4, "door_style": "Solid Door",
        "temperature_range": "Refrigerator 0 to +7 °C / Freezer -24 to -3 °C",
        "refrigerant": "R-134a",
    },
}

OFFICIAL_DOMAINS = {
    "TURBO AIR": "turboairinc.com",
    "TRUE": "truemfg.com",
    "HOSHIZAKI": "hoshizakiamerica.com",
    "ATOSA": "atosausa.com",
    "DUKER": "dukersusa.com",
    "NEIXER": None,
}

CATEGORY_URLS = {
    "TURBO AIR": [
        "https://www.turboairinc.com/product-category/product-category/reach-ins/refrigerators/solid-door/",
    ],
    "TRUE": [
        "https://www.truemfg.com/product-category/reach-in-refrigeration/",
    ],
    "ATOSA": [
        "https://atosausa.com/products/reach-ins/",
    ],
    "HOSHIZAKI": [],
    "DUKER": [],
    "NEIXER": [],
}

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/124.0 Safari/537.36"
}
GLASS_TERMS = [
    "glass door", "glass-door", "glass swing door", "glass hinged door",
    "glass merchandiser", "display cooler", "display refrigerator",
    "visi cooler", "vision door",
]
SOLID_TERMS = [
    "solid door", "solid-door", "solid swing door", "solid hinged door",
    "solid full door", "solid half door",
]

def allowed_official_url(url, brand):
    domain = OFFICIAL_DOMAINS.get(brand)
    if not domain:
        return False
    host = urlparse(url).netloc.lower().split(":")[0]
    return host == domain or host.endswith("." + domain)

def fetch_page(url):
    try:
        response = requests.get(url, headers=HEADERS, timeout=8)
        response.raise_for_status()
        if "html" not in response.headers.get("Content-Type", "").lower():
            return "", []
        soup = BeautifulSoup(response.text, "html.parser")
        links = [
            urljoin(url, a["href"]).split("#")[0]
            for a in soup.find_all("a", href=True)
        ]
        for tag in soup(["script", "style", "noscript", "svg", "header", "footer", "nav"]):
            tag.decompose()
        title = soup.title.get_text(" ", strip=True) if soup.title else ""
        meta_text = " ".join(
            m.get("content", "") for m in soup.find_all("meta")
            if m.get("name", "").lower() in ("description", "twitter:description")
            or m.get("property", "").lower() == "og:description"
        )
        body = soup.get_text(" ", strip=True)
        text = re.sub(r"\s+", " ", f"{title} {meta_text} {body}")
        return text, links
    except Exception:
        return "", []

def clean_search_url(url):
    try:
        parsed = urlparse(url)
        if parsed.netloc.lower().endswith("bing.com") and parsed.path == "/aclick":
            value = parse_qs(parsed.query).get("u", [""])[0]
            decoded = unquote(value)
            if decoded.startswith(("http://", "https://")):
                return decoded
    except Exception:
        pass
    return url

@st.cache_data(ttl=1800, show_spinner=False)
def find_candidate_urls(brand):
    domain = OFFICIAL_DOMAINS.get(brand)
    if not domain:
        return [], ["공식 도메인 미확인"]

    found, seen = [], set()

    # 공식 카테고리 페이지를 먼저 읽어 제품 상세 링크 수집
    for category_url in CATEGORY_URLS.get(brand, []):
        _, links = fetch_page(category_url)
        for url in links:
            if not allowed_official_url(url, brand):
                continue
            if url in seen or url.rstrip("/") == category_url.rstrip("/"):
                continue
            path = urlparse(url).path.lower()
            is_product_path = (
                "/product/" in path
                or "/products/" in path
                or path.rstrip("/").endswith("/product")
            )
            is_category_path = "category" in path or "subcategory" in path
            if is_product_path and not is_category_path:
                seen.add(url)
                found.append(url)

    # 공식 카테고리에서 후보를 거의 얻지 못했을 때만 검색엔진을 1회 사용
    if len(found) < 3:
        try:
            query = f"site:{domain} commercial reach in refrigerator freezer product"
            for item in DDGS().text(query, max_results=8):
                url = clean_search_url(item.get("href", ""))
                if url and allowed_official_url(url, brand) and url not in seen:
                    seen.add(url)
                    found.append(url)
        except Exception:
            pass

    return found[:12], []

def model_from_text(text):
    patterns = [
        r"\b([A-Z]{1,6}[- ]?\d{2,5}[A-Z0-9-]{0,10})\b",
        r"\b([A-Z]{1,6}\d{2,5}[A-Z]{1,5})\b",
    ]
    excluded = {
        "R-290", "R-134A", "R-404A", "R-600A", "R-452A",
        "R-448A", "R-449A", "R-513A", "R-22",
    }
    for pattern in patterns:
        for match in re.finditer(pattern, text or "", re.I):
            candidate = match.group(1).upper().replace(" ", "-")
            if candidate not in excluded:
                return candidate
    return "확인 필요"

def door_style_from_text(text):
    lower = (text or "").lower()
    if any(term in lower for term in GLASS_TERMS):
        return "Glass Door"
    if any(term in lower for term in SOLID_TERMS):
        return "Solid Door"
    return "형태 확인 필요"

def temperature_from_text(text):
    patterns = [
        r"(?P<a>[+-]?\d{1,2}(?:\.\d+)?)\s*°?\s*(?P<u1>[CF])\s*(?:to|through|~|–|—)\s*(?P<b>[+-]?\d{1,2}(?:\.\d+)?)\s*°?\s*(?P<u2>[CF])",
        r"(?P<a>[+-]?\d{1,2}(?:\.\d+)?)\s*(?:to|through|~|–|—)\s*(?P<b>[+-]?\d{1,2}(?:\.\d+)?)\s*°?\s*(?P<u2>[CF])",
    ]
    for pattern in patterns:
        match = re.search(pattern, text or "", re.I)
        if not match:
            continue
        a, b = float(match.group("a")), float(match.group("b"))
        unit = match.group("u2").upper()
        unit1 = match.groupdict().get("u1")
        if unit1 and unit1.upper() != unit:
            continue
        lo, hi = sorted((a, b))
        if (unit == "C" and -50 <= lo <= hi <= 25) or (unit == "F" and -60 <= lo <= hi <= 77):
            return f"{a:g} to {b:g} °{unit}"
    return "확인 필요"

def dimensions_from_text(text):
    match = re.search(
        r"\b(\d{2,4}(?:\.\d+)?)\s*[x×X]\s*(\d{2,4}(?:\.\d+)?)\s*[x×X]\s*(\d{2,4}(?:\.\d+)?)\s*mm\b",
        text or "", re.I
    )
    return " × ".join(match.groups()) + " mm" if match else "확인 필요"

def refrigerant_from_text(text):
    match = re.search(r"\b(R[- ]?(?:290|134a|404a|600a|452a|448a|449a|513a|22))\b", text or "", re.I)
    return match.group(1).upper().replace(" ", "-") if match else "확인 필요"

def door_count_confirmed(text, count):
    lower = (text or "").lower()
    words = {2: "two", 4: "four", 6: "six"}
    number_word = words.get(count)
    patterns = [rf"\b{count}\s*[- ]?\s*doors?\b", rf"\b{count}\s*door\b"]
    if number_word:
        patterns.append(rf"\b{number_word}\s*doors?\b")
    return any(re.search(pattern, lower) for pattern in patterns)

def type_matches(text, product_type):
    lower = (text or "").lower()
    if product_type == "Refrigerator":
        return any(term in lower for term in ("refrigerator", "refrigeration", "reach-in refrigerator", "reach in refrigerator"))
    if product_type == "Freezer":
        return "freezer" in lower
    return any(term in lower for term in ("refrigerator", "freezer", "dual temperature", "combination"))

def inspect_product(url, brand, reference):
    if not allowed_official_url(url, brand):
        return None
    page_text, _ = fetch_page(url)
    if not page_text:
        return None
    lower = page_text.lower()
    if not type_matches(page_text, reference["product_type"]):
        return None

    model_number = model_from_text(page_text[:18000])
    if model_number == "확인 필요":
        return None

    style = door_style_from_text(page_text)
    record = {
        "브랜드": brand,
        "모델명": model_number,
        "도어 형태": style,
        "도어 수": f"{reference['door_count']}도어 확인 필요",
        "제품 크기 (W×D×H)": dimensions_from_text(page_text),
        "온도 범위": temperature_from_text(page_text),
        "냉매": refrigerant_from_text(page_text),
        "제품 페이지": url,
    }

    count_ok = door_count_confirmed(page_text, reference["door_count"])
    if count_ok:
        record["도어 수"] = f"{reference['door_count']}도어"
    if style == "Glass Door":
        return ("exclude", record)
    if style == "Solid Door" and count_ok:
        return ("confirmed", record)
    return ("uncertain", record)

@st.cache_data(ttl=1800, show_spinner=False)
def search_brand(brand, model):
    reference = PRODUCTS[model]
    urls, errors = find_candidate_urls(brand)
    confirmed, uncertain = [], []

    # 상세 페이지는 동시에 확인해 전체 대기 시간을 줄임
    with ThreadPoolExecutor(max_workers=8) as executor:
        futures = {
            executor.submit(inspect_product, url, brand, reference): url
            for url in urls[:12]
        }
        for future in as_completed(futures):
            try:
                result = future.result()
            except Exception:
                result = None
            if not result:
                continue
            status, record = result
            if status == "confirmed":
                confirmed.append(record)
            elif status == "uncertain":
                uncertain.append(record)

    # 같은 모델이 여러 URL에서 발견되면 하나만 표시
    def unique(records):
        result, seen = [], set()
        for item in records:
            key = item["모델명"]
            if key not in seen:
                seen.add(key)
                result.append(item)
        return result

    return unique(confirmed), unique(uncertain), errors

st.title("❄️ LASSELE Competitor Finder")
st.caption("LASSELE 기준 모델을 선택하고 경쟁사 공식 홈페이지의 제품을 비교합니다.")

with st.sidebar:
    st.header("검색 설정")
    selected_model = st.selectbox(
        "LASSELE 기준 모델",
        list(PRODUCTS.keys()),
        index=1,
        format_func=lambda model: f"{model} ({PRODUCTS[model]['product_type']})",
    )
    st.divider()
    brands = st.multiselect(
        "검색할 브랜드",
        ["TURBO AIR", "TRUE", "HOSHIZAKI", "ATOSA", "DUKER", "NEIXER"],
        default=[],
        help="처음에는 선택된 브랜드가 없습니다. 검색할 브랜드를 직접 선택하세요.",
    )
    st.caption("이전 검색 결과는 약 30분간 저장되어 같은 검색을 빠르게 표시합니다.")

product = PRODUCTS[selected_model]
st.subheader(f"기준 제품: LASSELE · {product['model']}")
col1, col2, col3, col4 = st.columns(4)
col1.metric("제품 유형", product["product_type"])
col2.metric("도어 수", f"{product['door_count']}도어")
col3.metric("도어 형태", product["door_style"])
col4.metric("용량", f"{product['capacity_liter']:,} L")
st.write(
    f"기준 크기: **{product['width_mm']} × {product['depth_mm']} × {product['height_mm']} mm**  |  "
    f"온도: **{product['temperature_range']}**  |  냉매: **{product['refrigerant']}**"
)
st.caption("용량·크기·온도·냉매는 비교 참고값이며, 제품 유형·도어 수·도어 형태를 우선 비교합니다.")

if st.button("🔎 경쟁사 제품 검색 시작", type="primary"):
    if not brands:
        st.warning("검색할 브랜드를 선택해 주세요.")
    else:
        all_confirmed, all_uncertain, messages = [], [], []
        progress = st.progress(0)
        status = st.empty()

        # 선택 브랜드도 동시에 검색
        with ThreadPoolExecutor(max_workers=min(len(brands), 6)) as executor:
            future_map = {
                executor.submit(search_brand, brand, selected_model): brand
                for brand in brands
            }
            completed = 0
            for future in as_completed(future_map):
                brand = future_map[future]
                status.write(f"공식 사이트 확인 중: **{brand}**")
                try:
                    confirmed, uncertain, errors = future.result()
                except Exception as error:
                    confirmed, uncertain = [], []
                    errors = [str(error)]
                all_confirmed.extend(confirmed)
                all_uncertain.extend(uncertain)
                if not confirmed and not uncertain:
                    messages.append(f"{brand}: 공식 사이트에서 확인 가능한 제품 후보를 찾지 못했습니다.")
                completed += 1
                progress.progress(completed / len(brands))

        st.session_state["confirmed_results"] = all_confirmed
        st.session_state["uncertain_results"] = all_uncertain
        st.session_state["last_brands"] = brands
        st.session_state["last_model"] = selected_model
        st.session_state["search_messages"] = messages
        status.empty()
        progress.empty()

confirmed_results = st.session_state.get("confirmed_results", [])
uncertain_results = st.session_state.get("uncertain_results", [])
last_brands = st.session_state.get("last_brands", [])
last_model = st.session_state.get("last_model", selected_model)
columns = ["모델명", "도어 수", "도어 형태", "제품 크기 (W×D×H)", "온도 범위", "냉매", "제품 페이지"]

for message in st.session_state.get("search_messages", []):
    st.warning(message)

if confirmed_results:
    st.subheader(f"{last_model} 기준 · 도어 수와 솔리드도어 확인 제품")
    frame = pd.DataFrame(confirmed_results)
    for brand in last_brands:
        part = frame[frame["브랜드"] == brand]
        if not part.empty:
            st.markdown(f"### {brand}")
            st.dataframe(
                part[columns],
                use_container_width=True,
                hide_index=True,
                column_config={
                    "제품 페이지": st.column_config.LinkColumn("제품 페이지", display_text="페이지 열기")
                },
            )
    st.download_button(
        "📥 CSV 다운로드",
        data=frame[["브랜드"] + columns].to_csv(index=False).encode("utf-8-sig"),
        file_name=f"{last_model}_competitors.csv",
        mime="text/csv",
    )

if uncertain_results:
    with st.expander(f"도어 수 또는 도어 형태 확인 필요 ({len(uncertain_results)}개)"):
        uncertain_frame = pd.DataFrame(uncertain_results)
        st.dataframe(
            uncertain_frame[columns],
            use_container_width=True,
            hide_index=True,
            column_config={
                "제품 페이지": st.column_config.LinkColumn("제품 페이지", display_text="페이지 열기")
            },
        )

if not confirmed_results and not uncertain_results:
    st.info("검색할 브랜드를 선택하고 검색을 시작해 주세요.")

st.caption(
    "검색 결과는 제조사 공식 사이트의 공개 정보 기준입니다. "
    "공식 페이지에서 도어 수 또는 도어 형태를 확인하지 못한 제품은 별도 목록에 표시합니다."
)
