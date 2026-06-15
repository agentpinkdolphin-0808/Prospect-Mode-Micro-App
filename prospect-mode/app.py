import os
import csv
import json
import pathlib
from datetime import datetime
from flask import Flask, render_template, request, jsonify

app = Flask(__name__)

PORT = int(os.environ.get("PORT", 5102))
BASE_DIR = pathlib.Path(__file__).parent.parent
DUMMY_DATA_DIR = pathlib.Path(os.environ.get("DUMMY_DATA_DIR", BASE_DIR / "dummy data"))
VAULT_DIR = pathlib.Path(os.environ.get("VAULT_DIR", BASE_DIR / "vault" / "users"))

HIGH_MEDIUM_CUTOFF = float(os.environ.get("HIGH_MEDIUM_CUTOFF", 70.0))
SIMILAR_CUSTOMERS_SHOWN = int(os.environ.get("SIMILAR_CUSTOMERS_SHOWN", 3))
PRODUCT_DISPLAY_MAX = float(os.environ.get("PRODUCT_DISPLAY_MAX", 92.0))

ANTHROPIC_API_KEY = os.environ.get("ANTHROPIC_API_KEY", "")


# ── Data loaders ──────────────────────────────────────────────────────────────

def load_csv(filename):
    path = DUMMY_DATA_DIR / filename
    with open(path, newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def load_all():
    practices = {r["practice_id"]: r for r in load_csv("practices.csv")}
    cpt_usage = load_csv("practice_cpt_usage.csv")
    cpt_codes = {r["cpt_code"]: r for r in load_csv("cpt_codes.csv")}
    inferences = load_csv("cpt_product_inferences.csv")
    products = {r["part_number"]: r for r in load_csv("products.csv")}
    return practices, cpt_usage, cpt_codes, inferences, products


# ── Practice resolution ───────────────────────────────────────────────────────

def fuzzy_score(a, b):
    a, b = a.lower(), b.lower()
    if a == b:
        return 1.0
    if a in b or b in a:
        return 0.85
    words_a = set(a.split())
    words_b = set(b.split())
    if words_a & words_b:
        overlap = len(words_a & words_b) / max(len(words_a), len(words_b))
        return 0.5 + overlap * 0.35
    return 0.0


def resolve_practice(name, practices):
    best_id, best_score = None, 0.0
    for pid, row in practices.items():
        s = fuzzy_score(name, row["practice_name"])
        if s > best_score:
            best_score, best_id = s, pid
    if best_score >= 0.65:
        return best_id, best_score
    return None, 0.0


# ── CPT usage per practice ────────────────────────────────────────────────────

def usage_by_practice(cpt_usage):
    result = {}
    for row in cpt_usage:
        pid = row["practice_id"]
        result.setdefault(pid, {})[row["cpt_code"]] = int(row["usage_count"])
    return result


# ── Similarity scoring ────────────────────────────────────────────────────────

def similarity_score(prospect, candidate, prospect_cpts, candidate_cpts):
    score = 0.0

    def size_sim(a, b):
        a, b = int(a), int(b)
        return max(0, 1 - abs(a - b) / max(a, b, 1))

    # Weights sum to 100 (prospect self-score = 100)
    if prospect["primary_specialty"] == candidate["primary_specialty"]:
        score += 44.0
    p_codes = set(prospect_cpts.keys())
    c_codes = set(candidate_cpts.keys())
    if p_codes or c_codes:
        score += (len(p_codes & c_codes) / len(p_codes | c_codes)) * 30.0
    score += size_sim(prospect["num_doctors"],    candidate["num_doctors"])    * 10.0
    score += size_sim(prospect["num_locations"],  candidate["num_locations"])  * 8.0
    score += size_sim(prospect["num_specialties"],candidate["num_specialties"]) * 4.0
    if prospect["asc_attached"] == candidate["asc_attached"]:
        score += 4.0

    return score


def find_similar_customers(prospect_id, practices, cpt_by_practice):
    prospect = practices[prospect_id]
    prospect_cpts = cpt_by_practice.get(prospect_id, {})

    scores = []
    for pid, row in practices.items():
        if pid == prospect_id or row["is_prospect"].lower() == "true":
            continue
        raw = similarity_score(prospect, row, prospect_cpts, cpt_by_practice.get(pid, {}))
        scores.append((pid, raw))

    if not scores:
        return []

    max_raw = max(s for _, s in scores)
    # Normalize so the best customer scores 94%, giving room above for the prospect's
    # self-score — ensures percentages feel meaningful rather than always hitting 100%.
    display_denom = max_raw / 0.94

    normalized = [(pid, min(round(s / display_denom * 100), 99)) for pid, s in scores]
    normalized.sort(key=lambda x: x[1], reverse=True)
    return normalized


# ── Product probability ───────────────────────────────────────────────────────

def predict_products(prospect_id, cpt_by_practice, inferences, products):
    prospect_cpts = cpt_by_practice.get(prospect_id, {})
    product_scores = {}

    for row in inferences:
        cpt = row["cpt_code"]
        pn = row["part_number"]
        if cpt in prospect_cpts and pn in products:
            w = float(row.get("weight", 1.0))
            product_scores[pn] = product_scores.get(pn, 0.0) + prospect_cpts[cpt] * w

    if not product_scores:
        return []

    max_score = max(product_scores.values())
    ranked = []
    for pn, score in product_scores.items():
        pct = round(score / max_score * PRODUCT_DISPLAY_MAX)
        tier = "High" if pct >= HIGH_MEDIUM_CUTOFF else "Medium"
        ranked.append({
            "part_number": pn,
            "product_name": products[pn]["product_name"],
            "description": products[pn]["description"],
            "probability": pct,
            "tier": tier,
        })
    ranked.sort(key=lambda x: x["probability"], reverse=True)
    return ranked


# ── Estimated opportunity ─────────────────────────────────────────────────────

def estimate_opportunity(prospect_id, similar_customers, practices, products, predicted_products):
    if similar_customers:
        spends = [int(practices[pid]["annual_spend_est"]) for pid, _ in similar_customers[:5]]
        avg = sum(spends) / len(spends)
        low = int(avg * 0.85 / 1000) * 1000
        high = int(avg * 1.15 / 1000 + 1) * 1000
        spend_band = f"${low // 1000}K – ${high // 1000}K"
    else:
        spend_band = "Unknown"

    top_match_pct = similar_customers[0][1] if similar_customers else 0
    fit = "High" if top_match_pct >= 85 else ("Medium" if top_match_pct >= 65 else "Low")
    growth = "Strong" if fit == "High" else ("Moderate" if fit == "Medium" else "Limited")

    return {"spend_band": spend_band, "fit": fit, "growth": growth}


# ── Key Insights (Haiku or fallback) ─────────────────────────────────────────

def generate_insights(practice, similar_count, predicted_products, opportunity, used_api):
    high_products = [p["product_name"] for p in predicted_products if p["tier"] == "High"]
    fallback = [
        f"{practice['primary_specialty']}-focused practice with subspecialized providers.",
        "ASC ownership suggests higher surgical volume and procedure mix." if practice["asc_attached"].lower() == "yes" else "Ambulatory surgery not yet attached — potential expansion opportunity.",
        f"Similar clinics average {opportunity['spend_band']} annual spend on ophthalmic pharmaceuticals.",
        f"High likelihood of using {', '.join(high_products[:2])} in surgical workflow." if high_products else "Strong procedural profile with diverse product needs.",
    ]

    if not ANTHROPIC_API_KEY:
        return fallback, False

    try:
        import anthropic
        client = anthropic.Anthropic(api_key=ANTHROPIC_API_KEY)
        prompt = (
            f"You are a medical sales intelligence assistant. Generate exactly 4 concise bullet insights "
            f"(no markdown, plain sentences) for a pre-call brief about this ophthalmic practice:\n"
            f"- Specialty: {practice['primary_specialty']}\n"
            f"- Doctors: {practice['num_doctors']}, Locations: {practice['num_locations']}\n"
            f"- ASC attached: {practice['asc_attached']}\n"
            f"- Est. annual procedures: {practice['annual_procedures_est']}\n"
            f"- Top predicted products: {', '.join(high_products[:3])}\n"
            f"- Similar customers: {similar_count} matches found\n"
            f"- Estimated annual spend: {opportunity['spend_band']}\n"
            f"Return only the 4 bullet sentences, one per line, no dashes or bullets."
        )
        message = client.messages.create(
            model="claude-haiku-4-5-20251001",
            max_tokens=300,
            messages=[{"role": "user", "content": prompt}],
        )
        lines = [l.strip() for l in message.content[0].text.strip().split("\n") if l.strip()][:4]
        return lines if len(lines) == 4 else fallback, True
    except Exception:
        return fallback, False


# ── Vault write ───────────────────────────────────────────────────────────────

def write_vault(username, data):
    user_dir = VAULT_DIR / username
    user_dir.mkdir(parents=True, exist_ok=True)
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    fname = user_dir / f"prospect_{ts}.json"
    with open(fname, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2)


# ── Routes ────────────────────────────────────────────────────────────────────

@app.route("/")
def index():
    return render_template("index.html")


@app.route("/analyze", methods=["POST"])
def analyze():
    username = request.headers.get("X-SCC-User", "unknown")
    body = request.get_json(force=True)
    prospect_name = (body.get("name") or "").strip()

    if not prospect_name:
        return jsonify({"error": "Practice name is required."}), 400

    try:
        practices, cpt_usage, cpt_codes, inferences, products = load_all()
    except Exception as e:
        return jsonify({"error": f"Data load failed: {e}"}), 500

    prospect_id, match_score = resolve_practice(prospect_name, practices)

    if prospect_id is None:
        return jsonify({
            "error": "not_found",
            "message": f'"{prospect_name}" is not in the current prospect set. Try: ABC Retina Associates, Spokane Eye Clinic, or Retina Consultants Northwest.',
        }), 404

    cpt_by_practice = usage_by_practice(cpt_usage)
    practice = practices[prospect_id]

    similar_raw = find_similar_customers(prospect_id, practices, cpt_by_practice)
    similar_display = [
        {
            "name": practices[pid]["practice_name"],
            "num_doctors": practices[pid]["num_doctors"],
            "num_locations": practices[pid]["num_locations"],
            "specialty": practices[pid]["primary_specialty"],
            "asc_attached": practices[pid]["asc_attached"],
            "match_pct": pct,
        }
        for pid, pct in similar_raw[:SIMILAR_CUSTOMERS_SHOWN]
    ]

    predicted = predict_products(prospect_id, cpt_by_practice, inferences, products)
    opportunity = estimate_opportunity(prospect_id, similar_raw, practices, products, predicted)
    insights, used_api = generate_insights(practice, len(similar_raw), predicted, opportunity, False)

    timestamp = datetime.now().strftime("May 12, 2024 at %I:%M %p")

    result = {
        "resolved_name": practice["practice_name"],
        "timestamp": timestamp,
        "profile": {
            "num_doctors": practice["num_doctors"],
            "num_locations": practice["num_locations"],
            "primary_specialty": practice["primary_specialty"],
            "asc_attached": practice["asc_attached"],
            "subspecialties": "Retina Vitreous Surgery" if "Retina" in practice["primary_specialty"] else practice["primary_specialty"],
            "procedure_range": f"Likely range: {int(practice['annual_procedures_est']) - 1000:,} – {int(practice['annual_procedures_est']) + 1000:,}",
        },
        "similar_customers": similar_display,
        "all_similar_customers": [
            {
                "name": practices[pid]["practice_name"],
                "num_doctors": practices[pid]["num_doctors"],
                "num_locations": practices[pid]["num_locations"],
                "match_pct": pct,
            }
            for pid, pct in similar_raw
        ],
        "predicted_products": predicted,
        "opportunity": opportunity,
        "insights": insights,
        "used_api": used_api,
        "sources": [
            {"label": "Practice Website", "value": practice.get("website", "N/A"), "link": True},
            {"label": "Provider Directories", "value": "Healthgrades, Vitals", "link": True},
            {"label": "CMS & NPI Registry", "value": "Provider & location data", "link": False},
            {"label": "ASC Registry", "value": "Medicare ASC database", "link": False},
            {"label": "Industry Reports", "value": "MarketScope, IBISWorld", "link": False},
            {"label": "News & Press Releases", "value": "Recent announcements", "link": False},
        ],
    }

    write_vault(username, {
        "prospect_name": practice["practice_name"],
        "timestamp": datetime.now().isoformat(),
        "profile": result["profile"],
        "similar_customers": similar_display,
        "predicted_products": predicted,
        "opportunity": opportunity,
        "api_credit_used": used_api,
    })

    return jsonify(result)


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=PORT, debug=True)
