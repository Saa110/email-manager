from django import template

register = template.Library()


@register.filter
def tokens(n) -> str:
    """1234 -> 1.2k, 2500000 -> 2.5M"""
    n = int(n or 0)
    if n >= 1_000_000:
        return f"{n / 1_000_000:.1f}M"
    if n >= 1_000:
        return f"{n / 1_000:.1f}k"
    return str(n)
