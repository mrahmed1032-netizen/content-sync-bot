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
IMAGE_HASHES_FILE = "image_hashes.txt"
PIPELINE_STATE_FILE = "pipeline_state.json"

WP_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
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
        "style": "أسلوب صحفي إخباري رصين ومشوق يناسب القارئ العربي، يبدأ بأهم حدث في الخبر مباشرة ويشرح أبعاده وتأثيره بوضوح بعيداً عن الترجمة الحرفية."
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
        "style": "أسلوب صحفي عربي رفيع وموضوعي يغطي تطورات المنطقة والشرق الأوسط بوضوح، مع صياغة جذابة تبرز التفاصيل المهمة للقارئ العربي."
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
        "style": "أسلوب رياضي حماسي وسريع يناسب عشاق كرة القدم والرياضة في الوطن العربي، يركز على أبرز النتائج، الانتقالات، وتصريحات النجوم."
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
        "style": "أسلوب مجلات الفن والمنوعات العربية الجذاب، مع التركيز على الكواليس والتفاصيل المثيرة للاهتمام بأسلوب راقٍ."
    },
    {
        "name": "ترند الآن",
        "id": 1,
        "use_stock_photo": True,
        "feeds": [
            make_url("https://google.com", "/trending/rss?geo=US"),
            make_url("buzzfeed.com", "/index.xml"),
            make_url("mashable.com", "/feeds/rss/all"),
            make_url("ladbible.com", "/rss")
        ],
        "style": "أسلوب ترندات السوشيال ميديا الساخن والمثير للجدل؛ ركّز على القصة أو الفيديو أو الموقف الذي يشعل تيك توك ومنصة X عالمياً حالياً، واشرح سبب ضجة الجمهور وانقسام الآراء حوله بأسلوب مشوق وسريع الإيقاع يناسب القارئ العربي."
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
        "style": "أسلوب مشوق يثير الفضول، يبدأ بحقيقة مدهشة ويقسم المعلومات إلى فقرات وعناوين فرعية شيقة."
    },
    {
        "name": "قصص وحكايات",
        "id": 6,
        "use_stock_photo": True,
        "feeds": [
            make_url("rd.com", "/feed/"),
            make_url("reddit.com", "/r/HumansBeingBros/top/.rss?t=day")
        ],
        "style": "أسلوب سردي درامي وإنساني يجذب القارئ عاطفياً من السطر الأول حتى النهاية."
    },
    {
        "name": "حيل ذكية",
        "id": 2,
        "use_stock_photo": True,
        "feeds": [
            make_url("lifehacker.com", "/feed/rss"),
            make_url("makeuseof.com", "/feed/")
        ],
        "style": "أسلوب عملي منظم يعتمد على خطوات واضحة ونصائح سريعة قابلة للتطبيق فوراً."
    },
    {
        "name": "اختبارات وألغاز",
        "id": 11,
        "use_stock_photo": True,
        "feeds": [],
        "style": "أسلوب تفاعلي يخاطب القارئ مباشرة ويتحداه للتفكير، مع وضع الحل أو التفسير داخل زر تفاعلي في نهاية المقال."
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
        "style": "أسلوب أنيق وعصري يقدم نصائح تنسيق الملابس والجمال واللايف ستايل بلغة راقية ومُلهمة."
    },
    {
        "name": "منوعات",
        "id": 123,
        "use_stock_photo": True,
        "feeds": [
            make_url("goodhousekeeping.com", "/rss/all.xml/"),
            make_url("realsimple.com", "/feeds/all")
        ],
        "style": "أسلوب مجلات الأسرة والمجتمع واللايف ستايل العربي؛ يقدم نصائح عملية ومعلومات مفيدة بلغة واضحة وجذابة تهم القارئ اليومي."
    }
]

CATEGORY_KEYWORDS_FILTER = {
    130: {
        "include": ["football", "soccer", "goal", "match", "league", "champions", "player", "coach", "club", "cup", "fifa", "uefa", "premier", "madrid", "barcelona", "liverpool", "arsenal", "city", "messi", "ronaldo", "salah", "mbappe", "haaland", "transfer", "stadium", "tournament", "كرة", "مباراة", "دوري", "هدف", "نادي", "مدرب", "بطولة", "منتخب", "لاعب", "ملعب"],
        "exclude": ["recipe", "makeup", "horoscope", "skincare", "coupon", "promo code"]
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
    5: {
        "include": [],
        "exclude": ["recipe", "ingredients", "firmware", "router", "linux", "kernel"]
    }
}
def load_lines(filepath):
    if not os.path.exists(filepath):
        return []
    with open(filepath, "r", encoding="utf-8") as f:
        return [line.strip() for line in f if line.strip()]

def save_posted_url(url):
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

def update_pipeline_state(stage, url="", title="", category="", extra=None):
    state = {
        "timestamp": time.strftime("%Y-%m-%d %H:%M:%S"),
        "stage": stage,
        "url": url,
        "title": title,
        "category": category
    }
    if extra and isinstance(extra, dict):
        state.update(extra)
    try:
        with open(PIPELINE_STATE_FILE, "w", encoding="utf-8") as f:
            json.dump(state, f, ensure_ascii=False, indent=2)
    except Exception:
        pass

def check_duplicate_post_in_wp(title):
    if not title or not WP_URL:
        return False
    try:
        search_q = urllib.parse.quote(title[:60])
        res = requests.get(
            f"{WP_URL}/wp-json/wp/v2/posts?search={search_q}&per_page=3&_fields=id,title",
            headers=WP_HEADERS,
            timeout=8
        )
        if res.status_code == 200:
            clean_target = re.sub(r"\W+", "", title).lower()
            for post in res.json():
                existing_title = BeautifulSoup(post.get("title", {}).get("rendered", ""), "html.parser").get_text()
                clean_existing = re.sub(r"\W+", "", existing_title).lower()
                if clean_target and clean_target == clean_existing:
                    return True
    except Exception:
        pass
    return False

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
        "sprite", "icon", "pixel", "1x1", "spacer"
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

        for tag in soup(["script", "style", "nav", "footer", "header", "aside", "form", "iframe", "noscript", "button", "svg"]):
            tag.decompose()

        noise_selectors = re.compile(r"(ad-|ads|advert|promo|newsletter|subscribe|sidebar|related|comment|social|share|cookie|popup|modal|widget)", re.I)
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

        clean_paragraphs = []
        seen_p = set()
        for p in content_root.find_all("p"):
            txt = re.sub(r"\s+", " ", p.get_text()).strip()
            low_txt = txt.lower()
            if len(txt) < 45:
                continue
            if any(np in low_txt for np in noise_phrases) and len(txt) < 140:
                continue
            if txt not in seen_p:
                seen_p.add(txt)
                clean_paragraphs.append(txt)

        full_text = "\n".join(clean_paragraphs[:30])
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
    combined = f"{title} {text[:1200]}".lower()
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
    url_hits = ("/deals", "/deal-", "/coupon", "/promo-code", "/promo-codes", "/gift-guide", "/black-friday", "/cyber-monday", "/sale", "/affiliate")
    title_hits = ("% off", "on sale", "sale:", "discount", "deal:", "deals:", "coupon", "promo code", "price drop", "black friday", "cyber monday", "best deals")
    return any(h in path for h in url_hits) or any(h in t for h in title_hits)
def rewrite_with_gemini(title, content, style, category_name, is_riddle=False):
    client = genai.Client(api_key=GEMINI_API_KEY)
    riddle_instructions = ""
    if is_riddle:
        riddle_instructions = (
            "تعليمات خاصة بقسم (اختبارات وألغاز):\n"
            "- قدّم اللغز أو الاختبار بأسلوب مشوق ومقسم بوضوح دون كشف الإجابة في الفقرات العادية.\n"
            "- في نهاية المقال تماماً، ضع الحل والتفسير الكامل داخل وسم HTML تفاعلي حصراً بهذا الشكل:\n"
            "<details class=\"tb-riddle-reveal\"><summary>اضغط هنا لكشف الحل والتفسير</summary><p>اشرح الحل هنا بوضوح...</p></details>\n"
        )

    prompt = (
        f"أنت صحفي وكاتب عربي محترف تكتب لموقع (ترندا Buzz) بأسلوب بشري واضح ودقيق ومباشر.\n"
        f"القسم الحالي: {category_name}\n"
        f"الأسلوب المطلوب: {style}\n\n"
        "خطوة الفلترة الذكية قبل الكتابة:\n"
        "- إذا كان القسم الحالي هو (ترند الآن)، اقبل فقط الأخبار والترندات الرائجة على السوشيال ميديا والأحداث العامة؛ وتخطَّ فوراً أي وصفات طبخ أو نصائح أسرية بـ {\"skip\": true}.\n"
        "- إذا كان القسم الحالي هو (اختبارات وألغاز)، اقبل فقط الألغاز، الخدع البصرية، اختبارات الذكاء والملاحظة، أو الأسئلة التفاعلية؛ وتخطَّ فوراً أي أخبار فنية أو علمية عادية بـ {\"skip\": true}.\n"
        "- إذا كان الخبر يدور حول حياة شخصية أو أخبار فنية لفنان أجنبي ثانوي/مغمور لا يعرفه الجمهور العربي العادي، أرجع فوراً: {\"skip\": true} ولا تكتب المقال.\n"
        "- اقبل المقال فوراً إذا كان عن: مشاهير وفنانين عرب، ترندات عربية، مواقف إنسانية/غرائب/علوم/حيل/موضة/ألغاز عامة، رؤساء دول وقادة عالميين، نجوم كرة قدم عالميين، أو مشاهير هوليوود الصف الأول المعروفين عالمياً.\n"
        "- إذا كان النص عرضاً أو تخفيضاً أو إعلاناً أو مقالاً ترويجياً لمنتج، أرجع فوراً: {\"skip\": true}. قاعدة التخطي هذه لها الأولوية على قاعدة القبول.\n\n"
        "قواعد الدقة والأمانة الصحفية (إلزامية):\n"
        "- اذكر أهم تفصيل يغيّر فهم القارئ للخبر (مثل نوع المرض ومدى خطورته) إذا ورد في النص الأصلي، ولا تضفه من عندك.\n"
        "- يُمنع منعاً باتاً استخدام العبارات المستهلكة للذكاء الاصطناعي مثل: (في عالمنا المتسارع، في الختام، علاوة على ذلك، تجدر الإشارة إلى، يُعد بمثابة، في ظل التطور، في سياق متصل).\n"
        "- اكتب بصيغة المتكلم أو المخاطب (أنت/نحن) وكأنك تتحدث مع صديق ذكي. اطرح أسئلة استنكارية، وقدم تحليلاً أو نصيحة عملية مرتبطة بسياق الخبر دون اختلاق وقائع.\n"
        "- استخدم لغة عربية فصحى معاصرة، بسيطة، وواضحة. ابتعد عن الترادف المبالغ فيه والحشو اللغوي.\n"
        "- يُمنع التهويل في العنوان والنص، ومنه: صدمة، صادم، لن تصدق، حصري، مفاجأة مدوية، وعلامات التعجب.\n"
        "- اكتب الأرقام بالأرقام (مثل 42 و1080) لا بالحروف.\n"
        "- التزم بحقائق الخبر الأصلي المرفق فقط؛ يُمنع اختلاق أي أرقام أو تصريحات أو أحداث غير موجودة في النص الأصلي.\n"
        "- يُمنع كتابة أي كلمات أو أسماء بالحروف الإنجليزية أو اللاتينية داخل نص المقال أو العنوان؛ عرّب جميع أسماء المشاهير والماركات بالحروف العربية السليمة.\n\n"
        "قواعد الطول والبنية وتنوع السرد:\n"
        "- اكتب مقالاً غنياً ومفيداً لا يقل عن 350 كلمة، وغطِّ جميع تفاصيل وحقائق المادة الأصلية كاملة دون اقتطاع أو حشو.\n"
        "- نظّم المقال في فقرة افتتاحية مباشرة، يليها 3 إلى 4 عناوين فرعية (<h2>) مفصولة تماماً عن الفقرات (<p>)، ويمكنك استخدام قائمة نقطية واحدة (<ul><li>...</li></ul>) إذا كان الموضوع يتضمن خطوات أو نقاطاً متعددة.\n"
        "- نوّع أطوال الفقرات بشكل طبيعي: امزج بين فقرات قصيرة مركزة (سطرين) وفقرات متوسطة تشرح التفاصيل، وتجنب تماثل طول الفقرات.\n"
        "- انهِ المقال بخلاصة سريعة تدفع القارئ للتفكير أو بسؤال تفاعلي قصير دون استخدام كلمة 'خاتمة'.\n"
        f"{riddle_instructions}\n"
        "بيانات السيو والصور (JSON فقط - إلزامية لـ Rank Math):\n"
        "- focus_keyword: كلمة مفتاحية عربية دقيقة من كلمتين إلى 3 كلمات تعبر عن جوهر الموضوع.\n"
        "- new_title: عنوان عربي جذاب وواضح ومهيأ لـ Google Discover يتضمن focus_keyword حرفياً ويفضل في بدايته (50 إلى 65 حرفاً).\n"
        "- html_content: محتوى المقال بوسوم <h2> و <p> (و <ul><li> أو <details><summary> عند الحاجة فقط)، بحيث تظهر focus_keyword حرفياً في أول فقرة (<p>) وفي أحد العناوين الفرعية (<h2>) على الأقل، وتكرر 3 إلى 4 مرات بشكل طبيعي في كامل النص.\n"
        "- meta_description: وصف ميتا عربي طبيعي يتضمن focus_keyword حرفياً ويتراوح طوله بدقة بين 135 و 155 حرفاً.\n"
        "- tags: قائمة من 4 وسوم عربية دقيقة.\n"
        "- poll_question: سؤال استطلاع رأي قصير ومثير للنقاش مرتبط بموضوع هذا المقال تحديداً (لا يتجاوز 12 كلمة).\n"
        "- poll_options: قائمة من 3 خيارات إجابة قصيرة ومختلفة للسؤال (لا يتجاوز كل خيار 4 كلمات).\n"
        "- image_alt: وصف عربي دقيق ومختصر للصورة (6 إلى 12 كلمة) يصف المشهد البصري للصورة ويتضمن focus_keyword بشكل طبيعي لسيو الصور (يختلف عن العنوان).\n"
        "- image_query: كلمتان أو 3 كلمات بالإنجليزية تصف موضوع المقال للبحث عن صورة تعبيرية مناسبة (مثل: fashion red carpet أو smartphone technology) وتصف أشياء أو أماكن فقط دون وجوه.\n"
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
        "    \"image_query\": \"english search keywords\"\n"
        "}\n\n"
        f"الخبر الأصلي:\nالعنوان: {title}\nالنص: {content[:6000]}"
    )
    response = client.models.generate_content(
        model="gemini-3.5-flash-lite",
        contents=prompt,
        config=types.GenerateContentConfig(
            response_mime_type="application/json",
            temperature=0.45,
            top_p=0.90
        )
    )
    return json.loads(response.text)

def has_foreign_letters(ai_data):
    parts = [ai_data.get(k, "") for k in ("new_title", "html_content", "focus_keyword", "meta_description")]
    parts += ai_data.get("tags", [])
    text = re.sub(r"<[^>]+>|&\w+;", " ", " ".join(str(x) for x in parts))
    return any(c.isalpha() and "ARABIC" not in unicodedata.name(c, "") for c in text)

def proofread_with_gemini(ai_data):
    keys = ("new_title", "html_content", "meta_description")
    try:
        original = {k: ai_data.get(k, "") for k in keys}
        client = genai.Client(api_key=GEMINI_API_KEY)
        prompt = (
            "أنت مدقق لغوي عربي. صحّح فقط الأخطاء الإملائية والنحوية، وتذكير وتأنيث الضمائر، "
            "والكلمات المختلّة أو الدخيلة على السياق.\n"
            "لا تغيّر المعنى ولا الأسماء ولا الأرقام ولا وسوم HTML، ولا تضف أي معلومة.\n"
            "أرجع JSON بالمفاتيح نفسها: new_title و html_content و meta_description.\n\n"
            + json.dumps(original, ensure_ascii=False)
        )
        response = client.models.generate_content(
            model="gemini-3.5-flash-lite",
            contents=prompt,
            config=types.GenerateContentConfig(response_mime_type="application/json", temperature=0.1)
        )
        fixed = json.loads(response.text)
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
            ai_data["new_title"] = title[:70].strip()

        if kw not in meta:
            meta = f"{kw} - {meta}"
        if len(meta) > 158:
            meta = meta[:155].rsplit(" ", 1)[0] + "."
        ai_data["meta_description"] = meta

        soup = BeautifulSoup(html, "html.parser")
        first_p = soup.find("p")
        if first_p and kw not in first_p.get_text():
            first_p.string = f"حول {kw}، {first_p.get_text().strip()}"

        h2_tags = soup.find_all("h2")
        if h2_tags and not any(kw in h.get_text() for h in h2_tags):
            h2_tags[0].string = f"{h2_tags[0].get_text().strip()} ({kw})"

        ai_data["html_content"] = str(soup)

        if kw not in alt:
            ai_data["image_alt"] = f"{alt} - {kw}".strip(" -")

    plain_words = re.sub(r"<[^>]+>", " ", ai_data["html_content"]).split()
    score = 0
    if kw in ai_data["new_title"]:
        score += 25
    if kw in ai_data["meta_description"] and 115 <= len(ai_data["meta_description"]) <= 160:
        score += 20
    if len(plain_words) >= 260:
        score += 25
    if kw in ai_data["image_alt"]:
        score += 15
    if "<h2" in ai_data["html_content"]:
        score += 15
    print(f"تقييم الجاهزية البرمجية لـ Rank Math: {score}/100 (عدد الكلمات: {len(plain_words)})")
    return ai_data, score >= 80
def compute_dhash(image, hash_size=8):
    gray = image.convert("L").resize((hash_size + 1, hash_size), Image.Resampling.LANCZOS)
    pixels = list(gray.getdata())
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

def is_visual_duplicate(dhash_str, threshold=5):
    existing_hashes = load_lines(IMAGE_HASHES_FILE)
    for h in existing_hashes:
        if hamming_distance(dhash_str, h) <= threshold:
            return True
    return False

def save_image_hash(dhash_str):
    if dhash_str:
        with open(IMAGE_HASHES_FILE, "a", encoding="utf-8") as f:
            f.write(dhash_str + "\n")

def is_image_used(url):
    if not url:
        return True
    used = set(load_lines(USED_IMAGES_FILE))
    base_url = url.split("?")[0].strip()
    return any(base_url == u.split("?")[0].strip() for u in used)

def save_used_image(url):
    if url:
        with open(USED_IMAGES_FILE, "a", encoding="utf-8") as f:
            f.write(url.split("?")[0].strip() + "\n")

def search_pixabay_image(query):
    if not PIXABAY_API_KEY or not query:
        return None
    clean_query = query.strip().lower()
    try:
        params = {
            "key": PIXABAY_API_KEY,
            "q": clean_query,
            "image_type": "photo",
            "orientation": "horizontal",
            "min_width": 800,
            "per_page": 10,
            "safesearch": "true"
        }
        url_pixabay = "https://" + "pixabay.com" + "/api/"
        res = requests.get(url_pixabay, params=params, timeout=10)
        res.raise_for_status()
        hits = res.json().get("hits", [])
        for hit in hits:
            img_url = hit.get("largeImageURL") or hit.get("webformatURL")
            if img_url and not is_image_used(img_url):
                return img_url
    except Exception as e:
        print(f"ملاحظة في Pixabay API: {type(e).__name__}")
    return None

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

def download_and_process_image(url, crop_edges=False):
    headers_dl = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"}
    res = requests.get(url, headers=headers_dl, timeout=15)
    res.raise_for_status()
    raw_img = Image.open(BytesIO(res.content)).convert("RGB")

    if raw_img.width < 600 or raw_img.height < 315:
        raise ValueError(f"دقة الصورة منخفضة جداً ({raw_img.width}x{raw_img.height})")

    dhash_val = compute_dhash(raw_img)
    if is_visual_duplicate(dhash_val):
        raise ValueError("صورة مكررة بصرياً (dHash match)")

    if crop_edges:
        w, h = raw_img.size
        cx = int(w * 0.05)
        cy = int(h * 0.05)
        raw_img = raw_img.crop((cx, cy, w - cx, h - cy))

    img = ImageOps.fit(raw_img, (1200, 675), method=Image.Resampling.LANCZOS, centering=(0.5, 0.4))
    img = ImageEnhance.Contrast(img).enhance(1.03)
    save_image_hash(dhash_val)
    return img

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
            "gsrlimit": 10,
            "prop": "imageinfo",
            "iiprop": "url|size",
            "iiurlwidth": 1200,
            "format": "json"
        }
        headers = {"User-Agent": "TrendaBuzzBot/1.0 (https://trendabuzz.com)"}
        res = requests.get(api_url, params=params, headers=headers, timeout=10)
        res.raise_for_status()
        pages = res.json().get("query", {}).get("pages", {})
        for _, page in pages.items():
            info = page.get("imageinfo", [{}])[0]
            width = info.get("width", 0)
            height = info.get("height", 0)
            thumb_url = info.get("thumburl") or info.get("url")
            if thumb_url and width >= 600 and width > height and not is_bad_logo_url(thumb_url) and not is_image_used(thumb_url):
                return thumb_url
    except Exception as e:
        print(f"ملاحظة في Wikimedia API: {type(e).__name__}")
    return None

def prepare_and_upload_image(pixabay_url, orig_image_url, alt_text, wiki_url=None):
    try:
        img = None

        if wiki_url:
            try:
                print("جاري استخدام صورة نظيفة من Wikimedia Commons...")
                img = download_and_process_image(wiki_url, crop_edges=False)
                save_used_image(wiki_url)
            except Exception as e:
                print(f"تخطي صورة Wikimedia: {e}")

        if img is None and pixabay_url:
            try:
                img = download_and_process_image(pixabay_url, crop_edges=False)
                save_used_image(pixabay_url)
            except Exception as e:
                print(f"تخطي صورة Pixabay: {e}")

        if img is None and orig_image_url and not is_bad_logo_url(orig_image_url) and not is_image_used(orig_image_url):
            try:
                print("استخدام الصورة الاحتياطية من المصدر مع التعديل النظيف...")
                img = download_and_process_image(orig_image_url, crop_edges=True)
                save_used_image(orig_image_url)
            except Exception as e:
                print(f"تخطي الصورة الاحتياطية: {e}")

        if img is None:
            print("توليد الغلاف الرسمي كخيار أخير...")
            img = generate_brand_cover()

        webp_io = BytesIO()
        img.save(webp_io, format="WEBP", quality=85)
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

def publish_to_wordpress(ai_data, category_id, media_id, tag_ids, source_name):
    if check_duplicate_post_in_wp(ai_data["new_title"]):
        print("تم اكتشاف مقال منشور مسبقاً بنفس العنوان في ووردبريس، تخطي النشر المكرر.")
        return "DUPLICATE_IN_WP"

    post_endpoint = f"{WP_URL}/wp-json/wp/v2/posts"
    content_html = ai_data["html_content"]
    if source_name:
        content_html += f'\n<p class="article-source"><small>المصدر: {source_name}</small></p>'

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
        print("حدث Timeout أثناء النشر، جاري التحقق مما إذا تم نشر المقال...")
        time.sleep(3)
        if check_duplicate_post_in_wp(ai_data["new_title"]):
            return "PUBLISHED_AFTER_TIMEOUT"
        raise
def main():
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
                update_pipeline_state("riddle_generation", category=category["name"])
                print("جاري ابتكار لغز أو اختبار تفاعلي جديد عبر الذكاء الاصطناعي...")
                recent_titles = []
                try:
                    r_posts = requests.get(
                        f"{WP_URL}/wp-json/wp/v2/posts?categories=11&per_page=5&_fields=title",
                        headers=WP_HEADERS,
                        timeout=8
                    )
                    if r_posts.status_code == 200:
                        recent_titles = [p.get("title", {}).get("rendered", "") for p in r_posts.json()]
                except Exception:
                    pass

                avoid_txt = f" تجنب تكرار هذه المواضيع السابقة: {', '.join(recent_titles)}." if recent_titles else ""
                ai_data = rewrite_with_gemini(
                    f"ابتكر لغزاً ذكياً أو اختبار قوة ملاحظة ومنطق جديداً وممتعاً للقراء.{avoid_txt}",
                    "اكتب لغزاً منطقياً أو اختبار ذكاء وتفكير إبداعي من 3 مراحل أو أسئلة مشوقة للقارئ العربي مع التحدي ثم وضع الحل في النهاية.",
                    category["style"],
                    category["name"],
                    is_riddle=True
                )
                ai_data = proofread_with_gemini(ai_data)
                ai_data, _ = validate_and_fix_seo(ai_data)

                update_pipeline_state("image_processing", title=ai_data["new_title"], category=category["name"])
                fallback_queries = ["maze labyrinth", "clock gears time", "magnifying glass mystery", "rubik cube", "chess strategy", "light bulb idea"]
                pixabay_url = search_pixabay_image(ai_data.get("image_query") or random.choice(fallback_queries))
                wiki_url = None if pixabay_url else search_wikimedia_image(random.choice(fallback_queries))
                img_alt = ai_data.get("image_alt") or ai_data["new_title"]
                media_id = prepare_and_upload_image(pixabay_url, None, img_alt, wiki_url=wiki_url)
                if media_id == "AUTH_ERROR":
                    return

                update_pipeline_state("publishing", title=ai_data["new_title"], category=category["name"])
                tag_ids = get_or_create_tags(ai_data.get("tags", []))
                post_link = publish_to_wordpress(ai_data, category["id"], media_id, tag_ids, "فريق تحرير ترندا Buzz")
                if not target_cat:
                    save_next_category_index((current_idx + 1) % len(CATEGORIES_CONFIG))
                update_pipeline_state("completed", title=ai_data["new_title"], category=category["name"], extra={"link": post_link})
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
                    update_pipeline_state("extracting", url=link, title=entry_title, category=category["name"])
                    raw_text, final_url, orig_image_url = fetch_article_data(link, entry.get("summary", ""))
                    print(f"عينة النص المستخرج ({len(raw_text.strip())} حرف): {raw_text.strip()[:220]}...")
                    if len(raw_text.strip()) < 400:
                        print("تم تخطي الخبر لقِصر المادة المستخرجة.")
                        save_posted_url(link)
                        continue

                    update_pipeline_state("pre_filtering", url=link, title=entry_title, category=category["name"])
                    relevant, reason = is_topic_relevant(category["id"], entry_title, raw_text)
                    if not relevant:
                        print(f"تم تخطي المقال مسبقاً قبل Gemini: {reason}")
                        save_posted_url(link)
                        continue

                    update_pipeline_state("rewriting", url=link, title=entry_title, category=category["name"])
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

                    print("جاري التدقيق اللغوي وفحص معايير Rank Math...")
                    ai_data = proofread_with_gemini(ai_data)
                    ai_data, seo_ok = validate_and_fix_seo(ai_data)
                    if not seo_ok:
                        print("تحذير: درجة Rank Math البرمجية أقل من 80، لكن سيتم المتابعة بعد التحسين التلقائي.")

                    update_pipeline_state("image_processing", url=link, title=ai_data["new_title"], category=category["name"])
                    pixabay_url = None
                    wiki_url = None
                    query_str = ai_data.get("image_query")

                    if ai_data.get("about_person", True) is True:
                        wiki_url = search_wikimedia_image(query_str)
                        if not wiki_url and category.get("use_stock_photo"):
                            pixabay_url = search_pixabay_image(query_str)
                    else:
                        if category.get("use_stock_photo"):
                            pixabay_url = search_pixabay_image(query_str)
                        if not pixabay_url:
                            wiki_url = search_wikimedia_image(query_str)

                    print("جاري تجهيز الصورة النظيفة بمقاس 1200x675...")
                    img_alt = ai_data.get("image_alt") or ai_data["new_title"]
                    media_id = prepare_and_upload_image(pixabay_url, orig_image_url, img_alt, wiki_url=wiki_url)
                    if media_id == "AUTH_ERROR":
                        return

                    update_pipeline_state("publishing", url=link, title=ai_data["new_title"], category=category["name"])
                    print("جاري إنشاء وربط الوسوم (Tags)...")
                    tag_ids = get_or_create_tags(ai_data.get("tags", []))
                    source_name = extract_source_name(entry, final_url)

                    print("جاري نشر المقال مباشرة مع بيانات Rank Math والمصدر...")
                    post_link = publish_to_wordpress(ai_data, category["id"], media_id, tag_ids, source_name)
                    save_posted_url(link)
                    print(f"رابط المصدر للمراجعة: {final_url}")
                    if not target_cat:
                        save_next_category_index((current_idx + 1) % len(CATEGORIES_CONFIG))
                    update_pipeline_state("completed", url=link, title=ai_data["new_title"], category=category["name"], extra={"link": post_link})
                    print(f"تم النشر بنجاح! الرابط: {post_link}")
                    return
                except Exception as e:
                    print(f"حدث خطأ أثناء معالجة المقال ({link}): {e}")
                    update_pipeline_state("error", url=link, title=entry_title, category=category["name"], extra={"error": str(e)})
                    if "401" in str(e):
                        return
                    time.sleep(1)
                    continue
    print("لم يتم العثور على مقالات مناسبة في هذه الدورة.")

if __name__ == "__main__":
    main()
