import re


def normalize_ts_code(raw: str) -> str:
    if not isinstance(raw, str) or not re.fullmatch(
        r"[0-9]{6}(?:\.(?:SH|SZ|BJ|XSHG|XSHE|XBSE))?", raw
    ):
        raise ValueError(raw)
    number, _, suffix = raw.partition(".")
    for prefixes, short, long_name in [
        (("60", "68"), "SH", "XSHG"),
        (("00", "30"), "SZ", "XSHE"),
        (("4", "8", "92"), "BJ", "XBSE"),
    ]:
        if number.startswith(prefixes) and suffix in ("", short, long_name):
            return f"{number}.{short}"
    raise ValueError(raw)
