import os
import re
import sys
import io
import logging
import traceback
from datetime import datetime
from logging.handlers import RotatingFileHandler
from urllib.parse import urlparse

BASE_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
LOGS_DIR = os.path.join(BASE_DIR, "logs")
ERROR_LOGS_DIR = os.path.join(LOGS_DIR, "error_logs")

os.makedirs(LOGS_DIR, exist_ok=True)
os.makedirs(ERROR_LOGS_DIR, exist_ok=True)

ERROR_LOG_FILE = os.path.join(ERROR_LOGS_DIR, "error.log")
APP_LOG_FILE = os.path.join(LOGS_DIR, "app.log")

# Dynamically gather sensitive credentials from environment variables to redact exact matches
DYNAMIC_SENSITIVE_STRINGS = set()
for env_name in ["SQL_DATABASE_URI", "DATABASE_URL", "POSTGRESS_URL", "POSTGRES_URL", "GROQ_API_KEY", "SECRET_KEY", "JWT_SECRET_KEY"]:
    raw_val = (os.getenv(env_name) or "").strip()
    if raw_val and len(raw_val) >= 4:
        DYNAMIC_SENSITIVE_STRINGS.add(raw_val)
        if "://" in raw_val:
            try:
                parsed = urlparse(raw_val)
                if parsed.password:
                    DYNAMIC_SENSITIVE_STRINGS.add(parsed.password)
                if parsed.username:
                    DYNAMIC_SENSITIVE_STRINGS.add(parsed.username)
                if parsed.hostname:
                    DYNAMIC_SENSITIVE_STRINGS.add(parsed.hostname)
                if parsed.netloc:
                    DYNAMIC_SENSITIVE_STRINGS.add(parsed.netloc)
            except Exception:
                pass

# Static regex patterns for sensitive information that must NEVER appear in logs or terminal
SENSITIVE_PATTERNS = [
    # 1. Cloud database hostnames (Neon, Aiven, RDS, GCP, etc.) and accounts
    (r"(?i)[a-z0-9_\-\.]+\.neon\.tech(?::\d+)?", "[REDACTED_DB_HOST]"),
    (r"(?i)[a-z0-9_\-\.]+\.aivencloud\.com(?::\d+)?", "[REDACTED_DB_HOST]"),
    (r"(?i)[a-z0-9_\-\.]+\.rds\.amazonaws\.com(?::\d+)?", "[REDACTED_DB_HOST]"),
    (r"(?i)\bprotazsarkar(?:-2370)?\b", "[REDACTED_USER]"),
    (r"(?i)\bneondb_owner\b", "[REDACTED_USER]"),
    (r"(?i)\bavnadmin\b", "[REDACTED_USER]"),
    (r"(?i)\bneondb\b", "[REDACTED_DB]"),

    # 2. Database connection URIs
    (r"(?i)(?:mysql(?:\+pymysql)?|postgresql(?:\+psycopg2)?):\/\/[^\s'\"<>]+", "[REDACTED_DB_URI]"),
    (r"(?i)(sqlite:\/\/\/)[^\s'\"<>]+\.db", r"\1[REDACTED_LOCAL_DB].db"),

    # 3. Connection passwords and hashes
    (r"(?i)(password['\":\s=]+)(['\"][^'\"]+['\"]|\S+)", r"\1[REDACTED_PASSWORD]"),
    (r"(?i)(password_hash['\":\s=]+)(['\"][^'\"]+['\"]|\S+)", r"\1[REDACTED_HASH]"),
    (r"(?i)(mysql\+pymysql://[^:]+:)([^@]+)(@)", r"\1[REDACTED_DB_PWD]\3"),
    (r"(?i)(postgresql(?:\+psycopg2)?://[^:]+:)([^@]+)(@)", r"\1[REDACTED_DB_PWD]\3"),
    (r"AVNS_[a-zA-Z0-9_]{10,}", "[REDACTED_DB_PWD]"),
    (r"npg_[a-zA-Z0-9_]{10,}", "[REDACTED_DB_PWD]"),

    # 4. API keys and JWT Tokens
    (r"gsk_[a-zA-Z0-9]{20,}", "[REDACTED_GROQ_KEY]"),
    (r"eyJ[a-zA-Z0-9_-]{10,}\.eyJ[a-zA-Z0-9_-]{10,}\.[a-zA-Z0-9_-]{10,}", "[REDACTED_JWT_TOKEN]"),
    (r"(?i)(secret_key['\":\s=]+)(['\"][^'\"]+['\"]|\S+)", r"\1[REDACTED_SECRET]"),
    (r"(?i)(jwt_secret_key['\":\s=]+)(['\"][^'\"]+['\"]|\S+)", r"\1[REDACTED_JWT_SECRET]"),
    (r"(?i)(authorization:\s*bearer\s+)(\S+)", r"\1[REDACTED_BEARER]"),

    # 5. Database Operational/Driver Errors
    (r"(?i)(Can't connect to MySQL server on\s+['\"])[^'\"<>]+(['\"])", r"\1[REDACTED_DB_HOST]\2"),
]


class SensitiveDataRedactingFilter(logging.Filter):
    """
    Custom log filter that intercepts every log record and scrubs
    passwords, tokens, database credentials, hostnames, and API keys before emission.
    Works for messages, arguments, and exception tracebacks.
    Preserves int/float argument types to avoid TypeError with %d and %f format strings.
    """
    def filter(self, record: logging.LogRecord) -> bool:
        if isinstance(record.msg, str):
            record.msg = self.redact(record.msg)
        if record.args:
            if isinstance(record.args, dict):
                record.args = {k: (self.redact(v) if isinstance(v, str) else v) for k, v in record.args.items()}
            elif isinstance(record.args, tuple):
                record.args = tuple(self.redact(a) if isinstance(a, str) else a for a in record.args)
            elif isinstance(record.args, list):
                record.args = [self.redact(a) if isinstance(a, str) else a for a in record.args]
        if hasattr(record, "exc_text") and record.exc_text:
            record.exc_text = self.redact(record.exc_text)
        return True

    @staticmethod
    def redact(text: str) -> str:
        if not isinstance(text, str):
            return text
        sanitized = text

        # 1. Redact exact environment values first (sorted by length descending)
        for s in sorted(DYNAMIC_SENSITIVE_STRINGS, key=len, reverse=True):
            if s and s in sanitized:
                sanitized = sanitized.replace(s, "[REDACTED_SENSITIVE]")

        # 2. Redact regex patterns
        for pattern, replacement in SENSITIVE_PATTERNS:
            sanitized = re.sub(pattern, replacement, sanitized)

        return sanitized


class InfoOnlyTerminalFilter(logging.Filter):
    """
    Ensures that NO error, warning, or critical log prints in the terminal.
    Terminal output is strictly reserved for clean, informative status messages (level < WARNING).
    All errors and warnings are captured exclusively in dedicated log files.
    """
    def filter(self, record: logging.LogRecord) -> bool:
        return record.levelno < logging.WARNING


def audit_text_for_sensitive_leaks(text: str) -> list:
    """
    Audits a string, API response, or log output to verify whether any sensitive credential leaked.
    Returns list of leak violations detected (strictly empty for compliant zero-leak output).
    """
    leaks = []
    # Check for unmasked Groq key
    if re.search(r"gsk_[a-zA-Z0-9]{20,}", text):
        leaks.append("Unmasked Groq API Key detected!")
    # Check for unmasked Aiven/Neon DB password
    if re.search(r"AVNS_[a-zA-Z0-9_]{10,}", text) or re.search(r"npg_[a-zA-Z0-9_]{10,}", text):
        leaks.append("Unmasked Cloud Database Password detected!")
    # Check for unmasked JWT format
    if re.search(r"eyJ[a-zA-Z0-9_-]{20,}\.eyJ[a-zA-Z0-9_-]{20,}", text):
        leaks.append("Unmasked JWT Token detected!")
    # Check for raw DB connection strings
    if re.search(r"(?i)(?:mysql(?:\+pymysql)?|postgresql(?:\+psycopg2)?):\/\/[^@\s]+@[^\s]+", text):
        leaks.append("Unmasked DB URI credential detected!")
    # Check for raw Aiven/Neon hostnames
    if re.search(r"(?i)[a-z0-9_\-\.]+\.aivencloud\.com", text) or re.search(r"(?i)[a-z0-9_\-\.]+\.neon\.tech", text):
        leaks.append("Unmasked Cloud Database Hostname (.aivencloud.com / .neon.tech) detected!")
    # Check for database username
    if re.search(r"(?i)\bavnadmin\b", text) or re.search(r"(?i)\bneondb_owner\b", text):
        leaks.append("Unmasked Database Username (avnadmin / neondb_owner) detected!")
    # Check for specific user identity in host
    if re.search(r"(?i)\bprotazsarkar\b", text):
        leaks.append("Unmasked User Identity / Account Name (protazsarkar) detected!")
    return leaks


class _RedactingStdoutWrapper:
    """
    Stream wrapper for sys.stdout.
    Intercepts any standard print() output to prevent sensitive credential leaks in the console.
    """
    def __init__(self, target_stream):
        self._target = target_stream

    def write(self, s):
        if not s:
            return 0
        try:
            redacted = SensitiveDataRedactingFilter.redact(str(s))
            return self._target.write(redacted)
        except Exception:
            return self._target.write(s)

    def flush(self):
        return self._target.flush()

    def isatty(self):
        return getattr(self._target, "isatty", lambda: False)()

    def fileno(self):
        return self._target.fileno()

    def __getattr__(self, name):
        return getattr(self._target, name)


class _StderrToErrorLogWrapper:
    """
    Stream wrapper for sys.stderr.
    Guarantees that NO error log, compiler error, or runtime traceback prints to the terminal.
    Instead, it routes the complete, unabridged error description directly into error.log,
    with sensitive values scrubbed before writing.
    """
    def __init__(self, error_log_path: str):
        self._error_log_path = error_log_path

    def write(self, s):
        if not s or not s.strip():
            return 0
        try:
            sanitized = SensitiveDataRedactingFilter.redact(str(s))
            timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            entry = f"[{timestamp}] [STDERR_RUNTIME] {sanitized}\n" if not sanitized.startswith("[") else f"{sanitized}\n"
            with open(self._error_log_path, "a", encoding="utf-8") as f:
                f.write(entry)
        except Exception:
            pass
        # Do not print error to terminal console!
        return len(s)

    def flush(self):
        pass

    def isatty(self):
        return False

    def fileno(self):
        # Fallback to underlying stderr if requested
        if hasattr(sys.__stderr__, "fileno"):
            try:
                return sys.__stderr__.fileno()
            except Exception:
                pass
        raise io.UnsupportedOperation("fileno not supported on intercepted stderr")

    def __getattr__(self, name):
        return getattr(sys.__stderr__, name)


def install_global_stream_interceptions():
    """
    Installs:
    1. Redacting wrapper on sys.stdout (preserves info, masks credentials)
    2. Zero-terminal-print wrapper on sys.stderr (routes full error description into error.log)
    3. Global excepthook for uncaught runtime errors (stores full traceback in error.log)
    """
    if not isinstance(sys.stdout, _RedactingStdoutWrapper):
        sys.stdout = _RedactingStdoutWrapper(sys.stdout)

    if not isinstance(sys.stderr, _StderrToErrorLogWrapper):
        sys.stderr = _StderrToErrorLogWrapper(ERROR_LOG_FILE)

    def uncaught_exception_handler(exc_type, exc_value, exc_traceback):
        tb_lines = traceback.format_exception(exc_type, exc_value, exc_traceback)
        full_description = "".join(tb_lines)
        log_runtime_error(f"Uncaught Runtime Exception ({exc_type.__name__})", full_description)

    sys.excepthook = uncaught_exception_handler


# Automatically install global stream interceptors on module load
install_global_stream_interceptions()


class FlushingRotatingFileHandler(RotatingFileHandler):
    """A RotatingFileHandler that guarantees immediate disk flush after every log emission."""
    def emit(self, record):
        super().emit(record)
        self.flush()


def setup_logger(name: str = "FinLensLogger") -> logging.Logger:
    """Configures centralized FinLens logger with zero-leak filtering and strict separation."""
    logger = logging.getLogger(name)
    if logger.handlers:
        return logger

    logger.setLevel(logging.INFO)
    logger.propagate = False

    redactor = SensitiveDataRedactingFilter()
    terminal_filter = InfoOnlyTerminalFilter()

    formatter = logging.Formatter(
        "[%(asctime)s] [%(levelname)s] in [%(module)s]: %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S"
    )

    # 1. Terminal Console Handler (sys.stdout) - STRICTLY INFO ONLY (No Errors/Warnings in Terminal)
    console_handler = logging.StreamHandler(sys.stdout)
    console_handler.setLevel(logging.INFO)
    console_handler.setFormatter(formatter)
    console_handler.addFilter(terminal_filter)  # Suppresses all errors and warnings from terminal
    console_handler.addFilter(redactor)         # Scrubs any sensitive info
    logger.addHandler(console_handler)

    # 2. General Activity Log File (Backend/logs/app.log) - FLUSH IMMEDIATELY
    file_handler = FlushingRotatingFileHandler(
        APP_LOG_FILE, maxBytes=5 * 1024 * 1024, backupCount=5, encoding="utf-8"
    )
    file_handler.setLevel(logging.INFO)
    file_handler.setFormatter(formatter)
    file_handler.addFilter(redactor)
    logger.addHandler(file_handler)

    # 3. Dedicated Error Isolation Log File (Backend/logs/error_logs/error.log) - FLUSH IMMEDIATELY
    # Stores ALL Warnings, Errors, and Full Runtime/Compile-Time Exceptions
    error_file_handler = FlushingRotatingFileHandler(
        ERROR_LOG_FILE, maxBytes=5 * 1024 * 1024, backupCount=5, encoding="utf-8"
    )
    error_file_handler.setLevel(logging.WARNING)
    error_file_handler.setFormatter(formatter)
    error_file_handler.addFilter(redactor)
    logger.addHandler(error_file_handler)

    # 4. Attach handlers to root and werkzeug loggers so all module activities are flushed to app.log and error.log
    root_logger = logging.getLogger()
    root_logger.setLevel(logging.INFO)
    for h in [file_handler, error_file_handler]:
        if h not in root_logger.handlers:
            root_logger.addHandler(h)

    werkzeug_logger = logging.getLogger("werkzeug")
    werkzeug_logger.setLevel(logging.INFO)
    for h in [file_handler, error_file_handler]:
        if h not in werkzeug_logger.handlers:
            werkzeug_logger.addHandler(h)

    return logger


logger = setup_logger("FinLensLogger")


def log_runtime_error(title: str, error_detail=None):
    """
    Utility to record full runtime or compile-time error descriptions directly into error.log.
    Will NEVER print to the terminal.
    """
    if error_detail is not None:
        if isinstance(error_detail, Exception):
            tb = traceback.format_exc()
            if tb and "NoneType: None" not in tb:
                full_description = f"{title}: {type(error_detail).__name__}: {error_detail}\n{tb}"
            else:
                full_description = f"{title}: {type(error_detail).__name__}: {error_detail}"
        else:
            full_description = f"{title}: {error_detail}"
    else:
        full_description = title

    logger.error(full_description)
    for h in logger.handlers:
        try:
            h.flush()
        except Exception:
            pass
