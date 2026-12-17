from django.core.exceptions import PermissionDenied
from django.http import HttpResponse
from django.test import RequestFactory, TestCase, override_settings
from django.urls import reverse

from .models import LoginEvent, User
from .permissions import moderator_required, seller_required
from .security import MAX_FAILED_PER_IP, MAX_FAILED_PER_USER_IP, active_sessions, get_client_ip

PASSWORD = "Bardzo-Dobre-Haslo-123"


class RegistrationTests(TestCase):
    def test_register_creates_customer_and_logs_in(self):
        resp = self.client.post(reverse("accounts:register"), {
            "username": "jan", "email": "Jan@Example.com", "first_name": "", "last_name": "",
            "password1": PASSWORD, "password2": PASSWORD,
        })
        self.assertRedirects(resp, reverse("core:home"))
        user = User.objects.get(username="jan")
        self.assertEqual(user.role, User.Role.CUSTOMER)
        self.assertEqual(user.email, "jan@example.com")
        self.assertIn("_auth_user_id", self.client.session)

    def test_register_as_seller(self):
        self.client.post(reverse("accounts:register"), {
            "username": "ola", "email": "ola@example.com", "wants_to_sell": "on",
            "password1": PASSWORD, "password2": PASSWORD,
        })
        self.assertTrue(User.objects.get(username="ola").is_seller)

    def test_cannot_register_as_moderator_via_post(self):
        self.client.post(reverse("accounts:register"), {
            "username": "hacker", "email": "h@example.com", "role": "admin",
            "password1": PASSWORD, "password2": PASSWORD,
        })
        user = User.objects.get(username="hacker")
        self.assertEqual(user.role, User.Role.CUSTOMER)
        self.assertFalse(user.is_moderator)

    def test_duplicate_email_rejected(self):
        User.objects.create_user("a", "x@example.com", PASSWORD)
        resp = self.client.post(reverse("accounts:register"), {
            "username": "b", "email": "X@example.com", "password1": PASSWORD, "password2": PASSWORD,
        })
        self.assertEqual(resp.status_code, 200)
        self.assertFalse(User.objects.filter(username="b").exists())


class LoginTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user("kasia", "k@example.com", PASSWORD)

    def test_login_records_event_and_rotates_session(self):
        self.client.get(reverse("accounts:login"))
        resp = self.client.post(reverse("accounts:login"), {"username": "kasia", "password": PASSWORD})
        self.assertRedirects(resp, reverse("core:home"))
        self.assertTrue(LoginEvent.objects.filter(user=self.user, kind="success").exists())

    def _fail(self, username, ip, times):
        for _ in range(times):
            self.client.post(reverse("accounts:login"), {"username": username, "password": "zle"}, REMOTE_ADDR=ip)

    def _login(self, ip):
        return self.client.post(reverse("accounts:login"), {"username": "kasia", "password": PASSWORD}, REMOTE_ADDR=ip)

    def test_failed_logins_lead_to_lockout(self):
        self._fail("kasia", "10.0.0.1", MAX_FAILED_PER_USER_IP)
        resp = self._login("10.0.0.1")
        self.assertEqual(resp.status_code, 200)  # zablokowane
        self.assertNotIn("_auth_user_id", self.client.session)
        self.assertTrue(LoginEvent.objects.filter(username="kasia", kind="locked").exists())

    def test_attacker_cannot_lock_user_from_other_ip(self):
        self._fail("kasia", "10.0.0.66", MAX_FAILED_PER_USER_IP)
        resp = self._login("10.0.0.1")
        self.assertRedirects(resp, reverse("core:home"))

    def test_password_spraying_blocks_ip(self):
        for i in range(MAX_FAILED_PER_IP):
            self._fail(f"user{i}", "10.0.0.66", 1)
        resp = self._login("10.0.0.66")
        self.assertEqual(resp.status_code, 200)
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_logout_requires_post(self):
        self.client.force_login(self.user)
        self.assertEqual(self.client.get(reverse("accounts:logout")).status_code, 405)
        self.client.post(reverse("accounts:logout"))
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_profile_requires_login(self):
        resp = self.client.get(reverse("accounts:profile"))
        self.assertEqual(resp.status_code, 302)
        self.assertIn(reverse("accounts:login"), resp["Location"])


class RolePermissionTests(TestCase):
    def setUp(self):
        self.rf = RequestFactory()

    def _call(self, decorator, user):
        view = decorator(lambda request: HttpResponse("ok"))
        request = self.rf.get("/")
        request.user = user
        return view(request)

    def test_seller_required(self):
        seller = User.objects.create_user("s", "s@e.com", PASSWORD, role=User.Role.SELLER)
        customer = User.objects.create_user("c", "c@e.com", PASSWORD)
        self.assertEqual(self._call(seller_required, seller).status_code, 200)
        with self.assertRaises(PermissionDenied):
            self._call(seller_required, customer)

    def test_moderator_required_allows_admin(self):
        admin = User.objects.create_superuser("adm", "a@e.com", PASSWORD)
        self.assertEqual(admin.role, User.Role.ADMIN)
        self.assertEqual(self._call(moderator_required, admin).status_code, 200)


class ClientIpTests(TestCase):
    def setUp(self):
        self.rf = RequestFactory()

    def test_without_proxy_ignores_header(self):
        request = self.rf.get("/", REMOTE_ADDR="10.0.0.1", HTTP_X_FORWARDED_FOR="1.2.3.4")
        self.assertEqual(get_client_ip(request), "10.0.0.1")

    @override_settings(TRUSTED_PROXY_COUNT=1)
    def test_behind_alb_takes_last_entry(self):
        # klient podrobil 1.2.3.4, ALB dopisal prawdziwe 5.6.7.8
        request = self.rf.get("/", REMOTE_ADDR="172.31.0.10", HTTP_X_FORWARDED_FOR="1.2.3.4, 5.6.7.8")
        self.assertEqual(get_client_ip(request), "5.6.7.8")


class SessionMonitoringTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user("ania", "ania@example.com", PASSWORD)
        self.url = reverse("accounts:security")

    def _login(self, client, ua="Mozilla/5.0 (Windows NT 10.0) Chrome/120.0"):
        client.post(reverse("accounts:login"), {"username": "ania", "password": PASSWORD}, HTTP_USER_AGENT=ua)

    def test_login_saves_session_key(self):
        self._login(self.client)
        event = LoginEvent.objects.get(kind=LoginEvent.Kind.SUCCESS)
        self.assertEqual(event.session_key, self.client.session.session_key)
        self.assertEqual(event.device, "Chrome · Windows")

    def test_page_lists_sessions_and_marks_current(self):
        phone = self.client_class()
        self._login(phone, ua="Mozilla/5.0 (Linux; Android 14) Firefox/121.0")
        self._login(self.client)
        resp = self.client.get(self.url)
        self.assertEqual(len(resp.context["sessions"]), 2)
        self.assertContains(resp, "Firefox · Android")
        self.assertContains(resp, "(to urządzenie)", count=1)

    def test_logout_other_sessions(self):
        phone = self.client_class()
        self._login(phone)
        self._login(self.client)
        resp = self.client.post(reverse("accounts:logout_others"))
        self.assertRedirects(resp, self.url)
        # telefon wylogowany, ten komputer dalej zalogowany
        self.assertEqual(phone.get(reverse("accounts:profile")).status_code, 302)
        self.assertEqual(self.client.get(reverse("accounts:profile")).status_code, 200)
        self.assertEqual(len(self.client.get(self.url).context["sessions"]), 1)
        self.assertTrue(LoginEvent.objects.filter(kind=LoginEvent.Kind.REVOKED, user=self.user).exists())

    def test_logout_others_requires_post(self):
        self._login(self.client)
        self.assertEqual(self.client.get(reverse("accounts:logout_others")).status_code, 405)

    def test_cannot_logout_other_users_sessions(self):
        User.objects.create_user("bob", "bob@example.com", PASSWORD)
        bob = self.client_class()
        bob.post(reverse("accounts:login"), {"username": "bob", "password": PASSWORD})
        self._login(self.client)
        self.client.post(reverse("accounts:logout_others"))
        self.assertEqual(bob.get(reverse("accounts:profile")).status_code, 200)

    def test_sessions_after_password_change_not_listed(self):
        phone = self.client_class()
        self._login(phone)
        self._login(self.client)
        self.user.set_password("Inne-Mocne-Haslo-456")
        self.user.save()
        self.assertEqual(active_sessions(self.user), [])

    def test_failed_attempts_shown_to_owner(self):
        self.client.post(reverse("accounts:login"), {"username": "ania", "password": "zle"})
        self._login(self.client)
        resp = self.client.get(self.url)
        self.assertEqual(len(resp.context["failed"]), 1)
        self.assertContains(resp, "Nieudane logowanie")

    def test_requires_login(self):
        self.assertEqual(self.client.get(self.url).status_code, 302)
