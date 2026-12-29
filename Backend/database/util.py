import json
from datetime import datetime
from sqlalchemy.orm import aliased
from sqlalchemy import func
from werkzeug.security import generate_password_hash

from database.models import (
    db,
    UserBasicDetails,
    UserSpendingProfile,
    TransactionLog,
    TransactionClassification,
    ClassifierFeedback,
)


def get_user_by_username(username):
    return UserBasicDetails.query.filter_by(username=username).first()


def get_user_by_id(user_id):
    return UserBasicDetails.query.get(user_id)


def fetch_all_users():
    return UserBasicDetails.query.order_by(UserBasicDetails.id.asc()).all()


def create_user(username, password_hash, user_type="Personal", initial_balance=10000.0):
    user = UserBasicDetails(
        username=username,
        password_hash=password_hash,
        user_type=user_type,
        balance=initial_balance,
    )
    db.session.add(user)
    db.session.commit()
    return user


def deposit_to_user(user_id, amount):
    user = get_user_by_id(user_id)
    if not user:
        raise ValueError("User not found.")
    if amount <= 0:
        raise ValueError("Deposit amount must be greater than zero.")
    user.balance += amount
    db.session.commit()
    return user


def execute_transfer(
    sender_id,
    receiver_id,
    amount,
    payment_method,
    location,
    category,
    confidence,
    class_id,
    prediction_meta=None,
    override_category=None,
):
    sender = get_user_by_id(sender_id)
    receiver = get_user_by_id(receiver_id)

    if not sender or not receiver:
        raise ValueError("Invalid sender or receiver ID.")
    if sender_id == receiver_id:
        raise ValueError("Sender and receiver cannot be the same account.")
    if sender.balance < amount:
        raise ValueError(f"Insufficient balance. Available: INR {sender.balance:,.2f}, Requested: INR {amount:,.2f}")

    now = datetime.utcnow()
    sender.balance -= amount
    receiver.balance += amount

    tx_log = TransactionLog(
        sender_id=sender_id,
        receiver_id=receiver_id,
        amount=amount,
        payment_method=payment_method,
        location=location,
        timestamp=now,
    )
    db.session.add(tx_log)
    db.session.flush()

    final_category = override_category if override_category else category
    final_confidence = 1.0 if override_category else float(confidence)

    classification_log = TransactionClassification(
        transaction_id=tx_log.id,
        category=final_category,
        confidence=final_confidence,
        class_id=class_id,
        created_at=now,
    )
    db.session.add(classification_log)

    meta = prediction_meta or {}
    fb = ClassifierFeedback(
        transaction_id=tx_log.id,
        sender_id=sender_id,
        receiver_id=receiver_id,
        amount=amount,
        payment_method=payment_method,
        location=location,
        timestamp_hour=meta.get("timestamp_hour", now.hour),
        is_weekend=bool(meta.get("is_weekend", now.weekday() >= 5)),
        predicted_category=meta.get("category", category),
        predicted_confidence=float(meta.get("confidence", confidence)),
        decision_source="user_verified" if override_category else meta.get("decision_source", "ml_amount_prior"),
        uncertainty_score=float(meta.get("uncertainty_score", 0.0)),
        top_candidates_json=json.dumps(meta.get("top_candidates") or []),
        needs_review=False if override_category else bool(meta.get("needs_review", False)),
        user_confirmed_category=override_category if override_category else None,
        created_at=now,
        updated_at=now,
    )
    db.session.add(fb)

    db.session.commit()
    return tx_log, classification_log, fb


def fetch_transactions_with_classification(user_id=None, category=None, search=None, limit=None):
    sender_alias = aliased(UserBasicDetails)
    receiver_alias = aliased(UserBasicDetails)

    query = (
        db.session.query(
            TransactionLog,
            TransactionClassification,
            ClassifierFeedback,
            sender_alias.username.label("sender_username"),
            receiver_alias.username.label("receiver_username"),
        )
        .outerjoin(
            TransactionClassification,
            TransactionClassification.transaction_id == TransactionLog.id,
        )
        .outerjoin(
            ClassifierFeedback,
            ClassifierFeedback.transaction_id == TransactionLog.id,
        )
        .outerjoin(sender_alias, sender_alias.id == TransactionLog.sender_id)
        .outerjoin(receiver_alias, receiver_alias.id == TransactionLog.receiver_id)
        .order_by(TransactionLog.timestamp.desc())
    )

    if user_id is not None:
        query = query.filter(
            (TransactionLog.sender_id == user_id) | (TransactionLog.receiver_id == user_id)
        )

    if category:
        query = query.filter(TransactionClassification.category.ilike(f"%{category}%"))

    if search:
        search_term = f"%{search}%"
        query = query.filter(
            (sender_alias.username.ilike(search_term))
            | (receiver_alias.username.ilike(search_term))
            | (TransactionLog.location.ilike(search_term))
            | (TransactionClassification.category.ilike(search_term))
        )

    if limit:
        query = query.limit(limit)

    results = query.all()
    rows = []

    for tx, classification, feedback, sender_username, receiver_username in results:
        category_val = classification.category if classification else "Uncategorized"
        confidence_val = float(classification.confidence) if classification else 0.0
        class_id_val = classification.class_id if classification else None
        top_candidates = []
        if feedback and feedback.top_candidates_json:
            try:
                top_candidates = json.loads(feedback.top_candidates_json)
            except Exception:
                top_candidates = []
        needs_review_val = (
            bool(feedback.needs_review)
            if feedback is not None
            else (confidence_val < 0.55)
        )
        source_val = feedback.decision_source if feedback else "legacy_model"
        uncertainty_val = float(feedback.uncertainty_score) if feedback else 0.0
        user_confirmed_val = feedback.user_confirmed_category if feedback else None
        user_note_val = feedback.user_note if feedback else None

        rows.append({
            "id": tx.id,
            "sender_id": tx.sender_id,
            "sender_username": sender_username or f"User #{tx.sender_id}",
            "receiver_id": tx.receiver_id,
            "receiver_username": receiver_username or f"User #{tx.receiver_id}",
            "amount": float(tx.amount),
            "payment_method": tx.payment_method,
            "location": tx.location,
            "timestamp": tx.timestamp.isoformat() if tx.timestamp else None,
            "category": category_val,
            "confidence": confidence_val,
            "class_id": class_id_val,
            "predicted_category": category_val,
            "predicted_confidence": confidence_val,
            "predicted_class_id": class_id_val,
            "decision_source": source_val,
            "uncertainty_score": uncertainty_val,
            "needs_review": needs_review_val,
            "top_candidates": top_candidates,
            "user_confirmed_category": user_confirmed_val,
            "user_note": user_note_val,
            "classification": {
                "category": category_val,
                "confidence": confidence_val,
                "class_id": class_id_val,
                "decision_source": source_val,
                "needs_review": needs_review_val,
                "uncertainty_score": uncertainty_val,
                "top_candidates": top_candidates,
            },
        })

    return rows


def fetch_user_transactions(user_id):
    return fetch_transactions_with_classification(user_id=user_id)


def get_ledger_stats():
    total_tx = TransactionLog.query.count()
    total_volume = db.session.query(func.coalesce(func.sum(TransactionLog.amount), 0.0)).scalar() or 0.0
    avg_amount = (total_volume / total_tx) if total_tx > 0 else 0.0

    total_users = UserBasicDetails.query.count()
    total_liquidity = db.session.query(func.coalesce(func.sum(UserBasicDetails.balance), 0.0)).scalar() or 0.0

    # Category breakdown
    cat_rows = (
        db.session.query(
            TransactionClassification.category,
            func.count(TransactionLog.id).label("count"),
            func.coalesce(func.sum(TransactionLog.amount), 0.0).label("total_amount"),
        )
        .join(TransactionLog, TransactionLog.id == TransactionClassification.transaction_id)
        .group_by(TransactionClassification.category)
        .order_by(func.sum(TransactionLog.amount).desc())
        .all()
    )

    categories = []
    for cat, count, amount in cat_rows:
        pct = (float(amount) / float(total_volume) * 100) if total_volume > 0 else 0.0
        categories.append({
            "category": cat,
            "count": count,
            "total_amount": round(float(amount), 2),
            "percentage": round(pct, 1),
        })

    # Payment methods breakdown
    pm_rows = (
        db.session.query(
            TransactionLog.payment_method,
            func.count(TransactionLog.id).label("count"),
            func.coalesce(func.sum(TransactionLog.amount), 0.0).label("total_amount"),
        )
        .group_by(TransactionLog.payment_method)
        .order_by(func.count(TransactionLog.id).desc())
        .all()
    )

    payment_methods = [
        {"method": pm, "count": count, "total_amount": round(float(amount), 2)}
        for pm, count, amount in pm_rows
    ]

    # Top Inflow Merchants
    merchant_rows = (
        db.session.query(
            UserBasicDetails.username,
            func.count(TransactionLog.id).label("count"),
            func.coalesce(func.sum(TransactionLog.amount), 0.0).label("total_amount"),
        )
        .join(UserBasicDetails, UserBasicDetails.id == TransactionLog.receiver_id)
        .filter(UserBasicDetails.user_type == "Business")
        .group_by(UserBasicDetails.username)
        .order_by(func.sum(TransactionLog.amount).desc())
        .limit(5)
        .all()
    )
    top_merchants = [
        {"name": name, "count": count, "total_amount": round(float(amount), 2)}
        for name, count, amount in merchant_rows
    ]

    # Monthly Trends (aggregated over all tx logs)
    all_txs = TransactionLog.query.order_by(TransactionLog.timestamp.asc()).all()
    monthly_map = {}
    for tx in all_txs:
        if tx.timestamp:
            m_key = tx.timestamp.strftime("%Y-%m")
            m_label = tx.timestamp.strftime("%b %Y")
            if m_key not in monthly_map:
                monthly_map[m_key] = {"month": m_key, "label": m_label, "total_amount": 0.0, "count": 0}
            monthly_map[m_key]["total_amount"] += float(tx.amount)
            monthly_map[m_key]["count"] += 1

    monthly_trends = sorted(list(monthly_map.values()), key=lambda x: x["month"])
    for m in monthly_trends:
        m["total_amount"] = round(m["total_amount"], 2)

    # Recent transactions
    recent = fetch_transactions_with_classification(limit=6)

    return {
        "total_transactions": total_tx,
        "total_volume": round(float(total_volume), 2),
        "avg_amount": round(float(avg_amount), 2),
        "total_users": total_users,
        "total_liquidity": round(float(total_liquidity), 2),
        "categories": categories,
        "payment_methods": payment_methods,
        "top_merchants": top_merchants,
        "monthly_trends": monthly_trends,
        "recent_transactions": recent,
    }


def serialize_profile(profile, user_id):
    if not profile:
        return {
            "user_id": user_id,
            "monthly_budget": 0.0,
            "income_range": "",
            "primary_city": "",
            "primary_goal": "",
            "updated_at": None,
        }
    return {
        "user_id": profile.user_id,
        "monthly_budget": round(float(profile.monthly_budget or 0.0), 2),
        "income_range": profile.income_range or "",
        "primary_city": profile.primary_city or "",
        "primary_goal": profile.primary_goal or "",
        "updated_at": profile.updated_at.isoformat() if profile.updated_at else None,
    }


def upsert_user_spending_profile(user_id, payload):
    user = get_user_by_id(user_id)
    if not user:
        raise ValueError("User not found.")

    profile = UserSpendingProfile.query.filter_by(user_id=user_id).first()
    if not profile:
        profile = UserSpendingProfile(user_id=user_id)
        db.session.add(profile)

    if "monthly_budget" in payload:
        try:
            profile.monthly_budget = max(0.0, float(payload.get("monthly_budget") or 0.0))
        except (ValueError, TypeError):
            raise ValueError("monthly_budget must be a valid non-negative number.")
    if "income_range" in payload:
        profile.income_range = str(payload.get("income_range") or "").strip()[:50]
    if "primary_city" in payload:
        profile.primary_city = str(payload.get("primary_city") or "").strip()[:100]
    if "primary_goal" in payload:
        profile.primary_goal = str(payload.get("primary_goal") or "").strip()[:120]

    profile.updated_at = datetime.utcnow()
    db.session.commit()
    return profile


def get_classifier_diagnostics(user_id=None):
    total_tx = TransactionLog.query
    if user_id is not None:
        total_tx = total_tx.filter(
            (TransactionLog.sender_id == user_id) | (TransactionLog.receiver_id == user_id)
        )
    total_tx_count = total_tx.count()

    fb_q = ClassifierFeedback.query
    if user_id is not None:
        fb_q = fb_q.filter(
            (ClassifierFeedback.sender_id == user_id) | (ClassifierFeedback.receiver_id == user_id)
        )
    fb_rows = fb_q.all()

    source_counts = {}
    confirmed_count = 0
    needs_review_count = 0
    avg_conf_vals = []
    avg_unc_vals = []

    for r in fb_rows:
        src = r.decision_source or "unknown"
        source_counts[src] = source_counts.get(src, 0) + 1
        if r.user_confirmed_category:
            confirmed_count += 1
        if r.needs_review and not r.user_confirmed_category:
            needs_review_count += 1
        avg_conf_vals.append(float(r.predicted_confidence or 0.0))
        avg_unc_vals.append(float(r.uncertainty_score or 0.0))

    # Also compute average confidence across TransactionClassification rows (covers seeded records)
    cls_q = db.session.query(func.avg(TransactionClassification.confidence))
    if user_id is not None:
        cls_q = cls_q.join(TransactionLog, TransactionLog.id == TransactionClassification.transaction_id).filter(
            (TransactionLog.sender_id == user_id) | (TransactionLog.receiver_id == user_id)
        )
    overall_avg_conf = float(cls_q.scalar() or 0.0)

    legacy_untracked = max(0, total_tx_count - len(fb_rows))
    if legacy_untracked > 0:
        source_counts["legacy_seeded"] = legacy_untracked

    return {
        "total_transactions": total_tx_count,
        "tracked_feedback_rows": len(fb_rows),
        "user_verified_count": confirmed_count,
        "needs_review_count": needs_review_count,
        "avg_confidence": round(overall_avg_conf, 4),
        "avg_uncertainty": round(sum(avg_unc_vals) / len(avg_unc_vals), 4) if avg_unc_vals else 0.0,
        "source_breakdown": [
            {"source": k, "count": v}
            for k, v in sorted(source_counts.items(), key=lambda x: -x[1])
        ],
    }


def get_user_dashboard_stats(user_id):
    user = get_user_by_id(user_id)
    if not user:
        return None

    txs = fetch_transactions_with_classification(user_id=user_id)
    sent_txs = [t for t in txs if t["sender_id"] == user_id]
    recv_txs = [t for t in txs if t["receiver_id"] == user_id]

    total_spent = sum(float(t["amount"]) for t in sent_txs)
    total_received = sum(float(t["amount"]) for t in recv_txs)
    avg_ticket = (total_spent / len(sent_txs)) if sent_txs else 0.0

    # Category spend breakdown (outflows; if a business account only receives, show inflows gracefully)
    active_txs = sent_txs if sent_txs else recv_txs
    basis = "outflow" if sent_txs else "inflow"
    basis_total = total_spent if sent_txs else total_received

    cat_map = {}
    counterparty_map = {}
    monthly_map = {}
    pm_map = {}

    for t in active_txs:
        cat = t["category"] or "Uncategorized"
        amt = float(t["amount"])
        if cat not in cat_map:
            cat_map[cat] = {"category": cat, "count": 0, "total_amount": 0.0}
        cat_map[cat]["count"] += 1
        cat_map[cat]["total_amount"] += amt

        cp_name = t["receiver_username"] if basis == "outflow" else t["sender_username"]
        cp_id = t["receiver_id"] if basis == "outflow" else t["sender_id"]
        if cp_id not in counterparty_map:
            counterparty_map[cp_id] = {
                "id": cp_id,
                "name": cp_name,
                "count": 0,
                "total_amount": 0.0,
                "top_category": cat,
            }
        counterparty_map[cp_id]["count"] += 1
        counterparty_map[cp_id]["total_amount"] += amt

        if t["timestamp"]:
            dt_str = t["timestamp"][:7]
            try:
                m_label = datetime.strptime(dt_str, "%Y-%m").strftime("%b %Y")
            except Exception:
                m_label = dt_str
            if dt_str not in monthly_map:
                monthly_map[dt_str] = {"month": dt_str, "label": m_label, "total_amount": 0.0, "count": 0}
            monthly_map[dt_str]["total_amount"] += amt
            monthly_map[dt_str]["count"] += 1

        pm = t["payment_method"] or "UPI"
        if pm not in pm_map:
            pm_map[pm] = {"method": pm, "count": 0, "total_amount": 0.0}
        pm_map[pm]["count"] += 1
        pm_map[pm]["total_amount"] += amt

    categories = []
    for item in cat_map.values():
        pct = (item["total_amount"] / basis_total * 100) if basis_total > 0 else 0.0
        avg_c = (item["total_amount"] / item["count"]) if item["count"] > 0 else 0.0
        categories.append({
            "category": item["category"],
            "count": item["count"],
            "total_amount": round(item["total_amount"], 2),
            "avg_amount": round(avg_c, 2),
            "percentage": round(pct, 1),
        })
    categories.sort(key=lambda x: x["total_amount"], reverse=True)

    most_spent_category = categories[0] if categories else None
    most_frequent_category = max(categories, key=lambda x: x["count"]) if categories else None

    top_counterparties = sorted(counterparty_map.values(), key=lambda x: x["total_amount"], reverse=True)[:6]
    for cp in top_counterparties:
        cp["total_amount"] = round(cp["total_amount"], 2)

    monthly_trends = sorted(monthly_map.values(), key=lambda x: x["month"])
    for m in monthly_trends:
        m["total_amount"] = round(m["total_amount"], 2)

    # Current month spend vs budget
    curr_month = datetime.utcnow().strftime("%Y-%m")
    curr_month_spend = monthly_map.get(curr_month, {}).get("total_amount", 0.0)
    if curr_month_spend == 0.0 and monthly_trends:
        # Use latest active month so seeded historical users show meaningful budget progress
        curr_month_label = monthly_trends[-1]["label"]
        curr_month_spend = monthly_trends[-1]["total_amount"]
    else:
        curr_month_label = datetime.utcnow().strftime("%b %Y")

    profile = UserSpendingProfile.query.filter_by(user_id=user_id).first()
    profile_data = serialize_profile(profile, user_id)
    budget = profile_data["monthly_budget"]
    budget_used_pct = round((curr_month_spend / budget) * 100, 1) if budget > 0 else None

    payment_methods = sorted(pm_map.values(), key=lambda x: x["total_amount"], reverse=True)
    for pm in payment_methods:
        pm["total_amount"] = round(pm["total_amount"], 2)

    review_queue = [
        t for t in txs
        if t.get("needs_review") and not t.get("user_confirmed_category")
    ][:15]

    classifier_stats = get_classifier_diagnostics(user_id=user_id)

    return {
        "user": {
            "id": user.id,
            "username": user.username,
            "user_type": user.user_type,
            "balance": round(float(user.balance), 2),
            "created_at": user.created_at.isoformat() if user.created_at else None,
        },
        "profile": profile_data,
        "basis": basis,
        "summary": {
            "total_spent": round(total_spent, 2),
            "total_received": round(total_received, 2),
            "net_flow": round(total_received - total_spent, 2),
            "avg_ticket": round(avg_ticket, 2),
            "sent_count": len(sent_txs),
            "received_count": len(recv_txs),
            "total_tx_count": len(txs),
            "active_month_label": curr_month_label,
            "active_month_spend": round(curr_month_spend, 2),
            "budget_used_pct": budget_used_pct,
        },
        "most_spent_category": most_spent_category,
        "most_frequent_category": most_frequent_category,
        "categories": categories,
        "top_counterparties": top_counterparties,
        "monthly_trends": monthly_trends,
        "payment_methods": payment_methods,
        "review_queue": review_queue,
        "recent_transactions": txs[:12],
        "classifier_stats": classifier_stats,
    }


def seed_demo_data_if_empty():
    """Seeds rich demo users and realistic transactions if database is empty or has low volume."""
    from util.logger import logger, log_runtime_error
    from database.realistic_seeder import seed_realistic_financial_transactions

    try:
        user_count = UserBasicDetails.query.count()
        tx_count = TransactionLog.query.count()
        if tx_count < 100 or user_count < 10:
            logger.info(f"[SEED] Database contains {tx_count} transactions. Auto-populating realistic ledger dataset (target: 350)...")
            seed_realistic_financial_transactions(target_count=350)
        return
    except Exception as e:
        log_runtime_error("[SEED] Error during database seeding", e)
