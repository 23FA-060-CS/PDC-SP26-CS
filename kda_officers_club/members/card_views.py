from django.contrib import messages
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from audit import services as audit
from core.permissions import require_cap

from .cards import issue_card, render_card_pdf
from .models import Member, MembershipCard


@require_cap("issue_cards")
@require_POST
def card_issue(request, pk):
    member = get_object_or_404(Member, pk=pk)
    if member.is_archived or member.status not in (Member.ACTIVE,):
        messages.error(request, "Cards can only be issued for active, non-archived members.")
        return redirect("members:detail", pk=pk)
    reason = request.POST.get("reason", "").strip()
    if member.cards.filter(is_active=True).exists() and not reason:
        messages.error(request, "A reason is required to reissue a card (e.g. lost, damaged, renewed).")
        return redirect(f"/members/{pk}/?tab=card")
    card = issue_card(member, request.user, reason)
    messages.success(request, f"Card {card.card_number} issued.")
    return redirect(f"/members/{pk}/?tab=card")


@require_cap("view_members")
def card_pdf(request, pk, card_pk):
    card = get_object_or_404(MembershipCard.objects.select_related("member", "member__category"), pk=card_pk, member_id=pk)
    url = request.build_absolute_uri(reverse("verify_card", args=[card.token]))
    pdf = render_card_pdf(card, url)
    audit.log("CARD_PRINTED", obj=card.member, changes={"card": card.card_number})
    resp = HttpResponse(pdf, content_type="application/pdf")
    disp = "attachment" if request.GET.get("download") else "inline"
    resp["Content-Disposition"] = f'{disp}; filename="card_{card.card_number}.pdf"'
    return resp


def verify_card(request, token):
    """Public (LAN) verification page reached by scanning the card QR code.
    Shows only the minimum needed to confirm validity."""
    card = MembershipCard.objects.select_related("member", "member__category").filter(token=token).first()
    ctx = {"card": card}
    if card:
        m = card.member
        valid = card.is_active and not m.is_archived and m.effective_status == Member.ACTIVE
        ctx.update({"valid": valid, "member": m,
                    "reason": None if valid else ("This card has been superseded by a newer card." if not card.is_active
                                                  else f"Membership status: {m.effective_status_label}.")})
    return render(request, "members/verify.html", ctx)
