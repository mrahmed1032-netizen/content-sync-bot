import os
import sys
import json
import time
import random
import re
import unicodedata
import urllib.parse
from io import BytesIO
import feedparser
import requests
from bs4 import BeautifulSoup
from PIL import Image, ImageDraw, ImageFont, ImageEnhance, ImageOps
from google import genai
from google.genai import types

GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY", "").strip()
PIXABAY_API_KEY = os.environ.get("PIXABAY_API_KEY", "").strip()
WP_URL = os.environ.get("WP_URL", "").strip().rstrip("/")
WP_USER = os.environ.get("WP_USER", "").strip()
WP_APP_PASS = os.environ.get("WP_APP_PASS", "").replace(" ", "").strip()

POSTED_FILE = "posted.txt"
STATE_FILE = "state.txt"
LOGO_FILE = "watermark.png"
PIXABAY_CACHE_FILE = "pixabay_cache.json"
POLL_STATE_FILE = "poll_state.txt"
USED_IMAGES_FILE = "used_images.txt"
IMAGE_HASHES_FILE = "image_hashes.json"
PIPELINE_STATE_FILE = "pipeline_state.json"

WP_HEADERS = {
    "User-Agent": "TrendaBuzzAutoPublisher/2.0",
    "Accept": "application/json"
}

def make_url(domain, path):
    clean_domain = domain.replace("https://", "").replace("http://", "").strip("/")
    return f"https://{clean_domain}{path}"

CATEGORIES_CONFIG = [
    {
        "name": "أخبار عالمية",
        "id": 128,
        "use_stock_photo": True,
        "feeds": [
            make_url("feeds.bbci.co.uk", "/news/world/rss.xml"),
            make_url("aljazeera.com", "/xml/rss/all.xml"),
            make_url("france24.com", "/en/rss")
        ],
        "style": "أسلوب صحفي إخباري مباشر ورشيق يبدأ بأهم واقعة في الخبر دون مقدمات إنشائية."
    },
    {
        "name": "أخبار عربية",
        "id": 129,
        "use_stock_photo": True,
        "feeds": [
            make_url("aljazeera.com", "/xml/rss/middleeast.xml"),
            make_url("france24.com", "/en/middle-east/rss"),
            make_url("middleeasteye.net", "/rss")
        ],
        "style": "أسلوب صحفي عربي رفيع يغطي تطورات المنطقة بوضوح ومباشرة دون حشو."
    },
    {
        "name": "أخبار الرياضة",
        "id": 130,
        "use_stock_photo": True,
        "feeds": [
            make_url("feeds.bbci.co.uk", "/sport/football/rss.xml"),
            make_url("espn.com", "/espn/rss/soccer/news"),
            make_url("skysports.com", "/rss/12040")
        ],
        "style": "أسلوب رياضي حيوي وسريع يركز على الوقائع والأرقام وتصريحات اللاعبين والمدربين."
    },
    {
        "name": "أخبار المشاهير",
        "id": 5,
        "use_stock_photo": False,
        "feeds": [
            make_url("sayidaty.net", "/rss.xml"),
            make_url("people.com", "/feed/"),
            make_url("variety.com", "/feed/")
        ],
        "style": "أسلوب صحافة الفن والمنوعات الجذاب الذي يروي القصة والكواليس بسلاسة."
    },
    {
        "name": "ترند الآن",
        "id": 1,
        "use_stock_photo": True,
        "feeds": [
            make_url("google.com", "/trending/rss?geo=US"),
            make_url("buzzfeed.com", "/index.xml"),
            make_url("mashable.com", "/feeds/rss/all"),
            make_url("ladbible.com", "/rss")
        ],
        "style": "أسلوب قصصي سريع الإيقاع ينقل سبب انتشار القصة على المنصات وتفاعل الناس معها بواقعية."
    },
    {
        "name": "عجائب وغرائب",
        "id": 4,
        "use_stock_photo": True,
        "feeds": [
            make_url("odditycentral.com", "/feed"),
            make_url("livescience.com", "/feeds/all"),
            make_url("atlasobscura.com", "/feeds/latest"),
            make_url("mentalfloss.com", "/feed")
        ],
        "style": "أسلوب سردي مشوق يدخل في تفاصيل الظاهرة أو القصة الغريبة مباشرة بلغة حية."
    },
    {
        "name": "قصص وحكايات",
        "id": 6,
        "use_stock_photo": True,
        "feeds": [
            make_url("rd.com", "/feed/"),
            make_url("reddit.com", "/r/HumansBeingBros/top/.rss?t=day")
        ],
        "style": "أسلوب حكائي إنساني قريب من القارئ يروي التفاصيل والمشاعر بصدق وبساطة."
    },
    {
        "name": "حيل ذكية",
        "id": 2,
        "use_stock_photo": True,
        "feeds": [
            make_url("lifehacker.com", "/feed/rss"),
            make_url("makeuseof.com", "/feed/")
        ],
        "style": "أسلوب عملي مباشر يشرح المشكلة والحل بخطوات واضحة وتجربة واقعية."
    },
    {
        "name": "اختبارات وألغاز",
        "id": 11,
        "use_stock_photo": True,
        "feeds": [],
        "style": "أسلوب تفاعلي ذكي يطرح لغزاً منطقياً أو رياضياً أو استنتاجياً نصياً بالكامل دون أي إشارة لصور داخل النص."
    },
    {
        "name": "أزياء وموضة",
        "id": 9,
        "use_stock_photo": True,
        "feeds": [
            make_url("vogue.com", "/feed/rss"),
            make_url("elle.com", "/rss/all.xml/"),
            make_url("whowhatwear.com", "/rss")
        ],
        "style": "أسلوب مجلات الموضة العصري الذي يصف الصيحات وتنسيق الإطلالات بلغة طبيعية."
    },
    {
        "name": "منوعات",
        "id": 123,
        "use_stock_photo": True,
        "feeds": [
            make_url("goodhousekeeping.com", "/rss/all.xml/"),
            make_url("realsimple.com", "/feeds/all")
        ],
        "style": "أسلوب مجلات الأسرة والحياة اليومية بلغة دافئة وعملية ومباشرة."
    }
]

CATEGORY_KEYWORDS_FILTER = {
    130: {
        "include": ["football", "soccer", "goal", "match", "league", "champions", "player", "coach", "club", "cup", "fifa", "uefa", "premier", "madrid", "barcelona", "liverpool", "arsenal", "city", "messi", "ronaldo", "salah", "mbappe", "haaland", "transfer", "stadium", "tournament", "كرة", "مباراة", "دوري", "هدف", "نادي", "مدرب", "بطولة", "منتخب", "لاعب", "ملعب"],
        "exclude": ["recipe", "makeup", "horoscope", "skincare", "coupon", "promo code"]
    },
    5: {
        "include": ["celebrity", "actor", "actress", "singer", "star", "movie", "film", "series", "album", "concert", "festival", "red carpet", "hollywood", "oscar", "grammy", "فن", "فنان", "فنانة", "ممثل", "ممثلة", "مطرب", "مطربة", "فيلم", "مسلسل", "حفل", "مهرجان", "نجوم", "نجم", "سينما", "دراما", "عقد قران"],
        "exclude": ["recipe", "ingredients", "firmware", "router", "linux", "أمعاء", "مناعة", "ميكروبيوم", "علاج", "أعراض", "مرض", "رجيم", "تخسيس", "بشرة", "فيتامين"]
    },
    9: {
        "include": ["fashion", "style", "outfit", "dress", "trend", "wear", "designer", "runway", "beauty", "skincare", "makeup", "bag", "shoes", "collection", "vogue", "wardrobe", "aesthetic", "موضة", "أزياء", "إطلالة", "ملابس", "جمال", "بشرة", "مكياج", "حقيبة", "أحذية"],
        "exclude": ["war", "missile", "airstrike", "parliament", "election", "murder", "arrested"]
    },
    2: {
        "include": ["tip", "tips", "hack", "hacks", "how to", "guide", "trick", "app", "phone", "android", "iphone", "windows", "ai", "battery", "wifi", "browser", "productivity", "shortcut", "save", "clean", "fix", "حيلة", "حيل", "نصائح", "تطبيق", "هاتف", "طريقة", "خطوات", "توفير"],
        "exclude": ["obituary", "funeral", "airstrike", "war"]
    },
    1: {
        "include": [],
        "exclude": ["recipe", "ingredients", "tablespoon", "teaspoon", "bake", "preheat", "oven", "horoscope", "zodiac", "crossword"]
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

def save_posted_url(url):
    if url:
        with open(POSTED_FILE, "a", encoding="utf-8") as f:
            f.write(url + "\n")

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
        "stage": "completed",
        "last_published_link": completed_link
    }
    try:
        with open(PIPELINE_STATE_FILE, "w", encoding="utf-8") as f:
            json.dump(state, f, ensure_ascii=False, indent=2)
    except Exception:
        pass

def check_duplicate_post_in_wp(title):
    if not title or not WP_URL:
        return None
    try:
        search_q = urllib.parse.quote(title[:60])
        res = requests.get(
            f"{WP_URL}/wp-json/wp/v2/posts?search={search_q}&per_page=3&_fields=id,title,link",
            headers=WP_HEADERS,
            timeout=10
        )
        if res.status_code == 200:
            clean_target = re.sub(r"\W+", "", title).lower()
            for post in res.json():
                existing_title = BeautifulSoup(post.get("title", {}).get("rendered", ""), "html.parser").get_text()
                clean_existing = re.sub(r"\W+", "", existing_title).lower()
                if clean_target and clean_target == clean_existing:
                    return post.get("link") or "EXISTS"
    except Exception:
        pass
    return None
def parse_rss_safely(feed_url):
    headers = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"}
    try:
        res = requests.get(feed_url, headers=headers, timeout=10)
        return feedparser.parse(res.content)
    except Exception as e:
        print(f"تعذر قراءة الخلاصة ({feed_url}): {e}")
        return feedparser.parse(feed_url)

def extract_source_name(entry, final_url):
    if hasattr(entry, "source") and isinstance(entry.source, dict) and entry.source.get("title"):
        return entry.source["title"].strip()
    domain = urllib.parse.urlparse(final_url).netloc.replace("www.", "")
    if "youm7" in domain:
        return "اليوم السابع"
    return domain.split(".")[0].capitalize() if domain else "مصادر إعلامية"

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
    headers = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"}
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
        soup = BeautifulSoup(res.text, "html.parser")

        og_img = soup.find("meta", property="og:image")
        if og_img and og_img.get("content"):
            candidate = og_img["content"].strip()
            if candidate.startswith("http") and not any(x in candidate.lower() for x in ["googleusercontent.com", "gstatic.com", "google.com"]) and not is_bad_logo_url(candidate):
                orig_image_url = candidate

        for tag in soup(["script", "style", "nav", "footer", "header", "aside", "form", "iframe", "noscript", "button", "svg", "figcaption"]):
            tag.decompose()

        noise_selectors = re.compile(r"(ad-|ads|advert|promo|newsletter|subscribe|sidebar|related|comment|social|share|cookie|popup|modal|widget|author-bio|breadcrumb)", re.I)
        for bad_el in soup.find_all(attrs={"class": noise_selectors}):
            bad_el.decompose()
        for bad_el in soup.find_all(attrs={"id": noise_selectors}):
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
                src = (img_tag.get("src") or img_tag.get("data-src") or img_tag.get("data-lazy-src") or "").strip()
                if src.startswith("http") and not is_bad_logo_url(src):
                    if not any(ext in src.lower() for ext in [".svg", ".gif"]):
                        orig_image_url = src
                        break

        clean_blocks = []
        seen_txt = set()
        for el in content_root.find_all(["p", "h2", "h3", "li"]):
            txt = re.sub(r"\s+", " ", el.get_text()).strip()
            low_txt = txt.lower()
            min_len = 25 if el.name in ("h2", "h3") else 45
            if len(txt) < min_len:
                continue
            if any(np in low_txt for np in noise_phrases) and len(txt) < 160:
                continue
            if txt not in seen_txt:
                seen_txt.add(txt)
                clean_blocks.append(txt)

        full_text = "\n".join(clean_blocks[:35])
    except Exception as e:
        print(f"ملاحظة عند جلب الصفحة: {e}")

    if len(full_text) < 250:
        clean_summary = re.sub(r"\s+", " ", BeautifulSoup(summary, "html.parser").get_text()).strip()
        if len(clean_summary) > len(full_text):
            full_text = clean_summary
    return full_text, final_url, orig_image_url

def is_topic_relevant(category_id, title, text):
    rules = CATEGORY_KEYWORDS_FILTER.get(category_id)
    if not rules:
        return True, "لا توجد قيود مسبقة"
    combined = f"{title} {text[:1500]}".lower()
    for ex in rules.get("exclude", []):
        if ex in combined:
            return False, f"تطابق كلمة مستبعدة ({ex})"
    inc = rules.get("include", [])
    if inc and not any(k in combined for k in inc):
        return False, "لا يحتوي على كلمات مفتاحية مطابقة للقسم"
    return True, "متوافق"

def looks_like_deal(url, title):
    path = urllib.parse.urlparse(url).path.lower()
    t = (title or "").lower()
    url_hits = ("/ad/", "/deals", "/deal-", "/coupon", "/promo-code", "/promo-codes", "/gift-guide", "/black-friday", "/cyber-monday", "/sale", "/affiliate")
    title_hits = ("% off", "on sale", "sale:", "discount", "deal:", "deals:", "coupon", "promo code", "price drop", "black friday", "cyber monday", "best deals")
    return any(h in path for h in url_hits) or any(h in t for h in title_hits)

NARRATIVE_MODES = [
    "ابدأ فوراً بالحدث أو النتيجة الأهم في جملة خبرية قصيرة ومباشرة دون أي تمهيد عام، ثم انتقل إلى الخلفية والتفاصيل بأسلوب صحفي متدفق يمزج بين الجمل القصيرة المباشرة والجمل التفسيرية الغنية.",
    "ادخل إلى صلب الموضوع عبر تفصيل محدد أو رقم لافت من المصدر، ووزّع الأفكار تحت 3 عناوين فرعية طبيعية مع إدراج قائمة نقطية (<ul><li>...</li></ul>) عندما تخدم وضوح المعلومات.",
    "اروِ القصة بتسلسل زمني أو سببي طبيعي كما يكتب محرر صحفي محترف في غرفة أخبار، مع التنقل السلس بين الوقائع والتصريحات دون مقدمات تعريفية أو فقرة ختامية تلخيصية."
]

GEMINI_MODELS_CHAIN = [
    "gemini-3-flash-preview",
    "gemini-2.5-flash",
    "gemini-3.5-flash-lite"
]

def generate_json_with_fallback(prompt, temperature=0.85, top_p=0.95):
    client = genai.Client(api_key=GEMINI_API_KEY)
    last_err = None
    for model_name in GEMINI_MODELS_CHAIN:
        for attempt in range(2):
            try:
                cfg = types.GenerateContentConfig(
                    response_mime_type="application/json",
                    temperature=temperature,
                    top_p=top_p,
                    max_output_tokens=4096
                )
                response = client.models.generate_content(
                    model=model_name,
                    contents=prompt,
                    config=cfg
                )
                return response.text
            except Exception as e:
                last_err = e
                err_str = str(e)
                if "503" in err_str or "UNAVAILABLE" in err_str or "429" in err_str:
                    print(f"النموذج ({model_name}) مزدحم مؤقتاً (محاولة {attempt + 1})...")
                    time.sleep(3)
                    continue
                if "NOT_FOUND" in err_str:
                    break
                raise
    raise last_err
def rewrite_with_gemini(title, content, style, category_name, is_riddle=False):
    chosen_structure = random.choice(NARRATIVE_MODES)

    riddle_instructions = ""
    if is_riddle:
        riddle_instructions = (
            "تعليمات صارمة وحصرية لقسم (اختبارات وألغاز):\n"
            "- اكتب لغزاً نصياً خالصاً (لغز منطق، أو رياضيات، أو استنتاج، أو موقف غامض يُحل بالذكاء والتحليل النصي).\n"
            "- يُمنع منعاً باتاً الإشارة إلى أي صورة أو رسم أو عناصر مرئية أو مطالبة القارئ بالنظر إلى صورة أو مقارنة أشكال بصرية؛ كل معطيات اللغز يجب أن تكون مكتوبة بوضوح في النص.\n"
            "- قدّم اللغز وتحديه بأسلوب مشوق دون كشف الإجابة في الفقرات العادية.\n"
            "- في نهاية المقال تماماً، ضع الحل والتفسير المنطقي الكامل داخل هذا الوسم التفاعلي حصراً:\n"
            "<details class=\"tb-riddle-reveal\"><summary>اضغط هنا لكشف الحل والتفسير</summary><p>اشرح الحل المنطقي بالتفصيل هنا...</p></details>\n"
        )

    prompt = (
        f"أنت محرر صحفي عربي محترف تكتب لموقع (ترندا Buzz) بأسلوب بشري طبيعي، حيوي، ومباشر.\n"
        f"القسم الحالي: {category_name}\n"
        f"الأسلوب التحريري: {style}\n"
        f"بنية السرد المطلوبة: {chosen_structure}\n\n"
        "خطوة الفلترة الذكية قبل الكتابة:\n"
        "- إذا كان القسم الحالي هو (ترند الآن)، اقبل فقط الأخبار والترندات الرائجة على السوشيال ميديا والأحداث العامة؛ وتخطَّ فوراً أي وصفات طبخ أو نصائح أسرية بـ {\"skip\": true}.\n"
        "- إذا كان القسم الحالي هو (اختبارات وألغاز)، ابتكر لغزاً نصياً منطقياً أو رياضياً جديداً وممتعاً.\n"
        "- إذا كان الخبر يدور حول حياة شخصية أو أخبار فنية لفنان أجنبي ثانوي/مغمور لا يعرفه الجمهور العربي العادي، أرجع فوراً: {\"skip\": true} ولا تكتب المقال.\n"
        "- اقبل المقال فوراً إذا كان عن: مشاهير وفنانين عرب، ترندات عربية، مواقف إنسانية/غرائب/علوم/حيل/موضة/ألغاز نصية، رؤساء دول وقادة عالميين، نجوم كرة قدم عالميين، أو مشاهير هوليوود الصف الأول المعروفين عالمياً.\n"
        "- إذا كان النص عرضاً أو تخفيضاً أو إعلاناً أو مقالاً ترويجياً لمنتج، أرجع فوراً: {\"skip\": true}.\n\n"
        "قواعد الأسلوب البشري وكسر بصمة الذكاء الاصطناعي:\n"
        "- ادخل في صلب الحدث أو المعلومة من الجملة الأولى مباشرة؛ يُمنع البدء بمقدمات عامة أو فلسفية.\n"
        "- لا تكتب فقرة ختامية تلخص المقال؛ أنهِ المقال بآخر معلومة واقعية أو سؤال تفاعلي قصير للقارئ.\n"
        "- التزم بجميع الأسماء والأرقام والتواريخ والخطوات الواردة في النص الأصلي؛ وإذا احتوى النص على رموز تقنية مثل (# أو @ أو !) اذكرها أو صفها بوضوح (مثل علامة المربع #).\n"
        "- التفاوت الحاد في الإيقاع (Burstiness): امزج بين جمل خبرية قصيرة وحاسمة (3 إلى 5 كلمات) وجمل تفسيرية غنية بالتفاصيل تربط الأسباب بالنتائج بأسلوب طبيعي غير متكلف.\n"
        "- يُمنع منعاً باتاً استخدام القوالب المحفوظة مثل: (متكاملة، جبارة، في عالمنا المتسارع، في الختام، خلاصة القول، علاوة على ذلك، تجدر الإشارة إلى، يُعد بمثابة، في ظل التطور، في سياق متصل، مما لا شك فيه، محط أنظار).\n"
        "- يُمنع التهويل (صدمة، صادم، لن تصدق، حصري) وعلامات التعجب، وعرّب الأسماء الأجنبية بالحروف العربية.\n\n"
        "قواعد الطول والسيو لـ Rank Math:\n"
        + ("- اكتب اللغز والتحدي بأسلوب ممتع يتراوح بين 260 و 380 كلمة فقط مع وضع الحل في النهاية داخل وسم details.\n" if is_riddle else "- يجب ألا يقل طول المقال عن 620 كلمة أبداً (اكتب بين 650 و 880 كلمة تغطي جميع تفاصيل وأمثلة المصدر بعمق).\n") +
        f"{riddle_instructions}\n"
        "بيانات السيو والصور (JSON فقط):\n"
        "- focus_keyword: كلمة مفتاحية عربية دقيقة من كلمتين إلى 3 كلمات.\n"
        "- new_title: عنوان عربي جذاب يتضمن focus_keyword حرفياً وطوله بين 45 و 60 حرفاً.\n"
        "- html_content: محتوى المقال بوسوم <h2> و <p> (و <ul><li> أو <details><summary> عند الحاجة)، تُدمج فيه focus_keyword بسلاسة وطبيعية 3 إلى 4 مرات فقط (منها الفقرة الأولى وأحد العناوين الفرعية <h2>) دون تكرار آلي مفتعل.\n"
        "- meta_description: وصف ميتا عربي طبيعي يتضمن focus_keyword حرفياً ويتراوح طوله بدقة بين 135 و 155 حرفاً.\n"
        "- tags: قائمة من 4 وسوم عربية دقيقة.\n"
        "- poll_question: سؤال استطلاع رأي قصير ومثير للنقاش مرتبط بموضوع هذا المقال تحديداً (لا يتجاوز 12 كلمة).\n"
        "- poll_options: قائمة من 3 خيارات إجابة قصيرة ومختلفة للسؤال (لا يتجاوز كل خيار 4 كلمات).\n"
        "- image_alt: وصف عربي دقيق ومختصر للصورة (6 إلى 12 كلمة) يتضمن focus_keyword بشكل طبيعي.\n"
        "- image_query_primary: 2 إلى 4 كلمات بالإنجليزية تصف المشهد البصري العام للخبر للبحث في مكتبات الصور المجانية؛ وإذا كان الخبر عن كرة القدم استخدم كلمة (soccer) حصراً بدلاً من (football) لتجنب صور كرة القدم الأمريكية، وتجنب أسماء الأندية أو العلامات التجارية.\n"
        "- image_query_fallback: كلمتان أو 3 كلمات بالإنجليزية أوسع نطاقاً مرتبطة بفكرة المقال كخيار بديل.\n"
        "- about_person: true إذا كان المقال يتحدث عن شخص حقيقي محدد بالاسم، وإلا false.\n\n"
        "أرجع النتيجة بصيغة JSON فقط:\n"
        "{\n"
        "    \"skip\": false,\n"
        "    \"about_person\": false,\n"
        "    \"new_title\": \"العنوان العربي الجديد\",\n"
        "    \"html_content\": \"محتوى المقال المنسق بوسوم HTML\",\n"
        "    \"focus_keyword\": \"الكلمة المفتاحية الرئيسية\",\n"
        "    \"meta_description\": \"وصف الميتا\",\n"
        "    \"tags\": [\"وسم 1\", \"وسم 2\", \"وسم 3\", \"وسم 4\"],\n"
        "    \"poll_question\": \"سؤال استطلاع الرأي الخاص بالمقال؟\",\n"
        "    \"poll_options\": [\"الخيار الأول\", \"الخيار الثاني\", \"الخيار الثالث\"],\n"
        "    \"image_alt\": \"وصف بصري عربي للصورة متوافق مع السيو\",\n"
        "    \"image_query_primary\": \"detailed english search keywords\",\n"
        "    \"image_query_fallback\": \"broader english keywords\"\n"
        "}\n\n"
        f"الخبر الأصلي:\nالعنوان: {title}\nالنص: {content[:6000]}"
    )
    raw_json = generate_json_with_fallback(prompt, temperature=0.85, top_p=0.95)
    data = json.loads(raw_json)
    if not is_riddle and not data.get("skip"):
        word_cnt = len(re.sub(r"<[^>]+>", " ", data.get("html_content", "")).split())
        if word_cnt < 620:
            print(f"المقال قصير ({word_cnt} كلمة)، طلب توسيع التفاصيل لتجاوز 600 كلمة...")
            expand_prompt = prompt + "\n\nتنبيه هام: مسودتك السابقة كانت قصيرة. اكتب الآن مقالاً مفصلاً وغنياً لا يقل عن 650 كلمة مع التعمق في وقائع المصدر وأمثلة واقعية دون حشو أو مقدمات."
            data = json.loads(generate_json_with_fallback(expand_prompt, temperature=0.88, top_p=0.95))
    return data
def has_foreign_letters(ai_data):
    parts = [ai_data.get(k, "") for k in ("new_title", "html_content", "focus_keyword", "meta_description")]
    parts += ai_data.get("tags", [])
    text = re.sub(r"<[^>]+>|&\w+;", " ", " ".join(str(x) for x in parts))
    return any(c.isalpha() and "ARABIC" not in unicodedata.name(c, "") for c in text)

def proofread_with_gemini(ai_data):
    keys = ("new_title", "html_content", "meta_description", "poll_question")
    try:
        original = {k: ai_data.get(k, "") for k in keys}
        prompt = (
            "أنت مدقق لغوي عربي. صحّح فقط الأخطاء الإملائية والنحوية، وتذكير وتأنيث الضمائر، "
            "والكلمات المختلّة أو الدخيلة على السياق.\n"
            "لا تغيّر المعنى ولا الأسماء ولا الأرقام ولا وسوم HTML، ولا تضف أي معلومة.\n"
            "أرجع JSON بالمفاتيح نفسها: new_title و html_content و meta_description و poll_question.\n\n"
            + json.dumps(original, ensure_ascii=False)
        )
        raw_fixed = generate_json_with_fallback(prompt, temperature=0.1, top_p=0.95)
        fixed = json.loads(raw_fixed)

        for k in keys:
            old, new = original[k], fixed[k]
            if not isinstance(new, str) or not 0.85 * len(old) <= len(new) <= 1.15 * len(old):
                raise ValueError(k)
            if re.findall(r"\d+", old) != re.findall(r"\d+", new) or re.findall(r"<[^>]+>", old) != re.findall(r"<[^>]+>", new):
                raise ValueError(k)
        result = {**ai_data, **{k: fixed[k] for k in keys}}
        if has_foreign_letters(result):
            raise ValueError("foreign letters")
        return result
    except Exception as e:
        print(f"تعذر التدقيق اللغوي، سيُنشر النص الأصلي: {type(e).__name__}")
        return ai_data

def verify_facts_against_source(source_text, ai_html):
    src_nums = set(re.findall(r"\b\d{2,}\b", source_text or ""))
    gen_plain = re.sub(r"<[^>]+>", " ", ai_html or "")
    gen_nums = set(re.findall(r"\b\d{2,}\b", gen_plain))
    cur_y = int(time.strftime("%Y"))
    allowed_years = {str(cur_y - 1), str(cur_y), str(cur_y + 1)}
    hallucinated = [n for n in gen_nums if n not in src_nums and n not in allowed_years]
    if len(hallucinated) >= 3:
        print(f"تحذير تدقيق الحقائق: ظهور أرقام غير موجودة في المصدر ({', '.join(hallucinated[:5])})")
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

def validate_and_fix_seo(ai_data):
    kw = (ai_data.get("focus_keyword") or "").strip()
    title = (ai_data.get("new_title") or "").strip()
    meta = (ai_data.get("meta_description") or "").strip()
    html = (ai_data.get("html_content") or "").strip()
    alt = (ai_data.get("image_alt") or "").strip()

    if not kw and title:
        words = [w for w in title.split() if len(w) > 2]
        kw = " ".join(words[:3])
        ai_data["focus_keyword"] = kw

    if kw:
        if kw not in title:
            title = f"{kw}: {title}"
        if len(title) > 62:
            title = title[:60].rsplit(" ", 1)[0]
        ai_data["new_title"] = title.strip()

        if kw not in meta:
            meta = f"{kw} - {meta}"
        if len(meta) > 156:
            meta = meta[:154].rsplit(" ", 1)[0] + "."
        ai_data["meta_description"] = meta.strip()

        soup = BeautifulSoup(html, "html.parser")
        p_tags = [p for p in soup.find_all("p") if not p.find_parent("details")]
        if p_tags and kw not in p_tags[0].get_text():
            first_txt = p_tags[0].get_text().strip()
            p_tags[0].string = f"{first_txt} ({kw})."

        h2_tags = soup.find_all("h2")
        if h2_tags and not any(kw in h.get_text() for h in h2_tags):
            h2_tags[0].string = f"{h2_tags[0].get_text().strip()} - {kw}"

        ai_data["html_content"] = str(soup)

        if kw not in alt:
            ai_data["image_alt"] = f"{alt} - {kw}".strip(" -")

    plain_text = re.sub(r"<[^>]+>", " ", ai_data["html_content"])
    plain_words = plain_text.split()
    word_count = len(plain_words)
    kw_count = plain_text.count(kw) if kw else 0

    score = 0
    if kw and kw in ai_data["new_title"]:
        score += 20
    if len(ai_data["new_title"]) <= 62:
        score += 10
    if kw and kw in ai_data["meta_description"] and 120 <= len(ai_data["meta_description"]) <= 160:
        score += 15
    if word_count >= 600:
        score += 25
    elif word_count >= 420:
        score += 15
    if kw and kw in ai_data["image_alt"]:
        score += 10
    if "<h2" in ai_data["html_content"]:
        score += 10
    if kw_count >= 3:
        score += 10

    print(f"بوابة Rank Math SEO: التقييم المتوقع {score}/100 | الكلمات: {word_count} | تكرار الكلمة المفتاحية: {kw_count}")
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
    records.append({
        "hash": dhash_str,
        "id": str(image_id).strip(),
        "url": source_url.split("?")[0].strip(),
        "ts": now_ts
    })
    records = records[-800:]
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

def is_visual_duplicate(dhash_str, threshold=12, min_days=30):
    records = load_image_hashes()
    now_ts = int(time.time())
    min_seconds = min_days * 86400
    for rec in records:
        h = rec.get("hash", "") if isinstance(rec, dict) else str(rec)
        ts = rec.get("ts", now_ts) if isinstance(rec, dict) else now_ts
        if h and (now_ts - ts) <= min_seconds and hamming_distance(dhash_str, h) <= threshold:
            return True
    return False

def is_image_used(url, image_id=""):
    records = load_image_hashes()
    clean_id = str(image_id).strip()
    if clean_id:
        if any(isinstance(r, dict) and clean_id == str(r.get("id", "")).strip() for r in records):
            return True
    if not url:
        return False
    used = set(load_lines(USED_IMAGES_FILE))
    base_url = url.split("?")[0].strip()
    if any(base_url == u.split("?")[0].strip() for u in used):
        return True
    return any(isinstance(r, dict) and base_url == r.get("url", "") for r in records)

def save_used_image(url, image_id=""):
    clean_id = str(image_id).strip()
    if clean_id:
        with open(USED_IMAGES_FILE, "a", encoding="utf-8") as f:
            f.write(f"id:{clean_id}\n")
    if url:
        with open(USED_IMAGES_FILE, "a", encoding="utf-8") as f:
            f.write(url.split("?")[0].strip() + "\n")

def search_pixabay_image(query, is_sports=False):
    if not PIXABAY_API_KEY or not query:
        return None, ""
    clean_query = query.strip().lower()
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
                pix_id = str(hit.get("id", "")).strip()
                img_url = hit.get("largeImageURL") or hit.get("webformatURL")
                if img_url and not is_image_used(img_url, image_id=pix_id):
                    return img_url, pix_id
        except Exception as e:
            print(f"ملاحظة في Pixabay API: {type(e).__name__}")
    return None, ""

def search_wikimedia_image(query):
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
            "iiprop": "url|size",
            "iiurlwidth": 1200,
            "format": "json"
        }
        headers = {"User-Agent": "TrendaBuzzBot/1.0 (https://trendabuzz.com)"}
        res = requests.get(api_url, params=params, headers=headers, timeout=10)
        res.raise_for_status()
        pages = list(res.json().get("query", {}).get("pages", {}).values())
        random.shuffle(pages)
        for page in pages:
            info = page.get("imageinfo", [{}])[0]
            width = info.get("width", 0)
            height = info.get("height", 1)
            thumb_url = info.get("thumburl") or info.get("url")
            if thumb_url and width >= 700 and (width / max(height, 1)) >= 1.2 and not is_bad_logo_url(thumb_url) and not is_image_used(thumb_url):
                return thumb_url
    except Exception as e:
        print(f"ملاحظة في Wikimedia API: {type(e).__name__}")
    return None

def find_candidate_images(ai_data, use_stock_photo, is_sports=False):
    q_primary = (ai_data.get("image_query_primary") or ai_data.get("image_query") or "").strip()
    q_fallback = (ai_data.get("image_query_fallback") or "").strip()
    queries = [q for q in (q_primary, q_fallback) if q]
    about_person = ai_data.get("about_person", False) is True

    wiki_url = None
    pixabay_url = None
    pixabay_id = ""

    for q in queries:
        if about_person:
            if not wiki_url:
                wiki_url = search_wikimedia_image(q)
            if not wiki_url and use_stock_photo and not pixabay_url:
                pixabay_url, pixabay_id = search_pixabay_image(q, is_sports=is_sports)
        else:
            if use_stock_photo and not pixabay_url:
                pixabay_url, pixabay_id = search_pixabay_image(q, is_sports=is_sports)
            if not pixabay_url and not wiki_url:
                wiki_url = search_wikimedia_image(q)
        if wiki_url or pixabay_url:
            break

    return pixabay_url, pixabay_id, wiki_url

def generate_brand_cover():
    width, height = 1200, 675
    img = Image.new("RGB", (width, height), "#1E293B")
    draw = ImageDraw.Draw(img)
    for y in range(height):
        r = int(30 + (y / height) * 45)
        g = int(41 + (y / height) * 25)
        b = int(59 + (y / height) * 85)
        draw.line([(0, y), (width, y)], fill=(r, g, b))

    draw.rectangle([0, height - 18, width, height], fill="#e62e2d")
    draw.rectangle([60, 60, width - 60, height - 60], outline="#e62e2d", width=4)

    if os.path.exists(LOGO_FILE):
        logo = Image.open(LOGO_FILE).convert("RGBA")
        logo.thumbnail((640, 640), Image.Resampling.LANCZOS)
        lx = (width - logo.width) // 2
        ly = (height - logo.height) // 2
        img.paste(logo, (lx, ly), logo)
        return img

    try:
        font = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 72)
    except Exception:
        font = ImageFont.load_default()

    brand_text = "TRENDA BUZZ"
    bbox = draw.textbbox((0, 0), brand_text, font=font)
    tw = bbox[2] - bbox[0]
    th = bbox[3] - bbox[1]
    draw.text(((width - tw) // 2, (height - th) // 2), brand_text, fill="#FFFFFF", font=font)
    return img

def download_and_process_image(url, crop_edges=False, image_id=""):
    headers_dl = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"}
    res = requests.get(url, headers=headers_dl, timeout=15)
    res.raise_for_status()
    raw_img = Image.open(BytesIO(res.content)).convert("RGB")

    if raw_img.width < 650 or raw_img.height < 340:
        raise ValueError(f"دقة الصورة منخفضة ({raw_img.width}x{raw_img.height})")

    dhash_val = compute_dhash(raw_img)
    if is_visual_duplicate(dhash_val):
        raise ValueError("صورة متشابهة بصرياً مع صورة منشورة مسبقاً")

    if crop_edges:
        w, h = raw_img.size
        cx = int(w * 0.05)
        cy = int(h * 0.05)
        raw_img = raw_img.crop((cx, cy, w - cx, h - cy))

    img = ImageOps.fit(raw_img, (1200, 675), method=Image.Resampling.LANCZOS, centering=(0.5, 0.4))
    img = ImageEnhance.Contrast(img).enhance(1.03)
    save_image_hash(dhash_val, url, image_id=image_id)
    return img

def prepare_and_upload_image(pixabay_url, orig_image_url, alt_text, wiki_url=None, pixabay_id=""):
    try:
        img = None

        if wiki_url:
            try:
                print("جاري معالجة صورة نظيفة من Wikimedia Commons...")
                img = download_and_process_image(wiki_url, crop_edges=False)
                save_used_image(wiki_url)
            except Exception as e:
                print(f"تخطي صورة Wikimedia: {e}")

        if img is None and pixabay_url:
            try:
                print("جاري معالجة صورة نظيفة من Pixabay...")
                img = download_and_process_image(pixabay_url, crop_edges=False, image_id=pixabay_id)
                save_used_image(pixabay_url, image_id=pixabay_id)
            except Exception as e:
                print(f"تخطي صورة Pixabay: {e}")

        if img is None and orig_image_url and not is_bad_logo_url(orig_image_url) and not is_image_used(orig_image_url):
            try:
                print("استخدام الصورة الاحتياطية من المصدر بعد التحقق من جودتها...")
                img = download_and_process_image(orig_image_url, crop_edges=True)
                save_used_image(orig_image_url)
            except Exception as e:
                print(f"تخطي الصورة الاحتياطية: {e}")

        if img is None:
            print("توليد الغلاف الرسمي كخيار أخير...")
            img = generate_brand_cover()

        webp_io = BytesIO()
        img.save(webp_io, format="WEBP", quality=80)
        webp_data = webp_io.getvalue()

        media_endpoint = f"{WP_URL}/wp-json/wp/v2/media"
        headers_wp = {
            **WP_HEADERS,
            "Content-Disposition": f'attachment; filename="trendabuzz-{int(time.time())}.webp"',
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

def publish_to_wordpress(ai_data, category_id, media_id, tag_ids, source_name, final_url=""):
    existing_link = check_duplicate_post_in_wp(ai_data["new_title"])
    if existing_link:
        print(f"تم اكتشاف المقال منشوراً مسبقاً في ووردبريس، تخطي النشر المكرر: {existing_link}")
        return existing_link

    post_endpoint = f"{WP_URL}/wp-json/wp/v2/posts"
    content_html = ai_data["html_content"]

    cat_obj = next((c for c in CATEGORIES_CONFIG if c["id"] == category_id), None)
    cat_link_html = ""
    if cat_obj and WP_URL:
        cat_slug_url = f"{WP_URL}/?cat={category_id}"
        cat_link_html = f' | قسم: <a href="{cat_slug_url}">{cat_obj["name"]}</a>'

    if source_name:
        content_html += f'\n<p class="article-source"><small>المصدر: {source_name}{cat_link_html}</small></p>'

    poll_payload = ""
    if ai_data.get("poll_question") and isinstance(ai_data.get("poll_options"), list) and len(ai_data["poll_options"]) >= 2:
        opts = [str(o).strip() for o in ai_data["poll_options"][:3] if str(o).strip()]
        if len(opts) >= 2:
            poll_payload = json.dumps({
                "question": str(ai_data["poll_question"]).strip(),
                "options": opts
            }, ensure_ascii=False)

    payload = {
        "title": ai_data["new_title"],
        "slug": ai_data.get("focus_keyword", "") or ai_data["new_title"],
        "content": content_html,
        "excerpt": ai_data.get("meta_description", ""),
        "status": "publish",
        "categories": [category_id],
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
        res = requests.post(
            post_endpoint,
            headers=WP_HEADERS,
            json=payload,
            auth=(WP_USER, WP_APP_PASS),
            timeout=25
        )
        res.raise_for_status()
        return res.json().get("link")
    except requests.exceptions.Timeout:
        print("حدث Timeout أثناء النشر، جاري التحقق مما إذا كان المقال قد وصل بالفعل إلى ووردبريس...")
        time.sleep(4)
        confirmed_link = check_duplicate_post_in_wp(ai_data["new_title"])
        if confirmed_link:
            print(f"تم التأكد من وصول المقال ونشره بنجاح: {confirmed_link}")
            return confirmed_link
        raise

def resume_pending_article():
    state = load_pipeline_state()
    stage = state.get("stage", "")
    ai_data = state.get("ai_data")
    updated_ts = state.get("updated_at_ts", 0)
    if stage not in ("validated", "image_ready", "publishing") or not isinstance(ai_data, dict):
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

        if not media_id:
            pixabay_url, pixabay_id, wiki_url = find_candidate_images(ai_data, use_stock)
            img_alt = ai_data.get("image_alt") or ai_data["new_title"]
            media_id = prepare_and_upload_image(pixabay_url, orig_image_url, img_alt, wiki_url=wiki_url, pixabay_id=pixabay_id)
            if media_id == "AUTH_ERROR":
                return True
            update_pipeline_state("image_ready", media_id=media_id)

        update_pipeline_state("publishing")
        tag_ids = get_or_create_tags(ai_data.get("tags", []))
        final_cat_id = resolve_final_category(cat_id, ai_data["new_title"], ai_data["html_content"])
        post_link = publish_to_wordpress(ai_data, final_cat_id, media_id, tag_ids, source_name, final_url)
        if source_url:
            save_posted_url(source_url)
        clear_pipeline_state(completed_link=post_link)
        print(f"تم استكمال ونشر المقال المعلّق بنجاح! الرابط: {post_link}")
        return True
    except Exception as e:
        print(f"تعذر استكمال المقال المعلّق: {e}")
        return False

def resolve_final_category(category_id, title, text):
    if category_id != 129:
        return category_id
    combined = f"{title} {text[:1200]}".lower()
    arab_countries = [
        "egypt", "saudi", "uae", "emirates", "qatar", "kuwait", "bahrain", "oman",
        "jordan", "lebanon", "syria", "iraq", "palestine", "gaza", "yemen",
        "morocco", "algeria", "tunisia", "libya", "sudan", "arab",
        "مصر", "السعودية", "الإمارات", "قطر", "الكويت", "البحرين", "عمان",
        "الأردن", "لبنان", "سوريا", "العراق", "فلسطين", "غزة", "اليمن",
        "المغرب", "الجزائر", "تونس", "ليبيا", "السودان", "عربي", "العرب"
    ]
    if not any(c in combined for c in arab_countries):
        print("توجيه ذكي: الخبر دولي عام، سيتم نشره في قسم (أخبار عالمية) بدلاً من (أخبار عربية).")
        return 128
    return category_id

def main():
    if resume_pending_article():
        return

    posted_urls = set(load_lines(POSTED_FILE))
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

    for current_idx, category in categories_to_check:
        print(f"جاري فحص قسم: {category['name']} (ID: {category['id']})")
        if category["id"] == 11:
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
                    is_riddle=True
                )
                update_pipeline_state("rewritten", title=ai_data.get("new_title", ""))
                ai_data = proofread_with_gemini(ai_data)
                ai_data, _ = validate_and_fix_seo(ai_data)
                update_pipeline_state("validated", ai_data=ai_data, source_name="فريق تحرير ترندا Buzz", use_stock_photo=True)

                fallback_queries = [
                    "antique pocket watch", "chess board strategy", "vintage key lock",
                    "compass map adventure", "books library mystery", "hourglass sand time",
                    "detective magnifying glass", "brainstorming notebook pen", "wooden puzzle pieces"
                ]
                random.shuffle(fallback_queries)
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

def publish_to_wordpress(ai_data, category_id, media_id, tag_ids, source_name, final_url=""):
    existing_link = check_duplicate_post_in_wp(ai_data["new_title"])
    if existing_link:
        print(f"تم اكتشاف المقال منشوراً مسبقاً في ووردبريس، تخطي النشر المكرر: {existing_link}")
        return existing_link

    post_endpoint = f"{WP_URL}/wp-json/wp/v2/posts"
    content_html = ai_data["html_content"]

    cat_obj = next((c for c in CATEGORIES_CONFIG if c["id"] == category_id), None)
    cat_link_html = ""
    if cat_obj and WP_URL:
        cat_slug_url = f"{WP_URL}/?cat={category_id}"
        cat_link_html = f' | قسم: <a href="{cat_slug_url}">{cat_obj["name"]}</a>'

    if source_name:
        content_html += f'\n<p class="article-source"><small>المصدر: {source_name}{cat_link_html}</small></p>'

    poll_payload = ""
    if ai_data.get("poll_question") and isinstance(ai_data.get("poll_options"), list) and len(ai_data["poll_options"]) >= 2:
        opts = [str(o).strip() for o in ai_data["poll_options"][:3] if str(o).strip()]
        if len(opts) >= 2:
            poll_payload = json.dumps({
                "question": str(ai_data["poll_question"]).strip(),
                "options": opts
            }, ensure_ascii=False)

    payload = {
        "title": ai_data["new_title"],
        "slug": ai_data.get("focus_keyword", "") or ai_data["new_title"],
        "content": content_html,
        "excerpt": ai_data.get("meta_description", ""),
        "status": "publish",
        "categories": [category_id],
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
        res = requests.post(
            post_endpoint,
            headers=WP_HEADERS,
            json=payload,
            auth=(WP_USER, WP_APP_PASS),
            timeout=25
        )
        res.raise_for_status()
        return res.json().get("link")
    except requests.exceptions.Timeout:
        print("حدث Timeout أثناء النشر، جاري التحقق مما إذا كان المقال قد وصل بالفعل إلى ووردبريس...")
        time.sleep(4)
        confirmed_link = check_duplicate_post_in_wp(ai_data["new_title"])
        if confirmed_link:
            print(f"تم التأكد من وصول المقال ونشره بنجاح: {confirmed_link}")
            return confirmed_link
        raise

def resume_pending_article():
    state = load_pipeline_state()
    stage = state.get("stage", "")
    ai_data = state.get("ai_data")
    updated_ts = state.get("updated_at_ts", 0)
    if stage not in ("validated", "image_ready", "publishing") or not isinstance(ai_data, dict):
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

        if not media_id:
            pixabay_url, pixabay_id, wiki_url = find_candidate_images(ai_data, use_stock)
            img_alt = ai_data.get("image_alt") or ai_data["new_title"]
            media_id = prepare_and_upload_image(pixabay_url, orig_image_url, img_alt, wiki_url=wiki_url, pixabay_id=pixabay_id)
            if media_id == "AUTH_ERROR":
                return True
            update_pipeline_state("image_ready", media_id=media_id)

        update_pipeline_state("publishing")
        tag_ids = get_or_create_tags(ai_data.get("tags", []))
        final_cat_id = resolve_final_category(cat_id, ai_data["new_title"], ai_data["html_content"])
        post_link = publish_to_wordpress(ai_data, final_cat_id, media_id, tag_ids, source_name, final_url)
        if source_url:
            save_posted_url(source_url)
        clear_pipeline_state(completed_link=post_link)
        print(f"تم استكمال ونشر المقال المعلّق بنجاح! الرابط: {post_link}")
        return True
    except Exception as e:
        print(f"تعذر استكمال المقال المعلّق: {e}")
        return False

def resolve_final_category(category_id, title, text):
    if category_id != 129:
        return category_id
    combined = f"{title} {text[:1200]}".lower()
    arab_countries = [
        "egypt", "saudi", "uae", "emirates", "qatar", "kuwait", "bahrain", "oman",
        "jordan", "lebanon", "syria", "iraq", "palestine", "gaza", "yemen",
        "morocco", "algeria", "tunisia", "libya", "sudan", "arab",
        "مصر", "السعودية", "الإمارات", "قطر", "الكويت", "البحرين", "عمان",
        "الأردن", "لبنان", "سوريا", "العراق", "فلسطين", "غزة", "اليمن",
        "المغرب", "الجزائر", "تونس", "ليبيا", "السودان", "عربي", "العرب"
    ]
    if not any(c in combined for c in arab_countries):
        print("توجيه ذكي: الخبر دولي عام، سيتم نشره في قسم (أخبار عالمية) بدلاً من (أخبار عربية).")
        return 128
    return category_id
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

def publish_to_wordpress(ai_data, category_id, media_id, tag_ids, source_name, final_url=""):
    existing_link = check_duplicate_post_in_wp(ai_data["new_title"])
    if existing_link:
        print(f"تم اكتشاف المقال منشوراً مسبقاً في ووردبريس، تخطي النشر المكرر: {existing_link}")
        return existing_link

    post_endpoint = f"{WP_URL}/wp-json/wp/v2/posts"
    content_html = ai_data["html_content"]

    cat_obj = next((c for c in CATEGORIES_CONFIG if c["id"] == category_id), None)
    cat_link_html = ""
    if cat_obj and WP_URL:
        cat_slug_url = f"{WP_URL}/?cat={category_id}"
        cat_link_html = f' | قسم: <a href="{cat_slug_url}">{cat_obj["name"]}</a>'

    if source_name:
        content_html += f'\n<p class="article-source"><small>المصدر: {source_name}{cat_link_html}</small></p>'

    poll_payload = ""
    if ai_data.get("poll_question") and isinstance(ai_data.get("poll_options"), list) and len(ai_data["poll_options"]) >= 2:
        opts = [str(o).strip() for o in ai_data["poll_options"][:3] if str(o).strip()]
        if len(opts) >= 2:
            poll_payload = json.dumps({
                "question": str(ai_data["poll_question"]).strip(),
                "options": opts
            }, ensure_ascii=False)

    payload = {
        "title": ai_data["new_title"],
        "slug": ai_data.get("focus_keyword", "") or ai_data["new_title"],
        "content": content_html,
        "excerpt": ai_data.get("meta_description", ""),
        "status": "publish",
        "categories": [category_id],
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
        res = requests.post(
            post_endpoint,
            headers=WP_HEADERS,
            json=payload,
            auth=(WP_USER, WP_APP_PASS),
            timeout=25
        )
        res.raise_for_status()
        return res.json().get("link")
    except requests.exceptions.Timeout:
        print("حدث Timeout أثناء النشر، جاري التحقق مما إذا كان المقال قد وصل بالفعل إلى ووردبريس...")
        time.sleep(4)
        confirmed_link = check_duplicate_post_in_wp(ai_data["new_title"])
        if confirmed_link:
            print(f"تم التأكد من وصول المقال ونشره بنجاح: {confirmed_link}")
            return confirmed_link
        raise

def resume_pending_article():
    state = load_pipeline_state()
    stage = state.get("stage", "")
    ai_data = state.get("ai_data")
    updated_ts = state.get("updated_at_ts", 0)
    if stage not in ("validated", "image_ready", "publishing") or not isinstance(ai_data, dict):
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

        if not media_id:
            pixabay_url, pixabay_id, wiki_url = find_candidate_images(ai_data, use_stock)
            img_alt = ai_data.get("image_alt") or ai_data["new_title"]
            media_id = prepare_and_upload_image(pixabay_url, orig_image_url, img_alt, wiki_url=wiki_url, pixabay_id=pixabay_id)
            if media_id == "AUTH_ERROR":
                return True
            update_pipeline_state("image_ready", media_id=media_id)

        update_pipeline_state("publishing")
        tag_ids = get_or_create_tags(ai_data.get("tags", []))
        final_cat_id = resolve_final_category(cat_id, ai_data["new_title"], ai_data["html_content"])
        post_link = publish_to_wordpress(ai_data, final_cat_id, media_id, tag_ids, source_name, final_url)
        if source_url:
            save_posted_url(source_url)
        clear_pipeline_state(completed_link=post_link)
        print(f"تم استكمال ونشر المقال المعلّق بنجاح! الرابط: {post_link}")
        return True
    except Exception as e:
        print(f"تعذر استكمال المقال المعلّق: {e}")
        return False

def resolve_final_category(category_id, title, text):
    if category_id != 129:
        return category_id
    combined = f"{title} {text[:1200]}".lower()
    arab_countries = [
        "egypt", "saudi", "uae", "emirates", "qatar", "kuwait", "bahrain", "oman",
        "jordan", "lebanon", "syria", "iraq", "palestine", "gaza", "yemen",
        "morocco", "algeria", "tunisia", "libya", "sudan", "arab",
        "مصر", "السعودية", "الإمارات", "قطر", "الكويت", "البحرين", "عمان",
        "الأردن", "لبنان", "سوريا", "العراق", "فلسطين", "غزة", "اليمن",
        "المغرب", "الجزائر", "تونس", "ليبيا", "السودان", "عربي", "العرب"
    ]
    if not any(c in combined for c in arab_countries):
        print("توجيه ذكي: الخبر دولي عام، سيتم نشره في قسم (أخبار عالمية) بدلاً من (أخبار عربية).")
        return 128
    return category_id
def main():
    if resume_pending_article():
        return

    posted_urls = set(load_lines(POSTED_FILE))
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

    for current_idx, category in categories_to_check:
        print(f"جاري فحص قسم: {category['name']} (ID: {category['id']})")
        if category["id"] == 11:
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
                    is_riddle=True
                )
                update_pipeline_state("rewritten", title=ai_data.get("new_title", ""))
                ai_data = proofread_with_gemini(ai_data)
                ai_data, _ = validate_and_fix_seo(ai_data)
                update_pipeline_state("validated", ai_data=ai_data, source_name="فريق تحرير ترندا Buzz", use_stock_photo=True)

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
                media_id = prepare_and_upload_image(pixabay_url, None, img_alt, wiki_url=wiki_url, pixabay_id=pixabay_id)
                if media_id == "AUTH_ERROR":
                    return
                update_pipeline_state("image_ready", media_id=media_id)

                update_pipeline_state("publishing")
                tag_ids = get_or_create_tags(ai_data.get("tags", []))
                post_link = publish_to_wordpress(ai_data, category["id"], media_id, tag_ids, "فريق تحرير ترندا Buzz", WP_URL)
                if not target_cat:
                    save_next_category_index((current_idx + 1) % len(CATEGORIES_CONFIG))
                clear_pipeline_state(completed_link=post_link)
                print(f"تم نشر اللغز/الاختبار بنجاح! الرابط: {post_link}")
                return
            except Exception as e:
                print(f"تعذر توليد اللغز: {e}")
                continue

        for feed_url in category["feeds"]:
            feed = parse_rss_safely(feed_url)
            for entry in feed.entries[:6]:
                link = entry.get("link", "").strip()
                entry_title = entry.get("title", "").strip()
                if not link or link in posted_urls:
                    continue
                if looks_like_deal(link, entry_title):
                    save_posted_url(link)
                    continue

                print(f"فحص مقال مرشح: {entry_title}")
                try:
                    update_pipeline_state("found", url=link, title=entry_title, category_id=category["id"], category=category["name"])
                    raw_text, final_url, orig_image_url = fetch_article_data(link, entry.get("summary", ""))
                    print(f"عينة النص المستخرج ({len(raw_text.strip())} حرف): {raw_text.strip()[:200]}...")
                    if len(raw_text.strip()) < 450:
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
                    ai_data = rewrite_with_gemini(entry_title, raw_text, category["style"], category["name"], is_riddle=False)

                    for _ in range(2):
                        if ai_data.get("skip") or not has_foreign_letters(ai_data):
                            break
                        print("ظهرت حروف غير عربية، إعادة الكتابة...")
                        ai_data = rewrite_with_gemini(entry_title, raw_text, category["style"], category["name"], is_riddle=False)

                    if not ai_data.get("skip") and has_foreign_letters(ai_data):
                        print("بقيت حروف غير عربية، تم تخطي المقال.")
                        continue

                    if ai_data.get("skip"):
                        print("تم تخطي المقال لعدم ملاءمته للجمهور العربي.")
                        save_posted_url(link)
                        continue
                    update_pipeline_state("rewritten", title=ai_data.get("new_title", ""))

                    print("جاري التدقيق اللغوي وفحص الحقائق وتنوع البنية ومعايير Rank Math...")
                    ai_data = proofread_with_gemini(ai_data)
                    verify_facts_against_source(raw_text, ai_data.get("html_content", ""))
                    if not validate_structure_and_style(ai_data.get("html_content", "")):
                        print("تنبيه: البنية أقل تنوعاً من المطلوب، سيستمر النشر مع التحسين التلقائي.")
                    ai_data, seo_score = validate_and_fix_seo(ai_data)

                    source_name = extract_source_name(entry, final_url)
                    update_pipeline_state(
                        "validated",
                        ai_data=ai_data,
                        source_name=source_name,
                        final_url=final_url,
                        use_stock_photo=category.get("use_stock_photo", True)
                    )

                    pixabay_url, pixabay_id, wiki_url = find_candidate_images(ai_data, category.get("use_stock_photo", True), is_sports=(category["id"] == 130))
                    print("جاري تجهيز الصورة النظيفة بمقاس 1200x675...")
                    img_alt = ai_data.get("image_alt") or ai_data["new_title"]
                    media_id = prepare_and_upload_image(pixabay_url, orig_image_url, img_alt, wiki_url=wiki_url, pixabay_id=pixabay_id)
                    if media_id == "AUTH_ERROR":
                        return
                    update_pipeline_state("image_ready", media_id=media_id)

                    update_pipeline_state("publishing")
                    print("جاري إنشاء وربط الوسوم (Tags)...")
                    tag_ids = get_or_create_tags(ai_data.get("tags", []))

                    print("جاري نشر المقال مباشرة مع بيانات Rank Math والمصدر...")
                    final_cat_id = resolve_final_category(category["id"], ai_data["new_title"], ai_data["html_content"])
                    post_link = publish_to_wordpress(ai_data, final_cat_id, media_id, tag_ids, source_name, final_url)
                    save_posted_url(link)
                    print(f"رابط المصدر للمراجعة: {final_url}")
                    if not target_cat:
                        save_next_category_index((current_idx + 1) % len(CATEGORIES_CONFIG))
                    clear_pipeline_state(completed_link=post_link)
def main():
    if resume_pending_article():
        return

    posted_urls = set(load_lines(POSTED_FILE))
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

    for current_idx, category in categories_to_check:
        print(f"جاري فحص قسم: {category['name']} (ID: {category['id']})")
        if category["id"] == 11:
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
                    is_riddle=True
                )
                update_pipeline_state("rewritten", title=ai_data.get("new_title", ""))
                ai_data = proofread_with_gemini(ai_data)
                ai_data, _ = validate_and_fix_seo(ai_data)
                update_pipeline_state("validated", ai_data=ai_data, source_name="فريق تحرير ترندا Buzz", use_stock_photo=True)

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
                media_id = prepare_and_upload_image(pixabay_url, None, img_alt, wiki_url=wiki_url, pixabay_id=pixabay_id)
                if media_id == "AUTH_ERROR":
                    return
                update_pipeline_state("image_ready", media_id=media_id)

                update_pipeline_state("publishing")
                tag_ids = get_or_create_tags(ai_data.get("tags", []))
                post_link = publish_to_wordpress(ai_data, category["id"], media_id, tag_ids, "فريق تحرير ترندا Buzz", WP_URL)
                if not target_cat:
                    save_next_category_index((current_idx + 1) % len(CATEGORIES_CONFIG))
                clear_pipeline_state(completed_link=post_link)
                print(f"تم نشر اللغز/الاختبار بنجاح! الرابط: {post_link}")
                return
            except Exception as e:
                print(f"تعذر توليد اللغز: {e}")
                continue

        for feed_url in category["feeds"]:
            feed = parse_rss_safely(feed_url)
            for entry in feed.entries[:6]:
                link = entry.get("link", "").strip()
                entry_title = entry.get("title", "").strip()
                if not link or link in posted_urls:
                    continue
                if looks_like_deal(link, entry_title):
                    save_posted_url(link)
                    continue

                print(f"فحص مقال مرشح: {entry_title}")
                try:
                    update_pipeline_state("found", url=link, title=entry_title, category_id=category["id"], category=category["name"])
                    raw_text, final_url, orig_image_url = fetch_article_data(link, entry.get("summary", ""))
                    print(f"عينة النص المستخرج ({len(raw_text.strip())} حرف): {raw_text.strip()[:200]}...")
                    if len(raw_text.strip()) < 450:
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
                    ai_data = rewrite_with_gemini(entry_title, raw_text, category["style"], category["name"], is_riddle=False)

                    for _ in range(2):
                        if ai_data.get("skip") or not has_foreign_letters(ai_data):
                            break
                        print("ظهرت حروف غير عربية، إعادة الكتابة...")
                        ai_data = rewrite_with_gemini(entry_title, raw_text, category["style"], category["name"], is_riddle=False)

                    if not ai_data.get("skip") and has_foreign_letters(ai_data):
                        print("بقيت حروف غير عربية، تم تخطي المقال.")
                        continue

                    if ai_data.get("skip"):
                        print("تم تخطي المقال لعدم ملاءمته للجمهور العربي.")
                        save_posted_url(link)
                        continue
                    update_pipeline_state("rewritten", title=ai_data.get("new_title", ""))

                    print("جاري التدقيق اللغوي وفحص الحقائق وتنوع البنية ومعايير Rank Math...")
                    ai_data = proofread_with_gemini(ai_data)
                    verify_facts_against_source(raw_text, ai_data.get("html_content", ""))
                    if not validate_structure_and_style(ai_data.get("html_content", "")):
                        print("تنبيه: البنية أقل تنوعاً من المطلوب، سيستمر النشر مع التحسين التلقائي.")
                    ai_data, seo_score = validate_and_fix_seo(ai_data)

                    source_name = extract_source_name(entry, final_url)
                    update_pipeline_state(
                        "validated",
                        ai_data=ai_data,
                        source_name=source_name,
                        final_url=final_url,
                        use_stock_photo=category.get("use_stock_photo", True)
                    )

                    pixabay_url, pixabay_id, wiki_url = find_candidate_images(ai_data, category.get("use_stock_photo", True))
                    print("جاري تجهيز الصورة النظيفة بمقاس 1200x675...")
                    img_alt = ai_data.get("image_alt") or ai_data["new_title"]
                    media_id = prepare_and_upload_image(pixabay_url, orig_image_url, img_alt, wiki_url=wiki_url, pixabay_id=pixabay_id)
                    if media_id == "AUTH_ERROR":
                        return
                    update_pipeline_state("image_ready", media_id=media_id)

                    update_pipeline_state("publishing")
                    print("جاري إنشاء وربط الوسوم (Tags)...")
                    tag_ids = get_or_create_tags(ai_data.get("tags", []))

                    print("جاري نشر المقال مباشرة مع بيانات Rank Math والمصدر...")
                    final_cat_id = resolve_final_category(category["id"], ai_data["new_title"], ai_data["html_content"])
                    post_link = publish_to_wordpress(ai_data, final_cat_id, media_id, tag_ids, source_name, final_url)
                    save_posted_url(link)
                    print(f"رابط المصدر للمراجعة: {final_url}")
                    if not target_cat:
                        save_next_category_index((current_idx + 1) % len(CATEGORIES_CONFIG))
                    clear_pipeline_state(completed_link=post_link)
                    print(f"تم النشر بنجاح! الرابط: {post_link}")
                    return

                except Exception as e:
                    print(f"حدث خطأ أثناء معالجة المقال ({link}): {e}")
                    if "401" in str(e):
                        return
                    time.sleep(1)
                    continue
    print("لم يتم العثور على مقالات مناسبة في هذه الدورة.")

if __name__ == "__main__":
    main()
