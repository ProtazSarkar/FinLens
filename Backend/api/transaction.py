from flask import Blueprint, request, jsonify
from service.transaction import (
    process_transaction_service,
    predict_transaction_preview_service,
    submit_transaction_feedback_service,
    get_classifier_stats_service,
    export_classifier_feedback_service,
    get_insights_service,
    get_history_service,
    get_all_history_service,
    get_ledger_stats_service,
    verify_receipt_service,
)

transaction_bp = Blueprint("transaction_bp", __name__)


@transaction_bp.route("/transfer", methods=["POST"])
def transfer():
    data = request.get_json() or {}
    res, status = process_transaction_service(data)
    return jsonify(res), status


@transaction_bp.route("/predict", methods=["POST"])
def predict_preview():
    data = request.get_json() or {}
    res, status = predict_transaction_preview_service(data)
    return jsonify(res), status


@transaction_bp.route("/<int:tx_id>/feedback", methods=["POST"])
def submit_feedback(tx_id):
    data = request.get_json() or {}
    res, status = submit_transaction_feedback_service(tx_id, data)
    return jsonify(res), status


@transaction_bp.route("/classifier/stats", methods=["GET"])
def classifier_stats():
    user_id_arg = request.args.get("user_id")
    user_id = int(user_id_arg) if user_id_arg and user_id_arg.isdigit() else None
    res, status = get_classifier_stats_service(user_id=user_id)
    return jsonify(res), status


@transaction_bp.route("/classifier/feedback/export", methods=["GET"])
def export_feedback():
    res, status = export_classifier_feedback_service()
    return jsonify(res), status


@transaction_bp.route("/insights", methods=["GET"])
def insights():
    user_id_arg = request.args.get("user_id")
    user_id = int(user_id_arg) if user_id_arg and user_id_arg.isdigit() else None
    res, status = get_insights_service(user_id=user_id)
    return jsonify(res), status


@transaction_bp.route("/verify", methods=["POST"])
def verify_receipt():
    data = request.get_json() or {}
    res, status = verify_receipt_service(data)
    return jsonify(res), status


@transaction_bp.route("/stats", methods=["GET"])
def stats():
    res, status = get_ledger_stats_service()
    return jsonify(res), status


@transaction_bp.route("/history/<int:user_id>", methods=["GET"])
def history(user_id):
    res, status = get_history_service(user_id)
    return jsonify(res), status


@transaction_bp.route("/history/all", methods=["GET"])
def all_history():
    category = request.args.get("category")
    search = request.args.get("search")
    limit_arg = request.args.get("limit")
    limit = int(limit_arg) if limit_arg and limit_arg.isdigit() else None

    res, status = get_all_history_service(category=category, search=search, limit=limit)
    return jsonify(res), status
