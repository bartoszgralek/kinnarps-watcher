# Kinnarps Watcher (Brastech) — 0 tokenów, 24/7 w GitHub Actions

Automatyczny monitor dostępności fotela:
**https://brastech.pl/fotel-biurowy-kinnarps-plus-6000-freefloat-z-zaglowkiem/**

## Jak to działa?
- **0 tokenów AI i 0 zależności pip** — czysty skrypt Python (`check_stock.py`) odczytuje bezpośrednio znaczniki JSON-LD (`schema.org/OutOfStock` → `schema.org/InStock`), metatag `twitter:data2` (np. `Brak w magazynie` → `3 w magazynie`) oraz dane WooCommerce/GTM4WP.
- **GitHub Actions** uruchamia skrypt automatycznie co **30 minut** w chmurze (działa nawet przy wyłączonym komputerze).
- **Brak spamu** — plik `state.json` zapamiętuje ostatni status. Powiadomienie przyjdzie raz, gdy fotel pojawi się w magazynie (a potem ponownie dopiero, jeśli znów się wyprzeda i wróci).

---

## Szybka konfiguracja na GitHubie (3 minuty)

### 1. Wrzuć repozytorium na GitHuba
Utwórz nowe repozytorium na GitHubie (np. `kinnarps-watcher`) i wypchnij ten katalog:

```bash
cd ~/kinnarps-watcher
git init -b main
git add .
git commit -m "Initial commit: Kinnarps stock watcher"
git remote add origin https://github.com/<TWOJ_LOGIN>/kinnarps-watcher.git
git push -u origin main
```

> **Wskazówka dot. limitu minut GitHub Actions:**
> - **Repozytorium publiczne** — GitHub Actions ma **nielimitowane darmowe minuty** (sekrety są bezpieczne i zaszyfrowane nawet w publicznym repo!).
> - **Repozytorium prywatne** — darmowy plan daje 2000 min/miesiąc; sprawdzanie co 30 min zużywa ok. 1440 min/miesiąc, więc też mieści się w darmowym limicie.

### 2. Ustaw sekrety powiadomień
Wejdź w repozytorium na GitHubie → **Settings → Secrets and variables → Actions → New repository secret**.

Wybierz **jeden lub kilka** kanałów (skrypt wyśle powiadomienie wszystkimi skonfigurowanymi):

#### Opcja A: Email przez Gmail (SMTP)
1. Włącz weryfikację dwuetapową na koncie Google i wygeneruj **Hasło do aplikacji (App Password)**: https://myaccount.google.com/apppasswords
2. Dodaj poniższe sekrety w GitHub:
   - `SMTP_HOST` = `smtp.gmail.com`
   - `SMTP_PORT` = `465`
   - `SMTP_USER` = `twoj.email@gmail.com`
   - `SMTP_PASS` = `<16-znakowe hasło do aplikacji>`
   - `EMAIL_TO` = `odbiorca@gmail.com`

#### Opcja B: Push na telefon bez haseł (ntfy.sh — najprostsze!)
1. Zainstaluj darmową aplikację **ntfy** na Android/iOS (albo otwórz https://ntfy.sh w przeglądarce) i zasubskrybuj własną, losową nazwę kanału, np. `kinnarps-alert-9f4k2x`.
2. Dodaj jeden sekret w GitHub:
   - `NTFY_TOPIC` = `kinnarps-alert-9f4k2x`

#### Opcja C: Telegram lub Discord
- **Telegram**: ustaw sekrety `TELEGRAM_BOT_TOKEN` oraz `TELEGRAM_CHAT_ID`.
- **Discord**: ustaw sekret `DISCORD_WEBHOOK_URL`.

### 3. Przetestuj jednym kliknięciem
1. Wejdź w zakładkę **Actions → Check Kinnarps Stock**.
2. Kliknij **Run workflow**, zaznacz **Wyślij testowe powiadomienie** i kliknij **Run workflow**.
3. Po ~10 sekundach dostaniesz testowego maila / powiadomienie push.

---

## Test lokalny (bez wysyłania)
```bash
python3 check_stock.py --dry-run
```
