import json
import math
import os
from collections import Counter
from datetime import datetime, timedelta

import joblib
import numpy as np
import pandas as pd

ARTIFACT_PATH = os.path.join(os.path.dirname(__file__), "transaction_category_model.pkl")

CATEGORY_MAP = {
    0: "Entertainment",
    1: "Groceries",
    2: "Healthcare",
    3: "Online_Shopping",
    4: "Restaurants",
    5: "Shopping",
    6: "Travel",
    7: "Utilities",
}

CATEGORY_TO_ID = {v: k for k, v in CATEGORY_MAP.items()}
ALL_CATEGORIES = list(CATEGORY_MAP.values())

# Extended FinLens seeded categories accepted for feedback & keyword/history overrides
EXTRA_CATEGORY_IDS = {
    "Cloud & Infrastructure": 8,
    "Investments & Treasury": 9,
}

# Threshold below which a prediction is considered ambiguous / flagged for user review
REVIEW_CONFIDENCE_THRESHOLD = 0.55

# Middle rupee zone where empirical distributions overlap heavily (Rs 185 - Rs 3,678)
AMBIGUOUS_AMT_LOW = 185.0
AMBIGUOUS_AMT_HIGH = 3678.0

# Layer 1 keywords (specific Indian merchants & descriptors; fixes swiggy/zomato -> Restaurants)
KEYWORD_RULES = {
    "Healthcare": (
        "hospital", "health", "pharmacy", "clinic", "med", "doctor", "apollo",
        "practo", "pharmeasy", "1mg", "diagnostic", "lab", "dentist", "chemist",
    ),
    "Groceries": (
        "supermart", "grocery", "groceries", "dmart", "blinkit", "zepto",
        "bigbasket", "kirana", "mart", "fresh", "dairy", "vegetable", "ration", "reliance smart",
    ),
    "Restaurants": (
        "swiggy", "zomato", "cafe", "coffee", "restaurant", "starbucks",
        "bistro", "dine", "kitchen", "bakery", "pizza", "burger", "tea", "chai", "bar", "food",
    ),
    "Entertainment": (
        "cinema", "movie", "pvr", "imax", "theatre", "netflix", "spotify",
        "hotstar", "bookmyshow", "concert", "gaming", "steam", "prime video", "cult", "gym",
    ),
    "Utilities": (
        "power", "electricity", "utility", "bill", "water", "cesc", "bescom",
        "gas", "broadband", "jio", "airtel", "fiber", "recharge", "wifi", "rent", "maintenance",
    ),
    "Travel": (
        "flight", "airline", "indigo", "travel", "uber", "ola", "rapido",
        "railway", "irctc", "metro", "hotel", "makemytrip", "fuel", "petrol", "diesel", "bpcl", "hpcl", "iocl",
    ),
    "Online_Shopping": (
        "amazon", "flipkart", "myntra", "ajio", "meesho", "nykaa", "online order", "ecommerce", "techzone",
    ),
    "Shopping": (
        "mall", "store", "retail", "apparel", "fashion", "croma", "electronics", "boutique", "supplies",
    ),
}

# Log-normal empirical price-prior anchors (log1p(INR) center, wide sigma reflecting real overlap)
LOG_AMOUNT_PRIORS = {
    "Travel":          (5.45, 1.35, 0.11),
    "Entertainment":   (5.70, 0.90, 0.09),
    "Restaurants":     (5.85, 1.00, 0.15),
    "Healthcare":      (6.10, 1.05, 0.08),
    "Groceries":       (6.65, 1.00, 0.19),
    "Online_Shopping": (7.10, 1.10, 0.13),
    "Utilities":       (7.25, 1.10, 0.12),
    "Shopping":        (7.35, 1.15, 0.13),
}

# Module-level cache for model artifacts
_LOADED_ARTIFACTS = None


def _get_model_artifacts():
    global _LOADED_ARTIFACTS
    if _LOADED_ARTIFACTS is None and os.path.exists(ARTIFACT_PATH):
        try:
            _LOADED_ARTIFACTS = joblib.load(ARTIFACT_PATH)
        except Exception:
            from util.logger import logger
            logger.info("[MODEL] PKL artifact unavailable; using 3-layer hybrid classifier prior.")
            _LOADED_ARTIFACTS = False
    return _LOADED_ARTIFACTS if _LOADED_ARTIFACTS else None


def get_class_id(category: str) -> int:
    if category in CATEGORY_TO_ID:
        return CATEGORY_TO_ID[category]
    if category in EXTRA_CATEGORY_IDS:
        return EXTRA_CATEGORY_IDS[category]
    return CATEGORY_TO_ID["Shopping"]


def _normalize_probs(prob_dict: dict) -> dict:
    total = sum(max(0.0, float(v)) for v in prob_dict.values())
    if total <= 0:
        n = len(ALL_CATEGORIES)
        return {c: 1.0 / n for c in ALL_CATEGORIES}
    return {c: max(0.0, float(prob_dict.get(c, 0.0))) / total for c in ALL_CATEGORIES}


def _normalized_entropy(prob_dict: dict) -> float:
    n = len(prob_dict)
    if n <= 1:
        return 0.0
    h = 0.0
    for p in prob_dict.values():
        if p > 1e-12:
            h -= p * math.log(p)
    return min(1.0, max(0.0, h / math.log(n)))


def _parse_timestamp(ts_val):
    if isinstance(ts_val, datetime):
        return ts_val
    if isinstance(ts_val, str) and ts_val.strip():
        try:
            return datetime.fromisoformat(ts_val.replace("Z", "+00:00")).replace(tzinfo=None)
        except Exception:
            pass
    return datetime.utcnow()


def _text_signal_probs(receiver: str, location: str):
    """Layer 1: Lexical match over merchant/receiver + location descriptor."""
    combined = f"{receiver} {location}".lower().strip()
    scores = {}
    matched_hits = {}
    for cat, keywords in KEYWORD_RULES.items():
        hits = [kw for kw in keywords if kw in combined]
        if hits:
            # Stronger weight for more specific / longer keyword hits
            scores[cat] = sum(1.0 + min(len(kw), 10) * 0.08 for kw in hits)
            matched_hits[cat] = hits

    if not scores:
        return None, 0.0, {}

    # Convert hit counts into sharpened probability distribution
    probs = {c: 0.01 for c in ALL_CATEGORIES}
    for c, sc in scores.items():
        probs[c] += sc * 1.5
    norm = _normalize_probs(probs)
    strength = min(0.95, 0.62 + 0.14 * max(len(v) for v in matched_hits.values()))
    return norm, strength, matched_hits


def _history_signal_probs(sender_id=None, receiver_id=None):
    """
    Layer 2: Counterparty history memory from Postgres/SQLite.
    Strongly prioritizes user-confirmed feedback over unverified predictions.
    """
    if not sender_id and not receiver_id:
        return None, 0.0, {"reason": "no_party_ids"}

    try:
        from database.models import ClassifierFeedback, TransactionLog, TransactionClassification

        # 1. Check user-confirmed active-learning feedback for exact (sender_id, receiver_id)
        fb_q = ClassifierFeedback.query.filter(ClassifierFeedback.user_confirmed_category.isnot(None))
        if sender_id and receiver_id:
            fb_q = fb_q.filter_by(sender_id=sender_id, receiver_id=receiver_id)
        elif receiver_id:
            fb_q = fb_q.filter_by(receiver_id=receiver_id)
        else:
            return None, 0.0, {"reason": "no_receiver_id"}

        fb_rows = fb_q.order_by(ClassifierFeedback.updated_at.desc()).limit(25).all()
        if fb_rows:
            confirmed = [r.user_confirmed_category for r in fb_rows if r.user_confirmed_category in ALL_CATEGORIES]
            if confirmed:
                cnt = Counter(confirmed)
                probs = {c: cnt.get(c, 0) + 0.05 for c in ALL_CATEGORIES}
                norm = _normalize_probs(probs)
                top_share = max(cnt.values()) / len(confirmed)
                strength = min(0.98, 0.78 + 0.18 * top_share)
                return norm, strength, {"source": "user_verified_history", "count": len(confirmed)}

        # 2. Fallback to historical classified transactions with same receiver (preferring same sender)
        tx_q = (
            TransactionLog.query
            .join(TransactionClassification, TransactionClassification.transaction_id == TransactionLog.id)
            .with_entities(TransactionClassification.category)
        )
        if sender_id and receiver_id:
            pair_rows = tx_q.filter(
                TransactionLog.sender_id == sender_id,
                TransactionLog.receiver_id == receiver_id,
            ).order_by(TransactionLog.timestamp.desc()).limit(30).all()
        else:
            pair_rows = []

        if not pair_rows and receiver_id:
            pair_rows = tx_q.filter(
                TransactionLog.receiver_id == receiver_id
            ).order_by(TransactionLog.timestamp.desc()).limit(30).all()

        valid_cats = [r[0] for r in pair_rows if r[0] in ALL_CATEGORIES]
        if valid_cats:
            cnt = Counter(valid_cats)
            probs = {c: cnt.get(c, 0) + 0.15 for c in ALL_CATEGORIES}
            norm = _normalize_probs(probs)
            top_share = max(cnt.values()) / len(valid_cats)
            # Moderate strength so a large corpus of consistent history beats random amounts
            strength = min(0.86, 0.40 + 0.25 * top_share + 0.04 * min(len(valid_cats), 5))
            return norm, strength, {"source": "ledger_history", "count": len(valid_cats)}
    except Exception:
        # Safe when called outside app context (e.g., standalone script)
        return None, 0.0, {"reason": "db_unavailable"}

    return None, 0.0, {"reason": "no_prior_history"}


def _user_tx_context(sender_id, tx_dt: datetime, current_amount: float):
    """Fetches real 30-day average spend & 24h transaction count for model features."""
    if not sender_id:
        return current_amount, 1
    try:
        from database.models import TransactionLog
        since_30d = tx_dt - timedelta(days=30)
        since_24h = tx_dt - timedelta(hours=24)
        recent = TransactionLog.query.filter(
            TransactionLog.sender_id == sender_id,
            TransactionLog.timestamp >= since_30d,
        ).with_entities(TransactionLog.amount, TransactionLog.timestamp).all()

        if not recent:
            return current_amount, 1
        avg_30d = float(np.mean([float(r[0]) for r in recent])) or current_amount
        count_24h = sum(1 for _, ts in recent if ts and ts >= since_24h)
        return avg_30d, max(1, count_24h)
    except Exception:
        return current_amount, 1


def _amount_log_prior_probs(amount: float) -> dict:
    """Empirical log-normal Bayes prior reflecting real overlapping rupee spreads."""
    x = math.log1p(max(0.0, float(amount)))
    log_post = {}
    for cat, (mu, sigma, prior) in LOG_AMOUNT_PRIORS.items():
        z = (x - mu) / sigma
        log_post[cat] = math.log(prior) - math.log(sigma) - 0.5 * (z * z)
    max_lp = max(log_post.values())
    exps = {c: math.exp(v - max_lp) for c, v in log_post.items()}
    return _normalize_probs(exps)


def _ml_amount_probs(amount: float, payment_method: str, tx_dt: datetime, sender_id, matched_hits: dict):
    """
    Layer 3: Uses transaction_category_model.pkl with real timestamp/user features
    if available, otherwise falls back to the calibrated empirical log-amount prior.
    """
    artifacts = _get_model_artifacts()
    if artifacts:
        try:
            model = artifacts["model"]
            trained_feature_names = artifacts["feature_names"]
            avg_30d, count_24h = _user_tx_context(sender_id, tx_dt, amount)

            receiver_type = "Merchant"
            if "Healthcare" in matched_hits:
                receiver_type = "Hospital"
            elif "Groceries" in matched_hits or "Shopping" in matched_hits:
                receiver_type = "Store"
            elif "Restaurants" in matched_hits:
                receiver_type = "Restaurant"

            hour = tx_dt.hour
            is_weekend = 1 if tx_dt.weekday() >= 5 else 0
            model_input = {
                "amount": amount,
                "user_30d_avg_amount": avg_30d,
                "amount_ratio_vs_user_avg": round(amount / max(avg_30d, 1.0), 4),
                "tx_count_last_24h": count_24h,
                "distance_from_home_km": 2.0,
                "distance_from_work_km": 10.0,
                "is_at_home": 0,
                "is_at_work": 0,
                "is_in_mall": 1 if ("Groceries" in matched_hits or "Shopping" in matched_hits) else 0,
                "is_in_hospital": 1 if "Healthcare" in matched_hits else 0,
                "is_out_of_city": 1 if "Travel" in matched_hits else 0,
                "hour_of_day": hour,
                "is_weekend": is_weekend,
                "is_work_hours": 1 if 9 <= hour <= 18 and not is_weekend else 0,
                "is_late_night": 1 if (hour >= 22 or hour <= 5) else 0,
                "is_payday": 1 if tx_dt.day <= 5 else 0,
                "is_festival_season": 1 if tx_dt.month in (10, 11) else 0,
                "is_holiday": 0,
                "payment_method": payment_method,
                "sender_type": "Public_Client",
                "receiver_type": receiver_type,
            }

            df_raw = pd.DataFrame([model_input])
            df_encoded = pd.get_dummies(df_raw, columns=["payment_method", "sender_type", "receiver_type"], dtype=int)
            df_final = df_encoded.reindex(columns=trained_feature_names, fill_value=0)
            raw_proba = model.predict_proba(df_final)[0]
            probs = {CATEGORY_MAP[i]: float(raw_proba[i]) for i in range(len(raw_proba)) if i in CATEGORY_MAP}
            return _normalize_probs(probs), "pkl_model"
        except Exception:
            pass

    return _amount_log_prior_probs(amount), "log_amount_prior"


def predict_transaction_category(raw_tx: dict):
    """Returns tuple: (category, confidence, class_id)."""
    res = get_prediction_details(raw_tx)
    return res["category"], res["confidence"], res["class_id"]


def get_prediction_details(raw_tx: dict) -> dict:
    """
    3-layer uncertainty-aware hybrid classifier:
      1. Text & merchant lexical signal (receiver + location)
      2. Counterparty history memory (user-verified feedback + past ledger rows)
      3. Amount price prior (PKL model w/ real timestamp & 30d user avg, or log-amount prior)

    Explicitly flags overlapping / randomly distributed data points (`needs_review=True`)
    and returns Top-3 probability candidates for 1-click user verification.
    """
    location = (raw_tx.get("location") or "").strip()
    receiver = (raw_tx.get("receiver") or "").strip()
    amount = float(raw_tx.get("amount", 0.0) or 0.0)
    payment_method = raw_tx.get("payment_method", "UPI")
    sender_id = raw_tx.get("sender_id")
    receiver_id = raw_tx.get("receiver_id")
    tx_dt = _parse_timestamp(raw_tx.get("timestamp"))

    is_ambiguous_amount_zone = AMBIGUOUS_AMT_LOW <= amount <= AMBIGUOUS_AMT_HIGH

    text_probs, text_strength, matched_hits = _text_signal_probs(receiver, location)
    hist_probs, hist_strength, hist_meta = _history_signal_probs(sender_id, receiver_id)
    amt_probs, amt_backend = _ml_amount_probs(amount, payment_method, tx_dt, sender_id, matched_hits)

    # Dynamic weight allocation (prioritizes verified history & explicit text over noisy amount)
    w_hist = hist_strength if hist_probs is not None else 0.0
    w_text = text_strength if text_probs is not None else 0.0
    w_amt = 0.25 if (hist_probs is not None or text_probs is not None) else 1.0

    # If exact user-verified feedback exists, let it dominate tie-breaking
    if hist_probs is not None and hist_meta.get("source") == "user_verified_history":
        w_hist = max(w_hist, 1.35)

    total_w = w_hist + w_text + w_amt
    fused = {}
    for cat in ALL_CATEGORIES:
        val = (
            (w_text * (text_probs[cat] if text_probs else 0.0))
            + (w_hist * (hist_probs[cat] if hist_probs else 0.0))
            + (w_amt * amt_probs[cat])
        ) / total_w
        fused[cat] = val

    fused = _normalize_probs(fused)
    ranked = sorted(fused.items(), key=lambda x: x[1], reverse=True)
    pred_cat, confidence = ranked[0]
    top_candidates = [
        {"category": c, "probability": round(float(p), 4)}
        for c, p in ranked[:3]
    ]
    uncertainty = _normalized_entropy(fused)

    # Determine transparent decision source
    if hist_probs is not None and hist_meta.get("source") == "user_verified_history":
        decision_source = "counterparty_history"
        explanation = f"Matched {hist_meta['count']} user-verified transfer(s) to this counterparty."
    elif text_probs is not None and hist_probs is not None:
        decision_source = "fused"
        kw_sample = next(iter(matched_hits.values()))[:2]
        explanation = f"Combined merchant cues ({', '.join(kw_sample)}) with {hist_meta.get('count', 0)} past transfer(s) and amount prior."
    elif text_probs is not None:
        decision_source = "text_rules"
        kw_sample = matched_hits.get(pred_cat) or next(iter(matched_hits.values()))
        explanation = f"Matched merchant/descriptor keyword(s): {', '.join(kw_sample[:3])}."
    elif hist_probs is not None:
        decision_source = "counterparty_history"
        explanation = f"Used {hist_meta.get('count', 0)} prior transaction(s) with this counterparty to break price ambiguity."
    else:
        decision_source = "ml_amount_prior"
        if is_ambiguous_amount_zone:
            explanation = (
                f"No merchant keyword or counterparty history. Rs {amount:,.0f} sits inside the "
                f"overlapping Rs {AMBIGUOUS_AMT_LOW:,.0f}-Rs {AMBIGUOUS_AMT_HIGH:,.0f} zone — please verify."
            )
        else:
            explanation = f"No merchant keyword or history; used amount price prior ({amt_backend})."

    # Dampen overconfident legacy PKL probabilities when amount is the ONLY signal
    # inside the overlapping Rs 185 - Rs 3,678 zone so Top-3 chips match actual confidence
    if decision_source == "ml_amount_prior" and is_ambiguous_amount_zone:
        emp_prior = _amount_log_prior_probs(amount)
        fused = _normalize_probs({c: 0.25 * fused[c] + 0.75 * emp_prior[c] for c in ALL_CATEGORIES})
        ranked = sorted(fused.items(), key=lambda x: x[1], reverse=True)
        pred_cat, confidence = ranked[0]
        top_candidates = [
            {"category": c, "probability": round(float(p), 4)}
            for c, p in ranked[:3]
        ]
        uncertainty = _normalized_entropy(fused)

    needs_review = (confidence < REVIEW_CONFIDENCE_THRESHOLD) or (
        decision_source == "ml_amount_prior" and is_ambiguous_amount_zone
    )

    return {
        "category": pred_cat,
        "confidence": round(float(confidence), 4),
        "class_id": get_class_id(pred_cat),
        "decision_source": decision_source,
        "uncertainty_score": round(float(uncertainty), 4),
        "needs_review": bool(needs_review),
        "is_ambiguous_amount_zone": bool(is_ambiguous_amount_zone),
        "top_candidates": top_candidates,
        "signal_weights": {
            "text": round(w_text / total_w, 3),
            "history": round(w_hist / total_w, 3),
            "amount": round(w_amt / total_w, 3),
        },
        "amount_backend": amt_backend,
        "explanation": explanation,
        "timestamp_hour": tx_dt.hour,
        "is_weekend": tx_dt.weekday() >= 5,
    }


def serialize_top_candidates(candidates: list) -> str:
    return json.dumps(candidates or [])
