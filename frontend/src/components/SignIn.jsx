// The sign-in providers' own marks, as their sign-in buttons show them.
function ProviderLogo({ id }) {
  if (id === 'google') {
    return (
      <svg aria-hidden="true" viewBox="0 0 48 48" className="size-5 shrink-0">
        <path
          fill="#FBBC05"
          d="M43.6 20.1H42V20H24v8h11.3c-1.6 4.7-6.1 8-11.3 8-6.6 0-12-5.4-12-12s5.4-12 12-12c3.1 0 5.8 1.2 8 3l5.7-5.7C34 6.1 29.3 4 24 4 13 4 4 13 4 24s9 20 20 20 20-9 20-20c0-1.3-.1-2.6-.4-3.9z"
        />
        <path fill="#EA4335" d="M6.3 14.7l6.6 4.8C14.7 15.1 19 12 24 12c3.1 0 5.8 1.2 8 3l5.7-5.7C34 6.1 29.3 4 24 4 16.3 4 9.7 8.3 6.3 14.7z" />
        <path fill="#34A853" d="M24 44c5.2 0 9.9-2 13.4-5.2l-6.2-5.2C29.2 35.1 26.7 36 24 36c-5.2 0-9.6-3.3-11.3-7.9l-6.5 5C9.5 39.6 16.2 44 24 44z" />
        <path fill="#4285F4" d="M43.6 20.1H42V20H24v8h11.3c-.8 2.2-2.2 4.2-4.1 5.6l6.2 5.2C37 39.2 44 34 44 24c0-1.3-.1-2.6-.4-3.9z" />
      </svg>
    )
  }
  if (id === 'github') {
    return (
      <svg aria-hidden="true" viewBox="0 0 16 16" className="size-5 shrink-0 fill-current">
        <path d="M8 0C3.58 0 0 3.58 0 8c0 3.54 2.29 6.53 5.47 7.59.4.07.55-.17.55-.38 0-.19-.01-.82-.01-1.49-2.01.37-2.53-.49-2.69-.94-.09-.23-.48-.94-.82-1.13-.28-.15-.68-.52-.01-.53.63-.01 1.08.58 1.23.82.72 1.21 1.87.87 2.33.66.07-.52.28-.87.51-1.07-1.78-.2-3.64-.89-3.64-3.95 0-.87.31-1.59.82-2.15-.08-.2-.36-1.02.08-2.12 0 0 .67-.21 2.2.82.64-.18 1.32-.27 2-.27.68 0 1.36.09 2 .27 1.53-1.04 2.2-.82 2.2-.82.44 1.1.16 1.92.08 2.12.51.56.82 1.27.82 2.15 0 3.07-1.87 3.75-3.65 3.95.29.25.54.73.54 1.48 0 1.07-.01 1.93-.01 2.2 0 .21.15.46.55.38A8.01 8.01 0 0 0 16 8c0-4.42-3.58-8-8-8z" />
      </svg>
    )
  }
  return null
}

// Orders by sales channel in 2025, from the demo database: what an answer looks like.
const PREVIEW = [
  ['Web', 4773],
  ['Mobile app', 3415],
  ['Marketplace', 1414],
]

// A still picture of a question and its answer, beside the sign-in on wider screens.
function Preview() {
  const most = Math.max(...PREVIEW.map(([, n]) => n))
  return (
    <div data-testid="sign-in-preview" aria-hidden="true" className="w-full max-w-md space-y-5 select-none">
      <div className="flex justify-end">
        <p className="max-w-[80%] rounded-2xl rounded-tr-md bg-selected px-4 py-2.5 text-[15px]">
          Which sales channel brought the most orders in 2025?
        </p>
      </div>
      <p className="text-[15px] leading-relaxed">
        The web shop led with 4,773 orders, ahead of the mobile app (3,415) and the marketplace (1,414).
      </p>
      <div className="space-y-3 rounded-xl border border-line bg-surface p-4">
        <p className="text-sm font-medium">Orders by channel, 2025</p>
        {PREVIEW.map(([label, n]) => (
          <div key={label} className="space-y-1">
            <div className="flex justify-between text-xs text-muted">
              <span>{label}</span>
              <span className="tabular-nums">{n.toLocaleString('en-US')}</span>
            </div>
            <div className="h-2.5 rounded-full bg-sunken">
              <div className="h-full rounded-full bg-accent" style={{ width: `${(n / most) * 100}%` }} />
            </div>
          </div>
        ))}
      </div>
      <p className="text-xs text-faint">QueryMind wrote the SQL, checked it, and explained the result.</p>
    </div>
  )
}

// Shown when sign-in is on and nobody is signed in: sign-in on the left, a picture of an answer on
// the right (wider screens only).
// `next`: where to return after signing in (a shared chat's page).
export default function SignIn({ providers, failed, next = null }) {
  return (
    <main className="grid min-h-dvh md:grid-cols-2">
      <div className="flex items-center justify-center px-6 py-12">
        <div className="qm-fade-in w-full max-w-sm space-y-8">
          <div className="space-y-3">
            <h1 className="text-3xl font-semibold tracking-tight">QueryMind</h1>
            <p className="text-muted">
              Ask questions about your data in plain English. QueryMind writes the SQL, checks it, and
              explains the answer.
            </p>
          </div>
          {failed && (
            <p role="alert" className="rounded-lg border border-danger/30 bg-danger/5 px-3 py-2 text-sm text-danger">
              Sign-in did not complete. Please try again.
            </p>
          )}
          <div className="space-y-2.5">
            {providers.map((provider) => (
              <a
                key={provider.id}
                href={next ? `${provider.login_url}?next=${encodeURIComponent(next)}` : provider.login_url}
                className="flex items-center justify-center gap-3 rounded-xl border border-line bg-surface px-4 py-3 text-sm font-medium transition-colors hover:border-faint hover:bg-sunken"
              >
                <ProviderLogo id={provider.id} />
                Continue with {provider.label}
              </a>
            ))}
          </div>
          <p className="text-xs leading-relaxed text-muted">
            After signing in you can try the demo database with a few free questions a day, or add your
            own API key in Settings to use it without limits.
          </p>
          <p className="text-xs text-muted">
            <a href="/privacy" className="underline hover:text-fg">
              Privacy
            </a>
          </p>
        </div>
      </div>
      <div className="hidden items-center justify-center border-l border-line bg-sunken px-10 md:flex">
        <Preview />
      </div>
    </main>
  )
}
