# L9 — test Hydra na logowanie (staging.alledroogo.pl)

## Cel
Sprawdzenie, czy formularz logowania (`/konto/logowanie/`) oraz WAF/ALB mają
jakikolwiek mechanizm blokujący powtarzane próby logowania (rate limiting,
lockout konta, blokada IP).

## Metodologia
- Narzędzie: Hydra v9.6 (THC-Hydra), moduł `https-post-form`, uruchomione z WSL (Ubuntu).
- Cel: `staging.alledroogo.pl`, endpoint `/konto/logowanie/`.
- Konto testowe: `klient` (staging, nie produkcja).
- 10 sekwencyjnych prób logowania (`-t 1`, odstęp 2s) z celowo błędnymi hasłami.
- Django wymaga tokenu CSRF + dopasowanego ciasteczka `__Host-csrftoken` oraz
  nagłówka `Referer` (bo serwis jest po HTTPS) — token i ciasteczko złapane
  wcześniej jednorazowym żądaniem GET (`curl -c cookies.txt`) i użyte jako
  stałe wartości w każdej próbie Hydry (Django nie rotuje sekretu CSRF między
  nieudanymi próbami logowania).
- Warunek niepowodzenia dla Hydry: obecność w odpowiedzi klasy `errorlist`
  (generowanej przez Django przy błędnym formularzu).

## Komenda
```bash
hydra -l klient -P passwords.txt -V -t 1 -w 2 \
  staging.alledroogo.pl https-post-form \
  "/konto/logowanie/:username=^USER^&password=^PASS^&csrfmiddlewaretoken=<token>&next=:H=Cookie\: __Host-csrftoken=<cookie>:H=Referer\: https\://staging.alledroogo.pl/konto/logowanie/:F=errorlist"
```

## Wynik
- 10 z 10 prób zakończonych normalnie, bez błędów połączenia, bez zmiany kodu
  HTTP, bez wzrostu czasu odpowiedzi.
- Łączny czas: ~6 sekund (02:07:22 → 02:07:28).
- Brak kodu 429 (Too Many Requests), brak bloku WAF, brak jakiejkolwiek
  widocznej formy rate-limitingu ani lockoutu konta.

## Wniosek
Aplikacja i ALB **nie mają obecnie żadnego mechanizmu ograniczającego liczbę
prób logowania** — ani na poziomie Django, ani na poziomie WAF/ALB. Oznacza to
podatność na ataki brute-force / credential stuffing na formularz logowania.

## Rekomendacja
- Dodać `django-axes` (lub analogiczne rozwiązanie) blokujące konto/IP po
  N nieudanych próbach logowania w krótkim czasie.
- Alternatywnie / dodatkowo: reguła rate-based w AWS WAF na endpoint
  `/konto/logowanie/` (np. limit X requestów / 5 min z jednego IP).
- To zostało celowo pozostawione jako rekomendacja na przyszłość — zgodnie z
  zakresem zadania (L9 = test + audyt, nie implementacja ochrony).
