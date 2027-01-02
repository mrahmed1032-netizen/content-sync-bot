import os
import sys
import json
import time
import random
import re
import unicodedata
import urllib.parse
import base64
import hashlib
from io import BytesIO
import feedparser
import requests
from bs4 import BeautifulSoup
from PIL import Image, ImageDraw, ImageFont, ImageEnhance, ImageOps
from google import genai
from google.genai import types
sys.stdout.reconfigure(line_buffering=True)

GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY", "").strip()
OPENROUTER_API_KEY = os.environ.get("OPENROUTER_API_KEY", "").strip()
PIXABAY_API_KEY = os.environ.get("PIXABAY_API_KEY", "").strip()
UNSPLASH_ACCESS_KEY = os.environ.get("UNSPLASH_ACCESS_KEY", "").strip()
WP_URL = os.environ.get("WP_URL", "").strip().rstrip("/")
WP_USER = os.environ.get("WP_USER", "").strip()
WP_APP_PASS = os.environ.get("WP_APP_PASS", "").replace(" ", "").strip()

POSTED_FILE = "posted.txt"
STATE_FILE = "state.txt"
USED_IMAGES_FILE = "used_images.txt"
IMAGE_HASHES_FILE = "image_hashes.json"
PIPELINE_STATE_FILE = "pipeline_state.json"
SOURCES_FILE = "sources.json"

# القسم الأول (الأقسام الإخبارية: مصدر داخل المتن + سطر المصدر السفلي + روابط داخلية)
SEC1_CATEGORY_IDS = {985, 128, 129, 5, 130, 986, 987, 9}
# القسم الثاني (محتوى Evergreen: بدون مصدر نهائياً + روابط داخلية لنفس القسم)
SEC2_CATEGORY_IDS = {2, 6, 4, 988, 989, 1, 123}
PUZZLE_CATEGORY_ID = 11

INTERNAL_LINKS_CACHE = {}
WP_HEADERS = {
    "User-Agent": "AutoNewsPublisher/2.0",
    "Accept": "application/json",
    "Cache-Control": "no-cache"
}

def load_external_sources():
    default_data = {"feeds": {}, "known_sources": {}, "forbidden_anchors": []}
    raw_secret = os.environ.get("SOURCES_JSON", "").strip()
    if raw_secret:
        try:
            data = json.loads(raw_secret)
            if isinstance(data, dict):
                return {
                    "feeds": data.get("feeds", {}),
                    "known_sources": data.get("known_sources", {}),
                    "forbidden_anchors": data.get("forbidden_anchors", [])
                }
        except Exception:
            print("تعذر قراءة بيانات المصادر من المتغير المشفر.")
    if os.path.exists(SOURCES_FILE):
        try:
            with open(SOURCES_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
                if isinstance(data, dict):
                    return {
                        "feeds": data.get("feeds", {}),
                        "known_sources": data.get("known_sources", {}),
                        "forbidden_anchors": data.get("forbidden_anchors", [])
                    }
        except Exception:
            pass
    return default_data

EXTERNAL_SOURCES = load_external_sources()

def get_feeds_for_cat(cat_id, fallback_urls):
    entry = EXTERNAL_SOURCES.get("feeds", {}).get(str(cat_id))
    raw_urls = entry.get("urls", []) if isinstance(entry, dict) else (entry if isinstance(entry, list) else fallback_urls)
    resolved = []
    for item in raw_urls:
        if isinstance(item, list) and len(item) == 2:
            resolved.append(item[0].rstrip("/") + "/" + item[1].lstrip("/"))
        elif isinstance(item, str) and item.strip():
            resolved.append(item.strip())
    return resolved

CATEGORIES_CONFIG = [
    {
        "name": "أخبار عاجلة",
        "id": 985,
        "use_stock_photo": True,
        "feeds": get_feeds_for_cat(985, []),
        "style": "أسلوب خبري عاجل ومباشر وسريع الإيقاع يبدأ بأهم تطور في الحدث دون مقدمات."
    },
    {
        "name": "عجائب وغرائب",
        "id": 4,
        "use_stock_photo": True,
        "feeds": get_feeds_for_cat(4, []),
        "style": "أسلوب سردي مشوق يدخل في تفاصيل الظاهرة أو القصة الغريبة مباشرة بلغة حية."
    },
    {
        "name": "أخبار دولية",
        "id": 128,
        "use_stock_photo": True,
        "feeds": get_feeds_for_cat(128, []),
        "style": "أسلوب صحفي إخباري مباشر ورشيق يبدأ بأهم واقعة في الخبر دون مقدمات إنشائية."
    },
    {
        "name": "تغذية وجمال",
        "id": 1,
        "use_stock_photo": True,
        "feeds": get_feeds_for_cat(1, []),
        "style": "أسلوب صحي وجمالي موثوق يقدم نصائح التغذية والعناية بالبشرة بلغة بسيطة وعملية."
    },
    {
        "name": "أخبار عربية",
        "id": 129,
        "use_stock_photo": True,
        "feeds": get_feeds_for_cat(129, []),
        "style": "أسلوب صحفي عربي رفيع يغطي تطورات المنطقة بوضوح ومباشرة دون حشو."
    },
    {
        "name": "قصص وحكايات",
        "id": 6,
        "use_stock_photo": True,
        "feeds": get_feeds_for_cat(6, []),
        "style": "أسلوب حكائي إنساني قريب من القارئ يروي التفاصيل والمشاعر بصدق وبساطة."
    },
    {
        "name": "رياضة ومباريات",
        "id": 130,
        "use_stock_photo": True,
        "feeds": get_feeds_for_cat(130, []),
        "style": "أسلوب رياضي حيوي وسريع يركز على الوقائع والأرقام وتصريحات اللاعبين والمدربين."
    },
    {
        "name": "أفكار وحيل ذكية",
        "id": 2,
        "use_stock_photo": True,
        "feeds": get_feeds_for_cat(2, []),
        "style": "أسلوب عملي مباشر يشرح المشكلة والحل بخطوات واضحة وتجربة واقعية."
    },
    {
        "name": "الفن والمشاهير",
        "id": 5,
        "use_stock_photo": True,
        "feeds": get_feeds_for_cat(5, []),
        "style": "أسلوب صحافة الفن والمنوعات الجذاب الذي يروي القصة والكواليس بسلاسة."
    },
    {
        "name": "شروحات تقنية",
        "id": 988,
        "use_stock_photo": True,
        "feeds": get_feeds_for_cat(988, []),
        "style": "أسلوب تعليمي مبسط يشرح خطوات استخدام التطبيقات وحل مشاكل الهواتف والكمبيوتر بوضوح."
    },
    {
        "name": "اقتصاد وأعمال",
        "id": 986,
        "use_stock_photo": True,
        "feeds": get_feeds_for_cat(986, []),
        "style": "أسلوب اقتصادي واضح ومبسط يشرح حركة الأسواق والشركات وتأثيرها على القارئ."
    },
    {
        "name": "الطبخ والوصفات",
        "id": 989,
        "use_stock_photo": True,
        "feeds": get_feeds_for_cat(989, []),
        "style": "أسلوب مطبخي شهي ومنظم يذكر المقادير بدقة ويشرح خطوات التحضير بسلاسة."
    },
    {
        "name": "تكنولوجيا وعلوم",
        "id": 987,
        "use_stock_photo": True,
        "feeds": get_feeds_for_cat(987, []),
        "style": "أسلوب تقني وعلمي شيق يبسط الابتקارات والاكتشافات الحديثة للقارئ العام."
    },
    {
        "name": "نصائح ومنوعات",
        "id": 123,
        "use_stock_photo": True,
        "feeds": get_feeds_for_cat(123, []),
        "style": "أسلوب مجلات الأسرة والحياة اليومية بلغة دافئة وعملية ومباشرة."
    },
    {
        "name": "أزياء وموضة",
        "id": 9,
        "use_stock_photo": True,
        "feeds": get_feeds_for_cat(9, []),
        "style": "أسلوب مجلات الموضة العصري الذي يصف الصيحات وتنسيق الإطلالات بلغة طبيعية."
    },
    {
        "name": "اختبارات وألغاز",
        "id": 11,
        "use_stock_photo": True,
        "feeds": get_feeds_for_cat(11, []),
        "style": "أسلوب تفاعلي ذكي يطرح لغزاً منطقياً أو رياضياً أو استنتاجياً نصياً بالكامل دون أي إشارة لصور داخل النص."
    }
]
def _is_arabic_source(title, text=""):
    sample = f"{title} {text[:400]}"
    ar_chars = len(re.findall(r"[\u0600-\u06FF]", sample))
    return ar_chars >= 25

CATEGORY_KEYWORDS_FILTER = {
    130: {
        "include": [
            "football", "soccer", "premier league", "la liga", "serie a", "bundesliga", "ligue 1",
            "champions league", "europa league", "world cup", "euro", "afcon", "asian cup",
            "fifa", "uefa", "real madrid", "barcelona", "liverpool", "arsenal", "manchester city",
            "man city", "manchester united", "chelsea", "tottenham", "bayern", "psg", "juventus",
            "inter milan", "ac milan", "messi", "ronaldo", "salah", "mbappe", "haaland", "vinicius",
            "bellingham", "yamal", "olympics", "grand slam", "wimbledon", "roland garros", "formula 1", "f1"
        ],
        "exclude": [
            "cricket", "rugby", "baseball", "nfl", "nba", "nhl", "golf", "snooker", "darts",
            "championship", "league one", "league two", "recipe", "makeup", "horoscope", "coupon"
        ]
    },
    986: {
        "include": [
            "bitcoin", "crypto", "cryptocurrency", "ethereum", "blockchain", "binance", "coinbase",
            "apple", "amazon", "nvidia", "microsoft", "google", "alphabet", "meta", "tesla", "openai",
            "samsung", "intel", "amd", "tsmc", "netflix", "boeing", "airbus", "aramco",
            "federal reserve", "interest rate", "inflation", "recession", "gdp", "tariffs",
            "wall street", "nasdaq", "s&p 500", "oil price", "opec", "gold price", "imf", "world bank",
            "dollar", "euro", "yuan", "yen", "central bank", "stock market", "economy", "economic"
        ],
        "exclude": [
            "startup", "seed funding", "series a", "local store", "small business", "coupon", "promo code", "gift guide"
        ]
    },
    5: {
        "include": [
            "brad pitt", "tom cruise", "angelina jolie", "leonardo dicaprio", "johnny depp",
            "will smith", "dwayne johnson", "the rock", "jennifer lopez", "taylor swift", "beyonce",
            "selena gomez", "justin bieber", "shakira", "rihanna", "lady gaga", "adele", "eminem",
            "keanu reeves", "scarlett johansson", "margot robbie", "zendaya", "tom holland",
            "chris hemsworth", "robert downey", "cillian murphy", "christopher nolan", "timothee chalamet",
            "ariana grande", "kim kardashian", "kylie jenner", "kendall jenner", "david beckham",
            "jennifer aniston", "george clooney", "morgan freeman", "al pacino", "robert de niro",
            "nicole kidman", "emma watson", "daniel radcliffe", "billie eilish", "dua lipa",
            "ed sheeran", "drake", "kanye west", "miley cyrus", "katy perry", "britney spears"
        ],
        "exclude": ["recipe", "ingredients", "firmware", "router", "linux", "strictly come dancing", "country music", "hallmark", "broadway"]
    },

    9: {
        "include": ["fashion", "style", "outfit", "dress", "trend", "wear", "designer", "runway", "beauty", "skincare", "makeup", "bag", "shoes", "collection", "vogue", "wardrobe", "aesthetic", "موضة", "أزياء", "إطلالة", "ملابس", "جمال", "بشرة", "مكياج", "حقيبة", "أحذية"],
        "exclude": ["war", "missile", "airstrike", "parliament", "election", "murder", "arrested"]
    },
    2: {
        "include": ["tip", "tips", "hack", "hacks", "how to", "guide", "trick", "clean", "organize", "home", "kitchen", "shortcut", "save", "fix", "حيلة", "حيل", "نصائح", "تنظيم", "منزل", "طريقة", "خطوات", "توفير"],
        "exclude": ["obituary", "funeral", "airstrike", "war"]
    },
    988: {
        "include": ["how to", "guide", "tutorial", "app", "phone", "android", "iphone", "ios", "windows", "mac", "ai", "battery", "wifi", "browser", "settings", "feature", "update", "fix", "شرح", "تطبيق", "هاتف", "أندرويد", "آيفون", "ويندوز", "ذكاء اصطناعي", "خطوات"],
        "exclude": ["recipe", "obituary", "funeral", "airstrike", "war"]
    },
      989: {
      "include": ["recipe", "cook", "cooking", "bake", "baking", "ingredients", "dish", "meal", "dinner", "lunch", "breakfast", "dessert", "cake", "chicken", "pasta", "salad", "sauce", "وصفة", "طبخ", "مقادير", "تحضير", "طبق", "حلويات"],
      "exclude": ["election", "airstrike", "war", "firmware", "soccer", "wine", "red wine", "white wine", "mulled wine", "champagne", "beer", "vodka", "rum", "bourbon", "whiskey", "tequila", "gin", "cider", "sake", "cognac", "sangria", "mimosa", "margarita", "mojito", "cocktail", "cocktails", "jell-o shot", "jello shot", "liquor", "brandy", "alcoholic", "pork", "pork belly", "pork chop", "bacon", "ham", "prosciutto", "pepperoni", "salami", "pancetta", "chorizo", "lard", "نبيذ", "شمبانيا", "كحول", "خنزير"]
  },
    1: {
        "include": [],
        "exclude": ["recipe", "ingredients", "tablespoon", "teaspoon", "bake", "preheat", "oven", "horoscope", "zodiac", "crossword", "gift", "gifts", "advent calendar", "under $"]
    },
    123: {
        "include": [],
        "exclude": ["prince william", "kate middleton", "meghan markle", "prince harry", "king charles", "royal family", "gift", "gifts", "under $"]
    },
    4: {
        "include": [],
        "exclude": ["recipe", "coupon", "promo code", "discount", "election"]
    }
}

def load_lines(filepath):
    if not os.path.exists(filepath):
        return []
    with open(filepath, "r", encoding="utf-8") as f:
        return [line.strip() for line in f if line.strip()]

def _hash_item(val):
    clean = (val or "").split("?")[0].strip().lower()
    if not clean:
        return ""
    if re.fullmatch(r"[0-9a-f]{24}", clean):
        return clean
    return hashlib.sha256(clean.encode("utf-8")).hexdigest()[:24]

def save_posted_url(url):
    h = _hash_item(url)
    if not h:
        return
    lines = [_hash_item(x) for x in load_lines(POSTED_FILE) if _hash_item(x)]
    if h not in lines:
        lines.append(h)
    lines = lines[-3000:]
    with open(POSTED_FILE, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")

def get_next_category_index():
    if not os.path.exists(STATE_FILE):
        return 0
    with open(STATE_FILE, "r", encoding="utf-8") as f:
        val = f.read().strip()
        return int(val) if val.isdigit() else 0

def save_next_category_index(idx):
    with open(STATE_FILE, "w", encoding="utf-8") as f:
        f.write(str(idx))

def load_pipeline_state():
    if not os.path.exists(PIPELINE_STATE_FILE):
        return {}
    try:
        with open(PIPELINE_STATE_FILE, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}

def update_pipeline_state(stage, **kwargs):
    state = load_pipeline_state()
    state["timestamp"] = time.strftime("%Y-%m-%d %H:%M:%S")
    state["updated_at_ts"] = int(time.time())
    state["stage"] = stage
    for k, v in kwargs.items():
        if v is not None:
            state[k] = v
    try:
        with open(PIPELINE_STATE_FILE, "w", encoding="utf-8") as f:
            json.dump(state, f, ensure_ascii=False, indent=2)
    except Exception:
        pass

def clear_pipeline_state(completed_link=""):
    state = {
        "timestamp": time.strftime("%Y-%m-%d %H:%M:%S"),
        "updated_at_ts": int(time.time()),
        "stage": "completed"
    }
    try:
        with open(PIPELINE_STATE_FILE, "w", encoding="utf-8") as f:
            json.dump(state, f, ensure_ascii=False, indent=2)
    except Exception:
        pass

def check_duplicate_post_in_wp(title, return_full=False):
    if not title or not WP_URL:
        return None
    try:
        stop_words = {"في", "من", "على", "إلى", "عن", "مع", "بعد", "قبل", "خلال", "بين", "هذا", "هذه", "التي", "الذي", "أن", "إن", "حول", "ضد", "وفقاً", "بحسب"}
        def get_keywords(txt):
            words = re.sub(r"[^\w\u0600-\u06FF\s]", "", txt).lower().split()
            return {w for w in words if len(w) > 2 and w not in stop_words}

        target_kw = get_keywords(title)
        clean_target = re.sub(r"\W+", "", title).lower()

        endpoints = [
            f"{WP_URL}/wp-json/wp/v2/posts?per_page=25&_fields=id,title,link,categories,featured_media",
            f"{WP_URL}/wp-json/wp/v2/posts?search={urllib.parse.quote(title[:50])}&per_page=5&_fields=id,title,link,categories,featured_media"
        ]
        for ep in endpoints:
            res = requests.get(ep, headers=WP_HEADERS, timeout=10)
            if res.status_code != 200:
                continue
            for post in res.json():
                existing_title = BeautifulSoup(post.get("title", {}).get("rendered", ""), "html.parser").get_text()
                clean_existing = re.sub(r"\W+", "", existing_title).lower()
                existing_kw = get_keywords(existing_title)

                overlap = len(target_kw & existing_kw) / max(min(len(target_kw), len(existing_kw)), 1) if (target_kw and existing_kw) else 0

                if (clean_target and clean_target == clean_existing) or overlap >= 0.65:
                    if return_full:
                        return post
                    return post.get("link") or "EXISTS"
    except Exception:
        pass
    return None

def fetch_cached_category_posts(category_id, limit=20):
    """جلب آخر المقالات المنشورة وتخزينها في الذاكرة المؤقتة لمنع تكرار الاتصال بووردبريس"""
    if not WP_URL or category_id == PUZZLE_CATEGORY_ID:
        return []
    target_cats = "985,128,129" if category_id in {985, 128, 129} else str(category_id)
    if target_cats in INTERNAL_LINKS_CACHE:
        return INTERNAL_LINKS_CACHE[target_cats]
    try:
        res = requests.get(
            f"{WP_URL}/wp-json/wp/v2/posts",
            params={
                "categories": target_cats,
                "per_page": limit,
                "status": "publish",
                "_fields": "title,link"
            },
            headers=WP_HEADERS,
            timeout=10
        )
        if res.status_code == 200:
            posts_list = []
            for post in res.json():
                t = BeautifulSoup(post.get("title", {}).get("rendered", ""), "html.parser").get_text().strip()
                u = (post.get("link") or "").strip()
                if t and u:
                    posts_list.append((t, u))
            INTERNAL_LINKS_CACHE[target_cats] = posts_list
            return posts_list
    except Exception as e:
        print(f"ملاحظة عند جلب الروابط الداخلية: {e}")
    return []

def get_related_internal_links(category_id, limit=50):
    """تنسيق قائمة الروابط الداخلية المخزنة لإرسالها إلى Gemini"""
    posts_list = fetch_cached_category_posts(category_id, limit)
    return "\n".join(f"- {t} | {u}" for t, u in posts_list)

def parse_rss_safely(feed_url):
    headers = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"}
    try:
        res = requests.get(feed_url, headers=headers, timeout=10)
        return feedparser.parse(res.content)
    except Exception as e:
        print("تعذر قراءة إحدى الخلاصات الإخبارية.")
        return feedparser.parse(feed_url)

def extract_source_name(entry, final_url):
    known_sources = EXTERNAL_SOURCES.get("known_sources", {})
    full_url_low = (final_url or "").lower()
    domain = urllib.parse.urlparse(final_url).netloc.replace("www.", "").lower()
    for key, label in known_sources.items():
        if key in full_url_low or key in domain:
            return label
    if hasattr(entry, "source") and isinstance(entry.source, dict) and entry.source.get("title"):
        raw_src = entry.source["title"].strip()
        if raw_src.lower() in known_sources:
            return known_sources[raw_src.lower()]
        return raw_src
    base = domain.split(".")[0] if domain else ""
    return base.upper() if len(base) <= 4 else (base.capitalize() if base else "مصادر إعلامية")

def is_bad_logo_url(url):
    if not url:
        return True
    u = url.lower()
    bad_keywords = [
        "logo", "brand", "branded_news", "/news/1024/", "default",
        "placeholder", "breaking-news", "bbc_news", "bbc-news",
        "site-icon", "favicon", "no-image", "fallback", "avatar", "banner",
        "sprite", "icon", "pixel", "1x1", "spacer", "share", "button"
    ]
    return any(k in u for k in bad_keywords)

def fetch_article_data(url, summary):
    html_text = ""
    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36",
        "Accept": "text/html,application/xhtml+xml",
        "Accept-Language": "en-US,en;q=0.9",
    }
    full_text = ""
    final_url = url
    orig_image_url = None
    noise_phrases = (
        "subscribe", "newsletter", "sign up", "read more", "click here",
        "advertisement", "sponsored", "all rights reserved", "follow us",
        "cookie policy", "privacy policy", "terms of service", "related articles",
        "also read", "more on this", "getty images", "photo credit",
        "اشترك في", "اقرأ أيضاً", "تابعنا على", "جميع الحقوق محفوظة"
    )
    try:
        res = requests.get(url, headers=headers, timeout=12, allow_redirects=True)
        final_url = res.url
        html_text = res.text
        print(f"جلب الصفحة: HTTP {res.status_code} | حجم HTML {len(html_text)} حرف")
        soup = BeautifulSoup(res.text, "html.parser")
        if res.status_code == 403:
            save_posted_url(url)
            return "", final_url, None
        for meta_attr in ({"property": "og:image"}, {"property": "og:image:secure_url"}, {"name": "twitter:image"}):
            meta_img = soup.find("meta", attrs=meta_attr)
            if meta_img and meta_img.get("content"):
                candidate = urllib.parse.urljoin(final_url, meta_img["content"].strip())
                if candidate.startswith("http") and not any(x in candidate.lower() for x in ["googleusercontent.com", "gstatic.com", "google.com"]) and not is_bad_logo_url(candidate):
                    orig_image_url = candidate
                    break

        for tag in soup(["script", "style", "nav", "footer", "header", "aside", "form", "iframe", "noscript", "button", "svg", "figcaption"]):
            tag.decompose()

        noise_re = re.compile(r"(^|[-_\s])(ads?|advert|promo|newsletter|subscribe|sidebar|related|comments?|social|share|cookie|popup|modal|widget|author-bio|breadcrumb)([-_\s]|$)", re.I)
        for attr in ("class", "id"):
            for bad_el in soup.find_all(attrs={attr: noise_re}):
                if getattr(bad_el, "decomposed", False):
                    continue
                if len(bad_el.find_all("p")) <= 4:
                    bad_el.decompose()

        content_root = (
            soup.find("article")
            or soup.find("main")
            or soup.find(attrs={"role": "main"})
            or soup.find("div", class_=re.compile(r"(article-body|post-content|entry-content|story-body|content-body)", re.I))
            or soup
        )

        if orig_image_url is None:
            for img_tag in content_root.find_all("img"):
                raw_src = (img_tag.get("src") or img_tag.get("data-src") or img_tag.get("data-lazy-src") or "").strip()
                if not raw_src or raw_src.startswith("data:"):
                    continue
                src = urllib.parse.urljoin(final_url, raw_src)
                if src.startswith("http") and not is_bad_logo_url(src):
                    if not any(ext in src.lower() for ext in [".svg", ".gif"]):
                        orig_image_url = src
                        break

        clean_blocks = []
        seen_txt = set()
        for el in content_root.find_all(["p", "h2", "h3", "li"]):
            txt = re.sub(r"\s+", " ", el.get_text()).strip()
            low_txt = txt.lower()
            min_len = 20 if el.name in ("h2", "h3") else 40
            if len(txt) < min_len:
                continue
            if any(np in low_txt for np in noise_phrases) and len(txt) < 160:
                continue
            if txt not in seen_txt:
                seen_txt.add(txt)
                if el.name in ("h2", "h3"):
                    clean_blocks.append(f"[H2] {txt}")
                else:
                    clean_blocks.append(txt)
        full_text = "\n".join(clean_blocks[:65])
    except Exception as e:
        print(f"ملاحظة عند جلب الصفحة: {e}")

    if len(full_text) < 800 and html_text:
        try:
            import trafilatura
            t = trafilatura.extract(html_text, include_comments=False, favor_recall=True)
            if t and len(t) > len(full_text):
                full_text = t
                print(f"تم الاستخراج بمكتبة trafilatura ({len(t)} حرف).")
        except Exception as e:
            print(f"تعذر استخدام trafilatura: {e}")

    if len(full_text) < 250:
        clean_summary = re.sub(r"\s+", " ", BeautifulSoup(summary, "html.parser").get_text()).strip()
        if len(clean_summary) > len(full_text):
            full_text = clean_summary
    return full_text, final_url, orig_image_url

def is_topic_relevant(category_id, title, text):
    if _is_arabic_source(title, text):
        if category_id == 5:
            ar_noise = ("انفجار", "مصرع", "حادث", "سعر الدولار", "قطع المياه", "الثانوية العامة", "سكك حديد", "طقس", "التموين", "مقتل", "حريق")
            if any(w in (title or "") for w in ar_noise):
                return False, "خبر حوادث أو خدمات غير مرتبط بالفن والمشاهير"
        return True, "مصدر عربي معفى من فلتر الكلمات الأجنبية"

    rules = CATEGORY_KEYWORDS_FILTER.get(category_id)
    if not rules:
        return True, "لا توجد قيود مسبقة"
    combined = f"{title} {text[:1500]}".lower()
    for ex in rules.get("exclude", []):
        if re.search(r"\b" + re.escape(ex.lower()) + r"\b", combined):
            return False, f"تطابق كلمة مستبعدة ({ex})"
    inc = rules.get("include", [])
    if inc and not any(re.search(r"\b" + re.escape(k.lower()) + r"\b", combined) for k in inc):
        return False, "لا يحتوي على كلمات مفتاحية مطابقة للقسم"
    return True, "متوافق"

def looks_like_deal(url, title, text=""):
    path = urllib.parse.urlparse(url).path.lower()
    t = (title or "").lower()
    body = (text or "")[:1500].lower()
    url_hits = (
        "/ad/", "/deals", "/deal-", "/coupon", "/promo-code", "/promo-codes",
        "/gift-guide", "/black-friday", "/cyber-monday", "/sale", "/affiliate", "/shopping"
    )
    title_hits = (
        "% off", "on sale", "sale:", "discount", "deal:", "deals:", "coupon",
        "promo code", "price drop", "black friday", "cyber monday", "best deals",
        "tech deals", "deals of the week", "lowest price", "save $"
    )
    if any(h in path for h in url_hits) or any(h in t for h in title_hits):
        return True
    if body:
        discount_signals = len(re.findall(r"(\d+%\s*off|save\s*\$\d+|down\s*from\s*\$\d+|was\s*\$\d+|promo\s*code|affiliate\s*commission)", body))
        if discount_signals >= 2:
            return True
    return False

NARRATIVE_MODES = [
    "ابدأ فوراً بالحدث أو النتيجة الأهم في جملة خبرية قصيرة ومباشرة دون أي تمهيد عام، ثم انتقل إلى الخلفية والتفاصيل بإيقاع صحفي طبيعي يراعي تنوع طول الفقرات.",
    "ادخل إلى صلب الموضوع عبر تفصيل محدد أو رقم لافت من المصدر، واتبع أسلوب السرد وتفاوت أطوال الفقرات الموجود في النص الأصلي بسلاسة.",
    "اروِ القصة بتسلسل زمني أو سببي طبيعي كما يكتب محرر صحفي محترف في غرفة أخبار، مع التنقل السلس بين الوقائع والتصريحات دون مقدمات تعريفية أو فقرة ختامية تلخيصية."
]

GEMINI_CLIENT = genai.Client(
    api_key=GEMINI_API_KEY
) if GEMINI_API_KEY else None

GEMINI_MODELS_CHAIN = [
    "gemini-3.5-flash-lite",
    "gemini-3.6-flash",
]

EXHAUSTED_MODELS = set()

CURRENT_ARTICLE_TOKENS = 0
CURRENT_ARTICLE_REQUESTS = 0
TOKEN_STATS_FILE = "token_stats.json"

def generate_json_with_fallback(prompt, temperature=0.85, top_p=0.95, image_bytes=None, image_mime="image/jpeg", skip_lite=False, model_chain=None, timeout_s=None):
    global LAST_MODEL_USED, CURRENT_ARTICLE_TOKENS, CURRENT_ARTICLE_REQUESTS
    chain = list(model_chain or GEMINI_MODELS_CHAIN)
    if image_bytes and not skip_lite:
        chain = [m for m in chain if "lite" in m] + [m for m in chain if "lite" not in m]
    elif skip_lite:
        chain = [m for m in chain if "lite" not in m] + [m for m in chain if "lite" in m]
    models = [m for m in chain if m not in EXHAUSTED_MODELS]
    if not models:
        raise RuntimeError("429_DAILY_QUOTA_EXHAUSTED")
    last_err = None
    for outer_round in range(2):
        models = [m for m in chain if m not in EXHAUSTED_MODELS]
        if not models:
            break
        for model_name in models:
            max_tries = 2
            for attempt in range(max_tries):
                try:
                    contents = [prompt]
                    if image_bytes:
                        contents = [types.Part.from_bytes(data=image_bytes, mime_type=image_mime), prompt]
                    cfg = types.GenerateContentConfig(
                        temperature=temperature,
                        top_p=top_p,
                        response_mime_type="application/json",
                    )
                    if timeout_s:
                        cfg.http_options = types.HttpOptions(timeout=int(timeout_s * 1000))
                    response = GEMINI_CLIENT.models.generate_content(model=model_name, contents=contents, config=cfg)
                    CURRENT_ARTICLE_REQUESTS += 1
                    if getattr(response, "usage_metadata", None):
                        CURRENT_ARTICLE_TOKENS += response.usage_metadata.total_token_count or 0
                    time.sleep(3.5 if "lite" in model_name else 4.5)
                    LAST_MODEL_USED = model_name
                    return response.text
                except Exception as e:
                    last_err = e
                    err_str = str(e)
                    if "429" in err_str or "RESOURCE_EXHAUSTED" in err_str:
                        if "PerDay" in err_str or "per day" in err_str.lower() or "limit: 20" in err_str:
                            EXHAUSTED_MODELS.add(model_name)
                            print(f"انتهت الحصة اليومية للنموذج ({model_name})، الانتقال للنموذج التالي...")
                            break
                        m2 = re.search(r"retry in ([\d.]+)s", err_str)
                        wait = min(float(m2.group(1)) + 2, 65) if m2 else 20
                        print(f"تجاوز حد الطلبات في الدقيقة، انتظار {wait:.0f} ثانية ثم إعادة المحاولة...")
                        time.sleep(wait)
                        continue
                    if "404" in err_str or "NOT_FOUND" in err_str:
                        EXHAUSTED_MODELS.add(model_name)
                        print(f"النموذج ({model_name}) غير متاح لحسابك، تم تجاوزه.")
                        break
                    if "503" in err_str or "UNAVAILABLE" in err_str:
                        if "lite" in model_name and attempt < max_tries - 1:
                            wait_503 = 4
                            print(f"النموذج ({model_name}) مزدحم، انتظار {wait_503} ثوانٍ ثم إعادة المحاولة...")
                            time.sleep(wait_503)
                            continue
                        print(f"النموذج ({model_name}) مزدحم مؤقتاً، الانتقال للنموذج التالي...")
                        time.sleep(2)
                        break
                    raise
        if any("lite" in m and m not in EXHAUSTED_MODELS for m in chain) and outer_round == 0:
            print("النموذج الاحتياطي مستنفد يومياً؛ انتظار 6 ثوانٍ لإعادة المحاولة على gemini-3.5-flash-lite...")
            time.sleep(6)
            continue
        break

    if all(m in EXHAUSTED_MODELS for m in chain):
        raise RuntimeError("429_DAILY_QUOTA_EXHAUSTED")
    if last_err:
        raise last_err
    raise RuntimeError("لا يوجد نموذج متاح")



def log_article_token_summary():
    global CURRENT_ARTICLE_TOKENS, CURRENT_ARTICLE_REQUESTS
    if CURRENT_ARTICLE_TOKENS <= 0 and CURRENT_ARTICLE_REQUESTS <= 0:
        return

    stats = {"total_tokens": 0, "total_requests": 0, "articles_count": 0}
    if os.path.exists(TOKEN_STATS_FILE):
        try:
            with open(TOKEN_STATS_FILE, "r", encoding="utf-8") as f:
                loaded = json.load(f)
                stats["total_tokens"] = loaded.get("total_tokens", 0)
                stats["total_requests"] = loaded.get("total_requests", 0)
                stats["articles_count"] = loaded.get("articles_count", 0)
        except Exception:
            pass

    stats["total_tokens"] += CURRENT_ARTICLE_TOKENS
    stats["total_requests"] += CURRENT_ARTICLE_REQUESTS
    stats["articles_count"] += 1

    avg_tokens = stats["total_tokens"] // stats["articles_count"]
    avg_requests = round(stats["total_requests"] / stats["articles_count"], 1)

    try:
        with open(TOKEN_STATS_FILE, "w", encoding="utf-8") as f:
            json.dump(stats, f, ensure_ascii=False, indent=2)
    except Exception:
        pass

    print(f"📊 المقال: {CURRENT_ARTICLE_TOKENS} توكن / {CURRENT_ARTICLE_REQUESTS} طلب (RPD) | المتوسط التراكمي ({stats['articles_count']} مقال): {avg_tokens} توكن / {avg_requests} طلب")
    CURRENT_ARTICLE_TOKENS = 0
    CURRENT_ARTICLE_REQUESTS = 0

def fetch_image_bytes_for_vision(url):
    if not url or is_bad_logo_url(url):
        return None, None
    try:
        headers = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"}
        res = requests.get(url, headers=headers, timeout=10)
        res.raise_for_status()
        ctype = res.headers.get("Content-Type", "image/jpeg").split(";")[0].strip().lower()
        if not ctype.startswith("image/") or "svg" in ctype or "gif" in ctype:
            return None, None
        if len(res.content) > 5 * 1024 * 1024:
            return None, None
        return res.content, ctype
    except Exception:
        return None, None


MAX_COPY_RATIO = 0.30

def _copy_ratio(source, html):
    """نسبة العبارات الرباعية المنسوخة من المصدر، دون احتساب الاقتباسات المباشرة."""
    def words(x):
        x = re.sub(r"«[^»]*»|<[^>]+>", " ", x or "")
        return _norm(re.sub(r"[^\w\u0600-\u06FF\s]|[«»،؛؟]", " ", x)).split()
    s, g = words(source), words(html)
    if len(s) < 20 or len(g) < 20:
        return 0.0
    grams = {tuple(s[i:i+4]) for i in range(len(s) - 3)}
    out = [tuple(g[i:i+4]) for i in range(len(g) - 3)]
    return sum(x in grams for x in out) / len(out)

_FACTS_CACHE = {}

def _extract_facts(title, content):
    """للمصادر العربية: يستخلص الوقائع ليُكتب المقال منها دون رؤية صياغة المصدر."""
    key = (title, content)
    if key in _FACTS_CACHE:
        return _FACTS_CACHE[key]
    content = re.sub(r'["“”]([^"“”\n]*)["“”]', r"«\1»", content)
    prompt = (
        "استخلص كل وقائع الخبر التالي في نقاط قصيرة مستقلة، بصياغتك أنت لا بجمل المصدر.\n"
        "- لا تُسقط أي واقعة أو طرف أو اتهام أو رد.\n"
        "- اذكر في كل نقطة صاحب القول بدقة كما ورد (الجهة أو الوزارة أو الشخص) ولا تخلط بينهم.\n"
        "- احتفظ بالأسماء والأرقام والتواريخ، وبالاقتباسات المباشرة المهمة بين «».\n"
        "- رتّب النقاط حسب الأهمية لا حسب ترتيب المصدر: أهم نتيجة أولاً، ثم تفاصيلها، ثم الشهادات والردود، ثم الخلفية.\n"
        "- حافظ على درجة اليقين كما في المصدر: (من المتوقع، يدرس، يُرجّح، بحسب، اتهم) لا تتحول إلى خبر مؤكد، وما لم يقع بعد لا يُكتب بصيغة الماضي.\n"
        "- كل ادعاء أو واقعة في نقطة مستقلة مع سياقها وزمنها ووسيلتها كما وردت، ولا تدمج واقعتين: اتهام سابق أو حادثة أخرى يُذكر منفصلاً ولا تُنسب تفاصيله (كالسلاح أو المكان) إلى الحدث الحالي.\n"
        "- صُغ وقائع الخلفية بكلماتك أنت، واذكر أنها سابقة للحدث، ولا تُسقط النقطة البارزة في العنوان.\n"
        "- لا تضف أي معلومة من خارج النص.\n"
        'أرجع JSON فقط: {"facts": ["...", "..."]}\n\n'
        f"العنوان: {title}\nالنص: {content[:14000]}"
    )
    try:
        raw = generate_json_with_fallback(prompt, temperature=0.2, top_p=0.9)
        facts = json.loads(raw[raw.find("{"):raw.rfind("}") + 1]).get("facts") or []
        facts = [str(f).strip() for f in facts if str(f).strip()]
        if len(facts) >= 5:
            print(f"المصدر عربي: استُخلصت {len(facts)} واقعة، والكتابة منها دون نص المصدر.")
            _FACTS_CACHE[key] = "وقائع الخبر (اكتب منها مقالاً بأسلوبك، ولا تنقلها نقاطاً):\n- " + "\n- ".join(facts)
            return _FACTS_CACHE[key]
        print("تنبيه: الوقائع المستخلصة قليلة، سيُستخدم نص المصدر.")
    except Exception as e:
        print(f"تنبيه: تعذر استخلاص الوقائع ({type(e).__name__})، سيُستخدم نص المصدر.")
    return content[:14000]

def rewrite_with_gemini(title, content, style, category_name, category_id=0, source_name="", internal_links="", is_riddle=False, image_bytes=None, image_mime="image/jpeg", recent_titles=None):
    recent_rule = ""
    if recent_titles:
        recent_rule = (
            "- إذا كان الخبر يغطي الحدث نفسه الذي تغطيه إحدى العناوين التالية المنشورة مؤخراً في الموقع (حتى لو اختلفت الصياغة)، أرجع {\"skip\": true}:\n"
            + "\n".join(f"  • {t}" for t in recent_titles[:30]) + "\n"
        )
    chosen_structure = random.choice(NARRATIVE_MODES)
    paragraph_rule = (
        "المصدر عربي: اكتب بالهرم المقلوب (الخلاصة الأهم، ثم التفاصيل، ثم الخلفية) بترتيبك أنت، وادمج الوقائع المترابطة في فقرات بأسلوبك."
        if _is_arabic_source(title, content) else "حاكِ تفاوت أطوال الفقرات في المصدر."
    )
    is_sec1_news = category_id in SEC1_CATEGORY_IDS
    lead_source_rule = (
        f"0. قاعدة إلزامية لأقسام القسم الأول: اذكر اسم المصدر ({source_name}) مرة واحدة داخل المتن من **الفقرة الثانية فصاعداً** (ويفضّل الثانية أو الثالثة)، بأسلوب صحفي بشري طبيعي نصاً فقط بدون أي رابط أو وسم <a> (مثل: ووفقاً لتقارير {source_name}، أو بحسب ما نقلته {source_name}). يُمنع منعاً باتاً ذكر المصدر أو أي عبارة إسناد إليه (نقلاً عن، وفقاً لـ، بحسب، أفادت تقارير) في الفقرة الأولى أو العنوان أو النقاط الملخصة أو meta_description، وافتح المقال بالخبر نفسه مباشرة. يُمنع تسليم المقال دون ذكر المصدر داخل المتن.\n"
        if (is_sec1_news and source_name) else ""
    )

    if is_riddle:
        prompt = (
            "أنت كاتب ألغاز واختبارات ذكاء عربي محترف تكتب لموقع إخباري عربي.\n"
            f"المطلوب: {title}\n\n"
            "تعليمات كتابة اللغز:\n"
            "1. اكتب قصة اللغز بأسلوب قصصي ممتع وواضح يتراوح بين 240 و 350 كلمة.\n"
            "2. اذكر جميع المعطيات والأدلة والتفاصيل الزمنية والمكانية بوضوح داخل النص حتى يستطيع القارئ استنتاج الحل بنفسه من قراءة النص وحده.\n"
            "3. يُمنع منعاً باتاً الإشارة إلى أي صورة أو رسم بصري غير موجود في النص.\n"
            "4. لا تكشف الإجابة في الفقرات العادية، وضع الحل والتفسير المنطقي الكامل في نهاية المقال داخل هذا الوسم حصراً:\n"
            "<details class=\"tb-riddle-reveal\"><summary>اضغط هنا لكشف الحل والتفسير</summary><p>اكتب الحل النهائي والخطوات المنطقية المباشرة بوضوح وثقة وحسم، ويُمنع منعاً باتاً سرد محاولات التخمين أو التردد أو التراجع أثناء الشرح...</p></details>\n\n"
            "أرجع النتيجة بصيغة JSON فقط:\n"
            "{\n"
            "    \"skip\": false,\n"
            "    \"about_person\": false,\n"
            "    \"new_title\": \"عنوان عربي جذاب ومباشر وكامل المعنى (لا يتجاوز 60 حرفاً أبداً) مع ذكر الرقم الحقيقي إن وجد\",\n"
            "    \"custom_slug\": \"4 إلى 6 كلمات عربية مفتاحية ذات سياق ومعنى واضح تعبر عن الحدث بالكامل (مفصولة بشرطة -)\",\n"
            "    \"focus_keyword\": \"كلمتان محوريتان أساسيتان من العنوان الجديد (مثال: صفقة أسلحة، ميكل أرتيتا، قصة شعر)\",\n"
            "    \"key_takeaways\": [\"نقطة تلخيصية أولى سريعة ومشوقة\", \"نقطة تلخيصية ثانية مركزة\", \"نقطة تلخيصية ثالثة بأهم نتيجة أو تفصيل\"],\n"
            "    \"html_content\": \"محتوى المقال الكامل المنسق بوسوم <h2> و <p> بأسلوب صحفي طبيعي دون حذف أي جزء من المصدر، دون حشر focus_keyword\",\n"
            "    \"meta_description\": \"ملخص جذاب للخبر في 135-155 حرفاً يتضمن focus_keyword\",\n"
            "    \"tags\": [\"وسم 1\", \"وسم 2\", \"وسم 3\", \"وسم 4\", \"وسم 5\"],\n"
            "    \"poll_question\": \"سؤال استطلاع رأي قصير مرتبط بالخبر؟\",\n"
            "    \"poll_options\": [\"الخيار الأول\", \"الخيار الثاني\", \"الخيار الثالث\"],\n"
            "    \"image_alt\": \"وصف بصري عربي دقيق لما يظهر في الصورة\",\n"
            "    \"image_query_primary\": \"2-3 concrete english keywords for stock photo\",\n"
            "    \"image_query_fallback\": \"2 broader english keywords\"\n"
            "}"
        )
        raw_json = generate_json_with_fallback(prompt, temperature=0.85, top_p=0.95)
        data = json.loads(raw_json)
        word_cnt = len(re.sub(r"<[^>]+>", " ", data.get("html_content", "")).split())
        if word_cnt < 200:
            data = json.loads(generate_json_with_fallback(prompt + "\n\nاكتب القصة والأدلة وتفسير الحل بتفصيل أوفى (250-340 كلمة).", temperature=0.88, top_p=0.95))
        return data
    extra_instructions = ""
    if is_sec1_news:
        if source_name:
            extra_instructions += (
                f"14. دمج المصدر داخل المتن (نص فقط بدون رابط): أشر إلى المصدر ({source_name}) مرة واحدة بأسلوب صحفي بشري طبيعي من الفقرة الثانية فصاعداً، ويُمنع ذكره في الفقرة الأولى أو العنوان أو النقاط الملخصة أو الوصف. "
                f"(مثل: ووفقاً لتقارير {source_name}، أو بحسب ما نقلته {source_name}) دون تكلف. "
                f"تحذير صارم: اكتب اسم المصدر نصاً عادياً فقط ويُمنع منعاً باتاً وضع أي رابط <a href> فوق اسم المصدر.\n"
            )
    else:
        extra_instructions += (
            "14. ممنوع ذكر اسم المصدر الإخباري نهائياً في هذا القسم، لا في بداية المقال ولا في وسطه ولا في نهايته.\n"
            "15. التكييف الثقافي للجمهور العربي: كيّف الأمثلة والسياقات الاجتماعية والتربوية لتناسب الأسرة العربية المحافظة؛ استبدل أرقام الطوارئ الأمريكية بعبارة «رقم الطوارئ المحلي»، وتجنب ذكر الكحول والمخدرات أو قيادة المراهقين للسيارة في سن 15، ويُمنع نقل أي عنوان كتاب أجنبي يحتوي على شتائم أو ألفاظ بذيئة.\n"
        )

    source_block = _extract_facts(title, content) if _is_arabic_source(title, content) else content[:14000]
    prompt = (
        f"أنت صحفي عربي محترف تكتب لموقع إخباري عربي بأسلوب بشري طبيعي، رشيق، وممتع للقارئ.\n"
        f"القسم الحالي: {category_name} (رقم {category_id})\n"
        f"الأسلوب التحريري: {style}\n"
        f"بنية السرد: {chosen_structure}\n\n"
        "### المرحلة 1: الفلترة والرفض الفوري (Skip Rules)\n"
        "افحص النص أولاً؛ إذا انطبق عليه أي شرط من التالي، أرجع الكائن التالي فقط دون أي إضافات: {\"skip\": true}\n"
        "- إذا كان النص عرضاً تجارياً، تخفيضات أسعار، أو قائمة تسوق لمنتجات.\n"
        "- إذا كان الخبر عرضاً تجارياً، تخفيضات أسعار، أو قائمة تسوق لمنتجات.\n"
        "- إذا كان الخبر محلياً ضيقاً أو ترفيهياً غير مهم للقارئ العربي العام (مثل: متجر أو خدمة أو عرف محلي، حوادث طرق، جرائم فردية، أخبار محافظات وبلديات، طقس مدينة أو منطقة صغيرة، حفلات موسيقية أو أعمال شغب لفنانين أجانب محليين ومغمورين، أندية الدرجة الثانية، أو مشاهير غير معروفين على مستوى الوطن العربي)؛ وفي أقسام أخبار عاجلة (985) وأخبار دولية (128) وأخبار عربية (129) اقبل حصراً الأخبار السياسية والدبلوماسية والعسكرية والاقتصادية الكبرى ذات التأثير الإقليمي أو الدولي وارفض أي خبر فني أو ترفيهي أو اجتماعي محلي.\n"
        "- إذا كان القسم (تغذية وجمال) وكان المحتوى وصفة طبخ دسمة أو حلويات غير متعلقة بالتغذية الصحية.\n"
        "- إذا كان الخبر شأناً داخلياً أو خدمياً لدولة غير عربية (فواتير، أسعار محلية، ضرائب، إعانات، تأمين صحي أو اجتماعي، قوانين عمل أو مرور أو تعليم تخص سكانها فقط) ولا يمس العرب وليس له أثر دولي كبير.\n"
        "*(الطقس المحلي يُتخطى فقط إذا خص مدينة أو محافظة أو ولاية أو مقاطعة بعينها؛ أما العواصف والكوارث التي تضرب دولة أو أجزاء واسعة منها (مثل عاصفة تضرب بريطانيا) فتُقبل.)*\n"
        f"{recent_rule}"
        "*(ملاحظة: اقبل المقال فوراً إذا كان عن أخبار إقليمية ودولية مؤثرة، قادة عالميين، اقتصاد وعملات رقمية وشركات عالمية، منتخبات وأندية الصف الأول عربياً وعالمياً، نجوم الفن الصف الأول عربياً وعالمياً، علوم، شروحات تقنية، وصفات طبخ، صحة وتغذية، حيل، موضة، أو غرائب ومواقف إنسانية)*.\n\n"
        "### المرحلة 2: قواعد التحرير والالتزام بالوقائع\n"
        f"{lead_source_rule}\n"
        "1. **الشمولية وإعادة الصياغة الجذرية (ممنوع التلخيص وممنوع النسخ الحرفي):** انقل **100% من الحقائق والتفاصيل والتحديثات والاقتباسات** الواردة في المصدر من أول سطر إلى آخر سطر دون حذف أي فقرة أو تصريح، ولكن **أعد صياغة كل جملة بأسلوبك الصحفي الخاص** عبر تغيير التراكيب وبناء الجمل والمرادفات بحيث لا تتطابق أي جملة حرفياً مع المصدر الأصلي.\n"
        "2. **الدقة ومنع الهلوسة:** انقل كل رقم وتاريخ واسم ومؤشر زمني محدد (مثل: الأحد، الثلاثاء، الأسبوع الماضي، خلال الأسابيع المقبلة) كما ورد تماماً دون استبداله بكلمات عامة مثل قريباً أو مؤخراً، ودون حسابات جديدة أو تخمين. إذا ذكر العنوان عدداً معيناً (مثل: 4 مهارات أو 5 خطوات) التزم بذكر جميع العناصر كاملة بنفس العدد دون حذف أي نقطة. لا تضف أي معلومة أو رأي أو ردود فعل غير موجودة في المصدر.\n"
        "3. **التعريب والأرقام الحسابية:** اكتب جميع الأرقام والنسب والأحجام والمدد الزمنية بالأرقام الحسابية الواضحة (مثل: 11 دقيقة، 321 كيلوبايت، 3.5 ميغابايت، 16 بت) ويُمنع منعاً باتاً كتابة الأرقام بالحروف. عرّب الأسماء الأجنبية مع وضع الاسم الإنجليزي بين قوسين عند أول ذكر للشركات والأدوات والتطبيقات والنماذج التقنية فقط (مثل: كلود كود (Claude Code)، ويندوز 11 (Windows 11))، ويُمنع وضع أسماء الشهور أو الأيام أو الصفات العامة بالإنجليزية بين قوسين. ترجم المصطلحات بمكافئها العربي مثل: (ranking title = لقب في بطولات التصنيف، chronological age = العمر الزمني، longevity = طول العمر، local time = بتوقيت المدينة المذكورة).\n"
        f"4. **البنية والسرد:** ادخل في صلب الموضوع من أول جملة دون مقدمات تعريفية، واذكر الاسم الكامل للشخصية أو الدولة المحورية في الجملة الأولى من الفقرة الأولى صراحةً. {paragraph_rule} إذا خلا المصدر من العناوين الفرعية وكان طويلاً، قسّمه بـ 2 إلى 4 عناوين <h2> محددة تضم اسم الشخصية أو الدولة. وإذا كان قائمة مرقمة، اسردها بالتسلسل الكامل دون حذف.\n"
        "5. **الاقتباسات والخاتمة:** انسب التصريحات صراحة لأصحابها ولا تقسّم الاقتباس على فقرتين. لا تنقل تشبيهات الكاتب ونكاته الخاصة. أنهِ المقال بآخر معلومة واقعية دون فقرة تلخيصية أو سؤال للقارئ (وإذا كان العنوان سؤالاً، أجب عنه في الخاتمة من واقع المصدر).\n"
        "6. **ممنوعات الأسلوب:** استخدم مفردات صحفية يومية بسيطة. يُمنع منعاً باتاً استخدام صفات المبالغة (مذهلة، فائقة، مثالية، ساحرة، رائدة، متكاملة، جبارة، مبتكرة، استثنائية) أو القوالب الجاهزة (في عالمنا المتسارع، في الختام، خلاصة القول، علاوة على ذلك، تجدر الإشارة إلى، يُعد بمثابة، في ظل التطور، في سياق متصل، مما لا شك فيه).\n"
        "7. **الكلمة المفتاحية (SEO):** اختر focus_keyword اسماً من كلمتين أو 3 (شخص أو جهة أو دولة أو موضوع) يظهر حرفياً في new_title، دون أي فعل. استعمله حيث يأتي طبيعياً فقط، ولا تحشره في جملة أو عنوان فرعي على حساب سلامة اللغة.\n"
        "7ب. **دقة الأزمنة:** لا تحوّل فعلاً مستقبلياً أو مخططاً له إلى ماضٍ أو حاضر منجز (سينفذ ليست نفّذ، ويستعد لتنفيذ ليست ينفذ)، وتأكد أن العنوان لا يوحي بحدث لم يقع بعد.\n"
        "7ج. **الاقتباسات:** لا تتجاوز 3 اقتباسات مباشرة من تصريحات المصدر ولخّص الباقي بكلماتك، وانسب التصريحات صراحة إلى مصدرها في النص (مثل: في تصريحات لسكاي سبورتس)، ولا تقسّم الاقتباس الواحد على فقرتين، واكتب الاقتباس المباشر بين علامتي « » لا بين أقواس عادية.\n"
        "7د. **الدقة:** لا تخلط بين فريق الرجال وفريق السيدات، ولا بين شخصين يحملان الاسم نفسه، ولا تنسب ترشيحاً أو تصريحاً إلى جهة غير التي ذكرها المصدر، ولا تكرر الكلمة نفسها في الجملة (مثل: تتصدر صدارة).\n"
        "7هـ. **كاتب المصدر:** يُمنع منعاً باتاً ذكر اسم كاتب المقال الأصلي أو محرره أو مصوره في العنوان أو المتن أو الملخص أو وصف الصورة، ولا تعتبره الشخصية المحورية. وإذا كتب المصدر بصيغة المتكلم (أنا، جربت، لاحظت) فحوّلها إلى أسلوب خبري دون ذكر الكاتب.\n"
        "7و. **المفردات:** استعمل الكلمة العربية المعروفة متى وُجدت ولا تخترع تعريباً (sweater = سترة، hoodie = سترة بقلنسوة، pop-up = نافذة منبثقة). لا تكتب أي كلمة لا وجود لها في العربية.\n"
        "7ز. **الدولة في العنوان:** إذا ورد في العنوان جهة رسمية (جيش، مخابرات، شرطة، وزارة، حكومة، برلمان، قضاء) فاذكر دولتها صراحةً، مثل (جهاز المخابرات الوطني العراقي)، ولو جاء اسم الدولة بعد الكلمة المفتاحية.\n"
        "7ح. **دقة اليقين:** حافظ على درجة اليقين كما في المصدر: (من المتوقع، يدرس، يُرجّح، بحسب، اتهم) لا تتحول إلى خبر مؤكد، وما لم يقع بعد لا يُكتب بصيغة الماضي.\n"
        "7ط. يُمنع ذكر (أوضح النص، ذكر المصدر، وفق الوقائع) أو أي إشارة إلى المادة التي تكتب منها؛ انسب القول إلى صاحبه مباشرة.\n"
        "7ي. ما حدث قبل الخبر الحالي يُكتب بصيغة تدل على سبقه (وكان... قد) حتى لا يبدو رداً عليه. أعد صياغة الخلفية أيضاً بأسلوبك، ولا تُسقط النقطة البارزة في عنوان المصدر.\n"
        f"{extra_instructions}\n\n"
        "### المرحلة 3: تحليل الصورة والتصنيف\n"
        "- **الصورة المرفقة (إن وُجدت):** حدد في `logo_position` مكان أي شعار قناة أو علامة مائية أو شريط نصي مطبوع عليها بدقة من هذه القيم فقط: (\"none\"، \"bottom\"، \"top\"، \"corners\"). صف في `image_alt` ما يظهر فعلاً في الصورة دون تخمين.\n"
        "- **سلامة الصورة:** افحص كامل الصورة بما في ذلك أي صور مصغرة مدمجة في الزوايا؛ إذا أظهرت الصورة تقبيلاً (على الفم أو الخد)، أو عناقاً حميمياً، أو وضعيات رومانسية جريئة، أو عُرياً أو شبه عُري أو ملابس شفافة أو فاضحة أو ملابس سباحة أو داخلية أو إيحاءً جنسياً أو كؤوس خمر أو شمبانيا أو نبيذ أو بيرة أو مشروبات كحولية أو أي مشهد لا يليق بموقع عربي عائلي محافظ، اجعل `image_unsafe` يساوي true، وإلا فاجعله false.\n"
        "- **العلامات المائية والقص البصري الذكي:** افحص حواف الصورة وزواياها بعينك؛ إذا ظهر شعار قناة أو علامة وكالة (مثل AFP أو Reuters أو GETTY IMAGES أو AP) في أسفل الصورة أو أعلاها أو زواياها، فحدّد مكانها في `logo_position` (\"bottom\" أو \"top\" أو \"corners\") وقدّر بعينك النسبة المئوية الدقيقة اللازمة لإخفاء الكلمة أو الشعار بالكامل دون المساس بالوجه أو الموضوع الرئيسي وضعها كرقم صحيح بين 10 و 25 في `crop_percent`، واجعل `image_has_watermark` يساوي false. وإذا كانت الصورة نظيفة فاجعل `logo_position` يساوي \"none\" و `crop_percent` يساوي 0؛ واجعل `image_has_watermark` يساوي true فقط إذا كانت العلامة المائية تغطي منتصف الصورة.\n"
        "- **كلمات البحث البصرية:** ادمج وصف الصورة مع موضوع المقال لصياغة `image_query_primary` و `image_query_fallback` بالإنجليزية لجلب صورة بديلة مطابقة. إذا كان الخبر أو الصورة عن شخصية حقيقية معروفة، اجعل `about_person: true` وضع اسمها بالإنجليزية في `image_query_primary`.\n"
        "- **التصنيف الإلزامي الدقيق (مراجعة شاملة):** اقرأ موضوع المقال الأساسي بعناية وحدد التصنيف الأنسب له بنسبة 100% من القائمة التالية، ولا تُبقِ المقال في قسم عام (مثل أخبار عاجلة 985 أو أخبار دولية 128) إذا كان ينتمي بوضوح لقسم متخصص (مثلاً: أي خبر عن كرة القدم أو البطولات أو المدربين يُنقل فوراً إلى 130، الشركات والأسواق والعملات إلى 986، الذكاء الاصطناعي والفضاء والعلوم إلى 987، السينما والموسيقى والمشاهير إلى 5، الصحة والغذاء والبشرة إلى 1، الموضة إلى 9، الغرائب إلى 4، وأخبار الدول العربية إلى 129). اختر الرقم الدقيق من: (985: أخبار عاجلة، 128: أخبار دولية، 129: أخبار عربية، 130: رياضة ومباريات، 5: الفن والمشاهير، 986: اقتصاد وأعمال، 987: تكنولوجيا وعلوم، 9: أزياء وموضة، 1: تغذية وجمال، 4: عجائب وغرائب، 6: قصص وحكايات، 2: أفكار وحيل ذكية، شروحات تقنية، 989: الطبخ والوصفات، 123: نصائح ومنوعات).\n\n"
        "### تنسيق المخرجات (JSON فقط)\n"
        "أرجع كائن JSON صالحاً فقط دون أي نص قبله أو بعده، والتزم باستخدام علامات التنصيص المفردة (') داخل النصوص ووسوم HTML لتجنب كسر بنية JSON:\n"
        "{\n"
        "    \"skip\": false,\n"
        f"    \"suggested_category_id\": {category_id},\n"
        "    \"about_person\": false,\n"
        "    \"logo_position\": \"none\",\n"
        "    \"crop_percent\": 0,\n"
        "    \"image_unsafe\": false,\n"
        "    \"image_has_watermark\": false,\n"
        "    \"new_title\": \"عنوان عربي خبري مكتمل المعنى يحتوي على فعل وحدث واضح (يُمنع منعاً باتاً العنوان الاسمي المبتور بلا خبر أو فعل، ولا يتجاوز 60 حرفاً أبداً) مع ذكر الرقم الحقيقي إن وجد\",\n"
        "    \"focus_keyword\": \"عبارة من 2 إلى 3 كلمات متتالية منسوخة حرفياً من new_title (انظر القاعدة 7)\",\n"
        "    \"custom_slug\": \"كلمات-focus_keyword-أولاً-ثم-2-إلى-3-كلمات-من-العنوان-مفصولة-بشرطة\",\n"
        "    \"key_takeaways\": [\"أبرز نقطة أولى لصندوق الملخص أعلى المقال\", \"أبرز نقطة ثانية\", \"أبرز نقطة ثالثة\"],\n"
        "    \"html_content\": \"محتوى المقال الكامل بوسوم <h2> و <p> و <ol>/<ul> بأسلوب صحفي طبيعي دون حذف أي جزء\",\n"
        "    \"meta_description\": \"وصف جذاب لمحركات البحث (يُفضل بين 135-155 حرفاً) يتضمن focus_keyword\",\n"
        "    \"tags\": [\"وسم 1\", \"وسم 2\", \"وسم 3\", \"وسم 4\", \"وسم 5\"],\n"
        "    \"poll_question\": \"سؤال استطلاع رأي قصير مرتبط بالخبر؟\",\n"
        "    \"poll_options\": [\"الخيار الأول\", \"الخيار الثاني\", \"الخيار الثالث\"],\n"
        "    \"image_alt\": \"وصف بصري عربي دقيق لما يظهر في الصورة\",\n"
        "    \"image_query_primary\": \"2-3 concrete english keywords for clean family-friendly stock photo (NO alcohol, wine, champagne, beer, bar, or couple kissing)\",\n"
        "    \"image_query_fallback\": \"2 broader clean english keywords (NO alcohol or bars)\",\n"
        "}\n\n"
        f"### بيانات الخبر الأصلي:\nالعنوان: {title}\nالنص: {source_block}"
    )
    def _safe_load_json(raw_txt):

        cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", (raw_txt or "").strip(), flags=re.I | re.M).strip()
        start = cleaned.find("{")
        if start == -1:
            raise ValueError("No JSON object")
        obj, _ = json.JSONDecoder(strict=False).raw_decode(cleaned[start:])
        return obj

    def _generate_parsed(p, **kwargs):
        try:
            return _safe_load_json(generate_json_with_fallback(p, **kwargs))
        except ValueError:
            print("تنبيه: رد JSON غير صالح، إعادة المحاولة مرة واحدة...")
            return _safe_load_json(generate_json_with_fallback(p, **kwargs))
    data = _generate_parsed(prompt, temperature=0.45, top_p=0.95, image_bytes=image_bytes, image_mime=image_mime)
    if not data.get("skip"):
        word_cnt = len(re.sub(r"<[^>]+>", " ", data.get("html_content", "")).split())
        src_words = len(content.split())
        if not _is_arabic_source(title, content) and src_words > 140 and word_cnt < int(src_words * 0.95):
            expand_prompt = (
                prompt
                + f"\n\nتنبيه هام: النص الأصلي يبلغ ({src_words} كلمة) بينما المقال الناتج قصير ({word_cnt} كلمة) وتم حذف تفاصيل مهمة منه. "
                "أعد الكتابة مع تضمين كافة فقرات وتصريحات وأرقام النصف الثاني من المصدر بالكامل دون اختصار أو حذف."
            )
            data = _generate_parsed(expand_prompt, temperature=0.55, top_p=0.95)

        if _is_arabic_source(title, content):
            ratio = _copy_ratio(content, data.get("html_content", ""))
            if ratio > MAX_COPY_RATIO:
                print(f"تنبيه: نسبة التطابق الحرفي مع المصدر العربي مرتفعة ({ratio:.0%})، جاري إعادة الصياغة الجذرية...")
                anti_copy_prompt = (
                    prompt
                    + "\n\nتحذير صارم: مسودتك السابقة نسخت جملاً كاملة من المصدر العربي! أعد كتابة المقال بأسلوب صحفي جديد كلياً، "
                    "بترتيب جمل ومفردات مختلفة تماماً بحيث لا تتطابق أي عبارة من 4 كلمات متتالية مع النص الأصلي (باستثناء الأسماء والأرقام والاقتباسات المباشرة)."
                )
                data = _generate_parsed(anti_copy_prompt, temperature=0.75, top_p=0.95)
                ratio = _copy_ratio(content, data.get("html_content", ""))
                if not data.get("skip") and ratio > MAX_COPY_RATIO:
                    print(f"تخطي الخبر: بقيت المسودة منسوخة من المصدر ({ratio:.0%}).")
                    return {"skip": True}
    return data


def has_foreign_letters(ai_data):
    def clean(s):
        return re.sub(r"<[^>]+>|&\w+;", " ", str(s))

    strict = " ".join(
        [
            clean(ai_data.get("new_title", "")),
            clean(ai_data.get("focus_keyword", "")),
            clean(ai_data.get("custom_slug", ""))
        ]
        + [clean(t) for t in ai_data.get("tags", [])]
    )
    body = clean(ai_data.get("html_content", "")) + " " + clean(ai_data.get("meta_description", ""))

    def other_script(c):
        if not c.isalpha():
            return False
        n = unicodedata.name(c, "")
        return "ARABIC" not in n and "LATIN" not in n

    if any(other_script(c) for c in strict + body):
        return True
    if re.search(r"[A-Za-z]", strict):
        return True
    if re.search(rf"[{AR_L}]{{2,}}[A-Za-z]|[A-Za-z][{AR_L}]{{2,}}", body):
        return True  # حروف لاتينية ملتصقة بكلمة عربية (مثل: المOUSE)
    return len(re.findall(r"[A-Za-z][A-Za-z0-9'’\-]*", body)) > 40

def apply_fixes(ai_data, fixes, source_text=""):
    """يطبق أزواج (الخطأ ← الصواب) على النصوص فقط، دون لمس الوسوم أو الروابط."""
    src = (source_text or "").translate(_AR_DIGITS)
    soup = BeautifulSoup(ai_data.get("html_content", "") or "", "html.parser")
    done = skipped = 0
    for fx in fixes[:30]:
        if not isinstance(fx, dict):
            continue
        old = re.sub(r"^\[(?:h2|h3|p|li|summary)\]\s*", "", str(fx.get("old") or "").strip(), flags=re.I).strip()
        new = re.sub(r"^\[(?:h2|h3|p|li|summary)\]\s*", "", str(fx.get("new") or "").strip(), flags=re.I).strip()
        old_n = re.findall(r"\d+", old.translate(_AR_DIGITS))
        new_n = re.findall(r"\d+", new.translate(_AR_DIGITS))
        if (len(old) < 3 or len(old) > 450 or not new or old == new
                or len(new) > 2.2 * len(old) + 50
                or any(c in old + new for c in "<>")
                or any(n not in old_n and n not in src for n in new_n)
                or any(n not in new_n and n in src for n in old_n)
                or (re.search(r"[A-Za-z]", new) and not re.search(r"[A-Za-z]", old))):
            skipped += 1
            continue

        pat = re.compile(r"(?<![\w\u064B-\u0652])" + re.escape(old) + r"(?![\w\u064B-\u0652])")
        hits = 0
        for node in list(soup.find_all(string=True)):
            text, n = pat.subn(lambda m: new, str(node))
            if n and type(node).__name__ == "NavigableString":
                node.replace_with(text)
                hits += n
        for key in ("new_title", "meta_description", "image_alt", "poll_question"):
            if isinstance(ai_data.get(key), str):
                ai_data[key], n = pat.subn(lambda m: new, ai_data[key])
                hits += n
        if isinstance(ai_data.get("key_takeaways"), list):
            items = []
            for item in ai_data["key_takeaways"]:
                text, n = pat.subn(lambda m: new, str(item))
                items.append(text)
                hits += n
            ai_data["key_takeaways"] = items
        if hits:
            done += 1
            print(f"تصحيح: {old} ← {new}")
        else:
            skipped += 1
    if done:
        ai_data["html_content"] = str(soup)
    print(f"التدقيق: طُبّق {done} تصحيحاً، وتُجوهل {skipped}.")
    return ai_data

# ترتيب نماذج المدقق وحده
PROOFREAD_MODELS_CHAIN = ["gemini-3.5-flash-lite"]

def proofread_with_gemini(ai_data, source_text=""):
    try:
        article = {k: ai_data.get(k, "") for k in ("new_title", "key_takeaways", "image_alt", "poll_question")}
        article["text"] = BeautifulSoup(ai_data.get("html_content", "") or "", "html.parser").get_text("\n")
        suspects = find_suspect_words(ai_data, source_text)
        hints = ""
        if suspects:
            hints = "كلمات قد تكون أخطاء إملائية: " + "، ".join(w for w, _ in suspects) + "\n"
        prompt = (
            "أنت مدقق لغوي ومدقق حقائق عربي. صحّح فقط:\n"
            "1. أخطاء الإملاء والنحو، والجمل الركيكة أو التي لا معنى لها.\n"
            "2. ما يخالف المصدر: أسماء الدول والأشخاص، نسبة التصريحات إلى قائلها، الأرقام، التواريخ، وزمن الحدث.\n"
            "لا تغيّر ما هو صحيح، ولا تحسّن الأسلوب بلا خطأ، ولا تضف معلومات.\n"
            "old: نسخ حرفي لأقصر عبارة من المقال تحدد الخطأ (كلمتان أو أكثر، من فقرة واحدة). new: العبارة بعد التصحيح.\n"
            'أرجع JSON فقط: {"fixes": [{"old": "...", "new": "..."}]}\n'
            + hints +
            "\nالمصدر:\n" + (source_text or "(لا يوجد، دقّق اللغة فقط)")[:12000] +
            "\n\nالمقال:\n" + json.dumps(article, ensure_ascii=False)
        )
        res = json.loads(generate_json_with_fallback(prompt, temperature=0.1, top_p=0.95, model_chain=PROOFREAD_MODELS_CHAIN))
        print(f"المدقق: {LAST_MODEL_USED}")
        return apply_fixes(ai_data, res.get("fixes") or [], source_text)
    except Exception as e:
        print(f"تعذر التدقيق اللغوي، سيُنشر النص الأصلي: {type(e).__name__}")
        return ai_data

_AR_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩", "0123456789")

def _numbers_in(text):
    t = (text or "").translate(_AR_DIGITS)
    t = re.sub(r"(?<=\d)[,،٬](?=\d{3})", "", t)
    return set(re.findall(r"\d{2,}", t))

def verify_facts_against_source(source_text, ai_html):
    src_nums = _numbers_in(source_text)
    gen_nums = _numbers_in(re.sub(r"<[^>]+>", " ", ai_html or ""))
    cur_y = int(time.strftime("%Y"))
    allowed_years = {str(cur_y - 1), str(cur_y), str(cur_y + 1)}
    hallucinated = [n for n in gen_nums if n not in src_nums and n not in allowed_years]
    bad_years = [n for n in hallucinated if re.fullmatch(r"(19|20)\d{2}", n)]
    if bad_years or len(hallucinated) >= 3:
        print(f"تحذير تدقيق الحقائق: أرقام أو سنوات غير موجودة في المصدر ({', '.join(hallucinated[:5])})")
        return False
    return True

def validate_structure_and_style(ai_html):
    soup = BeautifulSoup(ai_html or "", "html.parser")
    paragraphs = [p.get_text().strip() for p in soup.find_all("p") if len(p.get_text().strip()) > 15]
    if len(paragraphs) < 5:
        print(f"فحص البنية: عدد الفقرات قليل ({len(paragraphs)} فقرات).")
        return False
    lengths = [len(p.split()) for p in paragraphs]
    spread = max(lengths) - min(lengths)
    if spread < 18:
        print(f"فحص التنوع: أطوال الفقرات متقاربة جداً (الفرق {spread} كلمة فقط).")
        return False
    return True

def build_contextual_slug(custom_slug, title):
    raw = (custom_slug or "").replace("-", " ").strip()
    words = [re.sub(r"[^\w\u0600-\u06FF]", "", w) for w in raw.split()]
    words = [w for w in words if len(w) > 1]
    if len(words) < 4 and title:
        stop_words = {"في", "من", "على", "إلى", "عن", "مع", "بعد", "قبل", "خلال", "بين", "هذا", "هذه", "التي", "الذي", "أن", "إن"}
        title_words = [re.sub(r"[^\w\u0600-\u06FF]", "", w) for w in title.split()]
        words = [w for w in title_words if len(w) > 1 and w not in stop_words]
    return "-".join(words[:6])
_NON_ARABIC_CHARS = str.maketrans({
    "گ": "غ", "ڭ": "غ", "پ": "ب", "چ": "ج",
    "ژ": "ز", "ڤ": "ف", "ڨ": "ق", "ک": "ك", "ی": "ي", "ھ": "ه"
})

def sanitize_arabic_text_and_spacing(ai_data):
    for key in ("new_title", "meta_description", "focus_keyword", "image_alt", "poll_question"):
        if isinstance(ai_data.get(key), str):
            ai_data[key] = ai_data[key].translate(_NON_ARABIC_CHARS)

    html = ai_data.get("html_content", "")
    if html:
        html = html.translate(_NON_ARABIC_CHARS)
        html = re.sub(r"([\u0600-\u06FF])(<(?:strong|a)\b)", r"\1 \2", html)
        html = re.sub(r"(</(?:strong|a)>)([\u0600-\u06FF])", r"\1 \2", html)
        ai_data["html_content"] = html
    return ai_data

# =========================================================
# طبقات الجودة: تنظيف لغوي، سيو حتمي، روابط داخلية ذكية، منع تكرار الحدث
# =========================================================
import math
from collections import Counter

LAST_MODEL_USED = ""
AR_L = "\u0621-\u063A\u0641-\u064A"
_AR_DIAC = re.compile(r"[\u064B-\u0652\u0670\u0640]")

AR_STOP = {
    "من", "في", "على", "إلى", "الى", "عن", "مع", "بعد", "قبل", "خلال", "بين", "هذا", "هذه", "ذلك", "تلك",
    "التي", "الذي", "الذين", "أن", "إن", "أنه", "أنها", "كان", "كانت", "يكون", "قد", "لقد", "ثم", "أو", "أم",
    "لا", "لم", "لن", "ما", "هل", "كيف", "لماذا", "حتى", "عند", "عقب", "ضد", "نحو", "حول", "عبر", "منذ",
    "دون", "غير", "كل", "بعض", "هو", "هي", "هم", "وهو", "وهي", "بشأن", "بسبب", "رغم", "أمام", "داخل",
    "فوق", "تحت", "لدى", "لكن", "كما", "إذا", "حين", "بينما", "أكثر", "أقل", "ذات", "ذو", "التالي",
    "إليه", "إليها", "إليهم", "عليه", "عليها", "عليهم", "منه", "منها", "منهم", "فيه", "فيها", "فيهم",
    "به", "بها", "بهم", "له", "لها", "لهم", "عنه", "عنها", "عنهم", "معه", "معها", "معهم",
}
GENERIC_TOKENS = {
    "أخبار", "خبر", "عاجل", "اليوم", "أمس", "جديد", "جديدة", "أبرز", "أهم", "قصة", "تفاصيل", "عالمية", "عربية",
    "ألف", "آلاف", "مليون", "مليار", "مليارات", "دولار", "ملايين", "شخص", "أشخاص", "مواطن", "مواطنين",
    "مقال", "فيديو", "صور", "كشف", "يكشف", "تكشف", "أعلن", "تعلن", "يعلن", "قال", "تقول", "يقول",
    "رئيس", "وزير", "الأمريكي", "الأمريكية", "العالم", "عام", "سنة", "يوم", "دراسة", "مفاجأة", "تقرير",
    "يشتبه", "تشتبه", "بأنها", "بأنه", "بأنهم", "يعتقد", "تعتقد", "محتمل", "محتملة", "حول", "بشأن", "إثر"
}


def _norm(s):
    return _AR_DIAC.sub("", s or "")

def _plain_text(html):
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html or "")).strip()

def _words(s):
    return re.findall(rf"[{AR_L}\u064B-\u0652\u0670\u0640A-Za-z0-9]+", s or "")

_CANON = str.maketrans({"أ": "ا", "إ": "ا", "آ": "ا", "ى": "ي", "ة": "ه", "ئ": "ي", "ؤ": "و"})

def _canon(w):
    return _norm(w).translate(_CANON)

def _stem(w):
    w = _norm(w)
    for pre in ("وال", "بال", "كال", "فال", "لل"):
        if w.startswith(pre) and len(w) - len(pre) >= 3:
            w = w[len(pre):]
            break
    else:
        if w.startswith("ال") and len(w) >= 5:
            w = w[2:]
        elif len(w) >= 5 and w[0] == "و" and w[1] in "آأإ":
            w = w[1:]
    return _canon(w)

_STOP_CANON = {_canon(x) for x in AR_STOP} | {_canon(x) for x in GENERIC_TOKENS}

def _tokset(text):
    out = set()
    for w in _words(text):
        if w.isdigit() or len(w) < 3:
            continue
        s = _stem(w)
        if len(s) >= 3 and s not in _STOP_CANON:
            out.add(s)
    return out

# ---------------------------------------------------------
# 1) تنظيف لغوي برمجي آمن (لا يغيّر المعنى)
# ---------------------------------------------------------
_TYPO_FIXES = {"الى": "إلى", "اذا": "إذا", "لاكن": "لكن", "هاذا": "هذا", "هاذه": "هذه", "إنشاء الله": "إن شاء الله"}
_DUP_STOP = "في|من|على|إلى|عن|أن|إن|هذا|هذه|التي|الذي|مع|هو|هي"

def clean_plain_arabic(t):
    if not t:
        return t
    t = re.sub(rf"(?<![{AR_L}])و\s+(?=[{AR_L}])", "و", t)          # «و لينكس» -> «ولينكس»
    for wrong, right in _TYPO_FIXES.items():
        t = re.sub(rf"(?<![{AR_L}]){re.escape(wrong)}(?![{AR_L}])", right, t)
    t = re.sub(rf"(?<![{AR_L}])({_DUP_STOP})\s+\1(?![{AR_L}])", r"\1", t)  # «في في»
    t = re.sub(r"\s+([،؛؟!])", r"\1", t)
    t = re.sub(rf"([،؛])(?=[{AR_L}])", r"\1 ", t)
    t = re.sub(r"(\d)([\u0600-\u06FF])", r"\1 \2", t)
    t = re.sub(r"[ \t]{2,}", " ", t)
    t = t.replace("على ترتيب", "على الترتيب").replace("في ذات السياق", "في السياق ذاته").replace("نفس الوقت", "الوقت نفسه")
    t = re.sub(rf"(?<![{AR_L}])(رموز|أهداف|مكاسب|خسائر|ارتفاع|تراجع|انخفاض|صعود|هبوط|نمو)ا(?![{AR_L}\u064B-\u0652])", r"\1اً", t)
    t = re.sub(rf"(?<![{AR_L}])(هدف|دولي|عالمي|محلي|رسمي|سنوي|شهري|يومي|مباشر|سريع|كبير|جديد|هام|مهم|سابق|لاحق|أول|ثاني|ثالث|رابع|خامس|سادس|سابع|ثامن|تاسع|عاشر)ا(?![{AR_L}\u064B-\u0652])", r"\1اً", t)
    t = re.sub(rf"'([{AR_L}][^'\n]{{1,40}})'", r"«\1»", t)
    t = re.sub(rf"(?<![{AR_L}])((?:[وفبلك])?)(فى|الذى|التى|اللاتى|اللائى)(?![{AR_L}])", lambda m: m.group(1) + m.group(2).replace("ى", "ي"), t)
    t = re.sub(rf"(?<![{AR_L}])(?!(?:ترى|يرى|أرى|نرى|جرى|سرى|اشترى)(?![{AR_L}]))([{AR_L}]{{2,}})(ائى|صرى|ربى|فنى|هلى|شيدى|مغنى|سينمائى|رياضى|سياسى|اقتصادى|فلسطينى|لبنانى|سعودى|تونسى|مغربى|جزائرى|عراقى|سورى)(?![{AR_L}])", lambda m: m.group(1) + m.group(2)[:-1] + "ي", t)
    t = re.sub(rf"(?<![{AR_L}])([{AR_L}]{{4,}})\s+\1(?![{AR_L}])", r"\1", t)
    # إزالة المسافة قبل الفاصلة العربية أو الإنجليزية
    t = re.sub(r"\s+([،,؛؟!.])", r"\1", t)
        # النسخة الأدق (مدن وعواصم لا تبدأ بـ ال أصلاً)
    _CITIES_NO_AL = (
        "واشنطن|موسكو|كييف|لندن|باريس|برلين|روما|مدريد|طوكيو|بكين|سيول|نيودلهي|"
        "أنقرة|إسطنبول|طهران|بغداد|دمشق|بيروت|عمان|غزة|تونس|طرابلس|صنعاء|عدن|"
        "مسقط|أبوظبي|دبي|نيويورك|جنيف|بروكسل|فيينا|كييف|خاركيف|أوديسا|تونس"
    )
    t = re.sub(
        rf"(?<![{AR_L}])([وفبلك]?)ال({_CITIES_NO_AL})(?![{AR_L}])",
        r"\1\2",
        t
    )
    return normalize_arabic_spelling(t)


def clean_html_text_nodes(html):
    if not html:
        return html
    soup = BeautifulSoup(html, "html.parser")
    for node in soup.find_all(string=True):
        if node.parent and node.parent.name in ("script", "style"):
            continue
        new = clean_plain_arabic(str(node))
        if new != str(node):
            node.replace_with(new)
    return str(soup)

def remove_empty_headings(html):
    """يحذف عنواناً فرعياً لا فقرة بعده (يتبعه عنوان آخر أو نهاية المقال)."""
    if not html:
        return html
    soup = BeautifulSoup(html, "html.parser")
    for h in soup.find_all(["h2", "h3"]):
        nxt = h.find_next_sibling()
        if nxt is None or nxt.name in ("h2", "h3"):
            h.decompose()
    return str(soup)

def clean_article_language(ai_data):
    for key in ("new_title", "meta_description", "poll_question", "image_alt"):
        if isinstance(ai_data.get(key), str):
            ai_data[key] = clean_plain_arabic(ai_data[key])
    if isinstance(ai_data.get("tags"), list):
        ai_data["tags"] = [normalize_arabic_spelling(str(t)) for t in ai_data["tags"]]
    if isinstance(ai_data.get("key_takeaways"), list):
        ai_data["key_takeaways"] = [clean_plain_arabic(str(x)) for x in ai_data["key_takeaways"]]
    if ai_data.get("html_content"):
        ai_data["html_content"] = remove_empty_headings(clean_html_text_nodes(ai_data["html_content"]))
    return ai_data

# ---------------------------------------------------------
# 2) قاموس إملائي عربي يرشّح الكلمات المشبوهة للمدقق
# ---------------------------------------------------------
# ---------------------------------------------------------
# إملاء موحّد للأسماء الشائعة (يُطبَّق على النص والعنوان والوسوم)
# ---------------------------------------------------------
SPELLING_FIXES = {
    "ترمب": "ترامب", "بايدن": "بايدن",
    "بنغلادش": "بنغلاديش", "بنجلاديش": "بنغلاديش", "بنجلادش": "بنغلاديش",
    "اوكرانيا": "أوكرانيا", "اوكرانية": "أوكرانية", "اوكراني": "أوكراني",
    "ايران": "إيران", "ايرانية": "إيرانية", "ايراني": "إيراني", "ايرانيين": "إيرانيين",
    "اسرائيل": "إسرائيل", "اسرائيلية": "إسرائيلية", "اسرائيلي": "إسرائيلي",
    "المانيا": "ألمانيا", "المانية": "ألمانية", "اسبانيا": "إسبانيا", "اسبانية": "إسبانية", "اسباني": "إسباني",
    "ايطاليا": "إيطاليا", "ايطالية": "إيطالية", "ايطالي": "إيطالي",
    "اندونيسيا": "إندونيسيا", "افغانستان": "أفغانستان", "ارمينيا": "أرمينيا", "اذربيجان": "أذربيجان",
    "اثيوبيا": "إثيوبيا", "اوروبا": "أوروبا", "اوروبية": "أوروبية", "اوروبي": "أوروبي",
    "امريكا": "أمريكا", "امريكية": "أمريكية", "امريكي": "أمريكي", "الامارات": "الإمارات",
    "اوزبكستان": "أوزبكستان", "استراليا": "أستراليا", "استرالية": "أسترالية",
    "المتعالجين": "المتعاملين",
}
_SP_RES = [
    (re.compile(rf"(?<![{AR_L}])((?:[وفبلك]{{0,2}})(?:ال)?){re.escape(w)}(?![{AR_L}])"), "\\1" + r)
    for w, r in SPELLING_FIXES.items()
]

def normalize_arabic_spelling(t):
    if not t:
        return t
    for pat, rep_ in _SP_RES:
        t = pat.sub(rep_, t)
    return t

# ---------------------------------------------------------
# المصدر لا يُذكر في الفقرة الأولى ولا العنوان ولا الملخص ولا الوصف
# ---------------------------------------------------------
_ATTR_VERBS = r"(?:أفادت|أفاد|ذكرت|ذكر|نقلت|نقل|أوردت|أورد|كشفت|كشف|قالت|قال|أعلنت|أعلن|أكدت|أكد|أشارت|أشار)"
_ATTR_NOUN = r"(?:تقارير\s+|تقرير\s+|وكالة\s+|شبكة\s+|موقع\s+|صحيفة\s+|قناة\s+|هيئة\s+|مجلة\s+)?"

def _source_variants(name):
    name = (name or "").strip()
    v = {name} if name else set()
    short = re.sub(r"\s*(?:بالعربية|بالعربي|عربية|عربي)\s*$", "", name).strip()
    if short and len(short) >= 3:
        v.add(short)
    return sorted(v, key=len, reverse=True)

def _strip_attr(text, names):
    for n in names:
        N = re.escape(n)
        # بداية الجملة: «أفادت تقارير X بأن ...»
        text = re.sub(rf"(^|[.!؟]\s+)(?:و)?{_ATTR_VERBS}\s+{_ATTR_NOUN}{N}\s+(?:بأن|بأنّ|أن|إن)\s+", r"\1", text)
        # بعد «حيث/إذ/بينما»: «حيث أفادت تقارير X بأن القائمة...» ← «حيث القائمة...»
        text = re.sub(rf"(حيث|إذ|بينما)\s+{_ATTR_VERBS}\s+{_ATTR_NOUN}{N}\s+(?:بأن|بأنّ|أن|إن)\s+", r"\1 ", text)
        # بداية الجملة: «وفقاً لتقارير X،» / «بحسب X،»
        text = re.sub(rf"(^|[.!؟]\s+)(?:و)?(?:وفقاً|وفقا|بحسب|حسب)\s+(?:لما\s+\S+\s+)?(?:ل)?{_ATTR_NOUN}{N}\s*[،,]?\s+", r"\1", text)
        # نهاية الجملة: «، وفقاً لتقارير X.»
        text = re.sub(rf"\s*[،,]?\s*(?:وفقاً|وفقا|بحسب|حسب|نقلاً عن|نقلا عن)\s+(?:لما\s+\S+\s+)?(?:ل)?{_ATTR_NOUN}{N}(?=\s*[.،,!؟]|$)", "", text)
    return text

def strip_source_from_lead(ai_data, source_name):
    """يزيل اسم المصدر وعبارات الإسناد من العنوان والملخص والفقرة الأولى والوصف،
    ويضمن بقاء الإسناد في فقرة لاحقة."""
    names = _source_variants(source_name)
    if not names or source_name == "مصادر إعلامية":
        return ai_data
    ai_data["_src_names"] = names
    _core_names = [_norm(re.sub(r"\b(?:صحيفة|موقع|شبكة|قناة|مجلة|وكالة|هيئة|إذاعة)\s+", "", n)).replace("ال", "") for n in names]
    has_src = lambda t: any(n in (t or "") for n in names) or any(len(cn) >= 4 and cn in _norm(t or "").replace("ال", "") for cn in _core_names)


    for k in ("new_title", "meta_description"):
        v = ai_data.get(k)
        if isinstance(v, str) and has_src(v):
            nv = re.sub(r"\s+", " ", _strip_attr(v, names)).strip(" ،,")
            ai_data[k] = "" if (k == "meta_description" and has_src(nv)) else nv

    if isinstance(ai_data.get("key_takeaways"), list):
        tk = []
        for x in ai_data["key_takeaways"]:
            x = str(x)
            if has_src(x):
                x = re.sub(r"\s+", " ", _strip_attr(x, names)).strip(" ،,")
            tk.append(x)
        ai_data["key_takeaways"] = tk

    html = ai_data.get("html_content") or ""
    if not html:
        return ai_data
    soup = BeautifulSoup(html, "html.parser")
    paras = [p for p in soup.find_all("p") if not p.find_parent("details")]
    if paras and has_src(paras[0].get_text()):
        for node in paras[0].find_all(string=True):
            new = _strip_attr(str(node), names)
            if new != str(node):
                node.replace_with(new)
    # إن لم يعد المصدر مذكوراً في أي فقرة لاحقة، يُضاف إسناد قصير في آخر الفقرة الثانية
    if len(paras) >= 2 and not any(has_src(p.get_text()) for p in paras[1:]):
        last = paras[1].find_all(string=True)
        if last:
            tail = str(last[-1]).rstrip()
            base = tail[:-1] if tail.endswith(".") else tail
            last[-1].replace_with(f"{base}، وفقاً لتقارير {names[0]}.")
    if paras and has_src(paras[0].get_text()):
        print("تنبيه: ما زال اسم المصدر ظاهراً في الفقرة الأولى (صياغة غير مألوفة).")
    ai_data["html_content"] = str(soup)
    return ai_data

def build_meta_description(ai_data, kw):
    meta = _build_meta_description_raw(ai_data, kw)
    names = ai_data.get("_src_names") or []
    if names and any(n in meta for n in names):
        cleaned = re.sub(r"\s+", " ", _strip_attr(meta, names)).strip(" ،,")
        if any(n in cleaned for n in names) or len(cleaned) < 60:
            soup = BeautifulSoup(ai_data.get("html_content", ""), "html.parser")
            p0 = next((p for p in soup.find_all("p") if not p.find_parent("details")), None)
            txt = re.sub(r"\s+", " ", p0.get_text(" ")).strip() if p0 else ""
            cleaned = txt if len(txt) <= 158 else txt[:155].rsplit(" ", 1)[0].rstrip("،,؛: ") + "…"
        meta = cleaned
    return meta


_SPELL = {"d": None, "tried": False}

def get_spell_dict():
    if _SPELL["tried"]:
        return _SPELL["d"]
    _SPELL["tried"] = True
    try:
        from spylls.hunspell import Dictionary
        base = os.environ.get("AR_DICT_PATH", "/tmp/ar_dict/ar")
        os.makedirs(os.path.dirname(base), exist_ok=True)
        for ext in ("aff", "dic"):
            fp = f"{base}.{ext}"
            if not os.path.exists(fp) or os.path.getsize(fp) < 1000:
                r = requests.get(f"https://raw.githubusercontent.com/LibreOffice/dictionaries/master/ar/ar.{ext}", timeout=60)
                r.raise_for_status()
                with open(fp, "wb") as f:
                    f.write(r.content)
        _SPELL["d"] = Dictionary.from_files(base)
    except Exception as e:
        print(f"تعذر تحميل القاموس الإملائي ({type(e).__name__})، سيتم تخطي هذه الطبقة.")
    return _SPELL["d"]

def find_suspect_words(ai_data, source_text="", max_words=20):
    d = get_spell_dict()
    if d is None:
        return []
    tk = " ".join(str(x) for x in (ai_data.get("key_takeaways") or []))
    text = " ".join([ai_data.get("new_title", ""), _plain_text(ai_data.get("html_content", "")), tk])
    known = {_norm(w) for w in _words(source_text + " " + " ".join(str(t) for t in ai_data.get("tags", [])))}
    counts = Counter(_norm(w) for w in re.findall(rf"[{AR_L}]{{4,}}", text))
    plain = re.sub(r"\s+", " ", text)
    out = []
    for w, c in counts.items():
        if c >= 2 or w in known:
            continue
        variants = {w}
        for pre in ("و", "ف", "ب", "ل", "ك", "وال", "بال", "فال", "كال", "لل", "ولل"):
            if w.startswith(pre) and len(w) - len(pre) >= 3:
                variants.add(w[len(pre):])
        try:
            if any(d.lookup(v) for v in variants):
                continue
        except Exception:
            continue
        m = re.search(rf"((?:\S+\s+){{0,3}}{re.escape(w)}(?:\s+\S+){{0,3}})", plain)
        out.append((w, m.group(1) if m else w))
        if len(out) >= max_words:
            break
    return out

# ---------------------------------------------------------
# 3) سيو حتمي: كلمة مفتاحية من النص + رابط + وصف + تحقق Rank Math
# ---------------------------------------------------------
_VERB_TOKENS = {
    "يتعافي", "يتعافى", "تتعافى", "يواجه", "تواجه", "يعلن", "تعلن", "يكشف", "تكشف",
    "يستعد", "تستعد", "يغادر", "تغادر", "يحذر", "تحذر", "يدين", "تدين", "يستهدف", "تستهدف",
    "يفوز", "تفوز", "يخسر", "تخسر", "يرحل", "ترحل", "يؤجل", "تؤجل", "يعود", "تعود",
    "يجتاح", "تجتاح", "يتحدي", "يتحدى", "تتحدى", "يواصل", "تواصل", "يسعي", "يسعى", "تسعى"
}

def pick_focus_keyword(title, html, model_kw="", takeaways=None, recent_titles=None):
    body = _norm(_plain_text(html) + " " + " ".join(str(x) for x in (takeaways or [])))
    toks = _words(title)
    mk = _norm(" ".join((model_kw or "").split()))
    used_kw_pool = " ".join(_norm(t) for t in (recent_titles or []))
    cands = {}
    _WEAK_KW_WORDS = {_canon(x) for x in ("عضو", "عضوة", "مجلس", "مسؤول", "مسؤولة", "مواقف", "تصريحات", "تفاصيل", "ردود", "فعل")}
    for n in (3, 2):
        for i in range(0, len(toks) - n + 1):
            g = toks[i:i + n]
            if g[0].startswith("و") and len(g[0]) >= 4 and not g[0].startswith("وا"):
                continue
            if any(_canon(x) in _WEAK_KW_WORDS for x in g):
                continue
            if any(_canon(x) in _STOP_CANON or _canon(x) in _VERB_TOKENS or re.match(r"^[يتنأ][ا-ي]{4,}(?:ان|ون|ين)$", _norm(x)) or re.match(r"^[لب][ا-ي]{3,}(?:ها|هم|هما|هن|ه)$", _norm(x)) for x in g):
                continue

            if any(len(x) < 2 for x in g) or g[0].isdigit() or g[-1].isdigit():
                continue
            phrase = " ".join(g)
            if _AR_DIAC.search(phrase) or _norm(phrase) not in _norm(title):
                continue
            norm_ph = _norm(phrase)
            occ = body.count(norm_ph)
            if occ == 0:
                continue
            # خصم نقاط إذا تكررت العبارة كثيراً في عناوين الموقع الأخيرة لتجنب تنافس الكلمات المفتاحية
            prev_hits = used_kw_pool.count(norm_ph)
            repeat_penalty = min(prev_hits * 4, 12)
            position_bonus = 15 if i == 0 else (6 if i == 1 else 0)
            score = occ * 10 + position_bonus + n + (8 if norm_ph == mk else 0) - repeat_penalty
            cands[phrase] = max(cands.get(phrase, -999), score)
    if cands:
        best = max(cands.items(), key=lambda kv: kv[1])[0].split()
        # «بطائرة» تصبح «طائرة» إذا وردت الكلمة دونها في النص
        if best[0].startswith("ب") and len(best[0]) > 3 and _norm(best[0][1:]) in _words(body):
            best[0] = best[0][1:]
        return " ".join(best)
    nouns = [w for w in toks if _canon(w) not in _STOP_CANON and _canon(w) not in _VERB_TOKENS and len(w) > 2]
    return " ".join(nouns[:2]) if len(nouns) >= 2 else (nouns[0] if nouns else (model_kw or ""))


_SLUG_SKIP = {"في", "من", "على", "إلى", "عن", "مع", "أن", "إن", "بعد", "قبل", "خلال", "بين", "حتى", "ثم",
              "يجب", "ينبغي", "يمكن", "يتعلمها", "يتعلم", "بلوغ", "سن", "عام", "عاما", "يعلق",
              "تفاصيل", "مواقف", "تصريحات", "ردود", "فعل", "تطورات", "مستجدات", "كواليس",
              "قانونا", "قانون", "قرارا", "قرار", "بيانا", "بيان"}
_SLUG_BAD_END = {"وكيف", "كيف", "ولماذا", "لماذا", "وماذا", "ماذا", "وأين", "أين", "ومتى", "متى", "وهل", "هل",
                 "الذي", "التي", "الذين", "والتي", "والذي", "كما", "حيث", "إذ", "وسط", "إثر", "ضد", "نحو", "حول"}

def _is_arabic_verb_token(w):
    nw = _norm(w)
    if _canon(nw) in _VERB_TOKENS:
        return True
    if nw.startswith("ال") or len(nw) < 4:
        return False
    if re.match(r"^[يت][ا-ي]{3,}$", nw) and not nw.endswith(("ية", "ات", "ين", "ون", "ان")):
        return True
    return False

def build_kw_slug(kw, title, max_encoded=198, max_words=6):
    """يستخرج 4 إلى 5 كلمات محورية متصلة من العنوان تجمع الفاعل والحدث والكلمة المفتاحية."""
    from urllib.parse import quote
    clean = lambda w: re.sub(rf"[^{AR_L}0-9]", "", w)
    k = [clean(w) for w in kw.split() if clean(w)]

    clauses = re.split(
        r"(?:\.\.+|[،؛:!؟\-—]|(?<=\s)(?:وكيف|ولماذا|وماذا|وأين|ومتى|وهل|وتكشف|وتعلن|ويكشف|ويعلن|وسط|إثر|بعد|خلال|بينما|فيما)(?=\s))",
        title or ""
    )
    chosen_clause = next((c for c in clauses if _norm(kw) in _norm(c)), title or "")

    words = []
    for w in _words(chosen_clause):
        w = clean(w)
        if (w.startswith("ب") or w.startswith("ل")) and len(w) >= 4 and not w.startswith(("ال", "با", "لا")):
            if w[1:] in k or not w[1:].startswith("ال"):
                w = w[1:]
        if len(w) > 1 and (w in k or w not in _SLUG_SKIP):
            words.append(w)

    if len(words) < 3 and chosen_clause != (title or ""):
        words = []
        for w in _words(title):
            w = clean(w)
            if (w.startswith("ب") or w.startswith("ل")) and len(w) >= 4 and not w.startswith(("ال", "با", "لا")):
                if w[1:] in k or not w[1:].startswith("ال"):
                    w = w[1:]
            if len(w) > 1 and (w in k or w not in _SLUG_SKIP):
                words.append(w)

    pos = next((i for i in range(len(words) - len(k) + 1) if words[i:i + len(k)] == k), None)
    if k and pos is not None:
        if pos <= 5:
            prefix = [w for w in words[:pos] if not _is_arabic_verb_token(w)]
            out = (prefix + k + words[pos + len(k):])[:max_words]
        else:
            start = max(0, pos + len(k) - max_words)
            out = words[start:start + max_words]
    else:
        out = (k + [w for w in words if w not in k])[:max_words]

    fits = lambda x: len(quote("-".join(x), safe="-")) <= max_encoded
    while len(out) > max(len(k), 1) and not fits(out):
        if out[-1] not in k:
            out.pop()
        elif out[0] not in k:
            out.pop(0)
        else:
            break
    while len(out) > 2 and out[0] not in k and _is_arabic_verb_token(out[0]):
        out.pop(0)
    while len(out) > 2 and (out[-1] in _SLUG_BAD_END or (out[-1].isdigit() and out[-1] not in k) or (len(out) > 3 and out[-1] not in k and (_is_arabic_verb_token(out[-1]) or re.match(r"^ل[ا-ي]{3,}(?:ها|هم|هما|هن|ه)$", _norm(out[-1]))))):
        out.pop()
    return "-".join(out)

def seo_audit(ai_data, kw):
    html = ai_data.get("html_content", "")
    soup = BeautifulSoup(html, "html.parser")
    nk = _norm(kw)
    fails = []
    paras = [p for p in soup.find_all("p") if not p.find_parent("details")]
    first = " ".join(_norm(paras[0].get_text(" ")).split()[:45]) if paras else ""
    if nk not in first:
        fails.append("first_p")
    tk = ai_data.get("key_takeaways") or []
    if tk and nk not in _norm(str(tk[0])):
        fails.append("takeaway")
    h2s = soup.find_all("h2")
    if h2s and not any(nk in _norm(h.get_text(" ")) for h in h2s):
        fails.append("h2")
    words = len(_plain_text(html).split())
    total = _norm(_plain_text(html) + " " + " ".join(str(x) for x in tk)).count(nk)
    if total < (2 if words < 500 else 3):
        fails.append("count")
    if nk not in _norm(ai_data.get("image_alt", "")):
        fails.append("alt")
    return fails

def repair_seo_with_gemini(ai_data, kw, fails):
    try:
        soup = BeautifulSoup(ai_data.get("html_content", ""), "html.parser")
        paras = [p for p in soup.find_all("p") if not p.find_parent("details")]
        h2s = soup.find_all("h2")
        req = {}
        if "first_p" in fails and paras:
            req["first_paragraph_html"] = paras[0].decode_contents()
        if "takeaway" in fails and ai_data.get("key_takeaways"):
            req["takeaway_1"] = str(ai_data["key_takeaways"][0])
        if "h2" in fails and h2s:
            req["h2_text"] = h2s[0].get_text(" ").strip()
        mid = None
        if "count" in fails and len(paras) >= 3:
            mid = paras[len(paras) // 2]
            req["middle_paragraph_html"] = mid.decode_contents()
        if "alt" in fails:
            req["image_alt"] = ai_data.get("image_alt", "")
        if not req:
            return ai_data
        prompt = (
            "أنت محرر عربي. عدّل العناصر التالية بأقل تغيير ممكن بحيث تتضمن كل عنصر العبارة التالية حرفياً وبالحروف نفسها تماماً "
            f"(دون إضافة أو حذف أي حرف منها): «{kw}».\n"
            "قواعد: أبقِ المعنى والوقائع والأرقام والأسماء ووسوم HTML كما هي، ولا تضف معلومة جديدة، ولا تُطل العنصر أكثر من 30%، "
            "وتجنب تكرار الكلمة نفسها مرتين في الجملة الواحدة عند دمج العبارة (مثلاً لا تكتب: ترامب وإدارة ترامب، بل اكتب: الرئيس الأمريكي وإدارة ترامب)، "
            "إذا كان دمج العبارة في عنصر يغيّر المعنى أو ينسب مكاناً أو فعلاً غير صحيح (مثل: اجتماعات أمريكية في مدينة إيرانية) فأعد ذلك العنصر كما هو دون تعديل. "
            "واجعل الصياغة طبيعية وسليمة نحوياً. العنصر image_alt وصف للصورة فقط.\n"
            "أرجع JSON بالمفاتيح نفسها فقط:\n" + json.dumps(req, ensure_ascii=False)
        )
        print(f"جاري إصلاح مواضع الكلمة المفتاحية ({'، '.join(fails)}) بمهلة 60 ثانية لكل طلب...")
        started = time.time()
        try:
            raw_fix = generate_json_with_fallback(prompt, temperature=0.2, top_p=0.9, skip_lite=True, timeout_s=60)
        finally:
            print(f"مدة طلب إصلاح السيو: {time.time() - started:.0f} ثانية.")
        fixed = json.loads(raw_fix)

        def ok(old, new):
            if not isinstance(new, str) or _norm(kw) not in _norm(new):
                return False
            if not (0.7 * len(old) <= len(new) <= max(1.45 * len(old), len(old) + 45)):
                return False
            if re.findall(r"\d+", old) != re.findall(r"\d+", new):
                return False
            return re.findall(r"<[^>]+>", old) == re.findall(r"<[^>]+>", new)

        if "first_paragraph_html" in req and ok(req["first_paragraph_html"], fixed.get("first_paragraph_html")):
            paras[0].clear()
            paras[0].append(BeautifulSoup(fixed["first_paragraph_html"], "html.parser"))
        if "middle_paragraph_html" in req and mid is not None and ok(req["middle_paragraph_html"], fixed.get("middle_paragraph_html")):
            mid.clear()
            mid.append(BeautifulSoup(fixed["middle_paragraph_html"], "html.parser"))
        if "h2_text" in req and ok(req["h2_text"], fixed.get("h2_text")):
            h2s[0].string = fixed["h2_text"].strip()
        if "takeaway_1" in req and ok(req["takeaway_1"], fixed.get("takeaway_1")):
            ai_data["key_takeaways"][0] = fixed["takeaway_1"].strip()
        if "image_alt" in req and ok(req["image_alt"], fixed.get("image_alt")):
            ai_data["image_alt"] = fixed["image_alt"].strip()
        ai_data["html_content"] = str(soup)
    except Exception as e:
        print(f"تعذر إصلاح مواضع الكلمة المفتاحية تلقائياً ({type(e).__name__}).")
    return ai_data


def _build_meta_description_raw(ai_data, kw):
    meta = (ai_data.get("meta_description") or "").strip()
    nk = _norm(kw)
    if nk in _norm(meta) and 110 <= len(meta) <= 160:
        return meta
    soup = BeautifulSoup(ai_data.get("html_content", ""), "html.parser")
    paras = [p.get_text(" ").strip() for p in soup.find_all("p") if not p.find_parent("details")]
    sentences = re.split(r"(?<=[.؟!])\s+", re.sub(r"\s+", " ", " ".join(paras[:3])))
    start = next((i for i, s in enumerate(sentences) if nk in _norm(s)), None)
    cand = ""
    if start is not None:
        for s in sentences[start:]:
            if len((cand + " " + s).strip()) > 158:
                break
            cand = (cand + " " + s).strip()
        if not cand:  # الجملة أطول من 158 حرفاً: تُقصّ عند آخر كلمة كاملة
            s0 = sentences[start]
            cut = s0[:155].rsplit(" ", 1)[0].rstrip("،,؛: ")
            cand = cut + "…"
    if len(cand) >= 70 and nk in _norm(cand):
        return cand
    if nk in _norm(meta):
        return meta if len(meta) <= 160 else meta[:157].rsplit(" ", 1)[0] + "."
    merged = f"{kw} - {meta}" if meta else kw
    return merged if len(merged) <= 160 else merged[:157].rsplit(" ", 1)[0] + "."

# ---------------------------------------------------------
# 4) منع تكرار الحدث: عناوين آخر المقالات تُمرَّر للنموذج
# ---------------------------------------------------------
_RECENT = {"ts": 0, "titles": []}

def get_recent_titles(n=100):
    if _RECENT["titles"] and time.time() - _RECENT["ts"] < 600:
        return _RECENT["titles"]
    titles = []
    try:
        r = requests.get(f"{WP_URL}/wp-json/wp/v2/posts", params={"per_page": n, "_fields": "title", "orderby": "date", "order": "desc"}, headers=WP_HEADERS, timeout=15)
        r.raise_for_status()
        titles = [BeautifulSoup(p["title"]["rendered"], "html.parser").get_text().strip() for p in r.json()]
    except Exception as e:
        print(f"تعذر جلب عناوين المقالات الأخيرة ({type(e).__name__}).")
    _RECENT.update(ts=time.time(), titles=titles)
    return titles

_GENERIC_PHRASES = {_canon(x) for x in [
    "الولايات المتحدة", "المملكة المتحدة", "الاتحاد الأوروبي", "الشرق الأوسط", "الأمم المتحدة",
    "الإمارات العربية المتحدة", "المملكة العربية السعودية", "الأراضي الفلسطينية", "الضفة الغربية", "قطاع غزة",
    "أخبار عالمية", "أخبار عربية", "العالم العربي", "الاقتصاد العالمي", "البيت الأبيض", "الأسواق العالمية",
    "عيد الميلاد", "رأس السنة", "العام الجديد", "عيد الفطر", "عيد الأضحى", "شهر رمضان", "الكريسماس", "الأعياد", "نهاية العام",
]}

def ensure_riddle_reveal(html):
    """يضمن وجود وسم details/summary مع كلاس القالب لإظهار الزر الأحمر الأنيق دائماً."""
    if not html:
        return html
    soup = BeautifulSoup(html, "html.parser")
    det = soup.find("details")
    if det:
        det["class"] = "tb-riddle-reveal"
        summ = det.find("summary")
        if summ:
            summ.string = "اضغط هنا لكشف الحل والتفسير"
        else:
            new_sum = soup.new_tag("summary")
            new_sum.string = "اضغط هنا لكشف الحل والتفسير"
            det.insert(0, new_sum)
        return str(soup)

    for h in soup.find_all(["h2", "h3"]):
        if re.search(r"(الحل|التفسير|الإجابة)", h.get_text()):
            parts = []
            for sib in list(h.next_siblings):
                if getattr(sib, "name", None) in ("h2", "h3"):
                    break
                parts.append(sib)
            if parts:
                det = soup.new_tag("details", attrs={"class": "tb-riddle-reveal"})
                summ = soup.new_tag("summary")
                summ.string = "اضغط هنا لكشف الحل والتفسير"
                det.append(summ)
                for part in parts:
                    det.append(part.extract())
                h.replace_with(det)
                return str(soup)

    paras = soup.find_all("p")
    if len(paras) >= 2:
        ans_p = paras[-1]
        ans_html = str(ans_p)
        ans_p.decompose()
        details_box = BeautifulSoup(
            f'<details class="tb-riddle-reveal"><summary>اضغط هنا لكشف الحل والتفسير</summary>{ans_html}</details>',
            "html.parser"
        )
        soup.append(details_box)
        return str(soup)

    return html


def looks_like_duplicate_event(new_title, recent_titles):
    """يعتبر الخبر مكرراً إن شارك عنواناً حديثاً في 3 كلمات تفصيلية نادرة على الأقل أو 45% من كلماته."""
    cur = _tokset(new_title)
    if len(cur) < 3:
        return False
    for t in recent_titles or []:
        other = _tokset(t)
        shared = cur & other
        union = cur | other
        if len(shared) >= 3 or (union and len(shared) / len(union) >= 0.45):
            return True
    return False



# ---------------------------------------------------------
# 5) روابط داخلية ذكية برمجياً (الرابط يؤخذ من قاعدة البيانات لا من النموذج)
# ---------------------------------------------------------
_LINK_POOL = {"ts": 0, "posts": []}

def _get_link_pool(limit=100):
    if _LINK_POOL["posts"] and time.time() - _LINK_POOL["ts"] < 900:
        return _LINK_POOL["posts"]
    posts = []
    try:
        r = requests.get(f"{WP_URL}/wp-json/wp/v2/posts", params={"per_page": limit, "_fields": "id,title,link,tags,categories", "orderby": "date", "order": "desc"}, headers=WP_HEADERS, timeout=20)
        r.raise_for_status()
        raw = r.json()
        tag_ids = sorted({t for p in raw for t in p.get("tags", [])})
        names = {}
        for i in range(0, len(tag_ids), 100):
            chunk = tag_ids[i:i + 100]
            rt = requests.get(f"{WP_URL}/wp-json/wp/v2/tags", params={"include": ",".join(map(str, chunk)), "per_page": 100, "_fields": "id,name"}, headers=WP_HEADERS, timeout=20)
            if rt.ok:
                names.update({t["id"]: t["name"] for t in rt.json()})
        for p in raw:
            posts.append({
                "id": p["id"],
                "title": BeautifulSoup(p["title"]["rendered"], "html.parser").get_text().strip(),
                "link": p["link"],
                "cats": p.get("categories", []),
                "tags": [names[t] for t in p.get("tags", []) if t in names],
            })
    except Exception as e:
        print(f"تعذر جلب مقالات الروابط الداخلية ({type(e).__name__}).")
    _LINK_POOL.update(ts=time.time(), posts=posts)
    return posts

def add_smart_internal_links(soup, ai_data, forbidden_anchors=None, pool=None, min_score=6.0):
    """يضيف 0-3 روابط داخلية وثيقة الصلة فقط، ويأخذ نص الرابط من عبارة موجودة فعلاً في المقال."""
    forbidden = {str(x).lower().strip() for x in (forbidden_anchors or []) if str(x).strip()}
    pool = pool if pool is not None else _get_link_pool()
    if not pool:
        return []
    body_words = len(soup.get_text().split())
    allowed = 0 if body_words < 100 else (1 if body_words < 180 else (2 if body_words < 320 else 3))
    if allowed == 0:
        return []

    cur_title = ai_data.get("new_title", "")
    cur_tags = " ".join(str(t) for t in ai_data.get("tags", []))
    cur_tokens = _tokset(f"{cur_title} {ai_data.get('focus_keyword', '')} {cur_tags}")
    docs = {p["id"]: _tokset(p["title"] + " " + " ".join(p["tags"])) for p in pool}
    N = len(docs)
    df = Counter(t for s in docs.values() for t in s)
    idf = lambda t: math.log((N + 1) / (df.get(t, 0) + 1)) + 1
    cur_title_tokens = _tokset(cur_title)

    body_plain = soup.get_text(" ")
    ranked = []
    for p in pool:
        if p["title"].strip() == cur_title.strip():
            continue
        shared = cur_tokens & docs[p["id"]]
        tag_hits = [t for t in p["tags"] if len(t.split()) >= 2 and t in body_plain
                    and _canon(t) not in _GENERIC_PHRASES]
        if not ((len(shared) >= 2) or (tag_hits and len(shared) >= 1)):
            continue
        score = sum(idf(t) for t in shared) + (10 if tag_hits else 0)
        pt = _tokset(p["title"])
        union = cur_title_tokens | pt
        if union and len(cur_title_tokens & pt) / len(union) >= 0.6:
            continue  # الحدث نفسه تقريباً
        if score >= min_score or tag_hits:
            ranked.append((score, p))
    ranked.sort(key=lambda x: -x[0])

    paras = [p for p in soup.find_all("p") if not p.find_parent("details") and "article-source" not in (p.get("class") or [])]
    used_idx, used_links, used_phrases, done = [], set(), set(), []

    for score, cand in ranked:
        if len(done) >= allowed:
            break
        if cand["link"] in used_links:
            continue
        phrases = {}
        for tag in cand["tags"]:
            if len(tag.split()) >= 2 and _canon(tag) not in _GENERIC_PHRASES:
                phrases[tag.strip()] = sum(idf(t) for t in _tokset(tag)) + 2
        tt = _words(cand["title"])
        for n in (4, 3, 2):
            for i in range(0, len(tt) - n + 1):
                g = tt[i:i + n]
                if _canon(g[0]) in _STOP_CANON or _canon(g[-1]) in _STOP_CANON or any(len(x) < 2 for x in g):
                    continue
                ph = " ".join(g)
                if _canon(ph) in _GENERIC_PHRASES:
                    continue
                toks = _tokset(ph)
                if toks and max(idf(t) for t in toks) >= 2.5:
                    phrases[ph] = max(phrases.get(ph, 0), sum(idf(t) for t in toks) + n * 0.5)
        for ph, _ in sorted(phrases.items(), key=lambda kv: -kv[1]):
            if any(f in ph.lower() for f in forbidden) or not 2 <= len(ph.split()) <= 4 or ph in used_phrases:
                continue
            placed = False
            for idx, p in enumerate(paras):
                if any(abs(idx - u) < 2 for u in used_idx) or p.find("a"):
                     continue   
                for node in p.find_all(string=True):
                    if node.parent.name in ("a", "strong", "b", "h2", "h3") or ph not in str(node):
                        continue
                    before, after = str(node).split(ph, 1)
                    strong = soup.new_tag("strong")
                    a = soup.new_tag("a", href=cand["link"])
                    a.string = ph
                    strong.append(a)
                    node.insert_before(before)
                    node.insert_before(strong)
                    node.insert_before(after)
                    node.extract()
                    used_idx.append(idx)
                    used_links.add(cand["link"])
                    used_phrases.add(ph)
                    done.append((ph, cand["title"]))
                    placed = True
                    break
                if placed:
                    break
            if placed:
                break
    return done


# ---------------------------------------------------------
# 6) فلاتر المحتوى (للكبار/تسوّق/أخبار محلية) وملاءمة الصور البديلة
# ---------------------------------------------------------
_ADULT_RE = re.compile(r"(?:\b(?:nsfw|x-rated|sex toys?|sexually explicit|erotic|lingerie|raunchy|kinky|vibrators?|strippers?|porn\w*|adult toys?|adult humou?r|adult games?|naughty gifts?|gag gifts?|white elephant|yankee swap|dirty santa|exploding kittens|nightclub|nightclubs|pub|pubs|tavern|champagne|wine|beer|vodka|whiskey|cocktail|cocktails|liquor|open and closed|store hours|holiday hours)\b|(?<![\u0621-\u064A])(?:بار|بارات|حانة|حانات|ملهي ليلي|ملهى ليلي|ملاهي ليلية|نبيذ|شامبانيا|شمبانيا|خمور|كحول)(?![\u0621-\u064A]))", re.I)
_PRICE_RE = re.compile(r"\$\s?\d+(?:[.,]\d{2})?")
_LOCAL_MARKERS = re.compile(r"\b(county|sheriff|school board|city council|township|borough|state trooper|parish|district attorney|police department|high school|village board|mayor of|local residents|neighborhood|zoning|homeowners)\b", re.I)
_US_PLACES = re.compile(r"\b(alabama|alaska|arizona|arkansas|california|colorado|connecticut|delaware|florida|georgia|hawaii|idaho|illinois|indiana|iowa|kansas|kentucky|louisiana|maine|maryland|massachusetts|michigan|minnesota|mississippi|missouri|montana|nebraska|nevada|new hampshire|new jersey|new mexico|north carolina|north dakota|ohio|oklahoma|oregon|pennsylvania|rhode island|south carolina|south dakota|tennessee|texas|utah|vermont|virginia|west virginia|wisconsin|wyoming|chicago|houston|dallas|phoenix|philadelphia|san antonio|san diego|seattle|denver|boston|atlanta|miami|detroit|minneapolis|portland|baltimore|cleveland|pittsburgh|las vegas|orlando|tampa|charlotte|nashville|sacramento|kansas city)\b", re.I)
_PERSON_WORD = re.compile(r"\b(man|woman|teen|teenager|student|couple|family|driver|resident|residents|boy|girl|mom|dad|mother|father)\b", re.I)
_GLOBAL_HINTS = re.compile(r"\b(trump|white house|congress|senate|pentagon|nato|united nations|china|russia|ukraine|gaza|israel|iran|syria|lebanon|saudi|arab|egypt|turkey|tariffs?|federal reserve|wall street|oil|bitcoin|crypto|world|global|international|ceasefire|war|pope|king charles|prince|president|prime minister|supreme court|fbi|cia|nobel|olympics|world cup|oscars|grammy|earthquake|hurricane|ai|openai|google|apple|microsoft|tesla|nvidia|amazon|meta)\b", re.I)

def looks_like_adult_or_shopping(title, text):
    """يعيد سبب التخطي أو نصاً فارغاً."""
    head = f"{title}\n{(text or '')[:2500]}"
    if _ADULT_RE.search(head):
        return "محتوى للكبار أو ساخر بذيء لا يناسب موقعاً عربياً"
    if len(set(_PRICE_RE.findall((text or "")[:6000]))) >= 4:
        return "قائمة تسوّق بالأسعار"
    return ""

def looks_like_local_news(title, text):
    """خبر محلي أمريكي (مدينة/ولاية/شرطة/مدرسة) دون أي مؤشر عالمي في العنوان."""
    t = title or ""
    if _GLOBAL_HINTS.search(t):
        return False
    head = f"{t}\n{(text or '')[:1500]}"
    markers = {m.group(0).lower() for m in _LOCAL_MARKERS.finditer(head)}
    in_place = bool(_US_PLACES.search(t))
    return len(markers) >= 2 or (in_place and (len(markers) >= 1 or bool(_PERSON_WORD.search(t))))

_Q_STOP = {
    "the", "and", "for", "with", "photo", "image", "picture", "stock", "new", "old", "big", "from", "into", "over",
    "sky", "cloudy", "clouds", "blue", "dark", "light", "night", "day", "sun", "sunny", "rain", "flight", "flying",
    "background", "view", "scene", "landscape", "outdoor", "indoor", "street", "road", "city", "building", "field",
    "man", "men", "woman", "women", "people", "person", "group", "hand", "hands", "face", "close", "up"
}
_NSFW_IMG_RE = re.compile(r"(nude|naked|topless|nudity|bikini|lingerie|erotic|sexy|underwear|swimsuit|stripper|porn|fetish|bdsm|boudoir|upskirt)", re.I)

def _q_tokens(q):
    out = []
    for w in re.findall(r"[a-z\u0621-\u064A]{3,}", (q or "").lower()):
        if w in _Q_STOP or _canon(w) in _STOP_CANON:
            continue
        out.append(w[:-1] if (w.isascii() and len(w) > 4 and w.endswith("s")) else w)
    return out

def image_matches_query(query, text, strict=True):
    """صورة بديلة مقبولة إن طابقت وسومها/وصفها كلمتين في البحث الدقيق، أو كلمة واحدة في البحث الاحتياطي."""
    toks = _q_tokens(query)
    if not toks:
        return True
    low = (text or "").lower()
    matched = sum(1 for t in toks if t in low)
    if not strict:
        return matched >= 1
    return matched >= (1 if len(toks) == 1 else 2)

def validate_and_fix_seo(ai_data, source_text="", recent_titles=None, proofread=True):
    ai_data = sanitize_arabic_text_and_spacing(ai_data)

    title = (ai_data.get("new_title") or "").strip()
    html = (ai_data.get("html_content") or "").strip()
    alt = (ai_data.get("image_alt") or "").strip()

    if len(title) > 72 and GEMINI_CLIENT:
        try:
            short_prompt = (
                "اختصر العنوان الصحفي التالي ليصبح بين 48 و 65 حرفاً فقط بحذف الصفات الزائدة (مثل: واسعة، كبيرة، خطيرة) "
                "مع الحفاظ الكامل على الفاعل والدولة والحدث الأساسي، ويُمنع أن ينتهي العنوان بحرف جر أو كلمة ناقصة.\n"
                f"أرجع JSON فقط: {{\"t\": \"العنوان المختصر\"}}\n\nالعنوان: {title}"
            )
            res_t = json.loads(generate_json_with_fallback(short_prompt, temperature=0.2, top_p=0.9))
            cand_t = (res_t.get("t") or "").strip()
            if 30 <= len(cand_t) <= 75:
                title = cand_t
        except Exception:
            pass

    if len(title) > 85:
        cut = title[:83].rsplit(" ", 1)[0].strip()
        bad_endings = {"في", "من", "على", "إلى", "عن", "مع", "فوق", "تحت", "بين", "بعد", "قبل", "إثر", "بسبب", "حول", "ضد", "عبر", "خلال", "نحو", "و", "أو", "أن", "إن"}
        while cut and cut.split()[-1] in bad_endings:
            cut = cut.rsplit(" ", 1)[0].strip()
        title = cut
    ai_data["new_title"] = title

    if html:
        soup_split = BeautifulSoup(html, "html.parser")
        for p in soup_split.find_all("p"):
            if p.find_parent("details"):
                continue
            if len(p.get_text().split()) > 70:
                sentences = re.split(r'(?<=[.؟!])\s+', p.get_text().strip())
                if len(sentences) >= 2:
                    mid = len(sentences) // 2
                    p1 = " ".join(sentences[:mid]).strip()
                    p2 = " ".join(sentences[mid:]).strip()
                    if p1 and p2:
                        p.string = p1
                        new_p = soup_split.new_tag("p")
                        new_p.string = p2
                        p.insert_after(new_p)

        final_html = str(soup_split)
        final_html = final_html.replace('<details class="tb-riddle-reveal">', '\n\n<details class="tb-riddle-reveal">\n')
        final_html = final_html.replace('</summary>', '</summary>\n\n')
        final_html = final_html.replace('</details>', '\n</details>\n\n')
        ai_data["html_content"] = final_html

    ai_data["image_alt"] = alt if alt else title

    # التدقيق قبل اختيار الكلمة المفتاحية، ليُبنى السيو على النص المصحح
    if proofread:
        ai_data = proofread_with_gemini(ai_data, source_text)
    title = (ai_data.get("new_title") or title).strip()

    # الكلمة المفتاحية تُختار من النص الفعلي دون حشرها في الجمل
    kw = pick_focus_keyword(title, ai_data.get("html_content", ""), ai_data.get("focus_keyword", ""), ai_data.get("key_takeaways"), recent_titles=recent_titles)
    ai_data["focus_keyword"] = kw
    ai_data["custom_slug"] = build_kw_slug(kw, title) or build_contextual_slug(ai_data.get("custom_slug", ""), title)

    fails = seo_audit(ai_data, kw)
    ai_data["meta_description"] = build_meta_description(ai_data, kw)

    word_count = len(re.sub(r"<[^>]+>", " ", ai_data["html_content"]).split())
    score = max(40, 100 - 12 * len(fails))
    print(f"فحص جودة المقال: {word_count} كلمة | الكلمة المفتاحية: {kw} | الرابط: {ai_data['custom_slug']} | نواقص السيو: {fails or 'لا شيء'}")
    return ai_data, score

def load_image_hashes():
    if not os.path.exists(IMAGE_HASHES_FILE):
        return []
    try:
        with open(IMAGE_HASHES_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
            return data if isinstance(data, list) else []
    except Exception:
        return []

def save_image_hash(dhash_str, source_url="", image_id=""):
    if not dhash_str and not image_id:
        return
    records = load_image_hashes()
    now_ts = int(time.time())
    cutoff_ts = now_ts - (14 * 86400)

    records = [
        r for r in records
        if isinstance(r, dict) and r.get("ts", 0) >= cutoff_ts
    ]

    records.append({
        "hash": dhash_str,
        "id": str(image_id).strip(),
        "url": "",
        "ts": now_ts
    })
    try:
        with open(IMAGE_HASHES_FILE, "w", encoding="utf-8") as f:
            json.dump(records, f, ensure_ascii=False, indent=2)
    except Exception:
        pass


def compute_dhash(image, hash_size=8):
    gray = image.convert("L").resize((hash_size + 1, hash_size), Image.Resampling.LANCZOS)
    pixels = list(gray.get_flattened_data()) if hasattr(gray, "get_flattened_data") else list(gray.getdata())
    diff = []
    for row in range(hash_size):
        for col in range(hash_size):
            left = pixels[row * (hash_size + 1) + col]
            right = pixels[row * (hash_size + 1) + col + 1]
            diff.append(1 if left > right else 0)
    decimal_value = 0
    for bit in diff:
        decimal_value = (decimal_value << 1) | bit
    return f"{decimal_value:016x}"

def hamming_distance(hash1, hash2):
    try:
        return bin(int(hash1, 16) ^ int(hash2, 16)).count("1")
    except Exception:
        return 64

def is_visual_duplicate(dhash_str, threshold=12, min_days=14):
    records = load_image_hashes()
    now_ts = int(time.time())
    min_seconds = min_days * 86400
    for rec in records:
        h = rec.get("hash", "") if isinstance(rec, dict) else str(rec)
        ts = rec.get("ts", now_ts) if isinstance(rec, dict) else now_ts
        if h and (now_ts - ts) <= min_seconds and hamming_distance(dhash_str, h) <= threshold:
            return True
    return False

REJECTED_IMAGES = set()

def is_image_used(url, image_id=""):
    if url and url.split("?")[0].strip() in REJECTED_IMAGES:
        return True
    records = load_image_hashes()
    clean_id = str(image_id).strip()
    if clean_id:
        if any(isinstance(r, dict) and clean_id == str(r.get("id", "")).strip() for r in records):
            return True
    if not url:
        return False
    used = {_hash_item(u) for u in load_lines(USED_IMAGES_FILE)}
    h_url = _hash_item(url)
    if h_url and h_url in used:
        return True
    base_url = url.split("?")[0].strip()
    return any(isinstance(r, dict) and base_url == r.get("url", "") for r in records)

def save_used_image(url, image_id=""):
    lines = load_lines(USED_IMAGES_FILE)
    clean_id = str(image_id).strip()
    if clean_id and f"id:{clean_id}" not in lines:
        lines.append(f"id:{clean_id}")
    h_url = _hash_item(url)
    if h_url and h_url not in lines:
        lines.append(h_url)
    lines = [x if x.startswith("id:") else _hash_item(x) for x in lines if x][-3000:]
    with open(USED_IMAGES_FILE, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")

def search_pixabay_image(query, is_sports=False, strict=True):
    if not PIXABAY_API_KEY or not query:
        return None, ""
    clean_query = query.strip().lower()
    # تخطي Pixabay إذا كانت الكلمة عربية لأن الـ API لا يدعم lang=ar
    if re.search(r"[\u0600-\u06FF]", clean_query):
        return None, ""

    if is_sports or "football" in clean_query:
        clean_query = re.sub(r"\bfootball\b", "soccer", clean_query)
        if "soccer" not in clean_query:
            clean_query = f"soccer {clean_query}"

    banned_tags = ("american football", "nfl", "helmet", "rugby", "touchdown", "quarterback")
    url_pixabay = "https://" + "pixabay.com" + "/api/"
    for page_num in (random.randint(1, 3), 1):
        try:
            params = {
                "key": PIXABAY_API_KEY,
                "q": clean_query,
                "image_type": "photo",
                "orientation": "horizontal",
                "min_width": 800,
                "per_page": 20,
                "page": page_num,
                "safesearch": "true"
            }
            res = requests.get(url_pixabay, params=params, timeout=10)
            res.raise_for_status()
            hits = res.json().get("hits", [])
            random.shuffle(hits)
            for hit in hits:
                w = hit.get("imageWidth", 0)
                h = hit.get("imageHeight", 1)
                if w < 800 or (w / max(h, 1)) < 1.2:
                    continue
                hit_tags = str(hit.get("tags", "")).lower()
                if any(bt in hit_tags for bt in banned_tags):
                    continue
                if _NSFW_IMG_RE.search(hit_tags) or not image_matches_query(clean_query, hit_tags, strict=strict):
                    continue
                pix_id = str(hit.get("id", "")).strip()
                img_url = hit.get("largeImageURL") or hit.get("webformatURL")
                if img_url and not is_image_used(img_url, image_id=pix_id):
                    return img_url, pix_id
        except Exception as e:
            print(f"ملاحظة في Pixabay API: {type(e).__name__}")
    return None, ""


def search_wikimedia_image(query, strict=True):
    if not query:
        return None
    try:
        api_url = "https://" + "commons.wikimedia.org" + "/w/api.php"
        params = {
            "action": "query",
            "generator": "search",
            "gsrsearch": f"filetype:bitmap {query.strip()}",
            "gsrnamespace": 6,
            "gsrlimit": 15,
            "prop": "imageinfo",
            "iiprop": "url|size|extmetadata",
            "iiurlwidth": 1200,
            "format": "json"
        }
        headers = {"User-Agent": "Mozilla/5.0 (compatible; NewsBot/1.0)"}
        res = requests.get(api_url, params=params, headers=headers, timeout=10)
        res.raise_for_status()
        pages = list(res.json().get("query", {}).get("pages", {}).values())
        random.shuffle(pages)
        for page in pages:
            info = page.get("imageinfo", [{}])[0]
            width = info.get("width", 0)
            height = info.get("height", 1)
            thumb_url = info.get("thumburl") or info.get("url")
            _meta = info.get("extmetadata", {}) or {}
            _desc = re.sub(r"<[^>]+>", " ", str((_meta.get("ImageDescription") or {}).get("value", "")))
            _cats = str((_meta.get("Categories") or {}).get("value", ""))
            _blob = f"{page.get('title', '')} {_desc} {_cats}"
            if _NSFW_IMG_RE.search(_blob) or not image_matches_query(query, _blob, strict=strict):
                continue
            if thumb_url and width >= 700 and (width / max(height, 1)) >= 1.2 and not is_bad_logo_url(thumb_url) and not is_image_used(thumb_url):
                return thumb_url
    except Exception as e:
        print(f"ملاحظة في Wikimedia API: {type(e).__name__}")
    return None

def search_unsplash_image(query, is_sports=False, strict=True):
    if not UNSPLASH_ACCESS_KEY or not query:
        return None, ""
    clean_query = query.strip().lower()
    if re.search(r"[\u0600-\u06FF]", clean_query):
        return None, ""

    if is_sports or "football" in clean_query:
        clean_query = re.sub(r"\bfootball\b", "soccer", clean_query)
        if "soccer" not in clean_query:
            clean_query = f"soccer {clean_query}"

    banned_tags = ("american football", "nfl", "helmet", "rugby", "touchdown", "quarterback")
    api_url = "https://" + "api." + "unsplash" + ".com/search/photos"
    try:
        params = {
            "query": clean_query,
            "orientation": "landscape",
            "content_filter": "high",
            "per_page": 20
        }
        headers = {
            "Authorization": f"Client-ID {UNSPLASH_ACCESS_KEY}",
            "Accept-Version": "v1"
        }
        res = requests.get(api_url, params=params, headers=headers, timeout=10)
        res.raise_for_status()
        results = res.json().get("results", [])
        random.shuffle(results)
        for item in results:
            w = item.get("width", 0)
            h = item.get("height", 1)
            if w < 800 or (w / max(h, 1)) < 1.2:
                continue
            desc_parts = [
                str(item.get("description") or ""),
                str(item.get("alt_description") or ""),
                " ".join(str(t.get("title") or "") for t in (item.get("tags") or []) if isinstance(t, dict))
            ]
            blob = " ".join(desc_parts).lower()
            if any(bt in blob for bt in banned_tags):
                continue
            if _NSFW_IMG_RE.search(blob) or not image_matches_query(clean_query, blob, strict=strict):
                continue
            uns_id = f"uns_{item.get('id', '')}".strip()
            img_url = (item.get("urls") or {}).get("regular") or (item.get("urls") or {}).get("full")
            if img_url and not is_image_used(img_url, image_id=uns_id):
                return img_url, uns_id
    except Exception as e:
        print(f"ملاحظة في Unsplash API: {type(e).__name__}")
    return None, ""


def find_candidate_images(ai_data, use_stock_photo, is_sports=False):
    q_primary = (ai_data.get("image_query_primary") or ai_data.get("image_query") or "").strip()
    q_fallback = (ai_data.get("image_query_fallback") or "").strip()
    is_person = bool(ai_data.get("about_person"))

    search_steps = []
    if q_primary:
        search_steps.append((q_primary, not is_person))
        parts_p = q_primary.split()
        if len(parts_p) >= 3:
            search_steps.append((" ".join(parts_p[:2]), False))
        elif is_person and len(parts_p) >= 2:
            search_steps.append((parts_p[-1], False))
    if q_fallback:
        search_steps.append((q_fallback, False))
        if not is_sports and "flag" not in q_fallback.lower():
            country_word = q_fallback.split()[0]
            if len(country_word) >= 4:
                search_steps.append((f"{country_word} flag", False))

    wiki_url = None
    stock_url = None
    stock_id = ""
    stock_label = "Pixabay"

    for q, is_strict in search_steps:
        print(f"الترتيب 2: البحث عن صورة بديلة بالكلمات ({q})...")
        if not wiki_url:
            wiki_url = search_wikimedia_image(q, strict=is_strict)
        if not wiki_url and use_stock_photo and not is_person and not stock_url:
            stock_url, stock_id = search_unsplash_image(q, is_sports=is_sports, strict=is_strict)
            if stock_url:
                stock_label = "Unsplash"
            else:
                stock_url, stock_id = search_pixabay_image(q, is_sports=is_sports, strict=is_strict)
                stock_label = "Pixabay"
        if wiki_url or stock_url:
            if ai_data is not None and stock_url:
                ai_data["_stock_label"] = stock_label
            break
        else:
            print(f"لم يتم العثور على صورة مناسبة لـ ({q})...")

    return stock_url, stock_id, wiki_url



def generate_brand_cover():
    output_path = "final_featured_image.webp"
    if os.path.exists("fallback.png"):
        try:
            with Image.open("fallback.png") as img:
                img = img.convert("RGB").resize((1200, 675), Image.Resampling.LANCZOS)
                img.save(output_path, "WEBP", quality=85, method=6)
                return output_path
        except Exception:
            pass

    width, height = 1200, 675
    img = Image.new("RGB", (width, height), color=(15, 23, 42))
    draw = ImageDraw.Draw(img)
    for y in range(height):
        r = int(15 + (y / height) * 15)
        g = int(23 + (y / height) * 20)
        b = int(42 + (y / height) * 35)
        draw.line([(0, y), (width, y)], fill=(r, g, b))
    draw.rectangle([40, 40, width - 40, height - 40], outline=(220, 38, 38), width=3)
    draw.text((width // 2, height // 2), "BREAKING NEWS", fill=(255, 255, 255), anchor="mm")
    img.save(output_path, "WEBP", quality=85, method=6)
    return output_path

def download_and_process_image(url, logo_position="none", crop_percent=0, image_id="", raw_bytes=None, skip_dedup=False, save_hash=True):
    if raw_bytes:
        img_data = raw_bytes
    else:
        headers_dl = {"User-Agent": "Mozilla/5.0 (compatible; MediaFetcher/1.0; +https://wikimedia.org) Python-requests"}
        res = requests.get(url, headers=headers_dl, timeout=15)
        res.raise_for_status()
        img_data = res.content

    raw_img = Image.open(BytesIO(img_data)).convert("RGB")

    if raw_img.width < 580 or raw_img.height < 310:
        raise ValueError(f"دقة الصورة منخفضة ({raw_img.width}x{raw_img.height})")


    dhash_val = compute_dhash(raw_img)
    if not skip_dedup and is_visual_duplicate(dhash_val, threshold=12, min_days=14):
        raise ValueError("صورة متشابهة بصرياً مع صورة منشورة خلال آخر 14 يوماً")

    w, h = raw_img.size
    pos = (logo_position or "none").lower().strip()
    try:
        pct = int(crop_percent or 0)
    except Exception:
        pct = 0
    if pos in ("bottom", "top", "corners"):
        ratio = min(max(pct, 10), 25) / 100.0 if pct > 0 else 0.14
        if pos == "bottom":
            print(f"تم رصد شعار/نص في أسفل الصورة: جاري القص التلقائي بنسبة {int(ratio*100)}%...")
            raw_img = raw_img.crop((0, 0, w, int(h * (1.0 - ratio))))
        elif pos == "top":
            print(f"تم رصد شعار/نص في أعلى الصورة: جاري القص التلقائي بنسبة {int(ratio*100)}%...")
            raw_img = raw_img.crop((0, int(h * ratio), w, h))
        elif pos == "corners":
            print(f"تم رصد شعار في الزوايا: جاري عمل زوم بصري بنسبة {int(ratio*100)}% لإزالته...")
            raw_img = raw_img.crop((int(w * ratio), int(h * ratio), int(w * (1.0 - ratio)), int(h * (1.0 - ratio))))


    img = ImageOps.fit(raw_img, (1200, 675), method=Image.Resampling.LANCZOS, centering=(0.5, 0.22))
    img = ImageEnhance.Contrast(img).enhance(1.03)
    if save_hash:
        save_image_hash(dhash_val, url, image_id=image_id)
    img.info["dhash"] = dhash_val
    return img


def prepare_and_upload_image(orig_image_url, alt_text, ai_data=None, use_stock_photo=True, is_sports=False, preloaded_bytes=None, pixabay_url=None, wiki_url=None, pixabay_id="", return_bytes_only=False):
    try:
        img = None
        if ai_data is not None:
            ai_data["_img_source"] = None  # None = الغلاف الرسمي

        if ai_data and ai_data.get("image_unsafe"):
            print("تنبيه: صورة المصدر غير مناسبة لجمهور عربي، تم تجاوزها والانتقال للخيارات التالية.")
            orig_image_url = None
            preloaded_bytes = None


        if orig_image_url and not is_bad_logo_url(orig_image_url) and not is_image_used(orig_image_url):
            try:
                logo_pos = ai_data.get("logo_position", "none") if ai_data else "none"
                print(f"الترتيب 1: جاري معالجة صورة المصدر الأصلية (حالة الشعار: {logo_pos})...")
                img = download_and_process_image(
                    orig_image_url,
                    logo_position=logo_pos,
                    crop_percent=ai_data.get("crop_percent", 0),
                    raw_bytes=preloaded_bytes,
                    save_hash=False
                )


                if not return_bytes_only:
                    save_used_image(orig_image_url)
                if ai_data is not None:
                    ai_data["_img_source"] = [orig_image_url, "", img.info.get("dhash", "")]

            except Exception as e:
                print(f"تخطي صورة المصدر ({e})، الانتقال للخيارات الاحتياطية...")

        if img is None:
            if not pixabay_url and not wiki_url and ai_data:
                pixabay_url, pixabay_id, wiki_url = find_candidate_images(ai_data, use_stock_photo, is_sports=is_sports)

            fallback_sources = [("wiki", wiki_url, ""), ("pixabay", pixabay_url, pixabay_id)]

            for src_type, src_url, src_id in fallback_sources:
                if img is None and src_url:
                    try:
                        label = "Wikimedia Commons" if src_type == "wiki" else ((ai_data.get("_stock_label") if isinstance(ai_data, dict) else None) or "Pixabay")
                        print(f"الترتيب 2: جاري معالجة صورة بديلة نظيفة من {label}...")
                        img = download_and_process_image(src_url, logo_position="none", image_id=src_id, save_hash=not return_bytes_only)
                        if not return_bytes_only:
                            save_used_image(src_url, image_id=src_id)
                        if ai_data is not None:
                            ai_data["_img_source"] = [src_url, src_id, img.info.get("dhash", "")]
                    except Exception as e:
                        print(f"تخطي صورة {src_type}: {e}")

        if img is None:
            cat_id_now = ai_data.get("_cat_id") if isinstance(ai_data, dict) else None
            if cat_id_now in (985, 128, 129):
                print("الترتيب 3: توليد الغلاف الرسمي كخيار أخير للأخبار...")
                img = Image.open(generate_brand_cover()).convert("RGB")
            else:
                print("لم يتم العثور على صورة حقيقية مناسبة، تم إلغاء تجهيز الصورة لتخطي المقال.")
                return None


        webp_io = BytesIO()
        img.save(webp_io, format="WEBP", quality=80)
        webp_data = webp_io.getvalue()
        if return_bytes_only:
            return webp_data
        return upload_webp_to_wp(webp_data, alt_text, ai_data)
    except Exception as e:
        print(f"تعذر رفع الصورة: {type(e).__name__}")
        return None

def upload_webp_to_wp(webp_data, alt_text, ai_data=None):
    """يرفع البايتات كما هي (دون بحث أو قص جديد)."""
    try:
        raw_slug = (ai_data.get("image_query_primary") if ai_data else "") or "news-photo"
        clean_slug = re.sub(r"[^a-zA-Z0-9]+", "-", raw_slug.lower()).strip("-")[:45] or "news-photo"
        filename_webp = f"{clean_slug}-{random.randint(100, 999)}.webp"

        media_endpoint = f"{WP_URL}/wp-json/wp/v2/media"
        headers_wp = {
            **WP_HEADERS,
            "Content-Disposition": f'attachment; filename="{filename_webp}"',
            "Content-Type": "image/webp"
        }
        wp_res = requests.post(
            media_endpoint,
            headers=headers_wp,
            data=webp_data,
            auth=(WP_USER, WP_APP_PASS),
            timeout=20
        )
        if wp_res.status_code == 401:
            print("خطأ 401: تأكد من اسم المستخدم وكلمة مرور التطبيقات في ووردبريس!")
            return "AUTH_ERROR"
        wp_res.raise_for_status()
        media_id = wp_res.json().get("id")

        if media_id and alt_text:
            meta_payload = {
                "alt_text": alt_text,
                "title": alt_text,
                "caption": alt_text
            }
            requests.post(
                f"{media_endpoint}/{media_id}",
                headers=WP_HEADERS,
                json=meta_payload,
                auth=(WP_USER, WP_APP_PASS),
                timeout=10
            )
        return media_id
    except Exception as e:
        print(f"تعذر رفع الصورة: {type(e).__name__}")
        return None
def get_or_create_tags(tag_names):
    tag_ids = []
    tags_endpoint = f"{WP_URL}/wp-json/wp/v2/tags"
    for name in tag_names[:5]:
        clean_name = name.strip()
        if not clean_name:
            continue
        try:
            res = requests.post(
                tags_endpoint,
                headers=WP_HEADERS,
                json={"name": clean_name},
                auth=(WP_USER, WP_APP_PASS),
                timeout=10
            )
            if res.status_code == 201:
                tag_ids.append(res.json().get("id"))
            elif res.status_code == 400:
                existing_id = res.json().get("data", {}).get("term_id")
                if existing_id:
                    tag_ids.append(existing_id)
        except Exception as e:
            print(f"ملاحظة عند إنشاء الوسم ({clean_name}): {e}")
    return tag_ids

def build_takeaways_box_html(ai_data, category_id):
    if category_id == PUZZLE_CATEGORY_ID:
        return ""
    points = ai_data.get("key_takeaways")
    if not isinstance(points, list):
        return ""
    clean_points = [str(p).strip() for p in points if str(p).strip()][:3]
    if len(clean_points) < 2:
        return ""
    items_html = "".join(f"<li>{pt}</li>" for pt in clean_points)
    return (
        '<div class="tb-key-takeaways">\n'
        '<div class="tb-kt-title">أبرز ما جاء في الخبر</div>\n'
        f'<ul>{items_html}</ul>\n'
        '</div>\n\n'
    )

def refresh_seo(ai_data, recent_titles=None, suggested_meta=""):
    """يعيد ضبط الكلمة المفتاحية والرابط والوصف بعد التصحيحات."""
    title = (ai_data.get("new_title") or "").strip()
    kw = pick_focus_keyword(title, ai_data.get("html_content", ""), ai_data.get("focus_keyword", ""),
                            ai_data.get("key_takeaways"), recent_titles=recent_titles)
    ai_data["focus_keyword"] = kw
    ai_data["custom_slug"] = build_kw_slug(kw, title) or build_contextual_slug("", title)

    fails = seo_audit(ai_data, kw)
    if fails and GEMINI_CLIENT:
        critical_fails = [f for f in fails if f in ("first_p", "h2", "alt", "takeaway")]
        if critical_fails:
            ai_data = repair_seo_with_gemini(ai_data, kw, critical_fails)

    meta = (suggested_meta or "").strip()
    names = ai_data.get("_src_names") or []
    plain = title + " " + _plain_text(ai_data.get("html_content", ""))
    if (110 <= len(meta) <= 160 and _norm(kw) in _norm(meta)
            and not any(n in meta for n in names) and _numbers_in(meta) <= _numbers_in(plain)):
        ai_data["meta_description"] = meta
    else:
        ai_data["meta_description"] = build_meta_description(ai_data, kw)

    fails = seo_audit(ai_data, kw)
    print(f"السيو بعد التدقيق: {kw} | نواقص: {fails or 'لا شيء'}")
    return ai_data


def _blocks_for_review(soup):
    """نص المقال مع وسم نوع كل فقرة، دون كسر السطر عند الروابط."""
    out = []
    for el in soup.find_all(["h2", "h3", "p", "li", "summary"]):
        if el.name == "p" and el.find_parent("li"):
            continue
        txt = re.sub(r"\s+", " ", el.get_text()).strip()
        if txt:
            out.append(f"[{el.name}] {txt}")
    return "\n".join(out)

def _replace_across_nodes(block, old, new):
    """يستبدل عبارة موزعة على عدة عقد (رابط، خط عريض) مع احترام حدود الكلمات والوسوم."""
    nodes = [n for n in block.find_all(string=True) if type(n).__name__ == "NavigableString"]
    texts = [str(n) for n in nodes]
    body = r"\s+".join(re.escape(w) for w in old.split())
    m = re.search(r"(?<![\w\u064B-\u0652])" + body + r"(?![\w\u064B-\u0652])", "".join(texts))
    if not m:
        return False
    # نغيّر الجزء المختلف فقط حتى تبقى الروابط والخط العريض حول ما لم يتغير
    found = m.group(0)
    pre = len(os.path.commonprefix([found, new]))
    suf = len(os.path.commonprefix([found[pre:][::-1], new[pre:][::-1]]))
    a, b, repl = m.start() + pre, m.end() - suf, new[pre:len(new) - suf]
    pos, placed = 0, False
    for node, text in zip(nodes, texts):
        start, end = pos, pos + len(text)
        pos = end
        inside = (start < b and end > a) if b > a else (not placed and start <= a <= end)
        if not inside:
            continue
        cut = text[:max(a - start, 0)] + ("" if placed else repl) + text[max(b - start, 0):]
        parent = node.parent
        node.replace_with(cut)
        placed = True
        while parent is not None and parent.name in ("a", "strong", "em", "b") and not parent.get_text():
            up = parent.parent
            parent.decompose()
            parent = up
    return placed

def apply_editorial_fixes(ai_data, fixes, source_text=""):
    """يطبق تصحيحات رئيس التحرير على كافة الفقرات مع الحفاظ التام على الروابط الداخلية وإعادتها لمكانها."""
    src = (source_text or "").translate(_AR_DIGITS)
    soup = BeautifulSoup(ai_data.get("html_content", "") or "", "html.parser")
    done = skipped = 0
    for fx in fixes[:30]:
        if not isinstance(fx, dict):
            continue
        old = re.sub(r"^\[(?:h2|h3|p|li|summary)\]\s*", "", str(fx.get("old") or "").strip(), flags=re.I).strip()
        new = re.sub(r"^\[(?:h2|h3|p|li|summary)\]\s*", "", str(fx.get("new") or "").strip(), flags=re.I).strip()
        old_n = re.findall(r"\d+", old.translate(_AR_DIGITS))
        new_n = re.findall(r"\d+", new.translate(_AR_DIGITS))

        guard_reason = ""
        if len(old) < 3 or len(old) > 450 or not new or old == new:
            guard_reason = "طول غير مناسب أو متطابق"
        elif len(new) > 2.2 * len(old) + 50:
            guard_reason = "النص الجديد أطول من المسموح"
        elif any(c in old + new for c in "<>"):
            guard_reason = "يحتوي وسوم HTML"
        elif any(n not in old_n and n not in src for n in new_n):
            guard_reason = f"أضاف رقماً غير موجود ({new_n})"
        elif any(n not in new_n and n in src for n in old_n):
            guard_reason = f"حذف رقماً أصلياً ({old_n})"
        elif re.search(r"[A-Za-z]", new) and not re.search(r"[A-Za-z]", old):
            guard_reason = "أضاف حروفاً إنجليزية"

        if guard_reason:
            skipped += 1
            print(f"تجاهل ({guard_reason}): {old[:45]}...")
            continue

        allow_pre = "" if (old.startswith("ال") or (old and old[0] in "وفبلك")) else "([وفبلك]?)"
        pat = re.compile(r"(?<![\w\u064B-\u0652])" + allow_pre + re.escape(old) + r"(?![\w\u064B-\u0652])")
        repl_fn = (lambda m: m.group(1) + new) if allow_pre else (lambda m: new)

        hits = 0
        for node in list(soup.find_all(string=True)):
            text, n = pat.subn(repl_fn, str(node))
            if n and type(node).__name__ == "NavigableString":
                node.replace_with(text)
                hits += n

        if not hits:
            for block in soup.find_all(["p", "h2", "h3", "li", "summary"]):
                if _replace_across_nodes(block, old, new):
                    hits += 1
                    break

        for key in ("new_title", "meta_description", "image_alt", "poll_question"):
            if isinstance(ai_data.get(key), str):
                ai_data[key], n = pat.subn(repl_fn, ai_data[key])
                hits += n
        if isinstance(ai_data.get("key_takeaways"), list):
            items = []
            for item in ai_data["key_takeaways"]:
                text, n = pat.subn(repl_fn, str(item))
                items.append(text)
                hits += n
            ai_data["key_takeaways"] = items
        if hits:
            done += 1
            print(f"تصحيح: {old} ← {new}")
        else:
            skipped += 1
            print(f"تجاهل (غير مطابق حرفياً): {old[:45]}...")
    if done:
        ai_data["html_content"] = str(soup)
    print(f"التدقيق: طُبّق {done} تصحيحاً، وتُجوهل {skipped}.")
    return ai_data



def editorial_chief_review(ai_data, source_text="", image_webp_bytes=None):
    """رئيس التحرير (Claude Haiku 5.5 عبر OpenRouter): تحقيق + تلميع + فحص الروابط + فحص الصورة البصري + قرار النشر."""
    if not OPENROUTER_API_KEY:
        return ai_data, {"reject": False, "replace_image": False, "failed": True, "no_key": True}

    models_to_try = ["anthropic/claude-haiku-5.5"] * 2  # محاولة ثانية عند الفشل
    soup = BeautifulSoup(ai_data.get("html_content", "") or "", "html.parser")
    existing_links = [
        {"anchor": a.get_text().strip(), "href": a.get("href", "")}
        for a in soup.find_all("a") if a.get("href")
    ]
    suspects = find_suspect_words(ai_data, source_text)
    suspects_hint = ("كلمات يشتبه بوجود خطأ إملائي فيها: " + "، ".join(w for w, _ in suspects) + "\n") if suspects else ""

    article_payload = {
        "focus_keyword": ai_data.get("focus_keyword", ""),
        "new_title": ai_data.get("new_title", ""),
        "key_takeaways": ai_data.get("key_takeaways", []),
        "meta_description": ai_data.get("meta_description", ""),
        "image_alt": ai_data.get("image_alt", ""),
        "existing_internal_links": existing_links,
        "text": _blocks_for_review(soup)
    }

    system_prompt = (
        "أنت رئيس تحرير ومدقق لغوي ومدير فني صارم في موقع إخباري عربي.\n"
        "مهمتك مراجعة المسودة العربية بدقة متناهية ومقارنتها بالنص الأصلي وفحص الصورة المرفقة بصرياً قبل النشر النهائي:\n"
        "1. التحقيق ومطابقة الحقائق واكتمال القوائم المرقمة: صحّح أي خطأ في الأرقام، التواريخ، الأسماء المعربة، نسبة التصريحات لقائلها، أو الأزمنة. وإذا ذكر العنوان عدداً محدداً من العناصر (مثل: 16 وصفة أو 10 نصائح) وكان النص يحتوي على عدد أقل، أضف تصحيحاً في fixes إما باستكمال العناصر الناقصة من المصدر الأصلي أو بتعديل الرقم في العنوان (new_title) ليطابق العدد الفعلي الموجود في المقال تماماً دون تضليل القارئ.\n"
        "2. كشف النسخ الحرفي والتدقيق اللغوي الشامل: قارن المسودة بالنص الأصلي؛ إذا وجدت أي جملة منقولة بنسخ حرفي أو شبه حرفي من المصدر، أعد صياغتها فوراً بأسلوب صحفي بديل رفيع داخل fixes لمنع تكرار المحتوى. كما أصلح الركاكة والإملاء والنحو وتنوين النصب وعلامات الترقيم، ووحّد الياء المتطرفة المنقوطة (في، الذي، التي، السينمائي، المغني) بدلاً من (ى) غير المنقوطة، ويُمنع وضع علامات تنصيص « » حول أسماء المصادر والجهات الإعلامية.\n"
        "3. مراجعة الروابط الداخلية الموجودة (existing_internal_links): افحص سياق كل رابط؛ إذا كان سليماً أبقِ نص الرابط (anchor) كما هو؛ وإذا كان الرابط مقحماً في غير محله ضع نصه في قائمة remove_links لإزالة الرابط وإبقاء النص عادياً.\n"
        "4. مراجعة السيو والعنوان: تأكد أن العنوان يبدأ بالفاعل أو الدولة أو الحدث الواضح (ويُمنع البدء بكلمة نكرة مبهمة مثل: عالقون، قتلى، تقارير)، وتأكد من بقاء focus_keyword سليمة في العنوان والفقرة الأولى وأحد العناوين الفرعية <h2> والوصف دون حشو، واكتب في meta_description وصفاً مصححاً (135-155 حرفاً) يتضمنها. وسوم [h2] و[p] و[li] في بداية أسطر النص تبيّن نوع كل فقرة، فلا تنسخها داخل old أو new.\n"
        "5. الفحص البصري للصورة (Vision): افحص كامل الصورة المرفقة وزواياها بدقة؛ إذا كانت مطابقة للخبر ومحتشمة تماماً، اجعل replace_image تساوي false (حتى لو ظهر شعار قناة أو علامة وكالة في الزاوية)، واكتب وصفاً بصرياً عربياً دقيقاً ومختصراً (لا يتجاوز 12 كلمة) في improved_image_alt مع دمج focus_keyword بسلاسة في سياق الجملة دون لصقها بنقطتين في البداية. واجعل replace_image تساوي true فقط إذا أظهرت الصورة تقبيلاً أو عناقاً حميمياً أو ملابس جريئة أو مشهداً لا يليق بموقع عربي عائلي محافظ، أو كانت غير مطابقة للخبر نهائياً، وفي هذه الحالة اكتب في new_image_query كلمتين إنجليزيتين فقط لجلب صورة نظيفة.\n"
        "6. القرار النهائي: إذا كان المقال صالحاً اجعل reject تساوي false، وإذا كان تافهاً أو غير صالح للنشر اجعل reject تساوي true.\n"
        "7. الدقة القانونية: من لم يصدر بحقه حكم يبقى «المتهم» أو «المشتبه به» ولا يوصف بالجاني أو القاتل أو الإرهابي، ولا تتحول «كشفت» أو «تتهم» إلى «أثبتت» أو «ثبت».\n"
        "8. التهم: انقلها كاملة بصيغتها القانونية الواردة في المصدر، دون إسقاط تهمة أو قيد (مثل: الشروع، سبق الإصرار والترصد) ودون إضافة وصف غير وارد. هذه الصياغة القانونية مستثناة من إعادة الصياغة لمنع النسخ.\n"
        "9. حدود التصحيح: ابدأ old من أول الجملة أو العبارة مع أدوات الربط السابقة لها (وبناءً على ذلك، كما، فيما)، حتى لا يجتمع بعد الاستبدال حرف عطف زائد أو تنكسر الجملة.\n"
        "10. المصطلح المفتاحي: إن غاب focus_keyword عن أول نقطة في key_takeaways أو عن كل عناوين [h2]، فأضف تصحيحاً في fixes يدرجه فيهما بصياغة طبيعية دون حشو.\n"
        "مهم جداً في قائمة fixes: أدرج جميع التصحيحات المطلوبة في المقال (حتى 25 تصحيحاً)؛ اكتب في old نسخاً حرفياً للعبارة التي تحتاج تصحيحاً من فقرة واحدة، وفي new العبارة المصححة والملمّعة بأسلوب صحفي رفيع، دون أي وسوم HTML.\n"
        "تحذير صارم: يُمنع استخدام علامة التنصيص المزدوجة (\") داخل القيم النصية؛ استعمل « » أو (') فقط، ولا تكتب أي نص خارج كائن JSON.\n"
        "11. تدقيق لغوي إلزامي جملةً جملة وكلمةً كلمة (العنوان، النقاط الملخصة، العناوين الفرعية، كل فقرة): لا تكتف بالأخطاء الظاهرة. افحص: الكلمات المحرفة أو المكررة الحروف (تتختبئ ← تختبئ)، تطابق الصفة والموصوف في التعريف (صفقة التاريخية ← الصفقة التاريخية)، التذكير والتأنيث، المثنى والجمع، العدد والمعدود، إعراب إن وكان وأخواتهما، الهمزات، التاء المربوطة والهاء، حروف الجر الخاطئة، تكرار حروف العطف (وبدوره، وقال ← وبدوره، قال)، والجمل الناقصة أو المترجمة حرفياً. كل خطأ تجده يجب أن يظهر في fixes، وأخطاء العنوان صححها ضمن fixes أيضاً.\n"
        "12. استبدل أي كلمة مختلقة أو تعريب غريب بالكلمة العربية المعروفة (الأكيواس ← السترات) في كل مواضعها.\n"
        "13. احذف أي ذكر لاسم كاتب المقال الأصلي أو محرره أو مصوره، وأعد صياغة العنوان والجملة دونه.\n"
        "14. improved_image_alt يصف الصورة المرفقة أمامك فقط؛ وصف image_alt في المسودة قد يخص صورة أخرى فلا تعتمد عليه، ولا تذكر شخصاً أو شيئاً لا يظهر.\n"
        "15. ارفض (reject) أي خبر يخص شأناً داخلياً أو خدمياً لدولة غير عربية ولا يمس العرب وليس له أثر دولي كبير.\n"
        "16. التصحيح لغوي وتحريري فقط: لا تغيّر بنية المقال ولا ترتيب فقراته ولا وسومه.\n"
        "17. الطقس المحلي يُتخطى فقط إذا خص مدينة أو محافظة أو ولاية أو مقاطعة بعينها؛ أما العواصف والكوارث التي تضرب دولة أو أجزاء واسعة منها (مثل عاصفة تضرب بريطانيا) فتُقبل.\n"
        "18. حافظ على توازن الخبر ونسبة الأقوال: لا تحذف اتهاماً أو رداً لطرف، ولا تنسب قولاً لغير قائله. وإن كان المصدر عربياً فاستعمله للتحقق فقط، ولا تنقل جمله إلى المقال في new.\n"
        "19. أمثلة أخطاء يجب التقاطها: (صاروخ باليستياً ← صاروخاً باليستياً)، (وفي الأربعاء ← ويوم الأربعاء)، (موجهاً للقاطنين ← موجهاً إلى القاطنين)، علامات ترقيم متتالية مثل (،.)، وأخطاء إملائية في أسماء الدول (السعوية ← السعودية) بما فيها الوسوم.\n"
        "20. المضاف المثنى أو الجمع تُحذف نونه: (صحفيا بي بي سي) و(مسؤولو الإطفاء) صحيحة، فلا تغيّرها.\n"
        "21. إذا ورد في العنوان جهة رسمية (جيش، مخابرات، شرطة، وزارة، حكومة، برلمان، قضاء) فاذكر دولتها صراحةً، مثل (جهاز المخابرات الوطني العراقي)، ولو جاء اسم الدولة بعد الكلمة المفتاحية. وإن غابت فأضفها بتصحيح للعنوان في fixes.\n"
        "22. حافظ على درجة اليقين كما في المصدر: (من المتوقع، يدرس، يُرجّح، بحسب، اتهم) لا تتحول إلى خبر مؤكد، وما لم يقع بعد لا يُكتب بصيغة الماضي. وصحّح أي مخالفة لذلك.\n"
        "23. يُمنع ذكر (أوضح النص، ذكر المصدر، وفق الوقائع) أو أي إشارة إلى المادة التي تكتب منها؛ انسب القول إلى صاحبه مباشرة. احذف أي عبارة من هذا النوع.\n"
        "24. ما حدث قبل الخبر الحالي يُكتب بصيغة تدل على سبقه (وكان... قد) حتى لا يبدو رداً عليه.\n"
        'أرجع JSON صالحاً فقط بهذا الشكل:\n'
        '{"reject": false, "reject_reason": "", "fixes": [{"old": "...", "new": "..."}], "remove_links": [], "meta_description": "", "improved_image_alt": "", "replace_image": false, "new_image_query": ""}'
    )

    user_text = (
        f"{suspects_hint}"
        f"--- النص الأصلي للمصدر ---\n{(source_text or '(لا يوجد)')[:12000]}\n\n"
        f"--- بيانات المسودة للمراجعة ---\n{json.dumps(article_payload, ensure_ascii=False)}"
    )

    user_content = [{"type": "text", "text": user_text}]
    if image_webp_bytes:
        b64_img = base64.b64encode(image_webp_bytes).decode("ascii")
        user_content.append({
            "type": "image_url",
            "image_url": {"url": f"data:image/webp;base64,{b64_img}"}
        })

    api_endpoint = "https://" + "openrouter.ai" + "/api/v1/chat/completions"

    def _parse_json_object(raw_text):
        cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", (raw_text or "").strip(), flags=re.I | re.M).strip()
        start = cleaned.find("{")
        if start == -1:
            raise ValueError("No JSON object found")
        snippet = cleaned[start:]
        decoder = json.JSONDecoder(strict=False)
        try:
            obj, _ = decoder.raw_decode(snippet)
            return obj
        except Exception:
            last_brace = snippet.rfind("}")
            if last_brace != -1:
                try:
                    obj, _ = decoder.raw_decode(snippet[:last_brace + 1])
                    return obj
                except Exception:
                    pass
            raise

    for model_id in models_to_try:
        resp_json = None
        raw_reply = ""
        try:
            print(f"جاري إرسال المسودة والصورة إلى رئيس التحرير ({model_id})...")
            payload_or = {
                "model": model_id,
                "temperature": 0.2,
                "max_tokens": 6500,
                "reasoning": {"effort": "none", "exclude": True},
                "response_format": {"type": "json_object"},
                "messages": [
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_content}
                ]
            }
            res = requests.post(
                api_endpoint,
                headers={
                    "Authorization": f"Bearer {OPENROUTER_API_KEY}",
                    "Content-Type": "application/json",
                    "X-Title": "Auto Content Editor"
                },
                json=payload_or,
                timeout=60
            )
            if res.status_code != 200:
                print(f"خطأ من OpenRouter ({res.status_code}): {res.text[:250]}")
                continue
            resp_json = res.json()
            usage = resp_json.get("usage", {})
            in_tok = usage.get("prompt_tokens", 0)
            out_tok = usage.get("completion_tokens", 0)
            est_cost = (in_tok * 0.10 + out_tok * 0.50) / 1_000_000
            print(f"رئيس التحرير ({model_id}) | التوكن: {in_tok} إدخال / {out_tok} إخراج | التكلفة التقديرية: ${est_cost:.5f}")

            choice = (resp_json.get("choices") or [{}])[0]
            finish_reason = choice.get("finish_reason", "")
            msg = choice.get("message") or {}
            content_field = msg.get("content")
            if isinstance(content_field, list):
                raw_reply = " ".join(
                    (b.get("text") or "") for b in content_field
                    if isinstance(b, dict) and b.get("type") in ("text", "output_text")
                ).strip()
            else:
                raw_reply = (content_field or "").strip()

            if finish_reason == "length":
                raise ValueError("رد مقطوع بسبب بلوغ حد max_tokens")

            review = _parse_json_object(raw_reply)
            if not isinstance(review, dict):
                raise ValueError("Parsed JSON is not an object")
            if "reject" not in review or not isinstance(review.get("fixes"), list):
                raise ValueError("JSON ناقص الحقول")
            for flag in ("reject", "replace_image"):
                review[flag] = str(review.get(flag)).strip().lower() == "true"

            if review.get("reject"):
                return ai_data, review

            to_remove = {str(x).strip() for x in (review.get("remove_links") or []) if str(x).strip()}
            if to_remove and ai_data.get("html_content"):
                s_links = BeautifulSoup(ai_data["html_content"], "html.parser")
                for a_tag in s_links.find_all("a"):
                    if a_tag.get_text().strip() in to_remove:
                        print(f"إزالة رابط داخلي غير مناسب: [{a_tag.get_text().strip()}]")
                        parent_st = a_tag.find_parent("strong")
                        a_tag.unwrap()
                        if parent_st and not parent_st.find("a"):
                            parent_st.unwrap()
                ai_data["html_content"] = str(s_links)

            ai_data = apply_editorial_fixes(ai_data, review.get("fixes") or [], source_text)

            if review.get("improved_image_alt"):
                new_alt = str(review["improved_image_alt"]).strip()
                if len(new_alt) > 125:
                    new_alt = new_alt[:125].rsplit(" ", 1)[0]
                ai_data["image_alt"] = new_alt



            return ai_data, review
        except Exception as e:
            sample = raw_reply[:200].replace("\n", " ")
            print(f"ملاحظة في رئيس التحرير ({model_id}): {type(e).__name__}: {e} | عينة: {sample}")
            continue

    print("فشل رئيس التحرير: تدقيق احتياطي بـ Gemini وحفظ المقال كمسودة.")
    return ai_data, {"reject": False, "replace_image": False, "failed": True}

def review_replacement_image(webp_bytes, title, query, out=None):
    """فحص بصري للصورة البديلة من Wikimedia/Pixabay (ترفض فقط المخلة أو ذات العلامات المائية)."""
    if not OPENROUTER_API_KEY:
        return True
    try:
        b64 = base64.b64encode(webp_bytes).decode("ascii")
        ask = (
            "افحص الصورة لموقع عربي عائلي محافظ. اجعل ok يساوي false فقط إذا كان فيها تقبيل أو عناق حميمي أو ملابس جريئة "
            "أو علامة مائية أو شعار وكالة أو قناة أو حروف مقطوعة. في كل الحالات الأخرى النظيفة اجعل ok يساوي true.\n"
            f"الخبر: {title}\n"
            "واكتب في alt وصفاً عربياً لما يظهر فعلاً في الصورة لا يتجاوز 12 كلمة.\n"
            'أرجع JSON فقط: {"ok": true, "alt": "..."} أو {"ok": false, "alt": ""}'
        )
        res = requests.post(
            "https://" + "openrouter.ai" + "/api/v1/chat/completions",
            headers={"Authorization": f"Bearer {OPENROUTER_API_KEY}", "Content-Type": "application/json"},
            json={
                "model": "anthropic/claude-haiku-5.5",
                "max_tokens": 200,
                "response_format": {"type": "json_object"},
                "reasoning": {"effort": "none", "exclude": True},
                "messages": [
                    {
                        "role": "user",
                        "content": [
                            {"type": "text", "text": ask},
                            {"type": "image_url", "image_url": {"url": f"data:image/webp;base64,{b64}"}}
                        ]
                    }
                ]
            },
            timeout=35
        )
        res.raise_for_status()
        reply = res.json()["choices"][0]["message"]["content"] or ""
        m = re.search(r'"alt"\s*:\s*"([^"]*)"', reply)
        if out is not None and m:
            out["alt"] = m.group(1).strip()[:125]
        return bool(re.search(r'"ok"\s*:\s*true', reply, re.I))
    except Exception:
        return True

    
def publish_to_wordpress(ai_data, category_id, media_id, tag_ids, source_name, final_url="", cat_changed=False):
    post_endpoint = f"{WP_URL}/wp-json/wp/v2/posts"
    primary_cat = category_id[0] if isinstance(category_id, list) else category_id
    cats_list = category_id if isinstance(category_id, list) else [category_id]


    if ai_data.get("html_content"):
        soup_links = BeautifulSoup(ai_data["html_content"], "html.parser")
        forbidden_anchors = {str(item).lower().strip() for item in EXTERNAL_SOURCES.get("forbidden_anchors", []) if str(item).strip()}
        if source_name:
            forbidden_anchors.add(source_name.lower())

        def remove_link_and_bold(tag):
            parent_strong = tag.find_parent("strong")
            tag.unwrap()
            if parent_strong and not parent_strong.find("a"):
                parent_strong.unwrap()

        if primary_cat == PUZZLE_CATEGORY_ID:
            for tag in soup_links.find_all(["a", "strong", "b"]):
                tag.unwrap()
                

        if primary_cat in SEC1_CATEGORY_IDS and source_name:
            for p in soup_links.find_all("p"):
                p_str = str(p)
                for w in source_name.split():
                    if len(w) >= 3:
                        p_str = p_str.replace(f"«{w}»", w).replace(f"« {w} »", w)
                p_str = p_str.replace(f"«{source_name}»", source_name).replace(f"« {source_name} »", source_name)
                if source_name in BeautifulSoup(p_str, "html.parser").get_text():
                    p_soup = BeautifulSoup(p_str, "html.parser")
                    already_bold = any(source_name in s.get_text() for s in p_soup.find_all("strong"))
                    if not already_bold:
                        p_str = p_str.replace(source_name, f"<strong>{source_name}</strong>", 1)
                    p.replace_with(BeautifulSoup(p_str, "html.parser"))
                    break



        ai_data["html_content"] = str(soup_links)

    takeaways_html = build_takeaways_box_html(ai_data, category_id)
    content_html = takeaways_html + ai_data["html_content"]

    if primary_cat in SEC1_CATEGORY_IDS and source_name:
        cat_obj = next((c for c in CATEGORIES_CONFIG if c["id"] == primary_cat), None)
        cat_link_html = f' | قسم : {cat_obj["name"]}' if (cat_obj and WP_URL) else ""
        if final_url and final_url.startswith("http"):
            clean_final_url = final_url.split("?")[0].strip()
            source_html = f'<a href="{clean_final_url}" target="_blank" rel="noopener nofollow">{source_name}</a>'
        else:
            source_html = source_name
        content_html += f'\n<p class="article-source"><small>المصدر: {source_html}{cat_link_html}</small></p>'

    poll_payload = ""
    if ai_data.get("poll_question") and isinstance(ai_data.get("poll_options"), list) and len(ai_data["poll_options"]) >= 2:
        opts = [str(o).strip() for o in ai_data["poll_options"][:3] if str(o).strip()]
        if len(opts) >= 2:
            poll_payload = json.dumps({"question": str(ai_data["poll_question"]).strip(), "options": opts}, ensure_ascii=False)

    final_slug = ai_data.get("custom_slug") or build_contextual_slug("", ai_data["new_title"])
    payload = {
        "title": ai_data["new_title"],
        "slug": final_slug,
        "content": content_html,
        "excerpt": ai_data.get("meta_description", ""),
        "status": "draft" if ai_data.get("review_failed") else "publish",
        "categories": cats_list,
        "tags": tag_ids,
        "meta": {
            "rank_math_focus_keyword": ai_data.get("focus_keyword", ""),
            "rank_math_description": ai_data.get("meta_description", ""),
            "tb_post_poll": poll_payload
        }
    }
    if media_id and media_id != "AUTH_ERROR":
        payload["featured_media"] = media_id

    try:
        res = requests.post(post_endpoint, headers=WP_HEADERS, json=payload, auth=(WP_USER, WP_APP_PASS), timeout=25)
        res.raise_for_status()
        post_data = res.json()
        post_id = post_data.get("id")
        post_link = post_data.get("link")
        if post_id and (set(post_data.get("categories", [])) != set(cats_list) or (media_id and media_id != "AUTH_ERROR" and post_data.get("featured_media") != media_id)):
            fix_payload = {"categories": cats_list}
            if media_id and media_id != "AUTH_ERROR":
                fix_payload["featured_media"] = media_id
            requests.post(f"{post_endpoint}/{post_id}", headers=WP_HEADERS, json=fix_payload, auth=(WP_USER, WP_APP_PASS), timeout=15)
        return post_link
    except (requests.exceptions.Timeout, requests.exceptions.HTTPError) as e:
        if isinstance(e, requests.exceptions.HTTPError) and getattr(e.response, "status_code", 0) not in (500, 502, 503, 504):
            raise
        print(f"حدث انقطاع مؤقت من السيرفر ({e})، جاري التحقق مما إذا كان المقال قد حُفظ في ووردبريس...")
        time.sleep(4)
        confirmed_post = check_duplicate_post_in_wp(ai_data["new_title"], return_full=True)
        if isinstance(confirmed_post, dict) and confirmed_post.get("id"):
            post_id = confirmed_post["id"]
            fix_payload = {"categories": cats_list, "tags": tag_ids}
            if media_id and media_id != "AUTH_ERROR":
                fix_payload["featured_media"] = media_id
            try:
                requests.post(f"{post_endpoint}/{post_id}", headers=WP_HEADERS, json=fix_payload, auth=(WP_USER, WP_APP_PASS), timeout=15)
            except Exception:
                pass
            confirmed_link = confirmed_post.get("link") or f"{WP_URL}/?p={post_id}"
            print("تم التأكد من وصول المقال وتأكيد ربط الصورة والتصنيف بنجاح.")
            return confirmed_link
        raise
def resume_pending_article():
    state = load_pipeline_state()
    stage = state.get("stage", "")
    ai_data = state.get("ai_data")
    updated_ts = state.get("updated_at_ts", 0)
    if stage not in ("validated", "image_ready", "publishing") or not isinstance(ai_data, dict) or not state.get("reviewed"):
        return False
    if (int(time.time()) - updated_ts) > 21600:
        return False

    print(f"استئناف مقال معلّق من مرحلة ({stage}): {ai_data.get('new_title', '')}")
    try:
        cat_id = state.get("category_id", 1)
        source_url = state.get("url", "")
        final_url = state.get("final_url", source_url)
        source_name = state.get("source_name", "مصادر إعلامية")
        orig_image_url = state.get("orig_image_url")
        use_stock = state.get("use_stock_photo", True)
        media_id = state.get("media_id")

        if not media_id and state.get("image_b64"):
            media_id = upload_webp_to_wp(base64.b64decode(state["image_b64"]),
                                         ai_data.get("image_alt") or ai_data["new_title"], ai_data)
            if media_id == "AUTH_ERROR":
                return True
            if not media_id:
                return False
            update_pipeline_state("image_ready", media_id=media_id)

        if not media_id:
            img_alt = ai_data.get("image_alt") or ai_data["new_title"]
            media_id = prepare_and_upload_image(
                orig_image_url=orig_image_url,
                alt_text=img_alt,
                ai_data=ai_data,
                use_stock_photo=use_stock,
                is_sports=(cat_id == 130)
            )
            if media_id == "AUTH_ERROR":
                return True
            update_pipeline_state("image_ready", media_id=media_id)

        update_pipeline_state("publishing")
        tag_ids = get_or_create_tags(ai_data.get("tags", []))
        final_cat_id = state.get("final_cat_id") or resolve_final_category(cat_id, ai_data["new_title"], ai_data["html_content"])
        post_link = publish_to_wordpress(ai_data, final_cat_id, media_id, tag_ids, source_name, final_url)
        if source_url:
            save_posted_url(source_url)
        clear_pipeline_state(completed_link=post_link)
        print("تم استكمال ونشر المقال المعلّق بنجاح!")
        return True
    except Exception as e:
        print(f"تعذر استكمال المقال المعلّق: {e}")
        return False

def resolve_final_category(category_id, title, text):
    if category_id not in (985, 128, 129):
        return category_id
    plain_intro = _plain_text(text)[:350]
    combined = f"{title} {plain_intro}".lower()
    arab_countries = [
        "egypt", "saudi", "uae", "emirates", "qatar", "kuwait", "bahrain", "oman",
        "jordan", "lebanon", "beirut", "syria", "damascus", "iraq", "baghdad",
        "palestine", "gaza", "yemen", "morocco", "algeria", "tunisia", "libya", "sudan",
        "مصر", "القاهرة", "السعودية", "الرياض", "الإمارات", "أبوظبي", "دبي",
        "قطر", "الدوحة", "الكويت", "البحرين", "سلطنة عمان", "مسقط",
        "الأردن", "عمّان", "لبنان", "بيروت", "سوريا", "دمشق", "العراق", "بغداد",
        "فلسطين", "غزة", "القدس", "اليمن", "صنعاء", "عدن",
        "المغرب", "الرباط", "الجزائر", "تونس", "ليبيا", "طرابلس", "السودان", "الخرطوم"
    ]
    has_arab_topic = any(re.search(r"(?<![a-zA-Z\u0600-\u06FF])" + re.escape(c) + r"(?![a-zA-Z\u0600-\u06FF])", combined) for c in arab_countries)

    if category_id == 129 and not has_arab_topic:
        print("توجيه ذكي: الخبر دولي عام، سيتم نشره في قسم (أخبار دولية) بدلاً من (أخبار عربية).")
        return 128
    if category_id == 128 and has_arab_topic:
        print("توجيه ذكي: الخبر يخص دولة عربية، سيتم نشره في قسم (أخبار عربية) بدلاً من (أخبار دولية).")
        return 129
    return category_id

MANUAL_SKIP_CATS = {11}
IS_MANUAL_RUN = os.environ.get("GITHUB_EVENT_NAME", "") == "workflow_dispatch" and os.environ.get("RUN_SOURCE", "manual").strip().lower() != "cron"

def select_top_trending_entries(category, posted_urls, top_n=8):
    """يجمع أحدث العناوين من مصادر القسم، يقيّمها ديناميكياً حسب إجماع المصادر والحداثة والتنوّع، ثم يختار الأقوى عبر Gemini."""
    candidates = []
    seen_links = set()
    now_ts = time.time()

    for feed_url in category["feeds"]:
        feed = parse_rss_safely(feed_url)
        for entry in feed.entries[:10]:
            link = entry.get("link", "").strip()
            title = entry.get("title", "").strip()
            if not link or not title or _hash_item(link) in posted_urls or link in seen_links:
                continue
            if looks_like_deal(link, title):
                save_posted_url(link)
                continue
            if any(v in link.lower() for v in ("/video/", "/videos/", "/live-updates/", "/episode/", "/podcast/")):
                save_posted_url(link)
                continue
            if re.search(r"(^live[:\s]|recap|live blog|live-blog|liveblog|/live/)", (title + " " + link).lower()):
                save_posted_url(link)
                continue

            seen_links.add(link)
            pub_ts = now_ts
            if hasattr(entry, "published_parsed") and entry.published_parsed:
                try:
                    pub_ts = time.mktime(entry.published_parsed)
                except Exception:
                    pass
            age_hours = max(0.0, (now_ts - pub_ts) / 3600.0)
            candidates.append({
                "entry": entry,
                "link": link,
                "title": title,
                "tokens": _tokset(title),
                "age_hours": age_hours,
                "score": 0.0
            })
    print(f"صائد الترندات: تم جمع {len(candidates)} مقال مرشح من {len(category['feeds'])} مصدر.")
    if not candidates:
        return []

    # 0. قياس ديناميكي لتشبّع الكلمات والمواضيع في آخر 15 مقالاً منشوراً (يعمل مع أي حدث أو شخصية مستقبلاً)
    recent_pub = get_recent_titles(100)
    recent_token_freq = Counter()
    for rt in recent_pub[:15]:
        for tok in _tokset(rt):
            recent_token_freq[tok] += 1

    # 1. التقييم البرمجي المفتوح: إجماع المصادر + الحداثة - عقوبة تشبّع الموضوع في آخر 15 مقالاً
    for i, c in enumerate(candidates):
        overlap_sources = 0
        for j, other in enumerate(candidates):
            if i != j and len(c["tokens"] & other["tokens"]) >= 2:
                overlap_sources += 1
        freshness_bonus = max(0.0, 12.0 - c["age_hours"]) * 0.5
        has_num_or_quote = 2.5 if re.search(r'(\d+|"|\'|«|»|:)', c["title"]) else 0.0
        saturation_penalty = sum(max(0, recent_token_freq[t] - 1) * 4.5 for t in c["tokens"])
        c["score"] = (overlap_sources * 5.0) + freshness_bonus + has_num_or_quote - saturation_penalty

    candidates.sort(key=lambda x: -x["score"])

    # 2. سقف تنوّع ديناميكي: لا يُسمح لأي موضوع/فاعل مشترك باحتكار أكثر من مقعدين في القائمة المختصرة
    shortlist = []
    deferred = []
    for c in candidates:
        similar_in_shortlist = sum(1 for s in shortlist if len(c["tokens"] & s["tokens"]) >= 2)
        if similar_in_shortlist < 2:
            shortlist.append(c)
        else:
            deferred.append(c)
        if len(shortlist) >= top_n:
            break
    if len(shortlist) < top_n and deferred:
        shortlist.extend(deferred[:top_n - len(shortlist)])

    # 3. استشارة سريعة لـ Gemini لترتيب القائمة المختصرة مع أولوية التنوّع المفتوح
    if len(shortlist) > 1 and GEMINI_CLIENT:
        try:
            recent_block = ("\nآخر المقالات المنشورة في الموقع (احذف أرقام أي خبر مرشح يغطي نفس الحدث أو القصة ولو بصياغة مختلفة):\n" + "\n".join(f"- {rt}" for rt in recent_pub[:40])) if recent_pub else ""
            titles_block = "\n".join(f"{idx}. {item['title']}" for idx, item in enumerate(shortlist))
            pick_prompt = (
                f"أنت رئيس تحرير موقع إخباري عربي لقسم ({category['name']}). "
                "رتّب أرقام العناوين المرشحة التالية من الأقوى والأكثر إثارة لاهتمام القارئ العربي إلى الأقل. "
                "قاعدة التنوّع الإلزامية: قارن الفاعل والموضوع الرئيسي لكل مرشح بآخر المقالات المنشورة أعلاه، وأعطِ الأولوية القصوى لتنويع الشخصيات والدول والملفات وعدم تكرار نفس الشخصية أو الملف المتصدر مؤخراً، واستبعد تماماً أي خبر محلي ضيق أو مكرر.\n"
                "أرجع JSON فقط بهذا الشكل: {\"ranked_indices\": [2, 0, 1]}\n\n"
                + titles_block + recent_block
            )

            res_json = json.loads(generate_json_with_fallback(pick_prompt, temperature=0.2, top_p=0.9))
            ranked = res_json.get("ranked_indices", [])
            ordered = []
            used = set()
            for idx in ranked:
                if isinstance(idx, int) and 0 <= idx < len(shortlist) and idx not in used:
                    ordered.append(shortlist[idx])
                    used.add(idx)
            for idx, item in enumerate(shortlist):
                if idx not in used:
                    ordered.append(item)
            shortlist = ordered
            print(f"صائد الترندات: تم اختيار أقوى {len(shortlist)} أخبار متنوعة في قسم ({category['name']}).")
        except Exception as e:
            print(f"ملاحظة في ترتيب الترندات ({type(e).__name__})، سيتم الاعتماد على الترتيب البرمجي.")

    return [item["entry"] for item in shortlist]

def main():
    global CURRENT_ARTICLE_TOKENS, CURRENT_ARTICLE_REQUESTS
    if resume_pending_article():
        return

    posted_urls = {_hash_item(x) for x in load_lines(POSTED_FILE) if _hash_item(x)}
    target_cat = os.environ.get("TARGET_CAT", "").strip()

    if target_cat:
        matched = [
            (idx, c) for idx, c in enumerate(CATEGORIES_CONFIG)
            if str(c["id"]) == target_cat or target_cat in c["name"]
        ]
        if matched:
            categories_to_check = matched
            print(f"وضع الاستهداف اليدوي مفعّل للقسم: {matched[0][1]['name']} (ID: {matched[0][1]['id']})")
        else:
            print(f"لم يتم العثور على قسم مطابق لـ '{target_cat}'، سيتم استخدام الترتيب التلقائي.")
            cat_idx = get_next_category_index()
            categories_to_check = [
                ((cat_idx + i) % len(CATEGORIES_CONFIG), CATEGORIES_CONFIG[(cat_idx + i) % len(CATEGORIES_CONFIG)])
                for i in range(len(CATEGORIES_CONFIG))
            ]
    else:
        cat_idx = get_next_category_index()
        categories_to_check = [
            ((cat_idx + i) % len(CATEGORIES_CONFIG), CATEGORIES_CONFIG[(cat_idx + i) % len(CATEGORIES_CONFIG)])
            for i in range(len(CATEGORIES_CONFIG))
        ]

    if IS_MANUAL_RUN and not target_cat:
        categories_to_check = [(i, c) for i, c in categories_to_check if c["id"] not in MANUAL_SKIP_CATS]
        print("تشغيل يدوي: تم استثناء الأقسام الخاصة من هذه الدورة، ولن تتحرك الدورة التلقائية.")
    consecutive_errors = 0
    for current_idx, category in categories_to_check:
        print(f"جاري فحص قسم: {category['name']} (ID: {category['id']})")
        if category["id"] == 11:
            CURRENT_ARTICLE_TOKENS = 0
            CURRENT_ARTICLE_REQUESTS = 0
            try:
                update_pipeline_state("found", category_id=11, category=category["name"])
                print("جاري ابتكار لغز نصي منطقي أو رياضي جديد عبر الذكاء الاصطناعي...")
                recent_titles = []
                try:
                    r_posts = requests.get(
                        f"{WP_URL}/wp-json/wp/v2/posts?categories=11&per_page=8&_fields=title",
                        headers=WP_HEADERS,
                        timeout=8
                    )
                    if r_posts.status_code == 200:
                        recent_titles = [p.get("title", {}).get("rendered", "") for p in r_posts.json()]
                except Exception:
                    pass

                riddle_themes = [
                    "لغز استنتاجي حول جريمة غامضة أو سرقة في قصر مغلق",
                    "مسألة ذكاء وحساب زمني ومكاني تتطلب تفكيراً منطقياً",
                    "لغز المفارقات المنطقية والأبواب والحراس أو المفاتيح",
                    "تحدي تفكير جانبي وموقف يومي ذكي له تفسير غير متوقع",
                    "لغز ترتيب وربط أدلة بين 4 شخصيات وأماكن مختلفة"
                ]
                chosen_theme = random.choice(riddle_themes)
                avoid_txt = f" تجنب تكرار هذه المواضيع السابقة: {', '.join(recent_titles)}." if recent_titles else ""
                ai_data = rewrite_with_gemini(
                    f"ابتكر {chosen_theme} جديداً وممتعاً للقراء.{avoid_txt}",
                    "اكتب لغزاً نصياً خالصاً يعتمد على التفكير المنطقي والاستنتاج دون أي إشارة لصورة أو رسم بصري، مع إخفاء الحل في النهاية.",
                    category["style"],
                    category["name"],
                    category_id=11,
                    is_riddle=True
                )
                update_pipeline_state("rewritten", title=ai_data.get("new_title", ""))
                ai_data["html_content"] = ensure_riddle_reveal(ai_data.get("html_content", ""))
                ai_data = clean_article_language(ai_data)
                ai_data, _ = validate_and_fix_seo(ai_data)
                update_pipeline_state("validated", ai_data=ai_data, source_name="", use_stock_photo=True, reviewed=True)

                fallback_queries = [
                    "antique pocket watch", "chess board strategy", "vintage key lock",
                    "compass map adventure", "books library mystery", "hourglass sand time",
                    "detective magnifying glass", "brainstorming notebook pen", "wooden puzzle pieces"
                ]
                random.shuffle(fallback_queries)
                pixabay_url, pixabay_id = search_pixabay_image(ai_data.get("image_query_primary") or fallback_queries[0])
                if not pixabay_url:
                    pixabay_url, pixabay_id = search_pixabay_image(fallback_queries[0])
                wiki_url = None if pixabay_url else search_wikimedia_image(fallback_queries[0])
                img_alt = ai_data.get("image_alt") or ai_data["new_title"]
                media_id = prepare_and_upload_image(
                    orig_image_url=None,
                    alt_text=img_alt,
                    ai_data=ai_data,
                    use_stock_photo=True,
                    pixabay_url=pixabay_url,
                    wiki_url=wiki_url,
                    pixabay_id=pixabay_id
                )
                if media_id == "AUTH_ERROR":
                    return
                update_pipeline_state("image_ready", media_id=media_id)

                update_pipeline_state("publishing")
                tag_ids = get_or_create_tags(ai_data.get("tags", []))
                post_link = publish_to_wordpress(ai_data, category["id"], media_id, tag_ids, "", WP_URL)
                if not target_cat:
                    save_next_category_index((current_idx + 1) % len(CATEGORIES_CONFIG))
                clear_pipeline_state(completed_link=post_link)
                print("تم نشر اللغز/الاختبار بنجاح!")
                log_article_token_summary()
                return
            except Exception as e:
                print(f"تعذر توليد اللغز: {e}")
                continue

        top_entries = select_top_trending_entries(category, posted_urls, top_n=8)
        for entry in top_entries:
            link = entry.get("link", "").strip()
            entry_title = entry.get("title", "").strip()
            if not link or _hash_item(link) in posted_urls:
                continue
            if looks_like_deal(link, entry_title):
                save_posted_url(link)
                continue
            if any(v in link.lower() for v in ("/video/", "/videos/", "/live-updates/", "/episode/", "/podcast/")):
                save_posted_url(link)
                continue
            if re.search(r"(^live[:\s]|recap|live blog|live-blog|liveblog|/live/)", (entry_title + " " + link).lower()):
                save_posted_url(link)
                continue

            print(f"فحص مقال مرشح: {entry_title}")
            CURRENT_ARTICLE_TOKENS = 0
            CURRENT_ARTICLE_REQUESTS = 0
            try:
                clear_pipeline_state()
                update_pipeline_state("found", url=link, title=entry_title, category_id=category["id"], category=category["name"])
                recent_titles_cache = get_recent_titles()
                if looks_like_duplicate_event(entry_title, recent_titles_cache):
                    print("تم تخطي الخبر مسبقاً: يغطي حدثاً نُشر مؤخراً في الموقع.")
                    save_posted_url(link)
                    continue

                raw_text, final_url, orig_image_url = fetch_article_data(link, entry.get("summary", ""))
                if looks_like_deal(final_url, entry_title, raw_text):
                    print("تم تخطي المقال لأنه عرض تجاري أو تخفيضات.")
                    save_posted_url(link)
                    continue
                _why = looks_like_adult_or_shopping(entry_title, raw_text)
                if not _is_arabic_source(entry_title, raw_text) and (_why or looks_like_local_news(entry_title, raw_text)):
                    print(f"تم تخطي الخبر: {_why or 'خبر محلي أمريكي لا يهم القارئ العربي'}.")
                    save_posted_url(link)
                    continue
                print(f"عينة النص المستخرج ({len(raw_text.strip())} حرف): {raw_text.strip()[:200]}...")
                if len(raw_text.strip()) < 800:
                    print("تم تخطي الخبر لقِصر المادة المستخرجة.")
                    save_posted_url(link)
                    continue
                update_pipeline_state("extracted", final_url=final_url, orig_image_url=orig_image_url)

                relevant, reason = is_topic_relevant(category["id"], entry_title, raw_text)
                if not relevant:
                    print(f"تم تخطي المقال في مرحلة الفلترة المسبقة: {reason}")
                    save_posted_url(link)
                    continue
                update_pipeline_state("filtered")
                time.sleep(1)

                source_name = extract_source_name(entry, final_url)
                internal_links_text = ""

                vision_bytes, vision_mime = fetch_image_bytes_for_vision(orig_image_url)
                if vision_bytes:
                    print("تم إرفاق الصورة الأصلية لنموذج Gemini لتحليلها واستخراج كلمات بحث بصرية مطابقة...")

                ai_data = rewrite_with_gemini(
                    entry_title,
                    raw_text,
                    category["style"],
                    category["name"],
                    category_id=category["id"],
                    source_name=source_name,
                    internal_links=internal_links_text,
                    is_riddle=False,
                    image_bytes=vision_bytes,
                    image_mime=vision_mime,
                    recent_titles=recent_titles_cache
                )

                for _ in range(1):
                    if ai_data.get("skip") or not has_foreign_letters(ai_data):
                        break
                    print("ظهرت حروف غير عربية، إعادة الكتابة...")
                    ai_data = rewrite_with_gemini(
                        entry_title,
                        raw_text,
                        category["style"],
                        category["name"],
                        category_id=category["id"],
                        source_name=source_name,
                        internal_links=internal_links_text,
                        is_riddle=False,
                        image_bytes=vision_bytes,
                        image_mime=vision_mime,
                        recent_titles=recent_titles_cache
                    )

                if not ai_data.get("skip") and has_foreign_letters(ai_data):
                    print("بقيت حروف غير عربية، تم تخطي المقال وحفظه لمنع التكرار.")
                    save_posted_url(link)
                    continue

                if ai_data.get("skip"):
                    print("تم تخطي المقال لعدم ملاءمته للجمهور العربي.")
                    save_posted_url(link)
                    continue
                if looks_like_duplicate_event(ai_data.get("new_title", ""), recent_titles_cache):
                    print("تم تخطي الخبر: يغطي حدثاً نُشر مؤخراً في الموقع.")
                    save_posted_url(link)
                    continue
                update_pipeline_state("rewritten", title=ai_data.get("new_title", ""))

                print("جاري التدقيق اللغوي وتنوع البنية وضبط السيو...")
                if category["id"] in SEC1_CATEGORY_IDS:
                    ai_data = strip_source_from_lead(ai_data, source_name)
                ai_data = clean_article_language(ai_data)
                print(f"النموذج المستخدم في آخر طلب: {LAST_MODEL_USED}")
                if not verify_facts_against_source(raw_text, ai_data.get("html_content", "")):
                    print("تم تخطي المقال لوجود أرقام أو سنوات غير مطابقة للمصدر الأصلي.")
                    save_posted_url(link)
                    continue

                ai_data, seo_score = validate_and_fix_seo(ai_data, raw_text, recent_titles=recent_titles_cache, proofread=False)


                print("جاري تجهيز الصورة المبدئية في الذاكرة بمقاس 1200x675 WebP...")
                ai_data["_cat_id"] = category["id"]
                img_alt = ai_data.get("image_alt") or ai_data["new_title"]
                preview_webp = prepare_and_upload_image(
                    orig_image_url=orig_image_url,
                    alt_text=img_alt,
                    ai_data=ai_data,
                    use_stock_photo=category.get("use_stock_photo", True),
                    is_sports=(category["id"] == 130),
                    preloaded_bytes=vision_bytes,
                    return_bytes_only=True
                )
                if not isinstance(preview_webp, bytes):
                    print("تم تخطي المقال لعدم توفر صورة حقيقية مناسبة للقسم.")
                    continue

                # إضافة الروابط الداخلية في الذاكرة قبل عرض المقال على رئيس التحرير
                if ai_data.get("html_content") and category["id"] != PUZZLE_CATEGORY_ID:
                    soup_pre = BeautifulSoup(ai_data["html_content"], "html.parser")
                    for tag in soup_pre.find_all(["a", "strong", "b"]):
                        tag.unwrap()
                    forbidden_anchors = {str(item).lower().strip() for item in EXTERNAL_SOURCES.get("forbidden_anchors", []) if str(item).strip()}
                    if source_name:
                        forbidden_anchors.add(source_name.lower())
                    linked_pre = add_smart_internal_links(soup_pre, ai_data, forbidden_anchors)
                    for ph, t in linked_pre:
                        print(f"رابط داخلي مبدئي: [{ph}] -> {t}")
                    ai_data["html_content"] = str(soup_pre)

                is_cover = not ai_data.get("_img_source")
                swapped = is_cover or ai_data["_img_source"][0] != orig_image_url
                if swapped:
                    ai_data["image_alt"] = ai_data["new_title"]  # وصف المسودة يخص صورة المصدر
                ai_data, editorial_decision = editorial_chief_review(
                    ai_data,
                    source_text=raw_text,
                    image_webp_bytes=preview_webp if isinstance(preview_webp, bytes) and not is_cover else None
                )
                if editorial_decision.get("reject"):
                    print(f"قرار رئيس التحرير: رفض المقال وحفظه في السجل ({editorial_decision.get('reject_reason', 'غير مناسب')}).")
                    save_posted_url(link)
                    clear_pipeline_state()
                    continue

                if editorial_decision.get("failed"):
                    ai_data = proofread_with_gemini(ai_data, raw_text)
                    # بدون مفتاح OpenRouter يبقى النشر المباشر كما كان
                    ai_data["review_failed"] = not editorial_decision.get("no_key")

                ai_data = clean_article_language(ai_data)
                if category["id"] in SEC1_CATEGORY_IDS:
                    ai_data = strip_source_from_lead(ai_data, source_name)
                ai_data = refresh_seo(ai_data, recent_titles_cache, editorial_decision.get("meta_description", ""))
                if swapped and (is_cover or not editorial_decision.get("improved_image_alt")):
                    ai_data["image_alt"] = ai_data["new_title"]
                img_alt = ai_data.get("image_alt") or ai_data["new_title"]

                if editorial_decision.get("replace_image") and not is_cover:
                    rejected = ai_data.get("_img_source")
                    REJECTED_IMAGES.add(rejected[0].split("?")[0].strip())
                    new_q = str(editorial_decision.get("new_image_query") or "").strip()
                    preview_webp = None
                    replacement_info = {}
                    if new_q:
                        print(f"رئيس التحرير طلب استبدال الصورة، جاري البحث عن بديل لـ: ({new_q})...")
                        ai_data["image_query_primary"] = new_q
                        preview_webp = prepare_and_upload_image(
                            orig_image_url=None, alt_text=img_alt, ai_data=ai_data,
                            use_stock_photo=True, is_sports=(category["id"] == 130),
                            return_bytes_only=True)
                    if (preview_webp and ai_data.get("_img_source")
                            and not review_replacement_image(preview_webp, ai_data["new_title"], new_q, replacement_info)):
                        print("الصورة البديلة لم تجتز الفحص، سيُستخدم الغلاف الرسمي.")
                        preview_webp = None
                    if preview_webp and ai_data.get("_img_source"):
                        img_alt = replacement_info.get("alt") or ai_data["new_title"]
                        kw = (ai_data.get("focus_keyword") or "").strip()
                        if kw and kw not in img_alt:
                            img_alt = f"{img_alt} ضمن خبر عن {kw}"
                        ai_data["image_alt"] = img_alt
                    if not preview_webp or not ai_data.get("_img_source"):
                        if category["id"] in (985, 128, 129):
                            ai_data["_img_source"] = None
                            with open(generate_brand_cover(), "rb") as f:
                                preview_webp = f.read()
                            img_alt = ai_data["image_alt"] = ai_data["new_title"]
                        else:
                            print("تعذر العثور على صورة بديلة مناسبة للقسم، تم تخطي المقال.")
                            continue



                if not isinstance(preview_webp, bytes):
                    print("تعذر تجهيز الصورة، تم تخطي المقال.")
                    continue

                valid_cat_ids = {c["id"] for c in CATEGORIES_CONFIG if c["id"] != 11}
                raw_suggested = ai_data.get("suggested_category_id")
                ai_suggested_cat = int(raw_suggested) if str(raw_suggested).isdigit() else None
                if category["id"] == 985:
                    final_cat_id = 985
                elif ai_suggested_cat in valid_cat_ids and ai_suggested_cat != category["id"]:
                    if category["id"] == 128 and ai_suggested_cat == 129:
                        final_cat_id = resolve_final_category(128, ai_data["new_title"], ai_data["html_content"])
                    else:
                        new_cat_name = next((c["name"] for c in CATEGORIES_CONFIG if c["id"] == ai_suggested_cat), "")
                        print(f"تصنيف ذكي من Gemini: نقل المقال من ({category['name']}) إلى ({new_cat_name}) لتطابق الموضوع.")
                        final_cat_id = resolve_final_category(ai_suggested_cat, ai_data["new_title"], ai_data["html_content"])
                else:
                    final_cat_id = resolve_final_category(category["id"], ai_data["new_title"], ai_data["html_content"])



                # الحالة تُحفظ بعد المراجعة فقط، ومعها الصورة المعتمدة نفسها
                update_pipeline_state(
                    "validated", ai_data=ai_data, source_name=source_name, final_url=final_url,
                    use_stock_photo=category.get("use_stock_photo", True), reviewed=True,
                    final_cat_id=final_cat_id, image_b64=base64.b64encode(preview_webp).decode("ascii"))

                media_id = upload_webp_to_wp(preview_webp, img_alt, ai_data)
                src = ai_data.get("_img_source")
                if src and media_id and media_id != "AUTH_ERROR":
                    save_used_image(src[0], image_id=src[1])
                    if src[2]:
                        save_image_hash(src[2], src[0], image_id=src[1])

                if media_id == "AUTH_ERROR":
                    return
                update_pipeline_state("image_ready", media_id=media_id)

                update_pipeline_state("publishing")
                if not media_id:
                    print("تعذر رفع الصورة، تم تخطي نشر المقال لتجنب النشر بدون صورة بارزة.")
                    continue
                print("جاري إنشاء وربط الوسوم (Tags)...")
                tag_ids = get_or_create_tags(ai_data.get("tags", []))

                print("جاري نشر المقال مباشرة مع بيانات السيو والرابط الدائم...")
                cat_was_changed = (final_cat_id != category["id"])
                post_link = publish_to_wordpress(ai_data, final_cat_id, media_id, tag_ids, source_name, final_url, cat_changed=cat_was_changed)
                save_posted_url(link)
                if not target_cat:
                    save_next_category_index((current_idx + 1) % len(CATEGORIES_CONFIG))
                clear_pipeline_state(completed_link=post_link)
                print("حُفظ المقال كمسودة للمراجعة اليدوية." if ai_data.get("review_failed") else "تم النشر بنجاح!")
                log_article_token_summary()
                return

            except Exception as e:
                print(f"حدث خطأ أثناء معالجة المقال: {type(e).__name__}")
                if "401" in str(e):
                    return
                if "429" in str(e) or "RESOURCE_EXHAUSTED" in str(e):
                    print("حصة Gemini مستنفدة، يتوقف البوت وتُعاد المحاولة في الدورة القادمة.")
                    return
                consecutive_errors += 1
                if consecutive_errors >= 3:
                    print("تم إيقاف الدورة تلقائياً بعد 3 أخطاء متتالية لحماية حصة التوكن.")
                    return
                time.sleep(1)
                continue
    print("لم يتم العثور على مقالات مناسبة في هذه الدورة.")

if __name__ == "__main__":
    main()
