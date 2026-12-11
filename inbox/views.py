from django.contrib import messages as flash
from django.core.paginator import Paginator
from django.db.models import Q
from django.http import HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.clickjacking import xframe_options_sameorigin
from django.views.decorators.http import require_POST

from inbox.forms import AccountForm, FilterForm
from inbox.models import AIUsage, Account, Category, Filter, Message, SenderRule
from inbox.services import ai, imap_sync, jobs
from inbox.services.sanitize import email_document

PRIMARY_Q = Q(category=Category.PRIMARY) | Q(category__isnull=True)  # not sorted yet -> Primary


def _back(request, fallback="inbox"):
    nxt = request.POST.get("next") or request.GET.get("next")
    if nxt and url_has_allowed_host_and_scheme(nxt, allowed_hosts={request.get_host()}):
        return redirect(nxt)
    return redirect(fallback)


# --- Inbox ---------------------------------------------------------------------

def inbox(request):
    qs = Message.objects.select_related("account").prefetch_related("labels")
    box = request.GET.get("box", "inbox")
    account_id = request.GET.get("account")
    label_id = request.GET.get("label")
    query = request.GET.get("q", "").strip()

    if box in ("spam", "promotions"):
        qs = qs.filter(category=box)
    elif box == "unread":
        qs = qs.filter(PRIMARY_Q, is_read=False)
    elif box == "all" or label_id:
        qs = qs.exclude(category=Category.SPAM) if box != "all" else qs
    else:
        qs = qs.filter(PRIMARY_Q)

    account = label = None
    if account_id:
        account = get_object_or_404(Account, pk=account_id)
        qs = qs.filter(account=account)
    if label_id:
        label = get_object_or_404(Filter, pk=label_id)
        qs = qs.filter(labels=label)
    if query:
        qs = qs.filter(
            Q(subject__icontains=query)
            | Q(from_name__icontains=query)
            | Q(from_addr__icontains=query)
            | Q(text_body__icontains=query)
        )

    page = Paginator(qs, 50).get_page(request.GET.get("page"))

    selected = None
    if request.GET.get("m"):
        selected = Message.objects.filter(pk=request.GET["m"]).select_related("account").first()
        if selected and not selected.is_read:
            selected.is_read = True
            selected.save(update_fields=["is_read"])

    if box in ("spam", "promotions"):
        title = box.title()
    elif label:
        title = label.name
    elif account:
        title = account.name
    else:
        title = {"unread": "Unread", "all": "All mail"}.get(box, "All inboxes")

    params = request.GET.copy()
    params.pop("m", None)
    params.pop("page", None)
    return render(
        request,
        "inbox/inbox.html",
        {
            "page": page,
            "selected": selected,
            "box": box,
            "current_account": account,
            "current_label": label,
            "query": query,
            "title": title,
            "base_qs": params.urlencode(),
            "full_qs": request.GET.urlencode(),
        },
    )


@xframe_options_sameorigin
def message_body(request, pk):
    """The sanitized email, loaded into a sandboxed iframe."""
    m = get_object_or_404(Message, pk=pk)
    images = request.GET.get("images") == "1"
    resp = HttpResponse(email_document(m.html_body, m.text_body))
    img_src = "data: cid: https: http:" if images else "data: cid:"
    resp["Content-Security-Policy"] = (
        f"default-src 'none'; style-src 'unsafe-inline'; img-src {img_src}; "
        "font-src data:; frame-ancestors 'self'; form-action 'none'; base-uri 'none'"
    )
    resp["Referrer-Policy"] = "no-referrer"
    resp["X-Content-Type-Options"] = "nosniff"
    return resp


@require_POST
def message_action(request, pk):
    m = get_object_or_404(Message, pk=pk)
    action = request.POST.get("action")
    if action == "move":
        category = request.POST.get("category")
        if category in Category.values:
            whole_sender = request.POST.get("whole_sender") == "1"
            n = ai.apply_user_choice(m, category, whole_sender)
            label = Category(category).label
            if whole_sender:
                flash.success(request, f"Moved {n} email(s) from {m.from_addr} to {label}. "
                              "New mail from this sender will go there too.")
            else:
                flash.success(request, f"Moved to {label}. Claude will learn from this.")
    elif action == "unread":
        m.is_read = False
        m.save(update_fields=["is_read"])
    elif action == "reclassify":
        m.ai_status = Message.AIStatus.PENDING
        m.user_category = None  # let Claude decide again
        m.save(update_fields=["ai_status", "user_category"])
        jobs.start("Sorting with Claude", jobs.classify_only)
    return _back(request)


# --- Accounts ------------------------------------------------------------------

def accounts(request):
    form = AccountForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        account = form.save(commit=False)
        password = form.cleaned_data["password"]
        try:
            imap_sync.test_login(account, password)
        except Exception as exc:  # noqa: BLE001 - show the server's message
            form.add_error(None, f"Could not log in to {account.imap_host}: {exc}")
        else:
            account.save()
            account.set_password(password)
            flash.success(request, f"Added {account.email}. Fetching mail…")
            jobs.start("Syncing", jobs.sync_and_classify)
            return redirect("accounts")
    return render(
        request,
        "inbox/accounts.html",
        {"form": form, "accounts": Account.objects.all()},
    )


@require_POST
def account_action(request, pk):
    account = get_object_or_404(Account, pk=pk)
    action = request.POST.get("action")
    if action == "delete":
        account.delete_password()
        account.delete()
        flash.success(request, f"Removed {account.email} and its downloaded mail.")
    elif action == "toggle":
        account.enabled = not account.enabled
        account.save(update_fields=["enabled"])
    return redirect("accounts")


# --- Filters -------------------------------------------------------------------

def filters(request):
    edit = None
    if request.GET.get("edit"):
        edit = get_object_or_404(Filter, pk=request.GET["edit"])
    form = FilterForm(request.POST or None, instance=edit)
    if request.method == "POST" and form.is_valid():
        f = form.save()
        flash.success(
            request,
            f"Saved filter “{f.name}”. Use “Re-sort recent mail” to apply it to existing emails.",
        )
        return redirect("filters")
    return render(
        request,
        "inbox/filters.html",
        {
            "form": form,
            "edit": edit,
            "filters": Filter.objects.all(),
            "suggestions": request.session.get("filter_suggestions", []),
            "rules": SenderRule.objects.all(),
            "idea": request.session.get("filter_idea", ""),
        },
    )


@require_POST
def filter_action(request, pk):
    f = get_object_or_404(Filter, pk=pk)
    action = request.POST.get("action")
    if action == "delete":
        f.delete()
        flash.success(request, f"Deleted filter “{f.name}”.")
    elif action == "toggle":
        f.enabled = not f.enabled
        f.save(update_fields=["enabled"])
    return redirect("filters")


@require_POST
def rule_delete(request, pk):
    SenderRule.objects.filter(pk=pk).delete()
    flash.success(request, "Sender rule removed. Claude decides for this sender again.")
    return redirect("filters")


@require_POST
def filter_suggest(request):
    idea = request.POST.get("idea", "")[:1000]
    try:
        suggestions = ai.suggest_filters(idea)
    except ai.ClaudeError as exc:
        flash.error(request, str(exc))
        suggestions = []
    else:
        if not suggestions:
            flash.info(request, "Claude had no new filter ideas.")
    request.session["filter_suggestions"] = suggestions
    request.session["filter_idea"] = idea
    return redirect("filters")


@require_POST
def filter_accept(request):
    suggestions = request.session.get("filter_suggestions", [])
    idx = int(request.POST.get("index", -1))
    if 0 <= idx < len(suggestions):
        s = suggestions.pop(idx)
        f, created = Filter.objects.get_or_create(
            name=s["name"][:60], defaults={"description": s["description"]}
        )
        request.session["filter_suggestions"] = suggestions
        flash.success(request, f"Added filter “{f.name}”." if created else "That filter exists already.")
    return redirect("filters")


# --- Jobs ----------------------------------------------------------------------

@require_POST
def job(request, name):
    if name == "sync":
        started = jobs.start("Syncing", jobs.sync_and_classify)
    elif name == "classify":
        Message.objects.filter(ai_status=Message.AIStatus.ERROR).update(
            ai_status=Message.AIStatus.PENDING
        )
        started = jobs.start("Sorting with Claude", jobs.classify_only)
    elif name == "reclassify":
        n = ai.reset_for_reclassify(days=int(request.POST.get("days", 30)))
        flash.info(request, f"Re-sorting {n} email(s) from the last 30 days.")
        started = jobs.start("Sorting with Claude", jobs.classify_only)
    else:
        return HttpResponse(status=404)
    if not started:
        flash.info(request, "Something is already running. Try again in a moment.")
    return _back(request)


def job_status(request):
    return JsonResponse(
        {
            **jobs.status(),
            "pending": Message.objects.filter(ai_status=Message.AIStatus.PENDING).count(),
            # Changes whenever mail arrives or Claude finishes sorting: the page reloads on change.
            "version": _mail_version(),
        }
    )


def _mail_version() -> str:
    from django.db.models import Count, Max

    agg = Message.objects.aggregate(
        last=Max("id"), sorted=Count("id", filter=Q(ai_status=Message.AIStatus.DONE))
    )
    return f"{agg['last'] or 0}:{agg['sorted']}"


# --- Claude usage ----------------------------------------------------------------

def _usage_totals(qs) -> dict:
    from django.db.models import Count, F, Sum

    t = qs.aggregate(
        calls=Count("id"),
        errors=Count("id", filter=Q(ok=False)),
        emails=Sum("emails"),
        input=Sum(F("input_tokens") + F("cache_write_tokens") + F("cache_read_tokens")),
        output=Sum("output_tokens"),
        cost=Sum("api_cost_usd"),
    )
    t = {k: v or 0 for k, v in t.items()}
    t["total"] = t["input"] + t["output"]
    t["per_email"] = round(t["total"] / t["emails"]) if t["emails"] else 0
    return t


def usage(request):
    from django.db.models.functions import TruncDate

    now = timezone.localtime()
    today = now.replace(hour=0, minute=0, second=0, microsecond=0)
    periods = [
        ("Today", AIUsage.objects.filter(created__gte=today)),
        ("Last 7 days", AIUsage.objects.filter(created__gte=now - timezone.timedelta(days=7))),
        ("Last 30 days", AIUsage.objects.filter(created__gte=now - timezone.timedelta(days=30))),
        ("All time", AIUsage.objects.all()),
    ]
    month = AIUsage.objects.filter(created__gte=now - timezone.timedelta(days=30))
    breakdown = []
    for purpose, model in month.values_list("purpose", "model").distinct().order_by("purpose", "model"):
        breakdown.append(
            {"purpose": AIUsage.Purpose(purpose).label, "model": model,
             **_usage_totals(month.filter(purpose=purpose, model=model))}
        )
    days = []
    two_weeks = AIUsage.objects.filter(created__gte=today - timezone.timedelta(days=13))
    for row in two_weeks.annotate(day=TruncDate("created")).values_list("day", flat=True).distinct().order_by("-day"):
        days.append({"day": row, **_usage_totals(two_weeks.filter(created__date=row))})
    return render(
        request,
        "inbox/usage.html",
        {
            "periods": [(name, _usage_totals(qs)) for name, qs in periods],
            "breakdown": breakdown,
            "days": days,
            "recent": AIUsage.objects.all()[:50],
        },
    )
