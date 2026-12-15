import os
import json
import time
import urllib.parse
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

GOOGLE_NEWS_HOST = "news." + "google.com"
BING_HOST = "www." + "bing.com"

def make_url(domain, path):
    clean_domain = domain.replace("https://", "").replace("http://", "").strip("/")
    return f"https://{clean_domain}{path}"

CATEGORIES_CONFIG = [
    {
        "name": "ترند الآن",
        "id": 1,
        "feeds": [
            make_url(GOOGLE_NEWS_HOST, "/rss/search?q=ترند+السوشيال+ميديا+OR+تصدر+الترند&hl=ar&gl=EG&ceid=EG:ar"),
            make_url(GOOGLE_NEWS_HOST, "/rss/search?q=تونس+OR+المغرب+OR+السعودية+ترند&hl=ar&gl=TN&ceid=TN:ar"),
            make_url("boredpanda.com", "/feed/"),
            make_url("upworthy.com", "/feeds/feed.rss")
        ],
        "style": "أسلوب صحفي سريع ومباشر ومشوق يلائم الذوق العربي، يبدأ بالحدث فوراً ويلخص القصة الرائجة ولماذا يتحدث عنها الجمهور."
    },
    {
        "name": "المشاهير والنجوم",
        "id": 5,
        "feeds": [
            make_url(GOOGLE_NEWS_HOST, "/rss/search?q=أخبار+الفن+والمشاهير+العرب&hl=ar&gl=EG&ceid=EG:ar"),
            make_url(GOOGLE_NEWS_HOST, "/rss/search?q=نجوم+الفن+العرب+OR+دراما+عربية&hl=ar&gl=LB&ceid=LB:ar"),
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
        "style": "أسلوب عملي منظم يعتمد على خطوات واضحة ونصائح سريعة قابلة للتطبيق فوراً."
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

def parse_rss_safely(feed_url):
    headers = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"}
    try:
        res = requests.get(feed_url, headers=headers, timeout=10)
        return feedparser.parse(res.content)
    except Exception as e:
        print(f"تعذر قراءة الخلاصة ({feed_url}): {e}")
        return feedparser.parse(feed_url)

def search_fallback_image(query):
    try:
        q = urllib.parse.quote(query)
        search_url = make_url(BING_HOST, f"/images/search?q={q}&qft=+filterui:imagesize-large&form=IRFLTR")
        headers = {
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
        }
        res = requests.get(search_url, headers=headers, timeout=10)
        soup = BeautifulSoup(res.text, "html.parser")
        for a in soup.find_all("a", class_="iusc"):
            m = a.get("m")
            if m:
                data = json.loads(m)
                img_url = data.get("murl")
                if img_url and img_url.startswith("http") and not any(x in img_url.lower() for x in ["gstatic", "bing", "svg", "logo"]):
                    return img_url
    except Exception as e:
        print(f"ملاحظة في البحث الاحتياطي للصور: {e}")
    return None

def fetch_article_data(url, summary):
    headers = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"}
    image_url = None
    full_text = ""
    try:
        res = requests.get(url, headers=headers, timeout=10, allow_redirects=True)
        soup = BeautifulSoup(res.text, "html.parser")
        og_img = soup.find("meta", property="og:image")
        if og_img and og_img.get("content"):
            candidate = og_img["content"]
            if "googleusercontent.com" not in candidate and "gstatic.com" not in candidate and "google.com" not in candidate:
                image_url = candidate
        paragraphs = [p.get_text().strip() for p in soup.find_all("p") if len(p.get_text().strip()) > 40]
        full_text = "\n".join(paragraphs[:15])
    except Exception as e:
        print(f"ملاحظة عند جلب الصفحة: {e}")
    if len(full_text) < 200:
        full_text = BeautifulSoup(summary, "html.parser").get_text()
    return full_text, image_url

def rewrite_with_gemini(title, content, style, category_name):
    client = genai.Client(api_key=GEMINI_API_KEY)
    prompt = (
        f"أنت صحفي عربي محترف تكتب بأسلوب واقعي ومباشر لموقع (ترندا Buzz).\n"
        f"القسم الحالي: {category_name}\n"
        f"الأسلوب المطلوب: {style}\n\n"
        "خطوة الفلترة الذكية قبل الكتابة:\n"
        "- إذا كان الخبر يدور حول حياة شخصية أو أخبار فنية لفنان أجنبي ثانوي/مغمور لا يعرفه الجمهور العربي العادي، أرجع فوراً: {\"skip\": true} ولا تكتب المقال.\n"
        "- اقبل المقال فوراً إذا كان عن: مشاهير وفنانين عرب، ترندات عربية، مواقف إنسانية/غرائب/علوم/حيل/موضة/ألغاز عامة لا تعتمد على شهرة شخص أجنبي مغمور، رؤساء دول وقادة عالميين، نجوم كرة قدم عالميين، أو مشاهير هوليوود الصف الأول المعروفين عالمياً.\n\n"
        "قواعد اللغة والأسماء (إلزامية):\n"
        "- يُمنع منعاً باتاً كتابة أي كلمات أو أسماء بالحروف الإنجليزية أو اللاتينية داخل نص المقال أو العنوان.\n"
        "- يجب تعريب جميع أسماء المشاهير والمدن والماركات بدقة ووضوح بالحروف العربية (مثال: زندايا، مارغو روبي، آن هاثاواي، ألكسندر سكارسجارد، بول ميسكال، غرايسي أبرامز).\n\n"
        "قواعد الطول والبنية الصحفية (إلزامية):\n"
        "- يجب أن يتراوح طول المقال الفعلي بين 380 إلى 480 كلمة عربية كاملة (لا يقل بأي حال عن 360 كلمة).\n"
        "- إذا كان النص المصدر قصيراً أو مقتضباً، لا تختصر المقال؛ بل قم بتوسيع السياق الصحفي، وشرح خلفية الموضوع، وتفصيل أبعاد القصة أو الصيحة بأسلوب غني ومفيد للقارئ مع الالتزام التام بحقائق الخبر الأصلي.\n"
        "- نظّم المقال في: فقرة افتتاحية، يليها 4 عناوين فرعية (<h2>)، وتحت كل عنوان فرعي اكتب فقرتين (<p>) غنيتين بالتفاصيل (كل فقرة من 3 إلى 4 أسطر)، ثم خاتمة بسؤال تفاعلي.\n\n"
        "قواعد هندسة الجمل والمفردات لكسر كواشف الذكاء الاصطناعي:\n"
        "1. ابدأ الخبر فوراً بالحدث أو الرقم في الجملة الأولى؛ ممنوع المقدمات العامة.\n"
        "2. التفاوت الشديد في أطوال الجمل (Burstiness) — قاعدة إلزامية:\n"
        "   - اكتب 3 جمل قصيرة جداً ومباشرة (من 3 إلى 5 كلمات فقط تنتهي بنقطة، مثل: \"النتيجة كانت صادمة للجميع.\" أو \"الفكرة بسيطة جداً.\").\n"
        "   - اكتب جملة صحفية واحدة طويلة ومفصلة (من 30 إلى 38 كلمة) تربط بين الحدث وتفاصيله بسلاسة.\n"
        "   - اجعل بقية الجمل متفاوتة بين 8 و18 كلمة. ممنوع تساوي أطوال الجمل!\n"
        "3. بساطة الكلمات (قِصر المفردات): استخدم أفعالاً وكلمات عربية قصيرة وشائعة (3 إلى 6 أحرف). تجنب تماماً الكلمات الطويلة ذات 8 أحرف فأكثر مثل (التكنولوجيا، التفاعلية، الاستثنائية، الاستكشاف، المتطورة) واستبدلها بـ (التقنية، الذكية، النادرة، البحث، الحديثة).\n"
        "4. افصل العناوين الفرعية (<h2>) تماماً عن الفقرات (<p>).\n"
        "5. ممنوع الروابط المكررة مثل: (علاوة على ذلك، بالإضافة إلى ذلك، من ناحية أخرى، جدير بالذكر، في سياق متصل، أكدت مصادر مقربة).\n"
        "6. اكتب عنواناً عربياً مشوقاً ومهيأ للظهور في Google Discover (بدون تضليل).\n"
        "7. استخرج كلمة مفتاحية رئيسية (Focus Keyword) من كلمتين إلى 4 كلمات بالعربية، وادمجها طبيعياً في الفقرة الأولى وفي أحد العناوين الفرعية (<h2>).\n"
        "8. اكتب وصف ميتا (Meta Description) طبيعياً بطول 140 إلى 155 حرفاً يتضمن الكلمة المفتاحية، واستخرج 4 إلى 5 وسوم (Tags) عربية دقيقة.\n\n"
        "أرجع النتيجة بصيغة JSON فقط:\n"
        "{\n"
        "    \"skip\": false,\n"
        "    \"new_title\": \"العنوان العربي الجديد\",\n"
        "    \"html_content\": \"محتوى المقال المنسق بوسوم HTML\",\n"
        "    \"focus_keyword\": \"الكلمة المفتاحية الرئيسية\",\n"
        "    \"meta_description\": \"وصف الميتا الجذاب لمحركات البحث\",\n"
        "    \"tags\": [\"وسم 1\", \"وسم 2\", \"وسم 3\", \"وسم 4\"]\n"
        "}\n\n"
        f"الخبر الأصلي:\nالعنوان: {title}\nالنص: {content[:3500]}"
    )
    response = client.models.generate_content(
        model="gemini-3.5-flash-lite",
        contents=prompt,
        config=types.GenerateContentConfig(
            response_mime_type="application/json",
            temperature=0.88,
            top_p=0.92
        )
    )
    return json.loads(response.text)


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

def upload_image_to_wp(image_url, alt_text):
    if not image_url:
        return None
    try:
        headers_dl = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"}
        res = requests.get(image_url, headers=headers_dl, timeout=15)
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
            timeout=20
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
                timeout=10
            )
        return media_id
    except Exception as e:
        print(f"تعذر رفع الصورة: {e}")
        return None

def publish_to_wordpress(ai_data, category_id, media_id, tag_ids):
    post_endpoint = f"{WP_URL}/wp-json/wp/v2/posts"
    payload = {
        "title": ai_data["new_title"],
        "content": ai_data["html_content"],
        "excerpt": ai_data.get("meta_description", ""),
        "status": "publish",
        "categories": [category_id],
        "tags": tag_ids,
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
        timeout=20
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
            feed = parse_rss_safely(feed_url)
            for entry in feed.entries[:6]:
                link = entry.get("link", "").strip()
                if not link or link in posted_urls:
                    continue
                print(f"فحص مقال مرشح: {entry.get('title')}")
                try:
                    raw_text, orig_img = fetch_article_data(link, entry.get("summary", ""))
                    time.sleep(1)
                    ai_data = rewrite_with_gemini(entry.get("title", ""), raw_text, category["style"], category["name"])
                    
                    if ai_data.get("skip"):
                        print("تم تخطي المقال لعدم ملاءمته للجمهور العربي.")
                        save_posted_url(link)
                        continue
                        
                    if not orig_img:
                        print("البحث عن صورة احتياطية عالية الجودة...")
                        orig_img = search_fallback_image(ai_data.get("focus_keyword") or ai_data.get("new_title"))
                        
                    print("جاري معالجة الصورة بمقاس Google Discover (1200x675)...")
                    media_id = upload_image_to_wp(orig_img, ai_data["new_title"])
                    if media_id == "AUTH_ERROR":
                        return
                        
                    print("جاري إنشاء وربط الوسوم (Tags)...")
                    tag_ids = get_or_create_tags(ai_data.get("tags", []))
                    
                    print("جاري نشر المقال مع بيانات Rank Math...")
                    post_link = publish_to_wordpress(ai_data, category["id"], media_id, tag_ids)
                    save_posted_url(link)
                    save_next_category_index((current_idx + 1) % len(CATEGORIES_CONFIG))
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
