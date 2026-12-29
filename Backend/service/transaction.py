import json
from datetime import datetime

from database.models import (
    db,
    TransactionLog,
    TransactionClassification,
    ClassifierFeedback,
)
from database.util import (
    execute_transfer,
    fetch_user_transactions,
    get_user_by_id,
    fetch_transactions_with_classification,
    get_ledger_stats,
    get_classifier_diagnostics,
)
from model.predict import (
    predict_transaction_category,
    get_prediction_details,
    get_class_id,
    ALL_CATEGORIES,
    EXTRA_CATEGORY_IDS,
)
from model.behavioral import analyze_behavioral_recurrence
from security.encrypt_message import encode, decode

VALID_FEEDBACK_CATEGORIES = set(ALL_CATEGORIES) | set(EXTRA_CATEGORY_IDS.keys())


def process_transaction_service(data):
    try:
        sender_id = int(data.get("sender_id"))
        receiver_id = int(data.get("receiver_id"))
        amount = float(data.get("amount", 0))
    except (ValueError, TypeError):
        return {"error": "Invalid transaction parameters: sender, receiver, and amount are required numbers."}, 400

    payment_method = data.get("payment_method", "UPI")
    location = (data.get("location") or "Unknown").strip()
    override_category = (data.get("override_category") or "").strip() or None
    if override_category and override_category not in VALID_FEEDBACK_CATEGORIES:
        return {"error": f"Invalid override category '{override_category}'."}, 400

    if amount <= 0:
        return {"error": "Transaction amount must be strictly greater than zero."}, 400

    if sender_id == receiver_id:
        return {"error": "Sender and receiver cannot be the same account."}, 400

    sender = get_user_by_id(sender_id)
    receiver = get_user_by_id(receiver_id)

    if not sender:
        return {"error": f"Sender account #{sender_id} does not exist."}, 404
    if not receiver:
        return {"error": f"Receiver account #{receiver_id} does not exist."}, 404

    if sender.balance < amount:
        return {
            "error": f"Insufficient funds: Sender #{sender_id} ({sender.username}) only has INR {sender.balance:,.2f}."
        }, 400

    raw_tx = {
        "amount": amount,
        "payment_method": payment_method,
        "timestamp": datetime.utcnow().isoformat(),
        "location": location,
        "sender": sender.username,
        "receiver": receiver.username,
        "sender_id": sender.id,
        "receiver_id": receiver.id,
    }

    prediction = get_prediction_details(raw_tx)
    final_category = override_category or prediction["category"]
    final_class_id = get_class_id(final_category)
    final_confidence = 1.0 if override_category else prediction["confidence"]

    try:
        tx, classification, feedback = execute_transfer(
            sender_id,
            receiver_id,
            amount,
            payment_method,
            location,
            prediction["category"],
            prediction["confidence"],
            final_class_id,
            prediction_meta=prediction,
            override_category=override_category,
        )
        payload = f"tx_id:{tx.id}|amount:{tx.amount:.2f}|sender:{sender.username}|receiver:{receiver.username}|cat:{final_category}|ts:{tx.timestamp.isoformat()}"
        encrypted_receipt = encode(payload)

        return {
            "message": "Transaction executed successfully",
            "transaction_id": tx.id,
            "sender": {
                "id": sender.id,
                "username": sender.username,
                "new_balance": round(float(sender.balance), 2),
            },
            "receiver": {
                "id": receiver.id,
                "username": receiver.username,
                "new_balance": round(float(receiver.balance), 2),
            },
            "amount": round(float(tx.amount), 2),
            "payment_method": tx.payment_method,
            "location": tx.location,
            "timestamp": tx.timestamp.isoformat(),
            "classification": {
                "category": classification.category,
                "confidence": round(float(classification.confidence), 4),
                "class_id": classification.class_id,
                "decision_source": feedback.decision_source,
                "needs_review": bool(feedback.needs_review),
                "uncertainty_score": round(float(feedback.uncertainty_score), 4),
                "top_candidates": prediction["top_candidates"],
                "explanation": prediction["explanation"],
            },
            "signature": encrypted_receipt,
        }, 200
    except ValueError as e:
        return {"error": str(e)}, 400


def predict_transaction_preview_service(data):
    """Provides real-time interactive 3-layer prediction preview with Top-3 & uncertainty flag."""
    try:
        amount = float(data.get("amount", 0.0) or 0.0)
    except (ValueError, TypeError):
        amount = 0.0

    raw_sender = data.get("sender_id")
    raw_receiver = data.get("receiver_id")
    sender_id = int(raw_sender) if str(raw_sender or "").isdigit() else None
    receiver_id = int(raw_receiver) if str(raw_receiver or "").isdigit() else None

    raw_tx = {
        "amount": amount,
        "payment_method": data.get("payment_method", "UPI"),
        "location": data.get("location", ""),
        "receiver": data.get("receiver", ""),
        "sender": data.get("sender", ""),
        "sender_id": sender_id,
        "receiver_id": receiver_id,
        "timestamp": data.get("timestamp") or datetime.utcnow().isoformat(),
    }

    prediction = get_prediction_details(raw_tx)
    return {"prediction": prediction}, 200


def submit_transaction_feedback_service(tx_id: int, data: dict):
    """
    Active-learning feedback endpoint: saves user-verified category label & optional note.
    Updates TransactionClassification immediately and feeds Layer 2 counterparty memory.
    """
    tx = TransactionLog.query.get(tx_id)
    if not tx:
        return {"error": f"Transaction #{tx_id} not found."}, 404

    confirmed_category = (data.get("category") or "").strip()
    if confirmed_category not in VALID_FEEDBACK_CATEGORIES:
        return {
            "error": f"Invalid category '{confirmed_category}'. Allowed: {sorted(VALID_FEEDBACK_CATEGORIES)}"
        }, 400

    user_note = (data.get("note") or "").strip()[:300] or None
    now = datetime.utcnow()

    classification = TransactionClassification.query.filter_by(transaction_id=tx_id).first()
    previous_category = classification.category if classification else "Uncategorized"
    previous_confidence = float(classification.confidence) if classification else 0.0

    if not classification:
        classification = TransactionClassification(
            transaction_id=tx_id,
            category=confirmed_category,
            confidence=1.0,
            class_id=get_class_id(confirmed_category),
            created_at=now,
        )
        db.session.add(classification)
    else:
        classification.category = confirmed_category
        classification.confidence = 1.0
        classification.class_id = get_class_id(confirmed_category)

    feedback = ClassifierFeedback.query.filter_by(transaction_id=tx_id).first()
    if not feedback:
        feedback = ClassifierFeedback(
            transaction_id=tx_id,
            sender_id=tx.sender_id,
            receiver_id=tx.receiver_id,
            amount=float(tx.amount),
            payment_method=tx.payment_method,
            location=tx.location,
            timestamp_hour=tx.timestamp.hour if tx.timestamp else None,
            is_weekend=(tx.timestamp.weekday() >= 5) if tx.timestamp else False,
            predicted_category=previous_category,
            predicted_confidence=previous_confidence,
            decision_source="user_verified",
            uncertainty_score=0.0,
            top_candidates_json=json.dumps([{"category": confirmed_category, "probability": 1.0}]),
            needs_review=False,
            user_confirmed_category=confirmed_category,
            user_note=user_note,
            created_at=now,
            updated_at=now,
        )
        db.session.add(feedback)
    else:
        feedback.user_confirmed_category = confirmed_category
        feedback.user_note = user_note
        feedback.decision_source = "user_verified"
        feedback.needs_review = False
        feedback.updated_at = now

    db.session.commit()
    return {
        "message": f"Transaction #{tx_id} verified as '{confirmed_category}'. Counterparty memory updated.",
        "transaction_id": tx_id,
        "previous_category": previous_category,
        "confirmed_category": confirmed_category,
        "note": user_note,
    }, 200


def get_classifier_stats_service(user_id=None):
    return {"classifier": get_classifier_diagnostics(user_id=user_id)}, 200


def export_classifier_feedback_service():
    rows = ClassifierFeedback.query.order_by(ClassifierFeedback.created_at.desc()).all()
    data = [
        {
            "transaction_id": r.transaction_id,
            "sender_id": r.sender_id,
            "receiver_id": r.receiver_id,
            "amount": float(r.amount),
            "payment_method": r.payment_method,
            "location": r.location,
            "timestamp_hour": r.timestamp_hour,
            "is_weekend": bool(r.is_weekend),
            "predicted_category": r.predicted_category,
            "predicted_confidence": float(r.predicted_confidence),
            "decision_source": r.decision_source,
            "uncertainty_score": float(r.uncertainty_score),
            "needs_review": bool(r.needs_review),
            "user_confirmed_category": r.user_confirmed_category,
            "user_note": r.user_note,
            "final_label": r.user_confirmed_category or r.predicted_category,
            "created_at": r.created_at.isoformat() if r.created_at else None,
        }
        for r in rows
    ]
    return {"rows": data, "total": len(data)}, 200


def get_insights_service(user_id=None):
    insights = analyze_behavioral_recurrence(user_id=user_id)
    return insights, 200


def get_history_service(user_id):
    logs = fetch_user_transactions(user_id)
    return {"transactions": logs}, 200


def get_all_history_service(category=None, search=None, limit=None):
    history = fetch_transactions_with_classification(category=category, search=search, limit=limit)
    return {"transactions": history, "total": len(history)}, 200


def get_ledger_stats_service():
    stats = get_ledger_stats()
    stats["classifier"] = get_classifier_diagnostics()
    return {"stats": stats}, 200


def verify_receipt_service(data):
    sig = data.get("signature", "").strip()
    if not sig:
        return {"error": "Signature string is required for verification."}, 400

    try:
        decoded = decode(sig)
        return {
            "valid": True,
            "raw_payload": decoded,
            "signature": sig,
        }, 200
    except Exception as e:
        return {"valid": False, "error": f"Invalid signature format: {e}"}, 400
