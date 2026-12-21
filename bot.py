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

# القسم الأول (الأقسام الإخبارية: مصدر داخل المتن + سطر المصدر السفلي + روابط داخلية)
SEC1_CATEGORY_IDS = {985, 128, 129, 5, 130, 986, 987, 9}
# القسم الثاني (محتوى Evergreen: بدون مصدر نهائياً + روابط داخلية لنفس القسم)
SEC2_CATEGORY_IDS = {2, 6, 4, 988, 989, 1, 123}
PUZZLE_CATEGORY_ID = 11

WP_HEADERS = {
    "User-Agent": "TrendaBuzzAutoPublisher/2.0",
    "Accept": "application/json",
    "Cache-Control": "no-cache"
}

def make_url(domain, path):
    clean_domain = domain.replace("https://", "").replace("http://", "").strip("/")
    return f"https://{clean_domain}{path}"

CATEGORIES_CONFIG = [
    {
        "name": "أخبار عاجلة",
        "id": 985,
        "use_stock_photo": True,
        "feeds": [
            make_url("https://cnn.com", "/rss/edition.rss"),
            make_url("cbsnews.com", "/latest/rss/main"),
            make_url("feeds.npr.org", "/1001/rss.xml"),
            make_url("cnbc.com", "/id/100727362/device/rss/rss.html"),
            make_url("time.com", "/feed/")
        ],
        "style": "أسلوب خبري عاجل ومباشر وسريع الإيقاع يبدأ بأهم تطور في الحدث دون مقدمات."
    },
    {
        "name": "أخبار دولية",
        "id": 128,
        "use_stock_photo": True,
        "feeds": [
            make_url("feeds.bbci.co.uk", "/news/world/rss.xml"),
            make_url("aljazeera.com", "/xml/rss/all.xml"),
            make_url("france24.com", "/en/rss"),
            make_url("theguardian.com", "/world/rss"),
            make_url("skynews.com", "/feeds/rss/world.xml"),
            make_url("apnews.com", "/hub/world-news.rss"),
            make_url("abcnews.com", "/abcnews/internationalheadlines"),
            make_url("dw.com", "/rdf/rss-en-top"),
            make_url("euronews.com", "/rss"),
            make_url("rfi.fr", "/en/international/rss"),
            make_url("upi.com", "/news/tn_int.rss"),
            make_url("nytimes.com", "/services/xml/rss/nyt/World.xml"),
            make_url("washingtonpost.com", "/rss/world"),
            make_url("independent.co.uk", "/news/world/rss")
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
            make_url("arabnews.com", "/rss.xml"),
            make_url("middleeasteye.net", "/rss"),
            make_url("al-monitor.com", "/rss")
        ],
        "style": "أسلوب صحفي عربي رفيع يغطي تطورات المنطقة بوضوح ومباشرة دون حشو."
    },
    {
        "name": "رياضة ومباريات",
        "id": 130,
        "use_stock_photo": True,
        "feeds": [
            make_url("feeds.bbci.co.uk", "/sport/football/rss.xml"),
            make_url("espn.com", "/espn/rss/soccer/news"),
            make_url("skysports.com", "/rss/12040"),
            make_url("talksport.com", "/football/premier-league/feed"),
            make_url("goal.com", "/feeds/en/news"),
            make_url("e00-marca.uecdn.es", "/rss/en/football.xml"),
            make_url("theguardian.com", "/football/rss")
        ],
        "style": "أسلوب رياضي حيوي وسريع يركز على الوقائع والأرقام وتصريحات اللاعبين والمدربين."
    },
    {
        "name": "الفن والمشاهير",
        "id": 5,
        "use_stock_photo": True,
        "feeds": [
            make_url("justjared.com", "/feed"),
            make_url("sayidaty.net", "/rss.xml"),
            make_url("people.com", "/feed/"),
            make_url("variety.com", "/feed/"),
            make_url("hollywoodreporter.com", "/feed/"),
            make_url("eonline.com", "/syndication/feeds/rssfeeds/topstories.xml"),
            make_url("billboard.com", "/feed/")
        ],
        "style": "أسلوب صحافة الفن والمنوعات الجذاب الذي يروي القصة والكواليس بسلاسة."
    },
    {
        "name": "اقتصاد وأعمال",
        "id": 986,
        "use_stock_photo": True,
        "feeds": [
            make_url("cnbc.com", "/id/100003114/device/rss/rss.html"),
            make_url("feeds.bbci.co.uk", "/news/business/rss.xml"),
            make_url("theguardian.com", "/uk/business/rss"),
            make_url("france24.com", "/en/business/rss")
        ],
        "style": "أسلوب اقتصادي واضح ومبسط يشرح حركة الأسواق والشركات وتأثيرها على القارئ."
    },
    {
        "name": "تكنولوجيا وعلوم",
        "id": 987,
        "use_stock_photo": True,
        "feeds": [
            make_url("techcrunch.com", "/feed/"),
            make_url("theverge.com", "/rss/index.xml"),
            make_url("engadget.com", "/rss.xml"),
            make_url("arstechnica.com", "/feed/"),
            make_url("sciencedaily.com", "/rss/top/technology.xml")
        ],
        "style": "أسلوب تقني وعلمي شيق يبسط الابتكارات والاكتشافات الحديثة للقارئ العام."
    },
    {
        "name": "أزياء وموضة",
        "id": 9,
        "use_stock_photo": True,
        "feeds": [
            make_url("vogue.com", "/feed/rss"),
            make_url("elle.com", "/rss/all.xml/"),
            make_url("whowhatwear.com", "/rss"),
            make_url("harpersbazaar.com", "/rss/all.xml/"),
            make_url("cosmopolitan.com", "/rss/all.xml/")
        ],
        "style": "أسلوب مجلات الموضة العصري الذي يصف الصيحات وتنسيق الإطلالات بلغة طبيعية."
    },
    {
        "name": "تغذية وجمال",
        "id": 1,
        "use_stock_photo": True,
        "feeds": [
            make_url("healthline.com", "/rss/nutrition"),
            make_url("medicalnewstoday.com", "/rss"),
            make_url("byrdie.com", "/rss"),
            make_url("allure.com", "/feed/rss")
        ],
        "style": "أسلوب صحي وجمالي موثوق يقدم نصائح التغذية والعناية بالبشرة بلغة بسيطة وعملية."
    },
    {
        "name": "عجائب وغرائب",
        "id": 4,
        "use_stock_photo": True,
        "feeds": [
            make_url("odditycentral.com", "/feed"),
            make_url("livescience.com", "/feeds/all"),
            make_url("atlasobscura.com", "/feeds/latest"),
            make_url("mentalfloss.com", "/feed"),
            make_url("sciencedaily.com", "/rss/strange_offbeat.xml")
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
        "name": "أفكار وحيل ذكية",
        "id": 2,
        "use_stock_photo": True,
        "feeds": [
            make_url("lifehacker.com", "/feed/rss"),
            make_url("apartmenttherapy.com", "/main.rss"),
            make_url("thekitchn.com", "/main.rss")
        ],
        "style": "أسلوب عملي مباشر يشرح المشكلة والحل بخطوات واضحة وتجربة واقعية."
    },
    {
        "name": "شروحات تقنية",
        "id": 988,
        "use_stock_photo": True,
        "feeds": [
            make_url("makeuseof.com", "/feed/"),
            make_url("howtogeek.com", "/feed/"),
            make_url("androidauthority.com", "/feed/"),
            make_url("tomsguide.com", "/feeds/all")
        ],
        "style": "أسلوب تعليمي مبسط يشرح خطوات استخدام التطبيقات وحل مشاكل الهواتف والكمبيوتر بوضوح."
    },
    {
        "name": "الطبخ والوصفات",
        "id": 989,
        "use_stock_photo": True,
        "feeds": [
            make_url("simplyrecipes.com", "/feed"),
            make_url("seriouseats.com", "/feed"),
            make_url("delish.com", "/rss/all.xml/"),
            make_url("foodandwine.com", "/feeds/all")
        ],
        "style": "أسلوب مطبخي شهي ومنظم يذكر المقادير بدقة ويشرح خطوات التحضير بسلاسة."
    },
    {
        "name": "نصائح ومنوعات",
        "id": 123,
        "use_stock_photo": True,
        "feeds": [
            make_url("goodhousekeeping.com", "/rss/all.xml/"),
            make_url("realsimple.com", "/feeds/all")
        ],
        "style": "أسلوب مجلات الأسرة والحياة اليومية بلغة دافئة وعملية ومباشرة."
    },
    {
        "name": "اختبارات وألغاز",
        "id": 11,
        "use_stock_photo": True,
        "feeds": [],
        "style": "أسلوب تفاعلي ذكي يطرح لغزاً منطقياً أو رياضياً أو استنتاجياً نصياً بالكامل دون أي إشارة لصور داخل النص."
    }
]
CATEGORY_KEYWORDS_FILTER = {
    130: {
        "include": ["football", "soccer", "goal", "match", "league", "champions", "player", "coach", "club", "cup", "fifa", "uefa", "premier", "madrid", "barcelona", "liverpool", "arsenal", "manchester city", "man city", "messi", "ronaldo", "salah", "mbappe", "haaland", "transfer", "stadium", "tournament", "كرة", "مباراة", "دوري", "هدف", "نادي", "مدرب", "بطولة", "منتخب", "لاعب", "ملعب"],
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
        "include": ["tip", "tips", "hack", "hacks", "how to", "guide", "trick", "clean", "organize", "home", "kitchen", "shortcut", "save", "fix", "حيلة", "حيل", "نصائح", "تنظيم", "منزل", "طريقة", "خطوات", "توفير"],
        "exclude": ["obituary", "funeral", "airstrike", "war"]
    },
    988: {
        "include": ["how to", "guide", "tutorial", "app", "phone", "android", "iphone", "ios", "windows", "mac", "ai", "battery", "wifi", "browser", "settings", "feature", "update", "fix", "شرح", "تطبيق", "هاتف", "أندرويد", "آيفون", "ويندوز", "ذكاء اصطناعي", "خطوات"],
        "exclude": ["recipe", "obituary", "funeral", "airstrike", "war"]
    },
    989: {
        "include": ["recipe", "cook", "cooking", "bake", "baking", "ingredients", "dish", "meal", "dinner", "lunch", "breakfast", "dessert", "cake", "chicken", "pasta", "salad", "sauce", "وصفة", "طبخ", "مقادير", "تحضير", "طبق", "حلويات"],
        "exclude": ["election", "airstrike", "war", "firmware", "soccer"]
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

def save_posted_url(url):
    if not url:
        return
    lines = load_lines(POSTED_FILE)
    if url not in lines:
        lines.append(url)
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
        "stage": "completed",
        "last_published_link": completed_link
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
        search_q = urllib.parse.quote(title[:60])
        res = requests.get(
            f"{WP_URL}/wp-json/wp/v2/posts?search={search_q}&per_page=3&_fields=id,title,link,categories,featured_media",
            headers=WP_HEADERS,
            timeout=10
        )
        if res.status_code == 200:
            clean_target = re.sub(r"\W+", "", title).lower()
            for post in res.json():
                existing_title = BeautifulSoup(post.get("title", {}).get("rendered", ""), "html.parser").get_text()
                clean_existing = re.sub(r"\W+", "", existing_title).lower()
                if clean_target and clean_target == clean_existing:
                    if return_full:
                        return post
                    return post.get("link") or "EXISTS"
    except Exception:
        pass
    return None
INTERNAL_LINKS_CACHE = {}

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
        print(f"تعذر قراءة الخلاصة ({feed_url}): {e}")
        return feedparser.parse(feed_url)

def extract_source_name(entry, final_url):
    known_sources = {
        "bbc": "هيئة الإذاعة البريطانية BBC",
        "cnn": "شبكة CNN",
        "cbsnews": "شبكة CBS News",
        "npr": "إذاعة NPR الأمريكية",
        "time": "مجلة Time",
        "skynews": "سكاي نيوز البريطانية",
        "skysports": "سكاي سبورتس",
        "france24": "فرانس 24 الإنجليزية",
        "aljazeera": "الجزيرة الإنجليزية",
        "abcnews": "شبكة ABC News",
        "theguardian": "صحيفة الغارديان",
        "nytimes": "صحيفة نيويورك تايمز",
        "euronews": "يورونيوز",
        "dw": "دويتشه فيله DW",
        "espn": "شبكة ESPN",
        "variety": "مجلة Variety",
        "people": "مجلة People",
        "sayidaty": "مجلة سيدتي",
        "arabnews": "صحيفة عرب نيوز",
        "youm7": "اليوم السابع",
        "apnews": "وكالة أسوشيتد برس",
        "washingtonpost": "صحيفة واشنطن بوست",
        "independent": "صحيفة إندبندنت البريطانية",
        "middleeasteye": "موقع ميدل إيست آي",
        "al-monitor": "موقع المونيتور",
        "goal": "موقع Goal العالمي",
        "marca": "صحيفة ماركا الإسبانية",
        "hollywoodreporter": "مجلة هوليوود ريبورتر",
        "eonline": "شبكة E! Online",
        "billboard": "مجلة بيلبورد",
        "sciencedaily": "موقع ScienceDaily",
        "howtogeek": "موقع How-To Geek",
        "androidauthority": "موقع Android Authority",
        "harpersbazaar": "مجلة هاربرز بازار",
        "cosmopolitan": "مجلة كوزموبوليتان",
        "justjared": "موقع جست جاريد",
        "cbc": "شبكة CBC News",
        "rfi": "إذاعة فرنسا الدولية RFI",
        "upi": "وكالة يونايتد برس",
        "talksport": "شبكة توك سبورت",
        "cnbc": "شبكة CNBC الاقتصادية",
        "techcrunch": "موقع TechCrunch",
        "theverge": "موقع The Verge",
        "engadget": "موقع Engadget",
        "arstechnica": "موقع Ars Technica",
        "makeuseof": "موقع MakeUseOf",
        "tomsguide": "موقع Tom's Guide",
        "healthline": "موقع Healthline",
        "medicalnewstoday": "موقع Medical News Today",
        "byrdie": "مجلة Byrdie",
        "allure": "مجلة Allure",
        "simplyrecipes": "موقع Simply Recipes",
        "seriouseats": "موقع Serious Eats",
        "delish": "مجلة Delish",
        "foodandwine": "مجلة Food & Wine",
        "apartmenttherapy": "موقع Apartment Therapy",
        "thekitchn": "موقع The Kitchn"
    }
    domain = urllib.parse.urlparse(final_url).netloc.replace("www.", "").lower()
    for key, label in known_sources.items():
        if key in domain:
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
    rules = CATEGORY_KEYWORDS_FILTER.get(category_id)
    if not rules:
        return True, "لا توجد قيود مسبقة"
    combined = f"{title} {text[:1500]}".lower()
    for ex in rules.get("exclude", []):
        if re.search(r"\b" + re.escape(ex.lower()) + r"\b", combined):
            return False, f"تطابق كلمة مستبعدة ({ex})"
    inc = rules.get("include", [])
    if inc and not any(k in combined for k in inc):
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
    api_key=GEMINI_API_KEY,
    http_options={"api_version": "v1beta"}
) if GEMINI_API_KEY else None

GEMINI_MODELS_CHAIN = [
    "gemini-3.5-flash-lite",
    "gemini-2.5-flash",
    "gemini-3-flash-preview"
]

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

def generate_json_with_fallback(prompt, temperature=0.85, top_p=0.95, image_bytes=None, image_mime="image/jpeg"):
    last_err = None
    for model_name in GEMINI_MODELS_CHAIN:
        for attempt in range(2):
            try:
                cfg = types.GenerateContentConfig(
                    response_mime_type="application/json",
                    temperature=temperature,
                    top_p=top_p,
                    max_output_tokens=8192
                )
                if image_bytes:
                    contents = [
                        types.Part.from_bytes(data=image_bytes, mime_type=image_mime),
                        prompt
                    ]
                else:
                    contents = prompt

                response = GEMINI_CLIENT.models.generate_content(
                    model=model_name,
                    contents=contents,
                    config=cfg
                )
                time.sleep(4.5)
                return response.text
            except Exception as e:
                last_err = e
                err_str = str(e)
                if "429" in err_str or "RESOURCE_EXHAUSTED" in err_str:
                    m = re.search(r"retry in ([\d.]+)s", err_str)
                    wait = min(float(m.group(1)) + 2, 65) if m else 25
                    print(f"تجاوز حد الطلبات، انتظار {wait:.0f} ثانية ثم إعادة المحاولة...")
                    time.sleep(wait)
                    continue
                if "503" in err_str or "UNAVAILABLE" in err_str:
                    print(f"النموذج ({model_name}) مزدحم مؤقتاً (محاولة {attempt + 1})...")
                    time.sleep(5)
                    continue
                if "NOT_FOUND" in err_str:
                    break
                raise
    if last_err:
        raise last_err

def rewrite_with_gemini(title, content, style, category_name, category_id=0, source_name="", internal_links="", is_riddle=False, image_bytes=None, image_mime="image/jpeg"):
    chosen_structure = random.choice(NARRATIVE_MODES)
    is_sec1_news = category_id in SEC1_CATEGORY_IDS
    lead_source_rule = (
        f"0. قاعدة إلزامية لأقسام القسم الأول: يجب ذكر اسم المصدر ({source_name}) صراحة داخل الفقرة الأولى أو الثانية بأسلوب صحفي بشري طبيعي نصاً فقط بدون وضع أي رابط أو وسم <a> فوقه (مثل: ووفقاً لتقارير {source_name}، أو بحسب ما نقلته {source_name}، أو أفادت {source_name}...). يُمنع تسليم المقال دون ذكر المصدر داخل المتن.\n"
        if (is_sec1_news and source_name) else ""
    )

    if is_riddle:
        prompt = (
            "أنت كاتب ألغاز واختبارات ذكاء عربي محترف تكتب لموقع (ترندا Buzz).\n"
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
            "    \"html_content\": \"محتوى المقال الكامل المنسق بوسوم <h2> و <p> بأسلوب صحفي طبيعي دون حذف أي جزء من المصدر، مع تضمين عبارة focus_keyword بشكل طبيعي 3 إلى 4 مرات في الفقرة الأولى وفي أحد العناوين الفرعية <h2> وداخل النص\",\n"
            "    \"meta_description\": \"ملخص جذاب للخبر في 135-155 حرفاً يتضمن focus_keyword\",\n"
            "    \"tags\": [\"وسم 1\", \"وسم 2\", \"وسم 3\", \"وسم 4\", \"وسم 5\"],\n"
            "    \"poll_question\": \"سؤال استطلاع رأي قصير مرتبط بالخبر؟\",\n"
            "    \"poll_options\": [\"الخيار الأول\", \"الخيار الثاني\", \"الخيار الثالث\"],\n"
            "    \"image_alt\": \"وصف بصري عربي دقيق لما يظهر في الصورة مع ربطه بعبارة focus_keyword بشكل طبيعي\",\n"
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

    # تعليمات المصدر والروابط الداخلية حسب القسم
    extra_instructions = ""
    if is_sec1_news:
        if source_name:
            extra_instructions += (
                f"14. دمج المصدر داخل المتن (نص فقط بدون رابط): أشر إلى المصدر ({source_name}) بأسلوب صحفي بشري طبيعي داخل الفقرة الأولى أو الثانية "
                f"(مثل: ووفقاً لتقارير {source_name}، أو بحسب ما نقلته {source_name}، أو أفادت {source_name}...) دون تكلف. "
                f"تحذير صارم: اكتب اسم المصدر نصاً عادياً فقط ويُمنع منعاً باتاً وضع أي رابط <a href> فوق اسم المصدر.\n"
            )
    else:
        extra_instructions += (
            "14. ممنوع ذكر اسم المصدر الإخباري نهائياً في هذا القسم، لا في بداية المقال ولا في وسطه ولا في نهايته.\n"
        )

    if internal_links:
        extra_instructions += (
            "15. الروابط الداخلية الذكية: ابحث في قائمة مقالات الموقع التالية عن مقال يرتبط موضوعياً بالموضوع الحالي، "
            "وأدرج رابطاً داخلياً واحداً فقط في الفقرة الثانية أو الثالثة (يُمنع وضعه في الفقرة الأولى) بصيغة "
            "<strong><a href=\"URL\">كلمتين إلى 4 كلمات من سياق الجملة</a></strong>. "
            "تحذير صارم: يُمنع إقحام جملة جديدة خارج موضوع المقال لمجرد وضع رابط، ويُمنع وضع الرابط فوق اسم مصدر، ويجب نسخ الرابط URL حرفياً:\n"
            f"{internal_links}\n"
        )
    prompt = (
        f"أنت صحفي عربي محترف تكتب لموقع (ترندا Buzz) بأسلوب بشري طبيعي، رشيق، وممتع للقارئ.\n"
        f"القسم الحالي: {category_name} (رقم {category_id})\n"
        f"الأسلوب التحريري: {style}\n"
        f"بنية السرد: {chosen_structure}\n\n"

        "### المرحلة 1: الفلترة والرفض الفوري (Skip Rules)\n"
        "افحص النص أولاً؛ إذا انطبق عليه أي شرط من التالي، أرجع الكائن التالي فقط دون أي إضافات: {\"skip\": true}\n"
        "- إذا كان النص عرضاً تجارياً، تخفيضات أسعار، أو قائمة تسوق لمنتجات.\n"
        "- إذا كان الخبر عن متجر أو خدمة محلية في مدينة أمريكية، أو عرف اجتماعي غربي لا يهم القارئ العربي.\n"
        "- إذا كان الخبر عن حياة شخصية أو أخبار فنية لفنان أجنبي مغمور لا يعرفه الجمهور العربي العادي.\n"
        "- إذا كان القسم (تغذية وجمال) وكان المحتوى وصفة طبخ دسمة أو حلويات غير متعلقة بالتغذية الصحية.\n"
        "*(ملاحظة: اقبل المقال فوراً إذا كان عن مشاهير عرب، ترندات عربية، مواقف إنسانية، غرائب، علوم، شروحات تقنية، وصفات طبخ، صحة وتغذية، حيل، موضة، قادة عالميين، نجوم كرة قدم عالميين، أو مشاهير هوليوود الصف الأول)*.\n\n"

        "### المرحلة 2: قواعد التحرير والالتزام بالوقائع\n"
        f"{lead_source_rule}\n"
        "1. **الشمولية وعدم الاختصار:** أعد صياغة النص بأسلوبك الصحفي الخاص بالكامل من أول كلمة لآخر كلمة دون ترجمة حرفية أو حذف أي جزء مهما طال المصدر. انقل جميع الوقائع، الأسماء (السفن، الشركات، الشخصيات)، الأرقام، والتصريحات.\n"
        "2. **الدقة ومنع الهلوسة:** انقل كل رقم وتاريخ واسم كما ورد تماماً دون حسابات جديدة أو تخمين. لا تضف أي معلومة أو رأي أو ردود فعل غير موجودة في المصدر.\n"
        "3. **التعريب الذكي:** عرّب الأسماء الأجنبية بحسب نطقها الصحيح (ويُسمح بالاسم اللاتيني للشركات والسفن والاختصارات الشائعة بين قوسين عند أول ذكر فقط). ترجم المصطلحات بمكافئها العربي مثل: (ranking title = لقب في بطولات التصنيف، chronological age = العمر الزمني، longevity = طول العمر، local time = بتوقيت المدينة المذكورة).\n"
        "4. **البنية والسرد:** ادخل في صلب الموضوع من أول جملة دون مقدمات تعريفية. حاكِ تفاوت أطوال الفقرات في المصدر. إذا خلا المصدر من العناوين الفرعية وكان طويلاً، قسّمه بـ 2 إلى 4 عناوين <h2> غنية بالكلمات المفتاحية. وإذا كان قائمة مرقمة، اسردها بالتسلسل الكامل دون حذف.\n"
        "5. **الاقتباسات والخاتمة:** انسب التصريحات صراحة لأصحابها ولا تقسّم الاقتباس على فقرتين. لا تنقل تشبيهات الكاتب ونكاته الخاصة. أنهِ المقال بآخر معلومة واقعية دون فقرة تلخيصية أو سؤال للقارئ (وإذا كان العنوان سؤالاً، أجب عنه في الخاتمة من واقع المصدر).\n"
        "6. **ممنوعات الأسلوب:** استخدم مفردات صحفية يومية بسيطة. يُمنع منعاً باتاً استخدام صفات المبالغة (مذهلة، فائقة، مثالية، ساحرة، رائدة، متكاملة، جبارة، مبتكرة، استثنائية) أو القوالب الجاهزة (في عالمنا المتسارع، في الختام، خلاصة القول، علاوة على ذلك، تجدر الإشارة إلى، يُعد بمثابة، في ظل التطور، في سياق متصل، مما لا شك فيه).\n"
        f"{extra_instructions}\n\n"

        "### المرحلة 3: تحليل الصورة والتصنيف\n"
        "- **الصورة المرفقة (إن وُجدت):** حدد في `logo_position` مكان أي شعار قناة أو علامة مائية أو شريط نصي مطبوع عليها بدقة من هذه القيم فقط: (\"none\"، \"bottom\"، \"top\"، \"corners\"). صف في `image_alt` ما يظهر فعلاً في الصورة دون تخمين.\n"
        "- **كلمات البحث البصرية:** ادمج وصف الصورة مع موضوع المقال لصياغة `image_query_primary` و `image_query_fallback` بالإنجليزية لجلب صورة بديلة مطابقة. إذا كان الخبر أو الصورة عن شخصية حقيقية معروفة، اجعل `about_person: true` وضع اسمها بالإنجليزية في `image_query_primary`.\n"
        "- **التصنيف:** إذا كان المقال مناسباً للقسم الحالي، أبقِ الرقم في `suggested_category_id`. أما إذا ينتمي بوضوح لقسم آخر، فاختر الرقم الأنسب من: (985: أخبار عاجلة، 128: أخبار دولية، 129: أخبار عربية، 130: رياضة ومباريات، 5: الفن والمشاهير، 986: اقتصاد وأعمال، 987: تكنولوجيا وعلوم، 9: أزياء وموضة، 1: تغذية وجمال، 4: عجائب وغرائب، 6: قصص وحكايات، 2: أفكار وحيل ذكية، 988: شروحات تقنية، 989: الطبخ والوصفات، 123: نصائح ومنوعات).\n\n"

        "### تنسيق المخرجات (JSON فقط)\n"
        "أرجع كائن JSON صالحاً فقط دون أي نص قبله أو بعده، والتزم باستخدام علامات التنصيص المفردة (') داخل النصوص ووسوم HTML لتجنب كسر بنية JSON:\n"
        "{\n"
        "    \"skip\": false,\n"
        f"    \"suggested_category_id\": {category_id},\n"
        "    \"about_person\": false,\n"
        "    \"logo_position\": \"none\",\n"
        "    \"new_title\": \"عنوان عربي جذاب ومباشر يعكس جوهر الخبر (يُفضل بين 48-65 حرفاً) مع الرقم الحقيقي إن وجد\",\n"
        "    \"custom_slug\": \"4-إلى-6-كلمات-عربية-مفتاحية-واضحة-مفصولة-بشرطة\",\n"
        "    \"focus_keyword\": \"عبارة مفتاحية من 3 إلى 4 كلمات من العنوان الجديد\",\n"
        "    \"key_takeaways\": [\"أبرز نقطة أولى لصندوق الملخص أعلى المقال\", \"أبرز نقطة ثانية\", \"أبرز نقطة ثالثة\"],\n"
        "    \"html_content\": \"محتوى المقال الكامل بوسوم <h2> و <p> و <ol>/<ul> بأسلوب صحفي طبيعي دون حذف أي جزء\",\n"
        "    \"meta_description\": \"وصف جذاب لمحركات البحث (يُفضل بين 135-155 حرفاً) يتضمن focus_keyword\",\n"
        "    \"tags\": [\"وسم 1\", \"وسم 2\", \"وسم 3\", \"وسم 4\", \"وسم 5\"],\n"
        "    \"poll_question\": \"سؤال استطلاع رأي قصير مرتبط بالخبر؟\",\n"
        "    \"poll_options\": [\"الخيار الأول\", \"الخيار الثاني\", \"الخيار الثالث\"],\n"
        "    \"image_alt\": \"وصف بصري عربي دقيق لما يظهر في الصورة\",\n"
        "    \"image_query_primary\": \"2-3 concrete English keywords (use 'soccer' instead of 'football', or full English name if about_person is true)\",\n"
        "    \"image_query_fallback\": \"2 broad English keywords for the main topic or country\"\n"
        "}\n\n"
        f"### بيانات الخبر الأصلي:\nالعنوان: {title}\nالنص: {content[:14000]}"
    )
    raw_json = generate_json_with_fallback(prompt, temperature=0.45, top_p=0.95, image_bytes=image_bytes, image_mime=image_mime)
    data = json.loads(raw_json)
    if not data.get("skip"):
        word_cnt = len(re.sub(r"<[^>]+>", " ", data.get("html_content", "")).split())
        src_words = len(content.split())
        if src_words > 500 and word_cnt < int(src_words * 0.55):
            expand_prompt = (
                prompt
                + f"\n\nتنبيه هام: النص الأصلي طويل ({src_words} كلمة) بينما المقال الناتج قصير ({word_cnt} كلمة). "
                "أعد الكتابة مع تضمين كافة فقرات وتفاصيل النصف الثاني من المصدر بالكامل دون اختصار أو حذف."
            )
            data = json.loads(generate_json_with_fallback(expand_prompt, temperature=0.85, top_p=0.95))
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
    return len(re.findall(r"[A-Za-z][A-Za-z0-9'’\-]*", body)) > 40

def proofread_with_gemini(ai_data):
    keys = ("new_title", "html_content", "meta_description", "poll_question")
    try:
        original = {k: ai_data.get(k, "") for k in keys}
        original["key_takeaways"] = ai_data.get("key_takeaways", [])
        prompt = (
            "أنت مدقق لغوي عربي. صحّح فقط الأخطاء الإملائية والنحوية (خاصة تمييز الأعداد مثل: ستة أهداف وليس ستة هدفا)، "
            "وتذكير وتأنيث الضمائر، والكلمات المختلّة أو الدخيلة على السياق.\n"
            "لا تغيّر المعنى ولا الأسماء ولا الأرقام ولا وسوم HTML، ولا تضف أي معلومة.\n"
            "أرجع JSON بالمفاتيح نفسها: new_title و html_content و meta_description و poll_question و key_takeaways.\n\n"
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
        if isinstance(fixed.get("key_takeaways"), list) and len(fixed["key_takeaways"]) == len(original["key_takeaways"]):
            result["key_takeaways"] = [str(item).strip() for item in fixed["key_takeaways"]]

        if has_foreign_letters(result):
            raise ValueError("foreign letters")
        return result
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
    return len(re.findall(r"[A-Za-z][A-Za-z0-9'’\-]*", body)) > 40

def proofread_with_gemini(ai_data):
    keys = ("new_title", "html_content", "meta_description", "poll_question")
    try:
        original = {k: ai_data.get(k, "") for k in keys}
        original["key_takeaways"] = ai_data.get("key_takeaways", [])
        prompt = (
            "أنت مدقق لغوي عربي. صحّح فقط الأخطاء الإملائية والنحوية (خاصة تمييز الأعداد مثل: ستة أهداف وليس ستة هدفا)، "
            "وتذكير وتأنيث الضمائر، والكلمات المختلّة أو الدخيلة على السياق.\n"
            "لا تغيّر المعنى ولا الأسماء ولا الأرقام ولا وسوم HTML، ولا تضف أي معلومة.\n"
            "أرجع JSON بالمفاتيح نفسها: new_title و html_content و meta_description و poll_question و key_takeaways.\n\n"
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
        if isinstance(fixed.get("key_takeaways"), list) and len(fixed["key_takeaways"]) == len(original["key_takeaways"]):
            result["key_takeaways"] = [str(item).strip() for item in fixed["key_takeaways"]]

        if has_foreign_letters(result):
            raise ValueError("foreign letters")
        return result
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
    """توليد رابط دائم من 4 إلى 6 كلمات عربية مفتاحية معبرة عن السياق لجميع الأقسام"""
    raw = (custom_slug or "").replace("-", " ").strip()
    words = [re.sub(r"[^\w\u0600-\u06FF]", "", w) for w in raw.split()]
    words = [w for w in words if len(w) > 1]
    if len(words) < 4 and title:
        stop_words = {"في", "من", "على", "إلى", "عن", "مع", "بعد", "قبل", "خلال", "بين", "هذا", "هذه", "التي", "الذي", "أن", "إن"}
        title_words = [re.sub(r"[^\w\u0600-\u06FF]", "", w) for w in title.split()]
        words = [w for w in title_words if len(w) > 1 and w not in stop_words]
    return "-".join(words[:6])

def validate_and_fix_seo(ai_data):
    title = (ai_data.get("new_title") or "").strip()
    meta = (ai_data.get("meta_description") or "").strip()
    html = (ai_data.get("html_content") or "").strip()
    alt = (ai_data.get("image_alt") or "").strip()

    if len(title) > 75:
        title = title[:73].rsplit(" ", 1)[0].strip()
    ai_data["new_title"] = title

    clean_title_words = [
        re.sub(r"[^\w\u0600-\u06FF]", "", w)
        for w in title.split()
        if re.sub(r"[^\w\u0600-\u06FF]", "", w)
    ]

    ai_kw = (ai_data.get("focus_keyword") or "").strip()
    ai_kw_words = [w for w in ai_kw.split() if len(w) > 1]
    if 2 <= len(ai_kw_words) <= 4:
        kw = " ".join(ai_kw_words)
    elif len(clean_title_words) >= 2:
        kw = f"{clean_title_words[0]} {clean_title_words[1]}"
    else:
        kw = clean_title_words[0] if clean_title_words else ai_kw
    ai_data["focus_keyword"] = kw

    base_slug = build_contextual_slug(ai_data.get("custom_slug", ""), title)
    ai_data["custom_slug"] = base_slug

    if kw and kw not in meta:
        meta = f"{kw}: {meta}"
    if len(meta) > 160:
        meta = meta[:157].rsplit(" ", 1)[0] + "."
    ai_data["meta_description"] = meta.strip()

    ai_data["image_alt"] = alt.strip() if alt else title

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

        # حماية زر كشف الحل في الألغاز من فلتر wpautop في ووردبريس
        final_html = str(soup_split)
        final_html = final_html.replace('<details class="tb-riddle-reveal">', '\n\n<details class="tb-riddle-reveal">\n')
        final_html = final_html.replace('</summary>', '</summary>\n\n')
        final_html = final_html.replace('</details>', '\n</details>\n\n')
        ai_data["html_content"] = final_html

    word_count = len(re.sub(r"<[^>]+>", " ", ai_data["html_content"]).split())
    print(f"فحص جودة المقال: {word_count} كلمة | الكلمة المفتاحية: {ai_data['focus_keyword']} | الرابط: {ai_data['custom_slug']}")
    return ai_data, 80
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

    wiki_url = None
    pixabay_url = None
    pixabay_id = ""

    for q in queries:
        if not wiki_url:
            wiki_url = search_wikimedia_image(q)
        if not wiki_url and use_stock_photo and not pixabay_url:
            pixabay_url, pixabay_id = search_pixabay_image(q, is_sports=is_sports)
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

def download_and_process_image(url, logo_position="none", image_id="", raw_bytes=None):
    if raw_bytes:
        img_data = raw_bytes
    else:
        headers_dl = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"}
        res = requests.get(url, headers=headers_dl, timeout=15)
        res.raise_for_status()
        img_data = res.content

    raw_img = Image.open(BytesIO(img_data)).convert("RGB")

    if raw_img.width < 650 or raw_img.height < 340:
        raise ValueError(f"دقة الصورة منخفضة ({raw_img.width}x{raw_img.height})")

    dhash_val = compute_dhash(raw_img)
    if is_visual_duplicate(dhash_val, threshold=12, min_days=14):
        raise ValueError("صورة متشابهة بصرياً مع صورة منشورة خلال آخر 14 يوماً")

    w, h = raw_img.size
    pos = (logo_position or "none").lower().strip()
    if pos == "bottom":
        print("تم رصد شعار/نص في أسفل الصورة: جاري القص من الأسفل فقط...")
        raw_img = raw_img.crop((0, 0, w, int(h * 0.88)))
    elif pos == "top":
        print("تم رصد شعار/نص في أعلى الصورة: جاري القص من الأعلى فقط...")
        raw_img = raw_img.crop((0, int(h * 0.12), w, h))
    elif pos == "corners":
        print("تم رصد شعار في الزوايا: جاري عمل زوم 11% لإزالة الشعار...")
        raw_img = raw_img.crop((int(w * 0.11), int(h * 0.11), int(w * 0.89), int(h * 0.89)))

    img = ImageOps.fit(raw_img, (1200, 675), method=Image.Resampling.LANCZOS, centering=(0.5, 0.22))
    img = ImageEnhance.Contrast(img).enhance(1.03)
    save_image_hash(dhash_val, url, image_id=image_id)
    return img

def prepare_and_upload_image(orig_image_url, alt_text, ai_data=None, use_stock_photo=True, is_sports=False, preloaded_bytes=None, pixabay_url=None, wiki_url=None, pixabay_id=""):
    try:
        img = None

        if orig_image_url and not is_bad_logo_url(orig_image_url) and not is_image_used(orig_image_url):
            try:
                logo_pos = ai_data.get("logo_position", "none") if ai_data else "none"
                print(f"الترتيب 1: جاري معالجة صورة المصدر الأصلية (حالة الشعار: {logo_pos})...")
                img = download_and_process_image(orig_image_url, logo_position=logo_pos, raw_bytes=preloaded_bytes)
                save_used_image(orig_image_url)
            except Exception as e:
                print(f"تخطي صورة المصدر ({e})، الانتقال للخيارات الاحتياطية...")

        if img is None:
            if not pixabay_url and not wiki_url and ai_data:
                pixabay_url, pixabay_id, wiki_url = find_candidate_images(ai_data, use_stock_photo, is_sports=is_sports)

            fallback_sources = [("wiki", wiki_url, ""), ("pixabay", pixabay_url, pixabay_id)]

            for src_type, src_url, src_id in fallback_sources:
                if img is None and src_url:
                    try:
                        label = "Wikimedia Commons" if src_type == "wiki" else "Pixabay"
                        print(f"الترتيب 2: جاري معالجة صورة بديلة نظيفة من {label}...")
                        img = download_and_process_image(src_url, logo_position="none", image_id=src_id)
                        save_used_image(src_url, image_id=src_id)
                    except Exception as e:
                        print(f"تخطي صورة {src_type}: {e}")

        if img is None:
            print("الترتيب 3: توليد الغلاف الرسمي كخيار أخير...")
            img = generate_brand_cover()

        webp_io = BytesIO()
        img.save(webp_io, format="WEBP", quality=80)
        webp_data = webp_io.getvalue()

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
    """بناء مربع النقاط التلخيصية الأنيق في بداية المقال لجميع التصنيفات باستثناء الألغاز"""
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

def inject_fallback_internal_link(soup, category_id, current_title, forbidden_anchors=None):
    """حقن رابط داخلي برمجياً من الذاكرة المؤقتة للقسمين الأول والثاني مع تجنب الفقرة الأولى وأسماء المصادر"""
    if category_id == PUZZLE_CATEGORY_ID or not WP_URL:
        return
    forbidden = forbidden_anchors or set()
    try:
        cached_posts = fetch_cached_category_posts(category_id, limit=50)
        if not cached_posts:
            return

        stop_words = {"في", "من", "على", "إلى", "عن", "مع", "بعد", "قبل", "خلال", "بين", "هذا", "هذه", "التي", "الذي", "أن", "إن", "حول", "ضد", "أمام", "وسط"}
        paragraphs = soup.find_all("p")
        if len(paragraphs) < 2:
            return
        target_paragraphs = paragraphs[1:]

        for old_title, old_link in cached_posts:
            if not old_title or not old_link or old_title == current_title:
                continue

            keywords = [w for w in re.sub(r"[^\w\u0600-\u06FF\s]", "", old_title).split() if len(w) >= 4 and w not in stop_words]
            for i in range(len(keywords) - 1):
                phrase = f"{keywords[i]} {keywords[i+1]}"
                if any(fa in phrase.lower() for fa in forbidden):
                    continue

                for p in target_paragraphs:
                    if p.find("a") or p.find_parent("details"):
                        continue
                    if phrase in p.get_text():
                        new_html = str(p).replace(phrase, f'<strong><a href="{old_link}">{phrase}</a></strong>', 1)
                        p.replace_with(BeautifulSoup(new_html, "html.parser"))
                        print(f"تم حقن رابط داخلي برمجياً من الكاش بنجاح: ({phrase}) -> {old_link}")
                        return
    except Exception as e:
        print(f"ملاحظة عند الحقن البرمجي للرابط: {e}")
def publish_to_wordpress(ai_data, category_id, media_id, tag_ids, source_name, final_url="", cat_changed=False):
    existing_link = check_duplicate_post_in_wp(ai_data["new_title"])
    if existing_link:
        print(f"تم اكتشاف المقال منشوراً مسبقاً في ووردبريس، تخطي النشر المكرر: {existing_link}")
        return existing_link

    post_endpoint = f"{WP_URL}/wp-json/wp/v2/posts"

    # فلتر حماية الروابط الداخلية وحظر وضع أي رابط فوق اسم المصدر
    if ai_data.get("html_content"):
        soup_links = BeautifulSoup(ai_data["html_content"], "html.parser")
        forbidden_anchors = {
            "bbc", "بي بي سي", "هيئة الإذاعة البريطانية", "cnn", "سي إن إن",
            "cbsnews", "cbs news", "شبكة cbs", "npr", "إذاعة npr", "time", "مجلة time", "تايم",
            "الجزيرة", "الجزيرة الإنجليزية", "فرانس 24", "فرانس 24 الإنجليزية",
            "سكاي نيوز", "سكاي نيوز البريطانية", "سكاي سبورتس",
            "الغارديان", "صحيفة الغارديان", "نيويورك تايمز", "صحيفة نيويورك تايمز",
            "واشنطن بوست", "إندبندنت", "أسوشيتد برس", "ميدل إيست آي", "المونيتور",
            "ماركا", "هوليوود ريبورتر", "بيلبورد", "هاربرز بازار", "كوزموبوليتان",
            "يورونيوز", "دويتشه فيله", "dw", "espn", "goal",
            "variety", "people", "سيدتي", "عرب نيوز", "اليوم السابع",
            "abcnews", "abc news", "إيه بي سي نيوز", "شبكة إيه بي سي نيوز",
            "هنا", "هذا الرابط", "المصدر",
            "justjared", "جست جاريد", "موقع جست جاريد", "شبكة إعلامية بارزة",
            "cbc", "rfi", "upi", "يونايتد برس", "توك سبورت", "إذاعة فرنسا الدولية",
            "cnbc", "techcrunch", "theverge", "the verge", "engadget", "arstechnica", "ars technica",
            "makeuseof", "tomsguide", "tom's guide", "healthline", "medicalnewstoday",
            "byrdie", "allure", "simplyrecipes", "seriouseats", "delish", "foodandwine",
            "apartmenttherapy", "thekitchn", "goodhousekeeping", "realsimple", "odditycentral", "livescience"
        }
        if source_name:
            forbidden_anchors.add(source_name.lower())

        def remove_link_and_bold(tag):
            parent_strong = tag.find_parent("strong")
            tag.unwrap()
            if parent_strong and not parent_strong.find("a"):
                parent_strong.unwrap()

        site_domain = urllib.parse.urlparse(WP_URL).netloc.replace("www.", "").lower().strip() if WP_URL else ""
        valid_links_count = 0

        for a_tag in soup_links.find_all("a"):
            href = (a_tag.get("href") or "").strip()
            anchor_txt = a_tag.get_text().strip()
            anchor_low = anchor_txt.lower()
            words_cnt = len(anchor_txt.split())
            link_domain = urllib.parse.urlparse(href).netloc.replace("www.", "").lower().strip()

            if any(fa in anchor_low for fa in forbidden_anchors) or words_cnt < 2 or words_cnt > 6:
                remove_link_and_bold(a_tag)
                continue

            parsed_path = urllib.parse.urlparse(href).path.strip("/")
            is_same_site = (not link_domain) or (site_domain and (site_domain in link_domain or link_domain in site_domain))
            if cat_changed or not parsed_path or not is_same_site or valid_links_count >= 1:
                remove_link_and_bold(a_tag)
                continue

            if not a_tag.find_parent("strong") and not a_tag.find("strong"):
                strong_tag = soup_links.new_tag("strong")
                a_tag.wrap(strong_tag)

            valid_links_count += 1

        if valid_links_count == 0 and category_id != PUZZLE_CATEGORY_ID:
            inject_fallback_internal_link(soup_links, category_id, ai_data["new_title"], forbidden_anchors)

        # تغليظ أول ظهور لاسم المصدر داخل المتن لأقسام القسم الأول فقط (نص فقط بدون أي رابط)
        if category_id in SEC1_CATEGORY_IDS and source_name:
            for p in soup_links.find_all("p"):
                if source_name in p.get_text():
                    already_bold = any(source_name in s.get_text() for s in p.find_all("strong"))
                    if not already_bold:
                        p_html = str(p).replace(source_name, f"<strong>{source_name}</strong>", 1)
                        p.replace_with(BeautifulSoup(p_html, "html.parser"))
                    break

        ai_data["html_content"] = str(soup_links)

    # 1. إضافة مربع النقاط التلخيصية في بداية المقال
    takeaways_html = build_takeaways_box_html(ai_data, category_id)
    content_html = takeaways_html + ai_data["html_content"]

    # 2. إضافة سطر المصدر السفلي لأقسام القسم الأول فقط وحذفه تماماً من القسم الثاني
    if category_id in SEC1_CATEGORY_IDS and source_name:
        cat_obj = next((c for c in CATEGORIES_CONFIG if c["id"] == category_id), None)
        cat_link_html = ""
        if cat_obj and WP_URL:
            cat_slug_url = f"{WP_URL}/?cat={category_id}"
            cat_link_html = f' | قسم : {cat_obj["name"]}'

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
            poll_payload = json.dumps({
                "question": str(ai_data["poll_question"]).strip(),
                "options": opts
            }, ensure_ascii=False)

    final_slug = ai_data.get("custom_slug") or build_contextual_slug("", ai_data["new_title"])

    payload = {
        "title": ai_data["new_title"],
        "slug": final_slug,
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
        post_data = res.json()
        post_id = post_data.get("id")
        post_link = post_data.get("link")
        if post_id and (post_data.get("categories") != [category_id] or (media_id and media_id != "AUTH_ERROR" and post_data.get("featured_media") != media_id)):
            fix_payload = {"categories": [category_id]}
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
            fix_payload = {"categories": [category_id], "tags": tag_ids}
            if media_id and media_id != "AUTH_ERROR":
                fix_payload["featured_media"] = media_id
            try:
                requests.post(f"{post_endpoint}/{post_id}", headers=WP_HEADERS, json=fix_payload, auth=(WP_USER, WP_APP_PASS), timeout=15)
            except Exception:
                pass
            confirmed_link = confirmed_post.get("link") or f"{WP_URL}/?p={post_id}"
            print(f"تم التأكد من وصول المقال وتأكيد ربط الصورة والتصنيف بنجاح: {confirmed_link}")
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
    if category_id not in (985, 128, 129):
        return category_id
    combined = f"{title} {text[:1200]}".lower()
    arab_countries = [
        "egypt", "saudi", "uae", "emirates", "qatar", "kuwait", "bahrain", "oman",
        "jordan", "lebanon", "beirut", "syria", "damascus", "iraq", "baghdad",
        "palestine", "gaza", "yemen", "morocco", "algeria", "tunisia", "libya", "sudan", "arab",
        "مصر", "القاهرة", "السعودية", "الرياض", "الإمارات", "أبوظبي", "دبي",
        "قطر", "الدوحة", "الكويت", "البحرين", "عمان", "مسقط",
        "الأردن", "عمّان", "لبنان", "بيروت", "سوريا", "دمشق", "العراق", "بغداد",
        "فلسطين", "غزة", "القدس", "اليمن", "صنعاء", "عدن",
        "المغرب", "الرباط", "الجزائر", "تونس", "ليبيا", "طرابلس", "السودان", "الخرطوم", "عربي", "العرب"
    ]
    has_arab_topic = any(c in combined for c in arab_countries)

    if category_id == 129 and not has_arab_topic:
        print("توجيه ذكي: الخبر دولي عام، سيتم نشره في قسم (أخبار دولية) بدلاً من (أخبار عربية).")
        return 128
    if category_id == 128 and has_arab_topic:
        print("توجيه ذكي: الخبر يخص دولة عربية، سيتم نشره في قسم (أخبار عربية) بدلاً من (أخبار دولية).")
        return 129
    return category_id

MANUAL_SKIP_CATS = {11}
IS_MANUAL_RUN = os.environ.get("GITHUB_EVENT_NAME", "") == "workflow_dispatch"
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

    if IS_MANUAL_RUN and not target_cat:
        categories_to_check = [(i, c) for i, c in categories_to_check if c["id"] not in MANUAL_SKIP_CATS]
        print("تشغيل يدوي: تم استثناء الأقسام الخاصة من هذه الدورة، ولن تتحرك الدورة التلقائية.")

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
                    category_id=11,
                    is_riddle=True
                )
                update_pipeline_state("rewritten", title=ai_data.get("new_title", ""))
                ai_data = proofread_with_gemini(ai_data)
                ai_data, _ = validate_and_fix_seo(ai_data)
                update_pipeline_state("validated", ai_data=ai_data, source_name="", use_stock_photo=True)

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
                if not target_cat and not IS_MANUAL_RUN:
                    save_next_category_index((current_idx + 1) % len(CATEGORIES_CONFIG))
                clear_pipeline_state(completed_link=post_link)
                print(f"تم نشر اللغز/الاختبار بنجاح! الرابط: {post_link}")
                return
            except Exception as e:
                print(f"تعذر توليد اللغز: {e}")
                continue
        for feed_url in category["feeds"]:
            feed = parse_rss_safely(feed_url)
            for entry in feed.entries[:3]:
                link = entry.get("link", "").strip()
                entry_title = entry.get("title", "").strip()
                if not link or link in posted_urls:
                    continue
                if looks_like_deal(link, entry_title):
                    save_posted_url(link)
                    continue
                if re.search(r"(^live[:\s]|recap|live blog|live-blog|liveblog|/live/)", (entry_title + " " + link).lower()):
                    save_posted_url(link)
                    continue

                print(f"فحص مقال مرشح: {entry_title}")
                try:
                    update_pipeline_state("found", url=link, title=entry_title, category_id=category["id"], category=category["name"])
                    raw_text, final_url, orig_image_url = fetch_article_data(link, entry.get("summary", ""))
                    if looks_like_deal(final_url, entry_title, raw_text):
                        print("تم تخطي المقال لأنه عرض تجاري أو تخفيضات.")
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
                    internal_links_text = get_related_internal_links(category["id"]) if category["id"] != PUZZLE_CATEGORY_ID else ""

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
                        image_mime=vision_mime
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
                            image_mime=vision_mime
                        )

                    if not ai_data.get("skip") and has_foreign_letters(ai_data):
                        print("بقيت حروف غير عربية، تم تخطي المقال وحفظه لمنع التكرار.")
                        save_posted_url(link)
                        continue

                    if ai_data.get("skip"):
                        print("تم تخطي المقال لعدم ملاءمته للجمهور العربي.")
                        save_posted_url(link)
                        continue
                    update_pipeline_state("rewritten", title=ai_data.get("new_title", ""))

                    print("جاري التدقيق اللغوي وتنوع البنية وضبط السيو...")
                    ai_data = proofread_with_gemini(ai_data)
                    if not validate_structure_and_style(ai_data.get("html_content", "")):
                        print("تنبيه: البنية أقل تنوعاً من المطلوب، سيستمر النشر مع التحسين التلقائي.")
                    ai_data, seo_score = validate_and_fix_seo(ai_data)

                    update_pipeline_state(
                        "validated",
                        ai_data=ai_data,
                        source_name=source_name,
                        final_url=final_url,
                        use_stock_photo=category.get("use_stock_photo", True)
                    )

                    print("جاري تجهيز الصورة بمقاس 1200x675 بصيغة WebP (الأولوية لصورة المصدر)...")
                    img_alt = ai_data.get("image_alt") or ai_data["new_title"]
                    media_id = prepare_and_upload_image(
                        orig_image_url=orig_image_url,
                        alt_text=img_alt,
                        ai_data=ai_data,
                        use_stock_photo=category.get("use_stock_photo", True),
                        is_sports=(category["id"] == 130),
                        preloaded_bytes=vision_bytes
                    )
                    if media_id == "AUTH_ERROR":
                        return
                    update_pipeline_state("image_ready", media_id=media_id)

                    update_pipeline_state("publishing")
                    print("جاري إنشاء وربط الوسوم (Tags)...")
                    tag_ids = get_or_create_tags(ai_data.get("tags", []))

                    print("جاري نشر المقال مباشرة مع بيانات السيو والرابط الدائم...")
                    valid_cat_ids = {c["id"] for c in CATEGORIES_CONFIG if c["id"] != 11}
                    ai_suggested_cat = ai_data.get("suggested_category_id")
                    if isinstance(ai_suggested_cat, int) and ai_suggested_cat in valid_cat_ids and ai_suggested_cat != category["id"]:
                        new_cat_name = next((c["name"] for c in CATEGORIES_CONFIG if c["id"] == ai_suggested_cat), "")
                        print(f"تصنيف ذكي من Gemini: نقل المقال من ({category['name']}) إلى ({new_cat_name}) لتطابق الموضوع.")
                        final_cat_id = ai_suggested_cat
                    else:
                        final_cat_id = resolve_final_category(category["id"], ai_data["new_title"], ai_data["html_content"])

                    cat_was_changed = (final_cat_id != category["id"])
                    post_link = publish_to_wordpress(ai_data, final_cat_id, media_id, tag_ids, source_name, final_url, cat_changed=cat_was_changed)
                    save_posted_url(link)
                    print(f"رابط المصدر للمراجعة: {final_url}")
                    if not target_cat and not IS_MANUAL_RUN:
                        save_next_category_index((current_idx + 1) % len(CATEGORIES_CONFIG))
                    clear_pipeline_state(completed_link=post_link)
                    print(f"تم النشر بنجاح! الرابط: {post_link}")
                    return

                except Exception as e:
                    print(f"حدث خطأ أثناء معالجة المقال ({link}): {e}")
                    if "401" in str(e):
                        return
                    if "429" in str(e) or "RESOURCE_EXHAUSTED" in str(e):
                        print("حصة Gemini مستنفدة، يتوقف البوت وتُعاد المحاولة في الدورة القادمة.")
                        return
                    time.sleep(1)
                    continue
    print("لم يتم العثور على مقالات مناسبة في هذه الدورة.")

if __name__ == "__main__":
    main()
