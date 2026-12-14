import os
import json
import time
from io import BytesIO
import feedparser
import requests
from bs4 import BeautifulSoup
from PIL import Image, ImageEnhance, ImageOps
from google import genai
from google.genai import types

GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY", "").strip()
WP_URL = os.environ.get("WP_URL", "").strip().rstrip("/")
WP_USER = os.environ.get("WP_USER", "").strip()
WP_APP_PASS = os.environ.get("WP_APP_PASS", "").replace(" ", "").strip()

POSTED_FILE = "posted.txt"
STATE_FILE = "state.txt"

def make_url(domain, path):
    clean_domain = domain.replace("https://", "").replace("http://", "").strip("/")
    return f"https://{clean_domain}{path}"

CATEGORIES_CONFIG = [
    {
        "name": "ترند الآن",
        "id": 1,
        "feeds": [
            make_url("https://google.com", "/rss/search?q=ترند+السوشيال+ميديا+OR+تصدر+الترند&hl=ar&gl=EG&ceid=EG:ar"),
            make_url("https://google.com", "/rss/search?q=تونس+OR+المغرب+OR+السعودية+ترند&hl=ar&gl=TN&ceid=TN:ar"),
            make_url("boredpanda.com", "/feed/"),
            make_url("upworthy.com", "/feeds/feed.rss")
        ],
        "style": "أسلوب صحفي سريع ومباشر ومشوق يلائم الذوق العربي، يبدأ بجذب الانتباه ويلخص القصة الرائجة ولماذا يتحدث عنها الجمهور."
    },
    {
        "name": "المشاهير والنجوم",
        "id": 5,
        "feeds": [
            make_url("https://google.com", "/rss/search?q=أخبار+الفن+والمشاهير+العرب&hl=ar&gl=EG&ceid=EG:ar"),
            make_url("https://google.com", "/rss/search?q=نجوم+الفن+العرب+OR+دراما+عربية&hl=ar&gl=LB&ceid=LB:ar"),
            make_url("people.com", "/feed/"),
            make_url("variety.com", "/feed/")
        ],
        "style": "أسلوب مجلات الفن والمنوعات العربية الجذاب، مع التركيز على الكواليس والتفاصيل المثيرة للاهتمام بأسلوب راقٍ."
    },
    {
        "name": "عجائب وغرائب",
        "id": 4,
        "feeds": [
            make_url("odditycentral.com", "/feed"),
            make_url("livescience.com", "/feeds/all"),
            make_url("atlasobscura.com", "/feeds/latest")
        ],
        "style": "أسلوب مشوق يثير الفضول، يبدأ بحقيقة مدهشة ويقسم المعلومات إلى فقرات وعناوين فرعية شيقة."
    },
    {
        "name": "قصص وحكايات",
        "id": 6,
        "feeds": [
            make_url("rd.com", "/feed/"),
            make_url("reddit.com", "/r/HumansBeingBros/top/.rss?t=day")
        ],
        "style": "أسلوب سردي درامي وإنساني يجذب القارئ عاطفياً من السطر الأول حتى النهاية."
    },
    {
        "name": "حيل ذكية",
        "id": 2,
        "feeds": [
            make_url("lifehacker.com", "/feed/rss"),
            make_url("makeuseof.com", "/feed/"),
            make_url("wikihow.com", "/feed.rss")
        ],
        "style": "أسلوب عملي منظم يعتمد على خطوات مرقمة واضحة ونصائح سريعة قابلة للتطبيق فوراً."
    },
    {
        "name": "اختبارات وألغاز",
        "id": 11,
        "feeds": [
            make_url("reddit.com", "/r/riddles/top/.rss?t=day"),
            make_url("mentalfloss.com", "/feed")
        ],
        "style": "أسلوب تفاعلي يخاطب القارئ مباشرة ويتحداه للتفكير، مع وضع الحل أو التفسير في نهاية المقال."
    },
    {
        "name": "أزياء وموضة",
        "id": 9,
        "feeds": [
            make_url("vogue.com", "/feed/rss"),
            make_url("elle.com", "/rss/all.xml/"),
            make_url("whowhatwear.com", "/rss")
        ],
        "style": "أسلوب أنيق وعصري يقدم نصائح تنسيق الملابس والجمال واللايف ستايل بلغة راقية ومُلهمة."
    }
]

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

def fetch_article_data(url, summary):
    headers = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"}
    image_url = None
    full_text = ""
    try:
        res = requests.get(url, headers=headers, timeout=15, allow_redirects=True)
        soup = BeautifulSoup(res.text, "html.parser")
        og_img = soup.find("meta", property="og:image")
        if og_img and og_img.get("content"):
            candidate = og_img["content"]
            if "googleusercontent.com" not in candidate and "gstatic.com" not in candidate:
                image_url = candidate
        paragraphs = [p.get_text().strip() for p in soup.find_all("p") if len(p.get_text().strip()) > 40]
        full_text = "\n".join(paragraphs[:15])
    except Exception as e:
        print(f"ملاحظة عند جلب الصفحة: {e}")
    if len(full_text) < 250:
        full_text = BeautifulSoup(summary, "html.parser").get_text()
    return full_text, image_url
import os
import json
import time
from io import BytesIO
import feedparser
import requests
from bs4 import BeautifulSoup
from PIL import Image, ImageEnhance, ImageOps
from google import genai
from google.genai import types

GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY", "").strip()
WP_URL = os.environ.get("WP_URL", "").strip().rstrip("/")
WP_USER = os.environ.get("WP_USER", "").strip()
WP_APP_PASS = os.environ.get("WP_APP_PASS", "").replace(" ", "").strip()

POSTED_FILE = "posted.txt"
STATE_FILE = "state.txt"

def make_url(domain, path):
    clean_domain = domain.replace("https://", "").replace("http://", "").strip("/")
    return f"https://{clean_domain}{path}"

CATEGORIES_CONFIG = [
    {
        "name": "ترند الآن",
        "id": 1,
        "feeds": [
            make_url("https://google.com", "/rss/search?q=ترند+السوشيال+ميديا+OR+تصدر+الترند&hl=ar&gl=EG&ceid=EG:ar"),
            make_url("https://google.com", "/rss/search?q=تونس+OR+المغرب+OR+السعودية+ترند&hl=ar&gl=TN&ceid=TN:ar"),
            make_url("boredpanda.com", "/feed/"),
            make_url("upworthy.com", "/feeds/feed.rss")
        ],
        "style": "أسلوب صحفي سريع ومباشر ومشوق يلائم الذوق العربي، يبدأ بجذب الانتباه ويلخص القصة الرائجة ولماذا يتحدث عنها الجمهور."
    },
    {
        "name": "المشاهير والنجوم",
        "id": 5,
        "feeds": [
            make_url("https://google.com", "/rss/search?q=أخبار+الفن+والمشاهير+العرب&hl=ar&gl=EG&ceid=EG:ar"),
            make_url("https://google.com", "/rss/search?q=نجوم+الفن+العرب+OR+دراما+عربية&hl=ar&gl=LB&ceid=LB:ar"),
            make_url("people.com", "/feed/"),
            make_url("variety.com", "/feed/")
        ],
        "style": "أسلوب مجلات الفن والمنوعات العربية الجذاب، مع التركيز على الكواليس والتفاصيل المثيرة للاهتمام بأسلوب راقٍ."
    },
    {
        "name": "عجائب وغرائب",
        "id": 4,
        "feeds": [
            make_url("odditycentral.com", "/feed"),
            make_url("livescience.com", "/feeds/all"),
            make_url("atlasobscura.com", "/feeds/latest")
        ],
        "style": "أسلوب مشوق يثير الفضول، يبدأ بحقيقة مدهشة ويقسم المعلومات إلى فقرات وعناوين فرعية شيقة."
    },
    {
        "name": "قصص وحكايات",
        "id": 6,
        "feeds": [
            make_url("rd.com", "/feed/"),
            make_url("reddit.com", "/r/HumansBeingBros/top/.rss?t=day")
        ],
        "style": "أسلوب سردي درامي وإنساني يجذب القارئ عاطفياً من السطر الأول حتى النهاية."
    },
    {
        "name": "حيل ذكية",
        "id": 2,
        "feeds": [
            make_url("lifehacker.com", "/feed/rss"),
            make_url("makeuseof.com", "/feed/"),
            make_url("wikihow.com", "/feed.rss")
        ],
        "style": "أسلوب عملي منظم يعتمد على خطوات مرقمة واضحة ونصائح سريعة قابلة للتطبيق فوراً."
    },
    {
        "name": "اختبارات وألغاز",
        "id": 11,
        "feeds": [
            make_url("reddit.com", "/r/riddles/top/.rss?t=day"),
            make_url("mentalfloss.com", "/feed")
        ],
        "style": "أسلوب تفاعلي يخاطب القارئ مباشرة ويتحداه للتفكير، مع وضع الحل أو التفسير في نهاية المقال."
    },
    {
        "name": "أزياء وموضة",
        "id": 9,
        "feeds": [
            make_url("vogue.com", "/feed/rss"),
            make_url("elle.com", "/rss/all.xml/"),
            make_url("whowhatwear.com", "/rss")
        ],
        "style": "أسلوب أنيق وعصري يقدم نصائح تنسيق الملابس والجمال واللايف ستايل بلغة راقية ومُلهمة."
    }
]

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

def fetch_article_data(url, summary):
    headers = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"}
    image_url = None
    full_text = ""
    try:
        res = requests.get(url, headers=headers, timeout=15, allow_redirects=True)
        soup = BeautifulSoup(res.text, "html.parser")
        og_img = soup.find("meta", property="og:image")
        if og_img and og_img.get("content"):
            candidate = og_img["content"]
            if "googleusercontent.com" not in candidate and "gstatic.com" not in candidate:
                image_url = candidate
        paragraphs = [p.get_text().strip() for p in soup.find_all("p") if len(p.get_text().strip()) > 40]
        full_text = "\n".join(paragraphs[:15])
    except Exception as e:
        print(f"ملاحظة عند جلب الصفحة: {e}")
    if len(full_text) < 250:
        full_text = BeautifulSoup(summary, "html.parser").get_text()
    return full_text, image_url
