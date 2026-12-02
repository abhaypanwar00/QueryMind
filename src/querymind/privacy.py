"""The privacy page (/privacy): what a QueryMind site stores, sends and deletes.

It describes how the code behaves, so it stays true for anyone running it. The site's contact
address comes from QUERYMIND_CONTACT_EMAIL; without one, no address is shown.
"""

from __future__ import annotations

from html import escape

from querymind.config import Settings

PROVIDER_NAMES = {
    "google_genai": "Google (Gemini)",
    "groq": "Groq",
    "openai": "OpenAI",
    "anthropic": "Anthropic",
}

_STYLE = """
:root { color-scheme: light dark; }
body { font: 16px/1.6 system-ui, sans-serif; margin: 0; padding: 2.5rem 1.25rem; }
main { max-width: 42rem; margin: 0 auto; }
h1 { font-size: 1.6rem; margin: 0 0 .25rem; }
h2 { font-size: 1.05rem; margin: 2rem 0 .5rem; }
p, li { color: CanvasText; }
.muted { opacity: .7; }
a { color: #2563eb; }
@media (prefers-color-scheme: dark) { a { color: #60a5fa; } }
"""


def render_privacy_page(settings: Settings) -> str:
    provider = PROVIDER_NAMES.get(settings.primary_model.provider, settings.primary_model.provider)
    if settings.contact_email:
        email = escape(settings.contact_email)
        contact = f'Questions or requests: <a href="mailto:{email}">{email}</a>.'
    else:
        contact = "For questions or requests, contact the person who runs this site."
    sign_in = (
        """<h2>Signing in</h2>
<p>You sign in with Google or GitHub. QueryMind never sees your password for them. They send it
your name, email address (and whether it is verified) and the address of your profile picture.
A Google and a GitHub account with the same verified email address are treated as one account.
Signing in sets one cookie, which keeps you signed in for 30 days.</p>"""
        if settings.auth
        else ""
    )
    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Privacy · QueryMind</title>
<style>{_STYLE}</style>
</head>
<body>
<main>
<h1>Privacy</h1>
<p class="muted">How this QueryMind site handles your data.</p>
{sign_in}
<h2>What is stored</h2>
<ul>
<li>Your account: name, email address, profile picture address, and when you last visited.</li>
<li>Your chats: the questions you ask and the answers, including the rows shown.</li>
<li>Which of your chats you share. A shared chat can be read, not changed, by anyone signed in who
has its link, until you stop sharing it or delete the chat.</li>
<li>Verified queries and answer ratings, if you save them through the API.</li>
<li>Saved choices: what you said an ambiguous term such as "revenue" means in a database, when you
ask for it to be remembered. They are listed, and can be forgotten, in Settings.</li>
<li>How many free demo questions you asked today.</li>
<li>Databases you upload, with the notes you write for them.</li>
<li>Databases you connect: the server address, database name, user name and password. The
password is encrypted, and it is never sent back to your browser.</li>
</ul>

<h2>What is never stored</h2>
<p>API keys you add in Settings are never stored on the server or written to its logs. They stay
in your browser and are sent, over an encrypted connection, only with your own requests.</p>

<h2>What is sent to an AI model</h2>
<p>To answer a question, QueryMind sends the question, the names and descriptions of the
relevant tables and columns, some sample values, and part of the result to an AI model provider.
Free demo questions use this site's key with {escape(provider)}. With your own key, they go to
the provider you chose, under your agreement with them. Queries only read data: QueryMind never
changes anything in a database.</p>

<h2>What is not done</h2>
<p>No advertising, no tracking or analytics, and no selling or sharing of your data. Your
settings, theme and API key are kept in your browser's storage.</p>

<h2>Hosting</h2>
<p>The site's hosting and storage providers keep the data above and their own short-lived
request logs (address, time and page), under their security and retention terms.</p>

<h2>Deleting your data</h2>
<p>Deleting a database removes its file, notes and the choices saved for it.
<strong>Settings → Delete account</strong> removes your account, chats, verified queries,
feedback, saved choices and every database you added, at once and for good.</p>

<h2>Contact</h2>
<p>{contact}</p>
<p><a href="/">Back to QueryMind</a></p>
</main>
</body>
</html>
"""
