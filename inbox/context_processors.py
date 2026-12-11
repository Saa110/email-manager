from django.db.models import Count, Q

from inbox.models import AIUsage, Account, Category, Filter, Message
from inbox.services import jobs

PRIMARY_Q = Q(category=Category.PRIMARY) | Q(category__isnull=True)


def sidebar(request):
    if request.path.startswith("/message/"):
        return {}
    unread_primary = Q(messages__is_read=False) & (
        Q(messages__category=Category.PRIMARY) | Q(messages__category__isnull=True)
    )
    unread_not_spam = Q(messages__is_read=False) & (
        Q(messages__category__in=[Category.PRIMARY, Category.PROMOTIONS])
        | Q(messages__category__isnull=True)
    )
    return {
        "nav_accounts": Account.objects.annotate(unread=Count("messages", filter=unread_primary)),
        "nav_filters": Filter.objects.filter(enabled=True).annotate(
            unread=Count("messages", filter=unread_not_spam)
        ),
        "nav_unread": Message.objects.filter(PRIMARY_Q, is_read=False).count(),
        "nav_promotions": Message.objects.filter(category=Category.PROMOTIONS, is_read=False).count(),
        "nav_spam": Message.objects.filter(category=Category.SPAM).count(),
        "nav_pending": Message.objects.filter(ai_status=Message.AIStatus.PENDING).count(),
        "job": jobs.status(),
        "nav_tokens_today": _tokens_today(),
    }


def _tokens_today() -> int:
    from django.db.models import F, Sum
    from django.utils import timezone

    start = timezone.localtime().replace(hour=0, minute=0, second=0, microsecond=0)
    total = AIUsage.objects.filter(created__gte=start).aggregate(
        t=Sum(F("input_tokens") + F("cache_write_tokens") + F("cache_read_tokens") + F("output_tokens"))
    )["t"]
    return total or 0
