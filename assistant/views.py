# Bluupick – Copyright (c) 2026 Bluugo Oy
# SPDX-License-Identifier: MIT
import json

from django.contrib import messages
from django.http import JsonResponse
from django.shortcuts import redirect, render
from django.utils.translation import gettext as _
from django.utils.translation import gettext_noop as N_
from django.views.decorators.http import require_POST

from core.access import menu_required

from . import engine
from .models import AiSettings, ChatLog

ERRORS = {
    "no_key": N_("The AI assistant is not connected yet. An administrator can add a Claude API key under Administration > AI settings."),
    "auth": N_("The Claude API key was rejected."),
    "rate": N_("The AI service is busy. Try again in a moment."),
    "connection": N_("No connection to the AI service."),
    "refusal": N_("The AI assistant could not answer this question."),
}


def suggestions():
    return [_("Which lots did not pass origin verification and why?"),
            _("Where were the strawberries of lot 260711MA picked, and which stores sold them?"),
            _("Explain the cold chain alerts and which lots they affect."),
            _("How does the packaging level change from field to consumer?"),
            _("What does SSCC 364301000000010565 contain and where is it now?"),
            _("Summarise this season: harvested kilograms, packs sold and waste.")]


@menu_required("assistant")
def page(request):
    s = AiSettings.get()
    logs = ChatLog.objects.select_related("user")[:20] if request.user.is_superuser else ChatLog.objects.filter(user=request.user)[:10]
    return render(request, "assistant/page.html", {"title": _("AI assistant"), "configured": engine.configured(),
                                                   "logs": logs, "sugg": suggestions()})


@menu_required("ai_settings")
def settings_page(request):
    """Ylläpito > AI-asetukset: Claude API -avain, malli ja päättelyn taso."""
    return render(request, "assistant/settings.html", {"title": _("AI settings"), "s": AiSettings.get(),
                                                       "configured": engine.configured(),
                                                       "from_env": bool(engine.settings.ANTHROPIC_API_KEY)})


@menu_required("ai_settings")
@require_POST
def settings_save(request):
    if request.POST.get("key"):
        engine.set_key(request.POST["key"].strip())
    if request.POST.get("clear"):
        engine.set_key("")
    s = AiSettings.get()
    s.model = request.POST.get("model") or s.model
    s.effort = request.POST.get("effort") or s.effort
    s.save()
    messages.success(request, _("AI settings saved."))
    return redirect("assistant:settings_page")


@menu_required("assistant")
@require_POST
def ask(request):
    try:
        d = json.loads(request.body or "{}")
        if not isinstance(d, dict):
            raise ValueError
    except ValueError:
        return JsonResponse({"ok": False, "error": _("Write a question.")}, status=400)
    q = (d.get("q") or "").strip()
    if not q:
        return JsonResponse({"ok": False, "error": _("Write a question.")})
    res = engine.ask(request.user, q, d.get("history") or [], d.get("page") or "")
    if not res["ok"]:
        err = res["error"]
        res["error"] = _(ERRORS[err]) if err in ERRORS else _("The AI service returned an error (%(e)s).") % {"e": err}
    ChatLog.objects.create(user=request.user, question=q, answer=res.get("answer", res.get("error", "")),
                           tools=res.get("tools", []), ok=res["ok"], page=(d.get("page") or "")[:200])
    return JsonResponse(res)
