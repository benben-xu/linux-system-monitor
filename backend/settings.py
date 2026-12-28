"""加载独立版本的运行配置。"""

import configparser
from dataclasses import dataclass, field
from email.errors import HeaderParseError
from email.headerregistry import Address
from pathlib import Path
from urllib.parse import urlsplit


ROOT = Path(__file__).resolve().parent.parent


@dataclass(frozen=True)
class Rule:
    high: float
    high_for: int
    low: float
    low_for: int


@dataclass(frozen=True)
class Settings:
    sample_seconds: int
    recovery_mail: bool
    rules: dict
    ai_url: str
    ai_model: str
    ai_key: str = field(repr=False)
    ai_wait: int
    smtp_host: str
    smtp_port: int
    smtp_tls: str
    smtp_user: str
    smtp_password: str = field(repr=False)
    smtp_from: str
    smtp_to: str

    @property
    def ai_ready(self):
        return bool(self.ai_url and self.ai_model)

    @property
    def mail_ready(self):
        return bool(self.smtp_host and self.smtp_from and self.smtp_to
                    and bool(self.smtp_user) == bool(self.smtp_password))


def load_settings(path=None):
    parser = configparser.ConfigParser(interpolation=None)
    if path is not None:
        with open(path, encoding="utf-8-sig") as config:
            parser.read_file(config)
    else:
        parser.read(ROOT / "config.ini", encoding="utf-8-sig")

    def value(section, key):
        return parser.get(section, key, fallback="").strip()

    def integer(section, key, default, minimum, maximum):
        try:
            result = parser.getint(section, key, fallback=default)
        except ValueError:
            raise ValueError(f"[{section}] {key} 必须为整数") from None
        if not minimum <= result <= maximum:
            raise ValueError(f"[{section}] {key} 须在 {minimum}–{maximum} 之间")
        return result

    rules = {}
    for name, high, high_for, low in (
        ("cpu", 85, 60, 75), ("memory", 90, 60, 85), ("disk", 90, 120, 87),
    ):
        section = "rule." + name
        try:
            enter = parser.getfloat(section, "high_percent", fallback=high)
            clear = parser.getfloat(section, "low_percent", fallback=low)
        except ValueError:
            raise ValueError(f"[{section}] 百分比须为数字") from None
        if not 0 <= clear < enter <= 100:
            raise ValueError(f"[{section}] 须满足 0 <= low_percent < high_percent <= 100")
        rules[name] = Rule(
            enter, integer(section, "high_seconds", high_for, 0, 86400),
            clear, integer(section, "low_seconds", 30, 0, 86400),
        )

    ai_url = value("deepseek", "base_url")
    if ai_url:
        try:
            url = urlsplit(ai_url)
            port = url.port
        except ValueError:
            raise ValueError("[deepseek] base_url 地址无效") from None
        if (
            url.scheme not in {"http", "https"} or not url.hostname or port == 0
            or url.username is not None or url.query or url.fragment
            or any(char.isspace() for char in ai_url)
        ):
            raise ValueError("[deepseek] base_url 须为 HTTP(S) API 基础地址")
        route = url.path.rstrip("/") or "/v1"
        if not route.endswith("/chat/completions"):
            route += "/chat/completions"
        ai_url = f"{url.scheme}://{url.netloc}{route}"

    mode = value("smtp", "tls") or "ssl"
    if mode not in {"ssl", "starttls"}:
        raise ValueError("[smtp] tls 须为 ssl 或 starttls")
    user = value("smtp", "username")
    password = value("smtp", "password")
    sender = value("smtp", "from_address") or user
    recipient = value("smtp", "to_address")
    for label, address in (("from_address", sender), ("to_address", recipient)):
        if address:
            try:
                Address(addr_spec=address)
            except (ValueError, HeaderParseError):
                raise ValueError(f"[smtp] {label} 须为单个邮箱地址") from None

    try:
        recovery_mail = parser.getboolean("monitor", "send_recovery_email", fallback=False)
    except ValueError:
        raise ValueError("[monitor] send_recovery_email 须为 true 或 false") from None

    return Settings(
        sample_seconds=integer("monitor", "sample_seconds", 5, 1, 60),
        recovery_mail=recovery_mail, rules=rules, ai_url=ai_url,
        ai_model=value("deepseek", "model"), ai_key=value("deepseek", "api_key"),
        ai_wait=integer("deepseek", "wait_seconds", 60, 1, 600),
        smtp_host=value("smtp", "host"),
        smtp_port=integer("smtp", "port", 465 if mode == "ssl" else 587, 1, 65535),
        smtp_tls=mode, smtp_user=user, smtp_password=password,
        smtp_from=sender, smtp_to=recipient,
    )
