from flask_sqlalchemy import SQLAlchemy
from datetime import datetime

db = SQLAlchemy()


class UserBasicDetails(db.Model):
    __tablename__ = "user_basic_details"

    id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    username = db.Column(db.String(100), unique=True, nullable=False)
    password_hash = db.Column(db.String(255), nullable=False)
    user_type = db.Column(db.String(50), default="Personal")
    balance = db.Column(db.Float, default=0.0)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    spending_profile = db.relationship("UserSpendingProfile", backref="user", uselist=False)


class UserSpendingProfile(db.Model):
    """Stores user-provided financial context & budgeting goals collected via the User Dashboard."""
    __tablename__ = "user_spending_profiles"

    id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    user_id = db.Column(db.Integer, db.ForeignKey("user_basic_details.id"), nullable=False, unique=True)
    monthly_budget = db.Column(db.Float, default=0.0)
    income_range = db.Column(db.String(50), nullable=True)     # e.g., '<25k', '25k-50k', '50k-1L', '1L+'
    primary_city = db.Column(db.String(100), nullable=True)
    primary_goal = db.Column(db.String(120), nullable=True)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


class TransactionLog(db.Model):
    __tablename__ = "transaction_logs"

    id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    sender_id = db.Column(db.Integer, db.ForeignKey("user_basic_details.id"), nullable=False)
    receiver_id = db.Column(db.Integer, db.ForeignKey("user_basic_details.id"), nullable=False)
    amount = db.Column(db.Float, nullable=False)
    payment_method = db.Column(db.String(50), default="UPI")
    location = db.Column(db.String(200), default="Unknown")
    timestamp = db.Column(db.DateTime, default=datetime.utcnow)

    # 1-to-1 relationship with Classification
    classification = db.relationship("TransactionClassification", backref="transaction", uselist=False)


class TransactionClassification(db.Model):
    __tablename__ = "transaction_classifications"

    id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    transaction_id = db.Column(db.Integer, db.ForeignKey("transaction_logs.id"), nullable=False, unique=True)
    category = db.Column(db.String(100), nullable=False)   # e.g., Shopping, Groceries, Healthcare
    confidence = db.Column(db.Float, nullable=False)         # Model Probability (0.0 to 1.0)
    class_id = db.Column(db.Integer, nullable=False)         # Numeric class ID (0 to 9)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)


class ClassifierFeedback(db.Model):
    """
    Captures prediction telemetry, Top-3 candidates, uncertainty flags, and user-verified
    category overrides to handle overlapping/random price points via active learning.
    """
    __tablename__ = "classifier_feedback"

    id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    transaction_id = db.Column(db.Integer, db.ForeignKey("transaction_logs.id"), nullable=True, unique=True)
    sender_id = db.Column(db.Integer, db.ForeignKey("user_basic_details.id"), nullable=True)
    receiver_id = db.Column(db.Integer, db.ForeignKey("user_basic_details.id"), nullable=True)

    amount = db.Column(db.Float, nullable=False)
    payment_method = db.Column(db.String(50), default="UPI")
    location = db.Column(db.String(200), default="Unknown")
    timestamp_hour = db.Column(db.Integer, nullable=True)
    is_weekend = db.Column(db.Boolean, default=False)

    predicted_category = db.Column(db.String(100), nullable=False)
    predicted_confidence = db.Column(db.Float, nullable=False)
    decision_source = db.Column(db.String(50), nullable=False)   # text_rules | counterparty_history | ml_amount_prior | fused | user_verified
    uncertainty_score = db.Column(db.Float, default=0.0)         # Normalized Shannon entropy (0.0 - 1.0)
    top_candidates_json = db.Column(db.Text, nullable=True)      # JSON list of Top-3 {category, probability}
    needs_review = db.Column(db.Boolean, default=False)

    user_confirmed_category = db.Column(db.String(100), nullable=True)
    user_note = db.Column(db.String(300), nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
