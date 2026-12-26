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
EVENTS_LINK_TEXT = "📅 MMDT Events တွေ ကြည့်မယ်"

FAQ_MENU_TEXT = (
    "📚 <b>MMDT Group Topics FAQ</b>\n\n"
    "MMDT group ထဲက topic တစ်ခုချင်းစီမှာ ဘာတွေ ဆွေးနွေးလို့ရလဲ သိချင်ရင် "
    "အောက်က ခလုတ်လေးတွေကို နှိပ်ကြည့်နိုင်ပါတယ်ဗျာ။\n\n"
    "💡 တိုက်ရိုက်ကြည့်ချင်ရင် <code>/faq python</code>, <code>/faq rules</code>, "
    "<code>/faq sql</code> စသဖြင့်လည်း ရိုက်မေးနိုင်ပါတယ်။"
)


@dataclass(frozen=True)
class FaqTopic:
    """One MMDT forum topic guide entry."""

    key: str
    button_label: str
    title: str
    aliases: tuple[str, ...]
    body: str


TOPICS: tuple[FaqTopic, ...] = (
    FaqTopic(
        key="general",
        button_label="#️⃣ General",
        title="#️⃣ General",
        aliases=("gen", "qa", "q&a", "help", "chat", "discussion"),
        body=(
            "ဘယ် topic ထဲ မေးရမလဲ မသေချာတဲ့ မေးခွန်းတွေနဲ့ အထွေထွေ ဆွေးနွေးမှုတွေအတွက် ဖြစ်ပါတယ်။\n\n"
            "• <b>မေးခွန်းမေးတဲ့အခါ အကြံပြုချက်</b> — ပိုမိုမြန်ဆန်စွာ အဖြေရဖို့ "
            "လက်ရှိတက်နေတဲ့ training track (ရှိရင်)၊ mentor group (ရှိရင်) နဲ့ "
            "ကြုံနေရတဲ့ အခက်အခဲကို တိတိကျကျ ရေးပေးပါ။\n"
            "• သက်ဆိုင်ရာ topic သီးသန့်ရှိရင် အဲဒီ topic ထဲမှာ မေးတာက ပိုအဆင်ပြေပါတယ်။"
        ),
    ),
    FaqTopic(
        key="subscriber",
        button_label="🪪 Subscriber Access",
        title="🪪 Subscriber Access",
        aliases=("sub", "subscription", "access", "expiry", "points", "point", "renew", "renewal", "membership", "bot"),
        body=(
            "Membership သက်တမ်းနဲ့ MMDT Points စစ်ဆေးဖို့၊ Account ဆိုင်ရာ မေးခွန်းတွေအတွက် ဖြစ်ပါတယ်။\n\n"
            "• <b>Bot Commands</b> — <code>/expiry</code> (သက်တမ်းကုန်ဆုံးရက်) နဲ့ "
            "<code>/points</code> (ရရှိထားတဲ့ MMDT Points)\n"
            "• <b>Telegram Username လိုအပ်ချက်</b> — Bot က Display Name မဟုတ်ဘဲ "
            "Telegram username ကိုသာ စစ်ပေးတာပါ။ မတွေ့ရင် (သို့) username ပြောင်းထားရင် "
            "Name Change Request တင်ပေးပါ၊ တင်ပြီးသား စစ်မရရင် Admin Team ကို ဆက်သွယ်ပါ။\n"
            "• <b>သက်တမ်းတိုးချိန်</b> — သက်တမ်းကုန်ဖို့ ရက် 30 အောက်ကျန်မှ renew လုပ်ဖို့ လိုပါတယ်။\n"
            "• <b>Points Goal</b> — သက်တမ်းတိုးဖို့ 20 points လိုပါတယ် "
            "(Event တက်ရောက်ရင် +1၊ Facilitator အဖြစ် ကူညီရင် +5 — Event အလိုက် ကွာခြားနိုင်ပါတယ်)။"
        ),
    ),
    FaqTopic(
        key="announcements",
        button_label="📢 Announcements",
        title="📢 Announcements (Read-only)",
        aliases=("announce", "announcement", "news", "updates", "notice", "webinar", "datacamp"),
        body=(
            "MMDT Team ဘက်က တရားဝင် ကြေညာချက်တွေ တင်ပေးတဲ့ read-only topic ဖြစ်ပါတယ်။\n\n"
            "• လစဉ် webinar အချိန်ဇယားတွေနဲ့ ပွဲသတင်းတွေ\n"
            "• Subscriber benefit နဲ့ scholarship အသိပေးချက်တွေ (ဥပမာ — DataCamp scholar)\n"
            "• Community club အသစ်တွေ၊ program အသစ်တွေနဲ့ အရေးကြီး updates တွေ\n\n"
            "မေးစရာရှိရင် သက်ဆိုင်ရာ topic (သို့) General မှာ မေးမြန်းနိုင်ပါတယ်။"
        ),
    ),
    FaqTopic(
        key="rules",
        button_label="🔥 Rules & Regulations",
        title="🔥 Rules and Regulations (Read-only)",
        aliases=("rule", "rules", "regulation", "guideline", "guidelines", "policy", "refund"),
        body=(
            "MMDT Community Guidelines တွေကို စုစည်းထားတဲ့ read-only topic ဖြစ်ပါတယ်။\n\n"
            "• <b>Respect Everyone</b> — အချင်းချင်း လေးစားစွာ ဆက်ဆံပါ\n"
            "• <b>Stay On Topic</b> — သက်ဆိုင်ရာ topic အလိုက် ဆွေးနွေးပါ\n"
            "• <b>No Spam / Unauthorized Promotions</b> — ခွင့်ပြုချက်မရှိတဲ့ promotion, "
            "affiliate link တွေ မတင်ပါနဲ့ (Research/survey form တွေအတွက် Admin ခွင့်ပြုချက် အရင်ယူပါ)\n"
            "• <b>No Misinformation, Harassment or Illegal Content</b> — "
            "သတင်းမှား၊ အနှောင့်အယှက်ပေးတာ၊ pirated/NSFW content တွေ မတင်ပါနဲ့\n"
            "• <b>စည်းကမ်းချိုးဖောက်မှု</b> — Warning → Temp Mute/Ban → Permanent Ban\n"
            "• <b>Refund Policy</b> — Subscription fee ကို ပြန်မအမ်းပါ (non-refundable)။"
        ),
    ),
    FaqTopic(
        key="ml_ai",
        button_label="🤖 ML & AI Resources",
        title="🤖 ML & AI resources",
        aliases=("ml", "ai", "machine", "deep", "nlp", "llm", "machinelearning"),
        body=(
            "Machine Learning, Deep Learning, NLP နဲ့ AI ဆိုင်ရာ "
            "သင်ခန်းစာတွေနဲ့ ဆွေးနွေးမှုတွေအတွက် ဖြစ်ပါတယ်။\n\n"
            "• အပတ်စဉ် ML/AI topic တွေနဲ့ လက်တွေ့ case study ဆွေးနွေးမှုတွေ\n"
            "• Model concept တွေ၊ training data နဲ့ evaluation အကြောင်း အပြန်အလှန် အမြင်မျှဝေမှုတွေ\n"
            "• AI နည်းပညာဆိုင်ရာ အသုံးဝင်တဲ့ article နဲ့ learning resource တွေ"
        ),
    ),
    FaqTopic(
        key="python",
        button_label="🐍 Python",
        title="🐍 Learning Resources - Python",
        aliases=("py", "python", "coding", "algo", "algorithm", "dsa"),
        body=(
            "Python programming လေ့လာသူတွေအတွက် သီးသန့် topic ဖြစ်ပါတယ်။\n\n"
            "• အပတ်စဉ် Python လေ့လာစရာ video/article နဲ့ Pythonic thinking လမ်းညွှန်တွေ\n"
            "• Coding exercise တွေ၊ algorithm/data structure မေးခွန်းတွေ\n"
            "• Code debugging နဲ့ အတွေ့အကြုံချင်း မျှဝေဆွေးနွေးမှုတွေ"
        ),
    ),
    FaqTopic(
        key="sql",
        button_label="🗄️ SQL",
        title="🗄️ Learning Resources - SQL",
        aliases=("sql", "db", "database", "rdbms", "query"),
        body=(
            "Database နဲ့ SQL လေ့လာသူတွေအတွက် ဖြစ်ပါတယ်။\n\n"
            "• Relational Database Management System (RDBMS) အခြေခံ သဘောတရားတွေ\n"
            "• SQL guided project တွေနဲ့ လေ့လာစရာ video link တွေ\n"
            "• SQL query လေ့ကျင့်ခန်းတွေနဲ့ အဖြေဆွေးနွေးမှုတွေ"
        ),
    ),
    FaqTopic(
        key="dataviz",
        button_label="📊 Data & Visualization",
        title="📊 Data And Data Visualization Resources",
        aliases=("data", "viz", "dataviz", "visualization", "chart", "charts", "tableau", "dashboard", "costudy"),
        body=(
            "Data Analysis နဲ့ Data Visualization လေ့လာစရာတွေ မျှဝေတဲ့ topic ဖြစ်ပါတယ်။\n\n"
            "• Data ကို နားလည်အောင် ကြည့်နည်းနဲ့ မှန်ကန်တဲ့ chart ရွေးချယ်နည်းတွေ\n"
            "• Storytelling with data, real-world data article နဲ့ PDF resource တွေ\n"
            "• Visualization နဲ့ data analysis ဆိုင်ရာ လေ့လာမှု/co-study အကြောင်းအရာတွေ"
        ),
    ),
    FaqTopic(
        key="english",
        button_label="👀 English",
        title="👀 Learning Resources - English",
        aliases=("eng", "english", "vocab", "vocabulary", "quiz", "grammar", "writing"),
        body=(
            "Data နဲ့ Tech ကို အွန်လိုင်းကနေ လေ့လာရာမှာ အထောက်အကူဖြစ်စေဖို့ "
            "English လေ့ကျင့်တဲ့ topic ဖြစ်ပါတယ်။\n\n"
            "• ပုံမှန် English quiz တွေနဲ့ အဖြေရှင်းလင်းချက်တွေ\n"
            "• နေ့စဉ်သုံး vocabulary, phrase နဲ့ expression တွေ\n"
            "• အင်္ဂလိပ်စာ အရေးအသား/ဖတ်ရှုမှု တိုးတက်စေမယ့် လေ့ကျင့်ခန်းတွေ"
        ),
    ),
    FaqTopic(
        key="security",
        button_label="🛡️ Security Engineering",
        title="🛡️ Security Engineering",
        aliases=("sec", "security", "cyber", "cybersecurity", "infosec", "privacy", "appsec"),
        body=(
            "Security Engineering နဲ့ လက်တွေ့ လုံခြုံရေး အသိပညာတွေ မျှဝေတဲ့ topic ဖြစ်ပါတယ်။\n\n"
            "• Secure-by-default လို security design principles တွေ\n"
            "• တကယ့် security incident နဲ့ vulnerability case study သုံးသပ်ချက်တွေ\n"
            "• AI / browser security နဲ့ engineer တွေ သိထားသင့်တဲ့ security sharing တွေ"
        ),
    ),
    FaqTopic(
        key="reading",
        button_label="📚 Reading Together",
        title="📚 Reading Together",
        aliases=("read", "reading", "book", "books", "bookclub"),
        body=(
            "MMDT Book Club (optional ပါဝင်နိုင်) အတွက် စုဝေးဆွေးနွေးတဲ့ topic ဖြစ်ပါတယ်။\n\n"
            "• Data, technology နဲ့ literature စာအုပ်တွေကို အခန်းလိုက် အတူတူဖတ်ကြပါတယ်\n"
            "• အပတ်စဉ် စာအုပ်ထဲက အယူအဆတွေ၊ မြင်ကွင်းတွေကို peers/mentors တွေနဲ့ ဆွေးနွေးနိုင်ပါတယ်"
        ),
    ),
    FaqTopic(
        key="wellbeing",
        button_label="💬 Wellbeing & Opportunities",
        title="💬 Wellbeing and Opportunities",
        aliases=("wellbeing", "wellness", "mindspace", "mental", "opportunity", "opportunities", "job", "jobs", "intern", "scholarship", "walker"),
        body=(
            "စိတ်ပိုင်းဆိုင်ရာ ကျန်းမာရေးနဲ့ အခွင့်အလမ်းကောင်းတွေ မျှဝေတဲ့ topic ဖြစ်ပါတယ်။\n\n"
            "• MindSpace Club reflection session နဲ့ wellness/walking activity အကြောင်းတွေ\n"
            "• Scholarship လျှောက်ထားနည်း အဆင့်ဆင့် လမ်းညွှန်တွေ\n"
            "• Job / Internship အခွင့်အလမ်းတွေနဲ့ career tips တွေ"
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


def topic_keyboard() -> InlineKeyboardMarkup:
    """Back button returning to the /faq topic menu."""
    return InlineKeyboardMarkup([[
        InlineKeyboardButton("⬅️ Topics အားလုံးကြည့်မယ်", callback_data=FAQ_MENU_CALLBACK),
    ]])


def _normalize_query(raw: str) -> str:
    cleaned = re.sub(r"[-_&/]+", " ", raw.strip().lower())
    return " ".join(cleaned.split())


def resolve_topic(query: str) -> Optional[FaqTopic]:
    """Match a `/faq <topic>` argument to a known topic, or None."""
    needle = _normalize_query(query)
    if not needle:
        return None
    compact = needle.replace(" ", "")
    for topic in TOPICS:
        if needle == topic.key or compact == topic.key.replace("_", ""):
            return topic
        if needle in topic.aliases or compact in topic.aliases:
            return topic
    for topic in TOPICS:
        title_norm = _normalize_query(topic.title)
        if needle in title_norm or any(needle in alias for alias in topic.aliases):
            return topic
    return None


def render_topic(topic: FaqTopic, events_url: str) -> str:
    """HTML body for one topic; appends the escaped Events link for Subscriber Access."""
    text = f"<b>{html.escape(topic.title)}</b>\n\n{topic.body}"
    if topic.key == "subscriber":
        safe_url = html.escape(events_url, quote=True)
        text += f'\n\n<a href="{safe_url}">{EVENTS_LINK_TEXT}</a>'
    return text
