import random
from datetime import datetime, timedelta
from werkzeug.security import generate_password_hash

from database.models import db, UserBasicDetails, TransactionLog, TransactionClassification
from util.logger import logger


DEMO_USERS = [
    # Personal Accounts
    ("Alice_Dev", "Personal", 45000.0),
    ("Bob_Trader", "Personal", 85000.0),
    ("Charlie_Student", "Personal", 12500.0),
    ("David_Consultant", "Personal", 65000.0),
    ("Elena_Architect", "Personal", 72000.0),
    ("Frank_Designer", "Personal", 38000.0),
    ("Grace_Manager", "Personal", 95000.0),
    ("Henry_Physician", "Personal", 110000.0),

    # Business / Merchant Accounts
    ("AWS_Cloud_Services", "Business", 1500000.0),
    ("Google_Cloud_Platform", "Business", 1200000.0),
    ("Microsoft_Azure", "Business", 950000.0),
    ("GitHub_Enterprise", "Business", 450000.0),
    ("OpenAI_Platform", "Business", 850000.0),
    ("Slack_Technologies", "Business", 320000.0),
    ("Notion_Labs", "Business", 280000.0),
    ("State_Power_Corp", "Business", 2500000.0),
    ("City_Water_Authority", "Business", 800000.0),
    ("Jio_Fiber_Broadband", "Business", 650000.0),
    ("Netflix_Streaming", "Business", 420000.0),
    ("Spotify_Music", "Business", 310000.0),
    ("PVR_Cinemas_IMAX", "Business", 540000.0),
    ("BookMyShow_Events", "Business", 390000.0),
    ("City_Supermart_Ltd", "Business", 1850000.0),
    ("Blinkit_Commerce", "Business", 920000.0),
    ("Zepto_Quick_Mart", "Business", 740000.0),
    ("Starbucks_Coffee", "Business", 480000.0),
    ("Swiggy_Food_Delivery", "Business", 1150000.0),
    ("Zomato_Hyperpure", "Business", 1350000.0),
    ("Apollo_Hospital_Pvt", "Business", 3200000.0),
    ("Practo_Care_Clinics", "Business", 750000.0),
    ("Uber_Mobility", "Business", 880000.0),
    ("IndiGo_Airlines", "Business", 2200000.0),
    ("MakeMyTrip_Corporate", "Business", 1450000.0),
    ("Zerodha_Broking", "Business", 5000000.0),
    ("Groww_Investments", "Business", 4200000.0),
    ("Office_Supplies_Direct", "Business", 620000.0),
]

CATEGORY_TEMPLATES = [
    {
        "category": "Cloud & Infrastructure",
        "class_id": 5,
        "merchants": ["AWS_Cloud_Services", "Google_Cloud_Platform", "Microsoft_Azure", "GitHub_Enterprise", "OpenAI_Platform"],
        "min_amt": 1200.0,
        "max_amt": 38500.0,
        "methods": ["Credit_Card", "NetBanking", "NEFT"],
        "locations": ["AWS US-East Gateway", "GCP Mumbai Zone", "Azure Cloud Portal", "GitHub SaaS Billing", "OpenAI API Usage"],
    },
    {
        "category": "Utilities",
        "class_id": 7,
        "merchants": ["State_Power_Corp", "City_Water_Authority", "Jio_Fiber_Broadband"],
        "min_amt": 650.0,
        "max_amt": 9800.0,
        "methods": ["UPI", "NetBanking", "Debit_Card"],
        "locations": ["CESC Power Online Portal", "Municipal Water Supply", "Jio Corporate Fiber Gateway", "State Electricity Board"],
    },
    {
        "category": "Entertainment",
        "class_id": 0,
        "merchants": ["Netflix_Streaming", "Spotify_Music", "PVR_Cinemas_IMAX", "BookMyShow_Events"],
        "min_amt": 199.0,
        "max_amt": 2850.0,
        "methods": ["UPI", "Credit_Card", "Debit_Card"],
        "locations": ["Netflix India Subscription", "Spotify Premium Portal", "PVR Cinemas IMAX South City", "BookMyShow Live Events"],
    },
    {
        "category": "Groceries",
        "class_id": 1,
        "merchants": ["City_Supermart_Ltd", "Blinkit_Commerce", "Zepto_Quick_Mart"],
        "min_amt": 320.0,
        "max_amt": 5400.0,
        "methods": ["UPI", "Debit_Card", "Credit_Card"],
        "locations": ["City Supermart Mall Counter", "Blinkit 10m Dark Store", "Zepto Fast Delivery App", "Supermart Central"],
    },
    {
        "category": "Restaurants",
        "class_id": 4,
        "merchants": ["Starbucks_Coffee", "Swiggy_Food_Delivery", "Zomato_Hyperpure"],
        "min_amt": 220.0,
        "max_amt": 3800.0,
        "methods": ["UPI", "Credit_Card"],
        "locations": ["Starbucks Park Street", "Swiggy Gourmet Delivery", "Zomato DineOut Restaurant", "Starbucks CyberHub"],
    },
    {
        "category": "Healthcare",
        "class_id": 2,
        "merchants": ["Apollo_Hospital_Pvt", "Practo_Care_Clinics"],
        "min_amt": 450.0,
        "max_amt": 18500.0,
        "methods": ["Credit_Card", "UPI", "Debit_Card"],
        "locations": ["Apollo Hospital Emergency Care", "Apollo Pharmacy Salt Lake", "Practo Specialist Consult", "Apollo Diagnostics"],
    },
    {
        "category": "Travel",
        "class_id": 3,
        "merchants": ["Uber_Mobility", "IndiGo_Airlines", "MakeMyTrip_Corporate"],
        "min_amt": 180.0,
        "max_amt": 16400.0,
        "methods": ["Credit_Card", "UPI", "NetBanking"],
        "locations": ["Uber Premier Ride Bangalore", "IndiGo Flight 6E-204 Del-Mum", "MakeMyTrip Hotel Booking", "Uber Airport Transfer"],
    },
    {
        "category": "Investments & Treasury",
        "class_id": 6,
        "merchants": ["Zerodha_Broking", "Groww_Investments"],
        "min_amt": 5000.0,
        "max_amt": 65000.0,
        "methods": ["NetBanking", "UPI", "NEFT"],
        "locations": ["Zerodha Coin Mutual Fund", "Groww Direct Equity Order", "NSE Treasury Settlement", "BSE Capital Trade"],
    },
    {
        "category": "Office & SaaS",
        "class_id": 5,
        "merchants": ["Slack_Technologies", "Notion_Labs", "Office_Supplies_Direct"],
        "min_amt": 800.0,
        "max_amt": 14500.0,
        "methods": ["Credit_Card", "NetBanking"],
        "locations": ["Slack Business Plus SaaS", "Notion Workspace Enterprise", "Office Furniture & Supplies", "Tech Hardware Depot"],
    },
]


def seed_realistic_financial_transactions(target_count: int = 350) -> int:
    """
    Seeds a rich, realistic financial transaction dataset into PostgreSQL.
    Creates 350+ diversified ledger entries across 9 categories, multiple users,
    varying payment methods, realistic dates over the past 180 days, and high-confidence classifications.
    """
    logger.info(f"[SEEDER] Checking ledger transaction volume (target: {target_count})...")

    # 1. Guarantee all users exist
    user_map = {}
    default_pwd_hash = generate_password_hash("FinLens2026!")

    for username, u_type, initial_bal in DEMO_USERS:
        u = UserBasicDetails.query.filter_by(username=username).first()
        if not u:
            u = UserBasicDetails(
                username=username,
                password_hash=default_pwd_hash,
                user_type=u_type,
                balance=initial_bal,
                created_at=datetime.utcnow() - timedelta(days=200),
            )
            db.session.add(u)
            db.session.flush()
        user_map[username] = u

    db.session.commit()

    current_tx_count = TransactionLog.query.count()
    if current_tx_count >= target_count:
        logger.info(f"[SEEDER] Database already contains {current_tx_count} transactions. Seeding not needed.")
        return current_tx_count

    to_create = target_count - current_tx_count
    logger.info(f"[SEEDER] Seeding {to_create} realistic ledger transactions across 9 categories...")

    personal_users = [u for u in user_map.values() if u.user_type == "Personal"]
    now = datetime.utcnow()

    # Pre-generate dates spread over the last 180 days
    random.seed(42)  # Deterministic repeatability

    batch_size = 50
    created_count = 0

    for i in range(to_create):
        sender = random.choice(personal_users)
        template = random.choice(CATEGORY_TEMPLATES)
        receiver_name = random.choice(template["merchants"])
        receiver = user_map.get(receiver_name)

        if not receiver:
            continue

        # Amount with realistic distribution
        base_amt = random.uniform(template["min_amt"], template["max_amt"])
        amt = round(base_amt, 2)

        # Payment method & location
        pm = random.choice(template["methods"])
        loc = random.choice(template["locations"])

        # Timestamp in past 180 days (more recent days have higher probability)
        day_offset = int(random.triangular(0, 180, 30))
        hour_offset = random.randint(8, 22)
        minute_offset = random.randint(0, 59)
        second_offset = random.randint(0, 59)
        tx_time = now - timedelta(days=day_offset, hours=hour_offset, minutes=minute_offset, seconds=second_offset)

        # High model classification confidence
        conf = round(random.uniform(0.945, 0.999), 3)

        tx = TransactionLog(
            sender_id=sender.id,
            receiver_id=receiver.id,
            amount=amt,
            payment_method=pm,
            location=loc,
            timestamp=tx_time,
        )
        db.session.add(tx)
        db.session.flush()

        classification = TransactionClassification(
            transaction_id=tx.id,
            category=template["category"],
            confidence=conf,
            class_id=template["class_id"],
            created_at=tx_time,
        )
        db.session.add(classification)
        created_count += 1

        if created_count % batch_size == 0:
            db.session.commit()

    db.session.commit()
    total_after = TransactionLog.query.count()
    logger.info(f"[SEEDER] Successfully seeded realistic ledger! Total transactions now: {total_after}")
    return total_after
