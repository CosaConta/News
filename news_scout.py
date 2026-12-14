import json
import os
import smtplib
import urllib.parse
from datetime import datetime, timezone
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from pathlib import Path
from typing import Dict, List

import feedparser
import requests

TOPICS: List[Dict[str, str]] = [
    {
        "area": "CNOP / Ordini / Professione psicologica",
        "query": 'CNOP OR "Consiglio Nazionale Ordine Psicologi" OR "Ordine degli Psicologi" psicologia',
    },
    {
        "area": "ENPAP / Casse previdenziali",
        "query": 'ENPAP OR "cassa previdenziale" psicologi OR contributi previdenziali liberi professionisti',
    },
    {
        "area": "Leggi e norme sociali / salute mentale",
        "query": '"salute mentale" OR "psicologo di base" OR "legge regionale" psicologia OR "politiche sociali" salute mentale',
    },
    {
        "area": "Psicologia (attualita e approfondimenti)",
        "query": "psicologia OR psicoterapeuta OR neuropsicologia OR benessere psicologico",
    },
    {
        "area": "Ordini regionali psicologi (siti istituzionali)",
        "query": (
            '(site:ordinepsicologilombardia.it OR site:opl.it OR site:ordinepsicologipiemonte.it '
            'OR site:psicologiveneto.it OR site:ordinepsicologier.it OR site:ordinepsicologitoscana.it '
            'OR site:psicologilazio.it OR site:ordinepsicologicampania.it OR site:ordinepsicologipuglia.it '
            'OR site:ordinepsicologisicilia.it) '
            '(notizie OR comunicato OR bando OR delibera OR assemblea OR formazione)'
        ),
    },

    
]

STATE_PATH = Path("data/sent_urls.json")
MAX_ITEMS_PER_TOPIC = 5

EXCLUDED_MODEL_SUBSTRINGS = (
    "-tts",
    "audio",
    "imagen",
    "veo",
    "embedding",
    "aqa",
)


def is_text_generation_model(name: str) -> bool:
    lowered = name.lower()
    if "gemini" not in lowered:
        return False
    return not any(bad in lowered for bad in EXCLUDED_MODEL_SUBSTRINGS)


def load_sent_urls(path: Path) -> List[str]:
    if not path.exists():
        return []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(data, list):
            return [str(u) for u in data]
    except Exception:
        pass
    return []


def save_sent_urls(path: Path, urls: List[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    trimmed = urls[-2000:]
    path.write_text(json.dumps(trimmed, indent=2, ensure_ascii=False), encoding="utf-8")


def fetch_google_news_rss(query: str, max_items: int = 5) -> List[Dict[str, str]]:
    encoded_q = urllib.parse.quote(query)
    url = f"https://news.google.com/rss/search?q={encoded_q}&hl=it&gl=IT&ceid=IT:it"
    feed = feedparser.parse(url)
    items: List[Dict[str, str]] = []
    for entry in feed.entries[:max_items]:
        title = (entry.get("title") or "").strip()
        link = (entry.get("link") or "").strip()
        published = (entry.get("published") or "").strip()
        source_title = ""
        source_obj = entry.get("source")
        if isinstance(source_obj, dict):
            source_title = (source_obj.get("title") or "").strip()
        if title and link:
            items.append(
                {
                    "title": title,
                    "link": link,
                    "published": published,
                    "source": source_title or "Google News RSS",
                }
            )
    return items


def discover_models(api_key: str) -> List[str]:
    candidates: List[str] = []
    try:
        resp = requests.get(
            "https://generativelanguage.googleapis.com/v1beta/models",
            params={"key": api_key},
            timeout=20,
        )
        resp.raise_for_status()
        models = resp.json().get("models", [])
        for m in models:
            name = (m.get("name") or "").replace("models/", "").strip()
            methods = m.get("supportedGenerationMethods") or []
            if name and "generateContent" in methods and is_text_generation_model(name):
                candidates.append(name)
    except Exception as exc:
        print(f"Warning: could not list models from API: {exc}")

    preferred_order = [
        "gemini-2.0-flash",
        "gemini-2.5-flash",
        "gemini-1.5-flash",
        "gemini-1.5-pro",
    ]
    ordered: List[str] = []
    for p in preferred_order:
        if p in candidates and p not in ordered:
            ordered.append(p)
    for c in candidates:
        if c not in ordered:
            ordered.append(c)
    for p in preferred_order:
        if p not in ordered:
            ordered.append(p)
    return ordered


def summarize_with_gemini(api_key: str, model: str, candidates: List[Dict[str, str]]) -> str:
    cleaned_model = (model or "").strip().replace("models/", "")
    discovered = discover_models(api_key)

    models_to_try: List[str] = []
    if cleaned_model and cleaned_model != "***" and is_text_generation_model(cleaned_model):
        models_to_try.append(cleaned_model)
    for m in discovered:
        if m not in models_to_try:
            models_to_try.append(m)

    system_instruction = (
        "Sei il News Scout quotidiano per una newsletter su Substack dedicata a "
        "previdenza degli psicologi, politica professionale, ordini regionali, CNOP, "
        "ENPAP, casse previdenziali per liberi professionisti, proposte di legge o "
        "normative regionali su sociale e salute mentale, e notizie rilevanti sul tema psicologia. "
        "Riceverai un elenco di notizie recenti raccolte dai feed. "
        "Regole ferree: "
        "1) Non inventare mai notizie, numeri, date, provvedimenti o URL. Usa solo i titoli e i link forniti. "
        "2) Se un dettaglio non e chiaro o manca nella fonte, scrivi [DA VERIFICARE]. "
        "3) Se non ci sono notizie pertinenti o affidabili, rispondi esattamente con NESSUNA_NOVITA_RILEVANTE. "
        "4) Quando ci sono notizie utili, scrivi in italiano chiaro e ben strutturato per email: "
        "indica per ciascuna notizia Titolo, Ambito, Cosa e successo, Spunto per Substack e Fonte (con URL esatto). "
        "In fondo aggiungi una breve nota ricordando di verificare fonti, numeri e link prima di scrivere su Substack."
    )

    user_prompt = (
        "Ecco le notizie nuove raccolte oggi (non ancora inviate):\n\n"
        + json.dumps(candidates, ensure_ascii=False, indent=2)
    )

    payload = {
        "system_instruction": {"parts": [{"text": system_instruction}]},
        "contents": [
            {
                "role": "user",
                "parts": [{"text": user_prompt}],
            }
        ],
        "generationConfig": {"temperature": 0.2},
    }

    last_error = None
    for current_model in models_to_try:
        endpoint = f"https://generativelanguage.googleapis.com/v1beta/models/{current_model}:generateContent"
        print(f"Trying Gemini model: {current_model}")
        try:
            resp = requests.post(
                endpoint,
                params={"key": api_key},
                headers={"Content-Type": "application/json"},
                json=payload,
                timeout=45,
            )
            resp.raise_for_status()
            data = resp.json()
            parts = (
                data.get("candidates", [{}])[0]
                .get("content", {})
                .get("parts", [])
            )
            text = "".join(p.get("text", "") for p in parts if isinstance(p, dict)).strip()
            if text:
                return text
        except requests.HTTPError as exc:
            status = exc.response.status_code if exc.response is not None else "unknown"
            print(f"Model {current_model} failed with HTTP {status}")
            last_error = exc
            continue
        except Exception as exc:
            print(f"Model {current_model} failed with error: {exc}")
            last_error = exc
            continue

    if last_error is not None:
        raise last_error
    raise RuntimeError("No valid Gemini model succeeded")


def send_email_smtp(
    smtp_host: str,
    smtp_port: int,
    smtp_user: str,
    smtp_password: str,
    sender_email: str,
    recipient_email: str,
    subject: str,
    body_text: str,
) -> None:
    msg = MIMEMultipart()
    msg["From"] = sender_email
    msg["To"] = recipient_email
    msg["Subject"] = subject
    msg.attach(MIMEText(body_text, "plain", "utf-8"))

    with smtplib.SMTP(smtp_host, smtp_port, timeout=30) as server:
        server.starttls()
        server.login(smtp_user, smtp_password)
        server.send_message(msg)


def main() -> None:
    gemini_api_key = os.environ["GEMINI_API_KEY"].strip()
    gemini_model = (os.environ.get("GEMINI_MODEL") or "").strip()
    smtp_host = (os.environ.get("SMTP_HOST") or "smtp-relay.brevo.com").strip()
    smtp_port = int((os.environ.get("SMTP_PORT") or "587").strip())
    smtp_user = os.environ["SMTP_USER"].strip()
    smtp_password = os.environ["SMTP_PASSWORD"].strip()
    sender_email = (os.environ.get("SENDER_EMAIL") or smtp_user).strip()
    recipient_email = os.environ["RECIPIENT_EMAIL"].strip()
    send_when_empty = (os.environ.get("SEND_WHEN_EMPTY") or "false").strip().lower() == "true"

    sent_urls = load_sent_urls(STATE_PATH)
    sent_set = set(sent_urls)

    new_candidates: List[Dict[str, str]] = []
    for topic in TOPICS:
        fetched = fetch_google_news_rss(topic["query"], max_items=MAX_ITEMS_PER_TOPIC)
        for item in fetched:
            if item["link"] not in sent_set:
                enriched = dict(item)
                enriched["area"] = topic["area"]
                new_candidates.append(enriched)
                sent_set.add(item["link"])

    today_str = datetime.now(timezone.utc).strftime("%d/%m/%Y")

    if not new_candidates:
        if send_when_empty:
            send_email_smtp(
                smtp_host=smtp_host,
                smtp_port=smtp_port,
                smtp_user=smtp_user,
                smtp_password=smtp_password,
                sender_email=sender_email,
                recipient_email=recipient_email,
                subject=f"Substack News Scout [{today_str}] - Nessuna nuova notizia",
                body_text=(
                    f"Controllo del {today_str} completato.\n\n"
                    "Non sono emerse nuove notizie non ancora inviate sui temi monitorati "
                    "(CNOP/ordini, ENPAP/previdenza, norme sociale/salute mentale, psicologia)."
                ),
            )
        return

    digest = summarize_with_gemini(
        api_key=gemini_api_key,
        model=gemini_model,
        candidates=new_candidates,
    )

    if not digest or digest.strip() == "NESSUNA_NOVITA_RILEVANTE":
        if send_when_empty:
            send_email_smtp(
                smtp_host=smtp_host,
                smtp_port=smtp_port,
                smtp_user=smtp_user,
                smtp_password=smtp_password,
                sender_email=sender_email,
                recipient_email=recipient_email,
                subject=f"Substack News Scout [{today_str}] - Nessuna notizia rilevante",
                body_text=(
                    f"Controllo del {today_str} completato.\n\n"
                    "Le notizie raccolte non sono risultate sufficientemente pertinenti o "
                    "verificate per uno spunto Substack."
                ),
            )
        return

    send_email_smtp(
        smtp_host=smtp_host,
        smtp_port=smtp_port,
        smtp_user=smtp_user,
        smtp_password=smtp_password,
        sender_email=sender_email,
        recipient_email=recipient_email,
        subject=f"Substack News Scout [{today_str}] - Rassegna psicologia e previdenza",
        body_text=digest,
    )

    updated_urls = sent_urls + [c["link"] for c in new_candidates]
    save_sent_urls(STATE_PATH, updated_urls)


if __name__ == "__main__":
    main()
