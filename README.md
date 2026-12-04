# Substack Daily News Scout (GitHub Actions + Python)

Workflow quotidiano per monitorare notizie su:
- CNOP, ordini regionali e professione psicologica
- ENPAP e casse previdenziali per liberi professionisti
- Proposte di legge o normative regionali legate al sociale o alla salute mentale
- Altre notizie rilevanti sul tema psicologia

## Struttura del repository
- `.github/workflows/daily-news-scout.yml`: pianificazione giornaliera (`cron`) e avvio manuale (`workflow_dispatch`).
- `news_scout.py`: raccoglie le notizie, filtra i duplicati salvati in `data/sent_urls.json`, chiede a Gemini una sintesi con fonti e invia l'email via SMTP.
- `requirements.txt`: dipendenze Python (`feedparser`, `requests`).

## Secrets da configurare in GitHub (Settings -> Secrets and variables -> Actions)
- `GEMINI_API_KEY`: chiave API di Google AI Studio / Gemini.
- `SMTP_USER`: indirizzo mittente SMTP (es. il tuo indirizzo Gmail).
- `SMTP_PASSWORD`: password per le app SMTP (non la password normale dell'account).
- `RECIPIENT_EMAIL`: indirizzo email che riceve la rassegna.
- Opzionali: `GEMINI_MODEL` (default `gemini-2.5-flash`), `SMTP_HOST` (default `smtp.gmail.com`), `SMTP_PORT` (default `587`), `SENDER_EMAIL`.
