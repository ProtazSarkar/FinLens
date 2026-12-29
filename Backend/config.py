import os
from typing import ClassVar
from dotenv import load_dotenv

BASE_DIR = os.path.abspath(os.path.dirname(__file__))
# Guarantee .env is loaded regardless of the process working directory
load_dotenv(os.path.join(BASE_DIR, ".env"))
load_dotenv()

SQLITE_PATH = os.path.join(BASE_DIR, "smartledger.db")
SQLITE_URI = f"sqlite:///{SQLITE_PATH}"


def _determine_database_uri():
    if os.getenv("USE_SQLITE", "").lower() in ("true", "1", "yes"):
        return SQLITE_URI

    uri = (
        os.getenv("POSTGRESS_URL")
        or os.getenv("POSTGRES_URL")
        or os.getenv("SQL_DATABASE_URI")
        or os.getenv("DATABASE_URL")
    )
    if not uri:
        return SQLITE_URI

    if uri.startswith("postgres://"):
        uri = uri.replace("postgres://", "postgresql+psycopg2://", 1)
    elif uri.startswith("postgresql://") and not uri.startswith("postgresql+psycopg2://"):
        uri = uri.replace("postgresql://", "postgresql+psycopg2://", 1)

    # For remote databases, perform a fast connectivity probe so backend never crashes on startup
    if uri.startswith("mysql") or uri.startswith("postgresql"):
        try:
            from util.logger import logger
            from sqlalchemy import create_engine
            connect_args = {}
            if uri.startswith("mysql"):
                connect_args = {
                    "connect_timeout": 3,
                    "ssl": {"check_hostname": False},
                }
            elif uri.startswith("postgresql"):
                connect_args = {
                    "connect_timeout": 8,
                }
            probe_engine = create_engine(uri, connect_args=connect_args)
            with probe_engine.connect():
                pass
            logger.info("[DATABASE] Successfully connected to remote PostgreSQL/MySQL database.")
            return uri
        except Exception as e:
            from util.logger import logger, log_runtime_error
            log_runtime_error("[DATABASE] Remote connection probe failed", e)
            logger.info("[DATABASE] Using local SQLite database.")
            return SQLITE_URI

    return uri


class Config:
    SECRET_KEY = os.getenv("SECRET_KEY", "finlens-super-secret-key")
    JWT_SECRET_KEY = os.getenv("JWT_SECRET_KEY", "finlens-jwt-secret-key")
    SQLALCHEMY_DATABASE_URI = _determine_database_uri()
    SQLALCHEMY_ENGINE_OPTIONS: ClassVar[dict] = {
        "pool_recycle": 3600,
        "pool_pre_ping": True,
    }

    if SQLALCHEMY_DATABASE_URI.startswith("mysql"):
        SQLALCHEMY_ENGINE_OPTIONS["connect_args"] = {
            "connect_timeout": 3,
            "ssl": {
                "check_hostname": False,
                "ssl_mode": "REQUIRED",
            },
        }
    elif SQLALCHEMY_DATABASE_URI.startswith("postgresql"):
        SQLALCHEMY_ENGINE_OPTIONS["connect_args"] = {
            "connect_timeout": 5,
        }
    elif SQLALCHEMY_DATABASE_URI.startswith("sqlite"):
        SQLALCHEMY_ENGINE_OPTIONS = {}
