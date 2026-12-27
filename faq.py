"""DM-only interactive FAQ guide for MMDT group topics.

All entries are static, public-safe descriptions of each forum topic and community rules:
no Google Sheet lookup, no personal names, no emails, no usernames and no private links.
"""
from __future__ import annotations

import html
import re
from dataclasses import dataclass
from typing import Optional

from telegram import InlineKeyboardButton, InlineKeyboardMarkup

FAQ_PREFIX = "faq:"
FAQ_MENU_CALLBACK = "faq:menu"

CATEGORY_ESSENTIALS = "Community Essentials"
CATEGORY_LEARNING = "Technical & Learning"
CATEGORY_GROWTH = "Clubs & Growth"

ACCESS_OPEN = "Open"
ACCESS_READ_ONLY = "Read-only"

FAQ_MENU_TEXT = (
    "📚 <b>MMDT Group Topics FAQ</b>\n\n"
    "MMDT group ထဲက topic တစ်ခုချင်းစီမှာ ဘာတွေ ဆွေးနွေးလို့ရလဲ၊ "
    "ဘယ်လို အသုံးပြုရမလဲ သိချင်ရင် အောက်က ခလုတ်လေးတွေကို နှိပ်ကြည့်ပါဗျာ။\n\n"
    "🏠 <b>Community Essentials</b>\n"
    "General · Subscriber Access · Announcements · Rules &amp; Regulations\n\n"
    "💻 <b>Technical &amp; Learning</b>\n"
    "ML &amp; AI · Python · SQL · Data &amp; Visualization · English · Security Engineering\n\n"
    "🌱 <b>Clubs &amp; Growth</b>\n"
    "Reading Together · Wellbeing &amp; Opportunities\n\n"
    "💡 တိုက်ရိုက်ကြည့်ချင်ရင် <code>/faq python</code>, <code>/faq rules</code>, "
    "<code>/faq sql</code> စသဖြင့်လည်း ရိုက်မေးနိုင်ပါတယ်။"
)


@dataclass(frozen=True)
class FaqTopic:
    """One MMDT forum topic guide entry, rendered as a structured card."""

    key: str
    button_label: str
    title: str
    category: str
    access: str
    aliases: tuple[str, ...]
    purpose: str
    highlights: tuple[str, ...]
    tips: tuple[str, ...]


TOPICS: tuple[FaqTopic, ...] = (
    # --- Community Essentials -------------------------------------------------
    FaqTopic(
        key="general",
        button_label="#️⃣ General",
        title="#️⃣ General",
        category=CATEGORY_ESSENTIALS,
        access=ACCESS_OPEN,
        aliases=("gen", "qa", "chat", "discussion", "survey"),
        purpose=(
            "Topic အားလုံးနဲ့ ဆက်စပ်တဲ့ အထွေထွေ မေးခွန်းတွေ၊ "
            "ဘယ် topic မှာ မေးရမလဲ မသေချာတဲ့ ကိစ္စတွေအတွက် ဖြစ်ပါတယ်။"
        ),
        highlights=(
            "MMDT program တွေနဲ့ ပတ်သက်တဲ့ အထွေထွေ Q&amp;A",
            "Club / training orientation နဲ့ community event ဖိတ်ကြားချက်တွေ",
            "Admin ခွင့်ပြုချက်ရပြီးသား survey / research form နဲ့ community ဆွေးနွေးမှုတွေ",
        ),
        tips=(
            "မေးခွန်းမေးရင် training track (ရှိရင်)၊ mentor group (ရှိရင်) နဲ့ "
            "ကြုံနေရတဲ့ အခက်အခဲကို တိတိကျကျ ရေးပေးပါ — ကိုယ်ရေးအချက်အလက် (ဥပမာ email) ကို public မှာ မတင်ပါနဲ့",
            "Support Bot command (<code>/expiry</code>, <code>/points</code>) တွေကို ဒီမှာ မသုံးပါနဲ့ — "
            "Subscriber Access topic (သို့) Bot DM မှာ သုံးပါ",
            "သက်ဆိုင်ရာ topic သီးသန့် ရှိရင် အဲဒီ topic ထဲမှာ မေးတာ ပိုမြန်ပါတယ်",
        ),
    ),
    FaqTopic(
        key="subscriber",
        button_label="🪪 Subscriber Access",
        title="🪪 Subscriber Access",
        category=CATEGORY_ESSENTIALS,
        access=ACCESS_OPEN,
        aliases=("sub", "subscription", "access", "expiry", "points", "point", "renew",
                 "renewal", "membership", "bot", "member"),
        purpose=(
            "Membership သက်တမ်း၊ MMDT Points၊ သက်တမ်းတိုးခြင်းနဲ့ "
            "subscriber account ဆိုင်ရာ မေးခွန်းတွေအတွက် ဖြစ်ပါတယ်။"
        ),
        highlights=(
            "Support Bot နဲ့ <code>/expiry</code> (သက်တမ်းကုန်ဆုံးရက်) နဲ့ "
            "<code>/points</code> (MMDT Points) စစ်ဆေးခြင်း",
            "Renewal လုပ်ငန်းစဉ်နဲ့ account ဆိုင်ရာ မေးမြန်းချက်တွေ",
            "သက်တမ်းတိုးဖို့ {points_goal} points လိုအပ်ချက် — Event တက်ရောက်ရင် +{attendance_points}၊ "
            "Facilitator အဖြစ် ကူညီရင် +{facilitator_points} (Event အလိုက် ကွာခြားနိုင်ပါတယ်)",
        ),
        tips=(
            "Bot က Display Name မဟုတ်ဘဲ Telegram username ကိုသာ စစ်ပါတယ် — "
            "username ပြောင်းထားရင် (သို့) ရှာမတွေ့ရင် Name Change Request တင်ပြီး Admin Team ကို ဆက်သွယ်ပါ",
            "Group ထဲက <code>/start</code> ခလုတ်တွေက <code>/start</code> ရိုက်သူအတွက်ပဲ အလုပ်လုပ်ပါတယ် — "
            "ကိုယ်တိုင် <code>/start</code>, <code>/expiry</code>, <code>/points</code> ရိုက်ပါ (သို့) Bot ကို DM ပို့ပါ",
            "သက်တမ်းကုန်ဖို့ ရက် 30 အောက် ကျန်မှသာ renew လုပ်ဖို့ လိုပါတယ်",
            "Renewal ကာလ ပြီးဆုံးပြီးမှ expiry date တွေကို အသုတ်လိုက် update လုပ်လေ့ ရှိပါတယ်",
        ),
    ),
    FaqTopic(
        key="announcements",
        button_label="📢 Announcements",
        title="📢 Announcements",
        category=CATEGORY_ESSENTIALS,
        access=ACCESS_READ_ONLY,
        aliases=("announce", "announcement", "news", "updates", "notice", "webinar", "ama", "rd"),
        purpose="MMDT Team ရဲ့ တရားဝင် ကြေညာချက်တွေ တင်ပေးတဲ့ noticeboard ဖြစ်ပါတယ်။",
        highlights=(
            "လစဉ် webinar တွေ၊ AMA session တွေနဲ့ project presentation ပွဲတွေ",
            "Training နဲ့ club registration တွေ (ဥပမာ — R&amp;D Club, Reading Club, MindSpace Club)",
            "Subscription နဲ့ renewal deadline အသိပေးချက်တွေ",
        ),
        tips=(
            "Read-only ဖြစ်လို့ အရေးကြီး ကြေညာချက်တွေ ရှာရလွယ်ပါတယ်",
            "Pinned post တွေကို ပုံမှန် စစ်ကြည့်ပေးပါ",
            "မေးစရာရှိရင် Subscriber Access (သို့) General topic မှာ မေးမြန်းပါ",
        ),
    ),
    FaqTopic(
        key="rules",
        button_label="🔥 Rules & Regulations",
        title="🔥 Rules and Regulations",
        category=CATEGORY_ESSENTIALS,
        access=ACCESS_READ_ONLY,
        aliases=("rule", "rules", "regulation", "guideline", "guidelines", "policy",
                 "refund", "handbook", "dos", "donts"),
        purpose="MMDT Community Guidelines တွေကို စုစည်းထားတဲ့ တရားဝင် စည်းကမ်းချက်များ ဖြစ်ပါတယ်။",
        highlights=(
            "<b>Respect Everyone</b> — အချင်းချင်း လေးစားစွာ ဆက်ဆံပါ",
            "<b>Stay On Topic</b> — သက်ဆိုင်ရာ topic အလိုက် ဆွေးနွေးပါ",
            "<b>No Spam / Unauthorized Promotions</b> — survey/research form တွေအတွက် Admin ခွင့်ပြုချက် "
            "အရင်ယူပြီး ရည်ရွယ်ချက်နဲ့ data အသုံးပြုပုံကို ရှင်းပြကာ General မှာ တင်ပါ",
            "<b>No Misinformation</b> — အတည်ပြုထားတဲ့ သတင်းအချက်အလက်ပဲ မျှဝေပါ",
            "<b>No Harassment / Bullying</b> — အနှောင့်အယှက်ပေးခြင်း၊ ခွဲခြားဆက်ဆံခြင်း မပြုရ",
            "<b>No Illegal / Pirated / NSFW Content</b>",
            "<b>Follow Telegram ToS</b>",
        ),
        tips=(
            "စည်းကမ်းချိုးဖောက်မှု — Warning → Temp Mute/Ban → Permanent Ban",
            "Subscription fee ကို ပြန်မအမ်းပါ (membership ရပ်စဲခံရရင်လည်း non-refundable)",
            "Admin ဆုံးဖြတ်ချက်သည် အပြီးသတ်ဖြစ်ပြီး စိုးရိမ်စရာရှိရင် Admin ကို private message ပို့ပါ",
        ),
    ),
    # --- Technical & Learning --------------------------------------------------
    FaqTopic(
        key="ml_ai",
        button_label="🤖 ML & AI Resources",
        title="🤖 ML & AI Resources",
        category=CATEGORY_LEARNING,
        access=ACCESS_OPEN,
        aliases=("ml", "ai", "machine", "deep", "nlp", "llm", "machinelearning", "genai"),
        purpose="Machine Learning, Deep Learning, NLP နဲ့ AI ဆိုင်ရာ လေ့လာမှုနဲ့ ဆွေးနွေးမှု hub ဖြစ်ပါတယ်။",
        highlights=(
            "အပတ်စဉ် စနေနေ့ curated article တွေနဲ့ discussion prompt တွေ",
            "Discriminative vs Generative AI၊ NLP၊ classification နဲ့ embedding concept တွေ",
            "ML/AI exam နဲ့ project ပြင်ဆင်မှု ဆွေးနွေးချက်တွေ",
        ),
        tips=(
            "Link တစ်ခုတည်း မတင်ဘဲ ကိုယ့်အမြင်နဲ့ reasoning ကိုပါ ထည့်ရေးပါ",
            "တက်ကြွစွာ ဆွေးနွေးသူတွေကို နောင်လာမယ့် program တွေမှာ ဦးစားပေး ရွေးချယ်လေ့ ရှိပါတယ်",
        ),
    ),
    FaqTopic(
        key="python",
        button_label="🐍 Python",
        title="🐍 Learning Resources - Python",
        category=CATEGORY_LEARNING,
        access=ACCESS_OPEN,
        aliases=("py", "python", "coding", "algo", "algorithm", "dsa", "py101", "py102", "github"),
        purpose="Python အခြေခံကနေ problem-solving နဲ့ course series အထိ လေ့လာတဲ့ topic ဖြစ်ပါတယ်။",
        highlights=(
            "အပတ်စဉ် ဗုဒ္ဓဟူးနေ့ Pythonic thinking နဲ့ learning guide တွေ",
            "PY101 / PY102 လို self-paced course series နဲ့ GitHub setup လမ်းညွှန်",
            "Tree, heap စတဲ့ coding / DSA / debugging challenge တွေ",
        ),
        tips=(
            "Debugging မေးခွန်းမေးရင် code snippet၊ expected vs actual output နဲ့ "
            "ကြိုးစားပြီးသား နည်းလမ်းတွေကို ထည့်ရေးပါ",
        ),
    ),
    FaqTopic(
        key="sql",
        button_label="🗄️ SQL",
        title="🗄️ Learning Resources - SQL",
        category=CATEGORY_LEARNING,
        access=ACCESS_OPEN,
        aliases=("sql", "db", "database", "rdbms", "query", "join", "cte"),
        purpose="Data career အတွက် Relational Database နဲ့ SQL လေ့လာတဲ့ topic ဖြစ်ပါတယ်။",
        highlights=(
            "RDBMS အခြေခံနဲ့ free online DB tool တွေသုံးပြီး schema design လေ့ကျင့်ခြင်း",
            "SQL guided project တွေနဲ့ <code>JOIN</code>, CTE (<code>WITH</code>), string function query လေ့ကျင့်ခန်းတွေ",
            "Indexing နဲ့ query performance — over-indexing မဖြစ်အောင် ဆွေးနွေးချက်တွေ",
        ),
        tips=(
            "Query မေးရင် table schema နဲ့ sample row တွေကိုပါ တွဲတင်ပေးပါ",
        ),
    ),
    FaqTopic(
        key="dataviz",
        button_label="📊 Data & Visualization",
        title="📊 Data And Data Visualization Resources",
        category=CATEGORY_LEARNING,
        access=ACCESS_OPEN,
        aliases=("data", "viz", "dataviz", "visualization", "chart", "charts", "tableau",
                 "dashboard", "costudy", "storytelling"),
        purpose="Data analysis၊ chart design နဲ့ visual storytelling လေ့လာတဲ့ topic ဖြစ်ပါတယ်။",
        highlights=(
            "မှန်ကန်တဲ့ chart ရွေးချယ်နည်းနဲ့ minimalist visualization principle တွေ",
            "Real-world data storytelling article တွေ",
            "30 Days Chart Challenge လို community challenge တွေနဲ့ BI conference takeaway တွေ",
            "ကာလအလိုက် တနင်္ဂနွေ ည (MMT) Co-Study session တွေ",
        ),
        tips=(
            "လေ့ကျင့်နေတဲ့ chart (သို့) dataset ကို မျှဝေပြီး clarity feedback တောင်းပါ",
        ),
    ),
    FaqTopic(
        key="english",
        button_label="👀 English",
        title="👀 Learning Resources - English",
        category=CATEGORY_LEARNING,
        access=ACCESS_OPEN,
        aliases=("eng", "english", "vocab", "vocabulary", "quiz", "grammar", "writing", "idiom"),
        purpose="Tech documentation နဲ့ online course တွေအတွက် လက်တွေ့သုံး English လေ့ကျင့်တဲ့ topic ဖြစ်ပါတယ်။",
        highlights=(
            "ပုံမှန် grammar / usage quiz တွေနဲ့ နောက်ဆက်တွဲ answer key တွေ",
            "နေ့စဉ်သုံးနဲ့ workplace idiom / vocabulary တွေကို ဥပမာ စာကြောင်းနဲ့ ရှင်းပြချက်",
            "Writing နဲ့ image-description လေ့ကျင့်ခန်း အတိုလေးတွေ",
        ),
        tips=(
            "အမှားကို မကြောက်ဘဲ quiz နဲ့ prompt တွေမှာ ဝင်ဖြေပါ — တက်ကြွစွာ လေ့ကျင့်တာက အမြန်ဆုံး တိုးတက်စေပါတယ်",
        ),
    ),
    FaqTopic(
        key="security",
        button_label="🛡️ Security Engineering",
        title="🛡️ Security Engineering",
        category=CATEGORY_LEARNING,
        access=ACCESS_OPEN,
        aliases=("sec", "security", "cyber", "cybersecurity", "infosec", "privacy", "appsec"),
        purpose="Security Engineering နဲ့ လက်တွေ့ software / AI security အသိပညာ မျှဝေတဲ့ topic ဖြစ်ပါတယ်။",
        highlights=(
            "Secure-by-default design principle တွေ",
            "User decision frequency လျှော့ချခြင်းနဲ့ developer / security tradeoff တွေကို မြင်သာအောင်လုပ်ခြင်း",
            "Real-world breach နဲ့ risk-acceptance case study သုံးသပ်ချက်တွေ",
            "AI နဲ့ browser security talk တွေ",
        ),
        tips=(
            "Responsible disclosure ကို လိုက်နာပါ — live exploit၊ credential (သို့) "
            "ကုမ္ပဏီတွေရဲ့ private vulnerability တွေကို မတင်ပါနဲ့",
        ),
    ),
    # --- Clubs & Growth -------------------------------------------------------
    FaqTopic(
        key="reading",
        button_label="📚 Reading Together",
        title="📚 Reading Together",
        category=CATEGORY_GROWTH,
        access=ACCESS_OPEN,
        aliases=("read", "reading", "book", "books", "bookclub", "teashop"),
        purpose=(
            "Data, technology, mindset နဲ့ literature စာအုပ်တွေ "
            "အတူတူဖတ်တဲ့ optional MMDT Book Club ဖြစ်ပါတယ်။"
        ),
        highlights=(
            "Member တွေ vote ပေးရွေးထားတဲ့ စာအုပ်တွေကို လအနည်းငယ်ကြာ cycle အလိုက် အခန်းလိုက်ဖတ်ခြင်း",
            "အပတ်စဉ် ဗုဒ္ဓဟူးနေ့ည (MMT) online discussion နဲ့ chapter summary / reflection တွေ",
            "Teashop Talk Conversation၊ boardgame night လို joint session တွေ",
        ),
        tips=(
            "ပါဝင်ခြင်းက optional ဖြစ်ပေမယ့် book cycle တစ်ခုအတွက် စာရင်းပေးပြီးရင် "
            "သတ်မှတ်အခန်းတွေ ဖတ်ပြီး discussion မှာ တက်ကြွစွာ ပါဝင်ပေးပါ",
        ),
    ),
    FaqTopic(
        key="wellbeing",
        button_label="💬 Wellbeing & Opportunities",
        title="💬 Wellbeing and Opportunities",
        category=CATEGORY_GROWTH,
        access=ACCESS_OPEN,
        aliases=("wellbeing", "wellness", "mindspace", "mental", "opportunity", "opportunities",
                 "job", "jobs", "intern", "scholarship", "walker", "walking"),
        purpose="စိတ်ပိုင်းဆိုင်ရာ ကျန်းမာရေးနဲ့ scholarship / career တိုးတက်မှုကို တွဲဖက်အားပေးတဲ့ topic ဖြစ်ပါတယ်။",
        highlights=(
            "MindSpace Club စနေနေ့ည (MMT) reflection နဲ့ mindfulness session တွေ",
            "အဖွဲ့လိုက် 30-day Walking Challenge တွေ",
            "Scholarship လျှောက်ထားဖို့ အဆင့်ဆင့် ပြင်ဆင်နည်း လမ်းညွှန်တွေ",
            "အတည်ပြုထားတဲ့ job နဲ့ internship အခွင့်အလမ်းတွေ",
        ),
        tips=(
            "Session အချိန်နဲ့ challenge အသစ်တွေအတွက် pinned message တွေကို စစ်ကြည့်ပါ",
            "Community rules အတိုင်း အတည်ပြုထားတဲ့ opportunity တွေကိုပဲ မျှဝေပါ",
        ),
    ),
)

TOPICS_BY_KEY: dict[str, FaqTopic] = {topic.key: topic for topic in TOPICS}
FAQ_CALLBACK_PATTERN = "^faq:(" + "|".join(("menu",) + tuple(t.key for t in TOPICS)) + ")$"


def menu_keyboard() -> InlineKeyboardMarkup:
    """2-column button grid for all 12 MMDT topics; callback data is constant."""
    rows = [
        [
            InlineKeyboardButton(topic.button_label, callback_data=f"{FAQ_PREFIX}{topic.key}")
            for topic in TOPICS[i:i + 2]
        ]
        for i in range(0, len(TOPICS), 2)
    ]
    return InlineKeyboardMarkup(rows)


def topic_keyboard(topic: FaqTopic) -> InlineKeyboardMarkup:
    """Prev / Next navigation (wrapping around) plus a button back to the topic menu."""
    idx = TOPICS.index(topic)
    prev_topic = TOPICS[(idx - 1) % len(TOPICS)]
    next_topic = TOPICS[(idx + 1) % len(TOPICS)]
    return InlineKeyboardMarkup([
        [
            InlineKeyboardButton("⬅️ ရှေ့", callback_data=f"{FAQ_PREFIX}{prev_topic.key}"),
            InlineKeyboardButton("နောက် ➡️", callback_data=f"{FAQ_PREFIX}{next_topic.key}"),
        ],
        [InlineKeyboardButton("📋 Topics အားလုံးကြည့်မယ်", callback_data=FAQ_MENU_CALLBACK)],
    ])


def _normalize_query(raw: str) -> str:
    cleaned = re.sub(r"[^a-z0-9]+", " ", raw.strip().lower())
    return " ".join(cleaned.split())


def resolve_topic(query: str) -> Optional[FaqTopic]:
    """Match a `/faq <topic>` argument by exact match or unambiguous prefix, else None."""
    needle = _normalize_query(query)
    if not needle:
        return None
    compact = needle.replace(" ", "")
    for topic in TOPICS:
        title_norm = _normalize_query(topic.title)
        if needle in (topic.key, title_norm) or compact == topic.key.replace("_", ""):
            return topic
        if needle in topic.aliases or compact in topic.aliases:
            return topic
    if len(needle) < 3:
        return None
    matches = []
    for topic in TOPICS:
        title_norm = _normalize_query(topic.title)
        words = title_norm.split()
        candidates = (topic.key, topic.key.replace("_", ""), title_norm, *topic.aliases, *words)
        if any(c.startswith(needle) or c.startswith(compact) for c in candidates):
            matches.append(topic)
    return matches[0] if len(matches) == 1 else None


def _bullets(items: tuple[str, ...]) -> str:
    return "\n".join(f"• {item}" for item in items)


def render_topic(
    topic: FaqTopic,
    *,
    points_goal: int,
    attendance_points: int,
    facilitator_points: int,
    events_link_html: str,
) -> str:
    """Structured HTML card for one topic; formats live points rules and Events link for Subscriber Access."""
    highlights = topic.highlights
    if topic.key == "subscriber":
        highlights = tuple(
            item.format(
                points_goal=points_goal,
                attendance_points=attendance_points,
                facilitator_points=facilitator_points,
            )
            for item in highlights
        )
    text = (
        f"<b>{html.escape(topic.title)}</b>\n"
        f"<i>{html.escape(topic.category)} · {html.escape(topic.access)}</i>\n\n"
        f"📌 <b>ဘာအတွက်လဲ</b>\n{topic.purpose}\n\n"
        f"✨ <b>အဓိက ပါဝင်တာတွေ</b>\n{_bullets(highlights)}\n\n"
        f"🧭 <b>အသုံးပြုနည်း &amp; Tips</b>\n{_bullets(topic.tips)}"
    )
    if topic.key == "subscriber":
        text += f"\n\n{events_link_html}"
    return text
