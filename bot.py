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
            make_url("boredpanda.com", "/feed/"),
            make_url("upworthy.com", "/feeds/feed.rss"),
            make_url("buzzfeed.com", "/index.xml")
        ],
        "style": "أسلوب صحفي سريع ومباشر ومشوق، يبدأ بجذب الانتباه ويلخص القصة الرائجة ولماذا يتحدث عنها الجميع."
    },
    {
        "name": "المشاهير والنجوم",
        "id": 5,
        "feeds": [
            make_url("eonline.com", "/syndication/feeds/rssfeeds/topstories.xml"),
            make_url("people.com", "/feed/"),
            make_url("https://google.com", "/rss/search?q=أخبار+المشاهير+والفن&hl=ar&gl=EG&ceid=EG:ar")
        ],
        "style": "أسلوب مجلات الفن والمنوعات الجذاب، مع التركيز على الكواليس والتفاصيل المثيرة للاهتمام بأسلوب راقٍ."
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
        res = requests.get(url, headers=headers, timeout=15)
        soup = BeautifulSoup(res.text, "html.parser")
        og_img = soup.find("meta", property="og:image")
        if og_img and og_img.get("content"):
            image_url = og_img["content"]
        paragraphs = [p.get_text().strip() for p in soup.find_all("p") if len(p.get_text().strip()) > 40]
        full_text = "\n".join(paragraphs[:15])
    except Exception as e:
        print(f"ملاحظة عند جلب الصفحة: {e}")
    if len(full_text) < 250:
        full_text = BeautifulSoup(summary, "html.parser").get_text()
    return full_text, image_url
def rewrite_with_gemini(title, content, style):
    client = genai.Client(api_key=GEMINI_API_KEY)
    prompt = f"""
    أنت رئيس تحرير ومدقق لغوي في موقع فيروسي عربي مشهور (ترندا Buzz).
    المطلوب: اقرأ الخبر التالي، افهم فكرته، وأعد صياغته بالكامل بأسلوبك ككاتب محترف (وليس ترجمة حرفية).
    
    الأسلوب المطلوب لهذا القسم: {style}
    
    الشروط الإلزامية:
    1. اكتب عنواناً عربياً مشوقاً وجذاباً يثير الفضول للنقر ومهيأ للظهور في Google Discover (بدون تضليل).
    2. اجعل المقال غنياً ومفيداً بطول يتراوح بين 450 إلى 650 كلمة.
    3. قسّم المقال إلى فقرات قصيرة باستخدام وسوم HTML (<p>) وعناوين فرعية (<h2>).
    4. أضف في نهاية المقال فقرة قصيرة بعنوان <h2>أسئلة شائعة حول الموضوع</h2> تحتوي على سؤالين وإجابتيهما لزيادة قوة السيو.
    5. استخرج كلمة مفتاحية رئيسية (Focus Keyword) من كلمتين إلى 4 كلمات، واكتب وصف ميتا (Meta Description) مشوقاً بطول 140 إلى 155 حرفاً يتضمن الكلمة المفتاحية.
    6. قم بمراجعة لغوية وإملائية دقيقة جداً للنص بالكامل للتأكد من خلوه تماماً من الكلمات المكررة بالخطأ أو الركاكة.

    أرجع النتيجة بصيغة JSON فقط بهذا الهيكل الدقيق:
    {{
        "new_title": "العنوان العربي الجديد",
        "html_content": "محتوى المقال المنسق بوسوم HTML",
        "focus_keyword": "الكلمة المفتاحية الرئيسية",
        "meta_description": "وصف الميتا الجذاب لمحركات البحث"
    }}

    الخبر الأصلي:
    العنوان: {title}
    النص: {content[:4000]}
    """
    response = client.models.generate_content(
        model="gemini-3.5-flash-lite",
        contents=prompt,
        config=types.GenerateContentConfig(
            response_mime_type="application/json",
            temperature=0.65
        )
    )
    return json.loads(response.text)

def upload_image_to_wp(image_url, alt_text):
    if not image_url:
        return None
    try:
        headers_dl = {"User-Agent": "Mozilla/5.0"}
        res = requests.get(image_url, headers=headers_dl, timeout=20)
        res.raise_for_status()
        img = Image.open(BytesIO(res.content)).convert("RGB")
        
        w, h = img.size
        crop_x = int(w * 0.05)
        crop_y = int(h * 0.05)
        img = img.crop((crop_x, crop_y, w - crop_x, h - crop_y))
        
        img = ImageOps.fit(img, (1200, 675), method=Image.Resampling.LANCZOS, centering=(0.5, 0.35))
        img = ImageEnhance.Contrast(img).enhance(1.04)
        img = ImageEnhance.Sharpness(img).enhance(1.05)
        
        webp_io = BytesIO()
        img.save(webp_io, format="WEBP", quality=84)
        webp_data = webp_io.getvalue()
        
        media_endpoint = f"{WP_URL}/wp-json/wp/v2/media"
        headers_wp = {
            "Content-Disposition": f'attachment; filename="trendabuzz-{int(time.time())}.webp"',
            "Content-Type": "image/webp"
        }
        wp_res = requests.post(
            media_endpoint,
            headers=headers_wp,
            data=webp_data,
            auth=(WP_USER, WP_APP_PASS),
            timeout=30
        )
        if wp_res.status_code == 401:
            print("خطأ 401: تأكد من اسم المستخدم وكلمة مرور التطبيقات في ووردبريس!")
            return "AUTH_ERROR"
        wp_res.raise_for_status()
        media_id = wp_res.json().get("id")
        
        if media_id and alt_text:
            requests.post(
                f"{media_endpoint}/{media_id}",
                json={"alt_text": alt_text, "title": alt_text},
                auth=(WP_USER, WP_APP_PASS),
                timeout=15
            )
        return media_id
    except Exception as e:
        print(f"تعذر رفع الصورة: {e}")
        return None

def publish_to_wordpress(ai_data, category_id, media_id):
    post_endpoint = f"{WP_URL}/wp-json/wp/v2/posts"
    payload = {
        "title": ai_data["new_title"],
        "content": ai_data["html_content"],
        "excerpt": ai_data.get("meta_description", ""),
        "status": "publish",
        "categories": [category_id],
        "meta": {
            "rank_math_focus_keyword": ai_data.get("focus_keyword", ""),
            "rank_math_description": ai_data.get("meta_description", "")
        }
    }
    if media_id and media_id != "AUTH_ERROR":
        payload["featured_media"] = media_id
        
    res = requests.post(
        post_endpoint,
        json=payload,
        auth=(WP_USER, WP_APP_PASS),
        timeout=30
    )
    res.raise_for_status()
    return res.json().get("link")

def main():
    posted_urls = set(load_lines(POSTED_FILE))
    cat_idx = get_next_category_index()
    for attempt in range(len(CATEGORIES_CONFIG)):
        current_idx = (cat_idx + attempt) % len(CATEGORIES_CONFIG)
        category = CATEGORIES_CONFIG[current_idx]
        print(f"جاري فحص قسم: {category['name']} (ID: {category['id']})")
        for feed_url in category["feeds"]:
            feed = feedparser.parse(feed_url)
            for entry in feed.entries[:10]:
                link = entry.get("link", "").strip()
                if not link or link in posted_urls:
                    continue
                print(f"تم العثور على مقال جديد: {entry.get('title')}")
                try:
                    raw_text, orig_img = fetch_article_data(link, entry.get("summary", ""))
                    ai_data = rewrite_with_gemini(entry.get("title", ""), raw_text, category["style"])
                    print("جاري معالجة الصورة بمقاس Google Discover (1200x675)...")
                    media_id = upload_image_to_wp(orig_img, ai_data["new_title"])
                    if media_id == "AUTH_ERROR":
                        return
                    print("جاري نشر المقال مع بيانات Rank Math...")
                    post_link = publish_to_wordpress(ai_data, category["id"], media_id)
                    save_posted_url(link)
                    save_next_category_index((current_idx + 1) % len(CATEGORIES_CONFIG))
                    print(f"تم النشر بنجاح! الرابط: {post_link}")
                    return
                except Exception as e:
                    print(f"حدث خطأ أثناء معالجة المقال ({link}): {e}")
                    if "401" in str(e):
                        return
                    continue
    print("لم يتم العثور على مقالات جديدة في هذه الدورة.")

if __name__ == "__main__":
    main()
