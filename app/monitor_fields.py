from app.database import split_keywords


INTERVAL_OPTIONS = {
    5: "5 分钟",
    15: "15 分钟",
    30: "30 分钟",
    60: "1 小时",
    120: "2 小时",
    240: "4 小时",
    480: "8 小时",
    720: "12 小时",
    1440: "24 小时",
}


def parse_price(value) -> int | None:
    """Convert a form price to int or None. Raises ValueError when invalid.

    "" / None -> None (no limit). Fractions and negatives are rejected.
    """
    if value is None:
        return None
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return None
        try:
            number = float(text)
        except ValueError:
            raise ValueError("价格必须是整数。") from None
    else:
        number = float(value)
    if not number.is_integer():
        raise ValueError("价格必须是整数。")
    if number < 0:
        raise ValueError("价格不能为负数。")
    return int(number)


def validate_monitor_form(
    name: str,
    keywords: str,
    min_price,
    max_price,
    keyword_mode: str,
) -> str | None:
    """Return a user-facing error message, or None when the form is valid."""
    if not (name or "").strip():
        return "任务名称不能为空。"
    if not split_keywords(keywords):
        return "请至少填写一个搜索关键词。"
    if keyword_mode not in ("AND", "OR"):
        return "匹配模式必须是 AND 或 OR。"
    try:
        min_p = parse_price(min_price)
        max_p = parse_price(max_price)
    except ValueError as exc:
        return str(exc)
    if min_p is not None and max_p is not None and min_p > max_p:
        return "最低价格不能高于最高价格。"
    return None


def monitor_fields_from_form(
    name: str,
    keywords: str,
    min_price,
    max_price,
    keyword_mode: str,
    filter_words: str,
    ai_requirement: str,
    interval_minutes: int,
    notification_email: str,
    enabled: bool,
) -> dict:
    """Build the create/update kwargs from raw form values.

    Blank prices/email become None (None = no limit / use SMTP_TO).
    Keywords/filter words are stored as the raw user string — the scanner
    splits them with split_keywords() later.
    """
    return dict(
        name=name.strip(),
        keywords=keywords.strip(),
        keyword_mode=keyword_mode,
        min_price=parse_price(min_price),
        max_price=parse_price(max_price),
        filter_words=(filter_words or "").strip(),
        ai_requirement=(ai_requirement or "").strip(),
        interval_minutes=int(interval_minutes),
        notification_email=(notification_email or "").strip() or None,
        enabled=bool(enabled),
    )
