from datetime import timedelta

from django.contrib import messages
from django.contrib.auth import login
from django.contrib.auth import views as auth_views
from django.contrib.auth.decorators import login_required
from django.contrib.auth.forms import PasswordChangeForm
from django.contrib.sessions.models import Session
from django.shortcuts import redirect, render
from django.urls import reverse_lazy
from django.utils import timezone
from django.views.decorators.http import require_http_methods, require_POST

from .forms import LoginForm, ProfileForm, RegisterForm, StyledFormMixin
from .models import LoginEvent
from .security import FAILED_HISTORY_DAYS, active_sessions, get_client_ip, get_user_agent


@require_http_methods(["GET", "POST"])
def register(request):
    if request.user.is_authenticated:
        return redirect("core:home")
    form = RegisterForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        user = form.save()
        login(request, user, backend="django.contrib.auth.backends.ModelBackend")
        messages.success(request, "Konto zostało utworzone. Witaj w Alledrogo!")
        return redirect("core:home")
    return render(request, "accounts/register.html", {"form": form})


class LoginView(auth_views.LoginView):
    template_name = "accounts/login.html"
    authentication_form = LoginForm
    redirect_authenticated_user = True


@login_required
@require_http_methods(["GET", "POST"])
def profile(request):
    form = ProfileForm(request.POST or None, instance=request.user)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "Dane zostały zapisane.")
        return redirect("accounts:profile")
    recent_logins = LoginEvent.objects.filter(user=request.user)[:10]
    return render(request, "accounts/profile.html", {"form": form, "recent_logins": recent_logins})


class _StyledPasswordChangeForm(StyledFormMixin, PasswordChangeForm):
    pass


class PasswordChangeView(auth_views.PasswordChangeView):
    template_name = "accounts/password_change.html"
    form_class = _StyledPasswordChangeForm
    success_url = reverse_lazy("accounts:profile")

    def form_valid(self, form):
        messages.success(self.request, "Hasło zostało zmienione.")
        return super().form_valid(form)


@login_required
def security(request):
    # monitoring sesji: gdzie jestem zalogowany + kto probowal wejsc na moje konto
    since = timezone.now() - timedelta(days=FAILED_HISTORY_DAYS)
    failed = LoginEvent.objects.filter(
        username__iexact=request.user.username,
        kind__in=[LoginEvent.Kind.FAILED, LoginEvent.Kind.LOCKED],
        created_at__gte=since,
    )[:20]
    return render(request, "accounts/security.html", {
        "sessions": active_sessions(request.user),
        "current_key": request.session.session_key,
        "failed": failed,
        "failed_days": FAILED_HISTORY_DAYS,
    })


@login_required
@require_POST
def logout_other_sessions(request):
    current = request.session.session_key
    keys = [e.session_key for e in active_sessions(request.user) if e.session_key != current]
    # sesje sa w bazie (SESSION_ENGINE = db), usuniecie wiersza = wylogowanie tego urzadzenia
    Session.objects.filter(session_key__in=keys).delete()
    LoginEvent.objects.create(
        user=request.user,
        username=request.user.get_username(),
        kind=LoginEvent.Kind.REVOKED,
        ip_address=get_client_ip(request),
        user_agent=get_user_agent(request),
        session_key=current or "",
    )
    if keys:
        messages.success(request, f"Wylogowano z innych urządzeń ({len(keys)}).")
    else:
        messages.info(request, "Nie było innych aktywnych sesji.")
    return redirect("accounts:security")
