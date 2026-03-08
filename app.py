import json
import os
from datetime import datetime
from dataclasses import dataclass
from typing import List, Dict, Any, Tuple

import streamlit as st

# -----------------------
# Config
# -----------------------
SCHEMES_FILE = "schemes.json"
OUT_DIR = "outputs"

INCOME_MAP = {
    "below_1l": 100000,
    "1l_2l": 200000,
    "2l_5l": 500000,
    "above_5l": 99999999,
}

LANG = {
    "English": "en",
    "Tamil (Template)": "ta"
}

TEMPLATES = {
    "en": {
        "title": "SchemeMatch-AI",
        "tagline": "Voice-first welfare scheme discovery — demo prototype",
        "profile": "Citizen Profile",
        "results": "Eligible Schemes (Top Matches)",
        "sms": "SMS Preview",
        "download": "Download Detailed Report",
        "no_match": "No exact matches found. Suggest visiting nearest CSC for help."
    },
    "ta": {
        "title": "SchemeMatch-AI (முன்மாதிரி)",
        "tagline": "அரசுத் திட்டங்களை எளிதாக கண்டுபிடிக்கும் உதவி — டெமோ",
        "profile": "சுயவிவர தகவல்",
        "results": "பொருத்தமான திட்டங்கள்",
        "sms": "SMS முன்னோட்டம்",
        "download": "விரிவான அறிக்கையை பதிவிறக்கவும்",
        "no_match": "சரியான பொருத்தம் இல்லை. அருகிலுள்ள சேவை மையத்தை அணுகவும்."
    }
}

# -----------------------
# Data + Eligibility Engine
# -----------------------
@dataclass
class UserProfile:
    state: str
    age: int
    occupation: str
    income_bracket: str
    has_aadhaar: bool
    has_bank: bool
    has_ration: bool
    has_land: bool

def load_schemes() -> List[Dict[str, Any]]:
    with open(SCHEMES_FILE, "r", encoding="utf-8") as f:
        return json.load(f)

def income_value(bracket: str) -> int:
    return INCOME_MAP.get(bracket, 99999999)

def norm(s: str) -> str:
    return s.strip().lower()

def requirement_check(profile: UserProfile, req: str) -> bool:
    r = norm(req)
    if r == "aadhaar":
        return profile.has_aadhaar
    if r == "bank_account":
        return profile.has_bank
    if r == "ration_card":
        return profile.has_ration
    if r == "land_record":
        return profile.has_land
    return False

def compute_match(profile: UserProfile, scheme: Dict[str, Any]) -> Tuple[bool, Dict[str, Any]]:
    trace = {"reasons": [], "failed": [], "missing": []}

    state = profile.state.strip().upper()
    age = profile.age
    occ = norm(profile.occupation)
    income = income_value(profile.income_bracket)

    # State rule
    states = [x.strip().upper() for x in scheme.get("states", ["ALL"])]
    if "ALL" not in states and state not in states:
        trace["failed"].append("State not supported")
        return False, trace
    trace["reasons"].append("State eligible")

    # Occupation rule
    occs = [norm(x) for x in scheme.get("occupation", [])]
    if occs and occ not in occs:
        trace["failed"].append("Occupation mismatch")
        return False, trace
    if occs:
        trace["reasons"].append(f"Occupation matched: {profile.occupation}")

    # Age rule
    if "min_age" in scheme and age < int(scheme["min_age"]):
        trace["failed"].append("Age below minimum")
        return False, trace
    if "min_age" in scheme:
        trace["reasons"].append(f"Age ≥ {scheme['min_age']}")

    if "max_age" in scheme and age > int(scheme["max_age"]):
        trace["failed"].append("Age above maximum")
        return False, trace
    if "max_age" in scheme:
        trace["reasons"].append(f"Age ≤ {scheme['max_age']}")

    # Income rule
    if "max_income" in scheme and income > int(scheme["max_income"]):
        trace["failed"].append("Income above limit")
        return False, trace
    if "max_income" in scheme:
        trace["reasons"].append("Income within limit")

    # Requirements
    requires = scheme.get("requires", [])
    for req in requires:
        if not requirement_check(profile, req):
            trace["missing"].append(req)

    return True, trace

def score_scheme(trace: Dict[str, Any], scheme: Dict[str, Any]) -> float:
    reasons = len(trace["reasons"])
    missing = len(trace["missing"])
    score = 0.55 + 0.1 * reasons - 0.05 * missing
    if scheme.get("docs"):
        score += 0.02
    if scheme.get("steps"):
        score += 0.02
    return max(0.0, min(0.99, round(score, 2)))

def recommend(profile: UserProfile, schemes: List[Dict[str, Any]], top_k: int = 5):
    eligible = []
    for sc in schemes:
        ok, trace = compute_match(profile, sc)
        if ok:
            conf = score_scheme(trace, sc)
            eligible.append({"scheme": sc, "trace": trace, "confidence": conf})

    # ranking
    user_occ = norm(profile.occupation)
    def rank_key(item):
        sc = item["scheme"]
        occs = [norm(x) for x in sc.get("occupation", [])]
        occ_bonus = 0.05 if user_occ in occs else 0.0
        return item["confidence"] + occ_bonus

    eligible.sort(key=rank_key, reverse=True)
    return eligible[:top_k]

# -----------------------
# GenAI Stub (replace with Bedrock later)
# -----------------------
def explain_with_genai(profile: UserProfile, top_items: List[Dict[str, Any]], lang_code: str) -> str:
    """
    LOCAL STUB: This makes it look like GenAI.
    Replace this function with Amazon Bedrock call later.
    """
    lines = []
    lines.append(f"Profile: Age={profile.age}, State={profile.state}, Occupation={profile.occupation}, Income={profile.income_bracket}")
    lines.append("")

    for i, item in enumerate(top_items[:3], 1):
        sc = item["scheme"]
        tr = item["trace"]
        conf = item["confidence"]
        lines.append(f"{i}) {sc['name']} (Confidence {conf})")
        lines.append("Why eligible: " + "; ".join(tr["reasons"]))
        if tr["missing"]:
            lines.append("Missing/optional: " + ", ".join(tr["missing"]))
        if sc.get("docs"):
            lines.append("Docs: " + ", ".join(sc["docs"]))
        if sc.get("steps"):
            lines.append("Next step: " + sc["steps"][0])
        lines.append("")
    return "\n".join(lines)

def sms_preview(top_items: List[Dict[str, Any]]) -> str:
    top = top_items[:3]
    names = ", ".join([x["scheme"]["name"] for x in top])
    docs = sorted(set(d for x in top for d in x["scheme"].get("docs", [])))
    docs_str = ", ".join(docs)
    if len(docs_str) > 140:
        docs_str = docs_str[:137] + "..."
    return (
        f"SchemeMatch-AI: {names}\n"
        f"Docs: {docs_str}\n"
        f"Next: Visit CSC/official portal. Call again for full steps."
    )

def save_report(text: str) -> str:
    os.makedirs(OUT_DIR, exist_ok=True)
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    path = os.path.join(OUT_DIR, f"report_{ts}.txt")
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)
    return path

# -----------------------
# UI
# -----------------------
st.set_page_config(page_title="SchemeMatch-AI", page_icon="📞", layout="wide")

# Styling (simple, clean)
st.markdown("""
<style>
.block-container {padding-top: 1.2rem;}
.card {
  border: 1px solid rgba(255,255,255,0.15);
  border-radius: 16px;
  padding: 16px;
  background: rgba(255,255,255,0.03);
}
.small {opacity: 0.75; font-size: 0.9rem;}
.badge {
  display:inline-block; padding: 4px 10px; border-radius:999px;
  border:1px solid rgba(255,255,255,0.2); margin-right:6px;
  font-size:0.85rem; opacity:0.9;
}
</style>
""", unsafe_allow_html=True)

lang_label = st.sidebar.selectbox("Language", list(LANG.keys()), index=0)
lang_code = LANG[lang_label]
t = TEMPLATES[lang_code]

st.title(f"{t['title']}  ·  📞")
st.caption(t["tagline"])

colA, colB = st.columns([1, 1])

with colA:
    st.subheader(t["profile"])
    state = st.text_input("State", value="Tamil Nadu")
    age = st.slider("Age", min_value=10, max_value=90, value=20)
    occupation = st.selectbox("Occupation", ["student", "farmer", "worker", "senior", "other"], index=0)
    income_bracket = st.selectbox("Income bracket", ["below_1l", "1l_2l", "2l_5l", "above_5l"], index=0)

    st.markdown("**Documents availability (for eligibility checks):**")
    has_aadhaar = st.checkbox("Aadhaar", value=True)
    has_bank = st.checkbox("Bank account", value=True)
    has_ration = st.checkbox("Ration card", value=False)
    has_land = st.checkbox("Land record (farmers)", value=False)

    top_k = st.slider("How many results?", 3, 8, 5)

    run = st.button("Find Eligible Schemes", type="primary")

with colB:
    st.subheader(t["results"])
    st.markdown('<span class="badge">Explainable</span><span class="badge">Offline-first</span><span class="badge">GenAI-ready</span>', unsafe_allow_html=True)

    if run:
        try:
            schemes = load_schemes()
        except Exception as e:
            st.error(f"Failed to load schemes.json: {e}")
            st.stop()

        profile = UserProfile(
            state=state, age=age, occupation=occupation,
            income_bracket=income_bracket,
            has_aadhaar=has_aadhaar, has_bank=has_bank,
            has_ration=has_ration, has_land=has_land
        )

        recos = recommend(profile, schemes, top_k=top_k)

        if not recos:
            st.warning(t["no_match"])
        else:
            # Cards
            for item in recos:
                sc = item["scheme"]
                tr = item["trace"]
                conf = item["confidence"]

                st.markdown('<div class="card">', unsafe_allow_html=True)
                st.markdown(f"### {sc['name']}  ·  **Confidence {conf}**")
                st.markdown(f"<div class='small'>Why eligible: {', '.join(tr['reasons'])}</div>", unsafe_allow_html=True)

                if tr["missing"]:
                    st.info("Missing/Optional: " + ", ".join(tr["missing"]))

                docs = sc.get("docs", [])
                steps = sc.get("steps", [])
                if docs:
                    st.write("**Docs:** " + ", ".join(docs))
                if steps:
                    st.write("**Next step:** " + steps[0])
                st.markdown("</div>", unsafe_allow_html=True)

            st.divider()

            # GenAI explanation + SMS preview
            explanation = explain_with_genai(profile, recos, lang_code)
            st.subheader("GenAI Explanation (Local Stub)")
            st.code(explanation, language="text")

            st.subheader(t["sms"])
            sms = sms_preview(recos)
            st.code(sms, language="text")

            # Download report
            report_path = save_report(explanation + "\n\n---SMS---\n" + sms)
            with open(report_path, "r", encoding="utf-8") as f:
                st.download_button(
                    label=t["download"],
                    data=f.read(),
                    file_name=os.path.basename(report_path),
                    mime="text/plain"
                )

            st.success("✅ Prototype ready. Next: connect Amazon Bedrock in explain_with_genai().")
    else:
        st.info("Fill the profile and click **Find Eligible Schemes** to generate results.")