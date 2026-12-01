import re
import time
from urllib.parse import urlparse, parse_qs, unquote, urljoin

import pandas as pd
import requests
import streamlit as st
from bs4 import BeautifulSoup
from ddgs import DDGS

st.set_page_config(page_title="LASSELE Competitor Finder", page_icon="❄️", layout="wide")

PRODUCTS = {
    "LR-1381PC": {
        "brand": "LASSELE", "model": "LR-1381PC",
        "product_type": "Refrigerator", "capacity_liter": 1081,
        "width_mm": 1260, "depth_mm": 800, "height_mm": 1830,
        "door_count": 4, "door_style": "Solid Door",
        "temperature_range": "0 to +7 °C", "refrigerant": "R-134a",
    }
}

OFFICIAL_DOMAINS = {
    "TURBO AIR": "turboairinc.com",
    "TRUE": "truemfg.com",
    "HOSHIZAKI": "hoshizakiamerica.com",
    "ATOSA": "atosausa.com",
    "DUKER": "dukersusa.com",
    "NEIXER": None,
}

# 검색엔진이 결과를 주지 않는 경우를 피하기 위해 확인된 공식 카테고리 페이지를 직접 읽습니다.
CATEGORY_URLS = {
    "TURBO AIR": [
        "https://www.turboairinc.com/product-category/product-category/reach-ins/refrigerators/solid-door/",
    ],
    "TRUE": [
        "https://www.truemfg.com/product-category/reach-in-refrigeration/",
        "https://www.truemfg.com/product-subcategory/reach-in-refrigerators/",
    ],
    "ATOSA": [
        "https://atosausa.com/products/reach-ins/",
    ],
    "HOSHIZAKI": [],
    "DUKER": [],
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
        r = requests.get(url, headers=HEADERS, timeout=15)
        r.raise_for_status()
        if "html" not in r.headers.get("Content-Type", "").lower():
            return None, ""
        soup = BeautifulSoup(r.text, "html.parser")
        for tag in soup(["script", "style", "noscript", "svg", "header", "footer", "nav"]):
            tag.decompose()
        title = soup.title.get_text(" ", strip=True) if soup.title else ""
        meta_text = " ".join(
            m.get("content", "") for m in soup.find_all("meta")
            if m.get("name", "").lower() in ("description", "twitter:description")
            or m.get("property", "").lower() == "og:description"
        )
        body = soup.get_text(" ", strip=True)
        return soup, re.sub(r"\s+", " ", f"{title} {meta_text} {body}")
    except Exception:
        return None, ""


def clean_search_url(url):
    try:
        p = urlparse(url)
        if p.netloc.lower().endswith("bing.com") and p.path == "/aclick":
            val = parse_qs(p.query).get("u", [""])[0]
            decoded = unquote(val)
            if decoded.startswith(("http://", "https://")):
                return decoded
    except Exception:
        pass
    return url


def find_candidate_urls(brand, max_results=20):
    domain = OFFICIAL_DOMAINS.get(brand)
    if not domain:
        return [], ["공식 도메인 미확인"]

    found = []
    seen = set()

    # 1) 브랜드 공식 카테고리 페이지를 직접 확인
    for category_url in CATEGORY_URLS.get(brand, []):
        soup, _ = fetch_page(category_url)
        if not soup:
            continue
        for a in soup.find_all("a", href=True):
            url = urljoin(category_url, a["href"]).split("#")[0]
            if not allowed_official_url(url, brand):
                continue
            if url in seen or url.rstrip("/") == category_url.rstrip("/"):
                continue
            label = a.get_text(" ", strip=True)
            # 제품 상세 링크로 보이는 링크만 우선 수집
            if label or re.search(r"/(product|products)/", url, re.I):
                seen.add(url)
                found.append(url)

    # 2) 카테고리 페이지를 못 읽거나 제품 링크가 적으면 DDGS 검색을 보조로 사용
    if len(found) < 3:
        queries = [
            f"site:{domain} commercial reach in refrigerator",
            f"site:{domain} reach in solid door refrigerator",
            f"site:{domain} commercial refrigerator product",
        ]
        try:
            ddgs = DDGS()
            for query in queries:
                try:
                    for item in ddgs.text(query, max_results=max_results):
                        url = clean_search_url(item.get("href", ""))
                        if url and allowed_official_url(url, brand) and url not in seen:
                            seen.add(url)
                            found.append(url)
                except Exception:
                    continue
        except Exception:
            pass

    return found[:max_results * 3], []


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
        for m in re.finditer(pattern, text or "", re.I):
            candidate = m.group(1).upper().replace(" ", "-")
            if candidate not in excluded:
                return candidate
    return "확인 필요"


def door_style_from_text(text):
    t = (text or "").lower()
    if any(x in t for x in GLASS_TERMS):
        return "Glass Door"
    if any(x in t for x in SOLID_TERMS):
        return "Solid Door"
    return "형태 확인 필요"


def temperature_from_text(text):
    patterns = [
        r"(?P<a>[+-]?\d{1,2}(?:\.\d+)?)\s*°?\s*(?P<u1>[CF])\s*(?:to|through|~|–|—)\s*(?P<b>[+-]?\d{1,2}(?:\.\d+)?)\s*°?\s*(?P<u2>[CF])",
        r"(?P<a>[+-]?\d{1,2}(?:\.\d+)?)\s*(?:to|through|~|–|—)\s*(?P<b>[+-]?\d{1,2}(?:\.\d+)?)\s*°?\s*(?P<u2>[CF])",
    ]
    for pattern in patterns:
        m = re.search(pattern, text or "", re.I)
        if not m:
            continue
        a, b = float(m.group("a")), float(m.group("b"))
        unit = m.group("u2").upper()
        u1 = m.groupdict().get("u1")
        if u1 and u1.upper() != unit:
            continue
        lo, hi = sorted((a, b))
        if (unit == "C" and -50 <= lo <= hi <= 25) or (unit == "F" and -60 <= lo <= hi <= 77):
            return f"{a:g} to {b:g} °{unit}"
    return "확인 필요"


def dimensions_from_text(text):
    m = re.search(
        r"\b(\d{2,4}(?:\.\d+)?)\s*[x×X]\s*(\d{2,4}(?:\.\d+)?)\s*[x×X]\s*(\d{2,4}(?:\.\d+)?)\s*mm\b",
        text or "", re.I
    )
    return " × ".join(m.groups()) + " mm" if m else "확인 필요"


def refrigerant_from_text(text):
    m = re.search(r"\b(R[- ]?(?:290|134a|404a|600a|452a|448a|449a|513a|22))\b", text or "", re.I)
    return m.group(1).upper().replace(" ", "-") if m else "확인 필요"


def search_brand(brand, model):
    if not OFFICIAL_DOMAINS.get(brand):
        return [], [], ["공식 도메인 확인 전까지 검색 보류"]

    urls, errors = find_candidate_urls(brand)
    confirmed, uncertain = [], []
    seen_models = set()
    reference = PRODUCTS[model]

    for url in urls:
        if not allowed_official_url(url, brand):
            continue
        soup, page_text = fetch_page(url)
        if not page_text:
            continue

        # 카테고리/검색 페이지 자체가 아닌 개별 제품 페이지를 우선 처리
        lower_url = url.lower()
        if not any(x in lower_url for x in ("/product/", "/products/")):
            # 제품 링크 텍스트와 페이지 안에 모델 번호가 없는 일반 페이지는 제외
            pass

        model_number = model_from_text(page_text[:18000])
        if model_number == "확인 필요" or model_number in seen_models:
            continue
        seen_models.add(model_number)

        # 냉장고/냉동고 카테고리와 관련된 페이지만 후보로 인정
        lower = page_text.lower()
        if not any(term in lower for term in (
            "refrigerator", "refrigeration", "reach-in", "reach in", "freezer"
        )):
            continue

        style = door_style_from_text(page_text)
        record = {
            "브랜드": brand,
            "모델명": model_number,
            "도어 형태": style,
            "제품 크기 (W×D×H)": dimensions_from_text(page_text),
            "온도 범위": temperature_from_text(page_text),
            "냉매": refrigerant_from_text(page_text),
            "제품 페이지": url,
        }

        # 기준 모델은 냉장고 4도어 솔리드도어. 페이지 텍스트에서 도어 수가 확인될 때만 4도어 확정.
        door_count_match = re.search(r"\b(?:four|4)\s*(?:full\s*)?(?:door|doors)\b|\b4[- ]door\b", lower)
        if style == reference["door_style"] and door_count_match:
            confirmed.append(record)
        elif style == "형태 확인 필요" or (style == reference["door_style"] and not door_count_match):
            uncertain.append(record)
        # 유리문 제품은 메인 결과에서 제외

    return confirmed, uncertain, errors


st.title("❄️ LASSELE Competitor Finder")
st.caption("공식 제조사 카테고리와 제품 페이지를 직접 확인하는 검색 방식")

with st.sidebar:
    st.header("검색 설정")
    selected_model = st.selectbox("LASSELE 기준 모델", list(PRODUCTS.keys()))
    st.divider()
    brands = st.multiselect(
        "검색할 브랜드",
        ["TURBO AIR", "TRUE", "HOSHIZAKI", "ATOSA", "DUKER", "NEIXER"],
        default=["TURBO AIR", "TRUE", "ATOSA"],
    )

p = PRODUCTS[selected_model]
st.subheader(f"기준 제품: {p['brand']} · {p['model']}")
a, b, c, d = st.columns(4)
a.metric("제품 유형", p["product_type"])
b.metric("도어 수", f"{p['door_count']}도어")
c.metric("도어 형태", p["door_style"])
d.metric("용량", f"{p['capacity_liter']:,} L")
st.write(
    f"기준 크기: **{p['width_mm']} × {p['depth_mm']} × {p['height_mm']} mm** | "
    f"온도: **{p['temperature_range']}** | 냉매: **{p['refrigerant']}**"
)

with st.expander("직접 확인하는 공식 카테고리 페이지"):
    st.markdown(
        "- TURBO AIR: [Solid Door Reach-Ins](https://www.turboairinc.com/product-category/product-category/reach-ins/refrigerators/solid-door/)\n"
        "- TRUE: [Reach-In Refrigeration](https://www.truemfg.com/product-category/reach-in-refrigeration/)\n"
        "- ATOSA: [Reach-Ins](https://atosausa.com/products/reach-ins/)"
    )

if st.button("🔎 경쟁사 제품 검색 시작", type="primary"):
    if not brands:
        st.warning("검색할 브랜드를 선택해 주세요.")
    else:
        all_ok, all_check, messages = [], [], []
        bar = st.progress(0)
        status = st.empty()
        for i, brand in enumerate(brands):
            status.write(f"공식 사이트 확인 중: **{brand}**")
            ok, check, errs = search_brand(brand, selected_model)
            all_ok.extend(ok)
            all_check.extend(check)
            if not ok and not check:
                messages.append(f"{brand}: 공식 카테고리/제품 페이지에서 후보를 찾지 못했습니다.")
            bar.progress((i + 1) / len(brands))
            time.sleep(0.2)
        st.session_state["ok_results"] = all_ok
        st.session_state["check_results"] = all_check
        st.session_state["last_brands"] = brands
        st.session_state["search_messages"] = messages
        status.empty()
        bar.empty()
        for msg in messages:
            st.warning(msg)
        if all_ok:
            st.success(f"4도어 솔리드도어 후보 {len(all_ok)}개를 확인했습니다.")
        else:
            st.info("조건을 모두 확인한 제품은 아직 없습니다. 아래 '확인 필요' 목록도 살펴봐 주세요.")

ok_results = st.session_state.get("ok_results", [])
check_results = st.session_state.get("check_results", [])
last_brands = st.session_state.get("last_brands", brands)
cols = ["모델명", "도어 형태", "제품 크기 (W×D×H)", "온도 범위", "냉매", "제품 페이지"]

if ok_results:
    st.subheader("4도어 솔리드도어 확인 제품")
    df = pd.DataFrame(ok_results)
    for brand in last_brands:
        part = df[df["브랜드"] == brand]
        if not part.empty:
            st.markdown(f"### {brand}")
            st.dataframe(
                part[cols], use_container_width=True, hide_index=True,
                column_config={"제품 페이지": st.column_config.LinkColumn("제품 페이지", display_text="페이지 열기")}
            )
    st.download_button(
        "📥 CSV 다운로드",
        data=df[["브랜드"] + cols].to_csv(index=False).encode("utf-8-sig"),
        file_name=f"{selected_model}_competitors.csv",
        mime="text/csv",
    )

if check_results:
    with st.expander(f"도어 형태 또는 도어 수 확인 필요 ({len(check_results)}개)"):
        check_df = pd.DataFrame(check_results)
        st.dataframe(
            check_df[cols], use_container_width=True, hide_index=True,
            column_config={"제품 페이지": st.column_config.LinkColumn("제품 페이지", display_text="페이지 열기")}
        )

if not ok_results and not check_results:
    st.info("아직 검색 결과가 없습니다. 왼쪽에서 브랜드를 선택하고 검색을 시작해 주세요.")

st.caption(
    "자동 수집은 제조사 사이트의 페이지 구조와 접속 제한에 영향을 받습니다. "
    "제품 모델과 도어 수/형태는 공식 페이지에서 최종 확인해 주세요."
)
