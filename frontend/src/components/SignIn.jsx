import Icon from './Icon.jsx'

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

// What QueryMind does, in four lines, beside the sign-in.
const FEATURES = [
  { icon: 'chat', title: 'Ask in plain English', text: 'No SQL needed: QueryMind writes the query for you.' },
  { icon: 'check', title: 'Answers you can check', text: 'See the SQL, the steps and the assumptions behind every answer.' },
  { icon: 'database', title: 'Bring your own data', text: 'CSV, Excel or SQLite files, or a live MySQL or PostgreSQL database.' },
  { icon: 'shield', title: 'Private by default', text: 'Queries only read your data, and an API key of your own stays in your browser.' },
]

// Shown when sign-in is on and nobody is signed in: what QueryMind does on the left, the sign-in on
// the right (on phones, the sign-in first).
// `next`: where to return after signing in (a shared chat's page).
export default function SignIn({ providers, failed, next = null }) {
  return (
    <main className="grid min-h-dvh md:grid-cols-2">
      <div className="order-2 flex items-center justify-center border-t border-line bg-sunken px-6 py-12 md:order-1 md:border-t-0 md:border-r md:px-12">
        <div className="qm-fade-in w-full max-w-md space-y-10">
          <div className="space-y-3">
            <h1 className="text-3xl font-semibold tracking-tight">QueryMind</h1>
            <p className="text-muted">
              Ask questions about your data in plain English. QueryMind writes the SQL, checks it, and explains the
              answer.
            </p>
          </div>
          <ul aria-label="What QueryMind does" className="space-y-6">
            {FEATURES.map((feature) => (
              <li key={feature.title} className="flex gap-4">
                <span className="grid size-9 shrink-0 place-items-center rounded-lg border border-line bg-surface">
                  <Icon name={feature.icon} className="size-4 text-muted" />
                </span>
                <div className="space-y-0.5">
                  <h3 className="text-sm font-medium">{feature.title}</h3>
                  <p className="text-sm text-muted">{feature.text}</p>
                </div>
              </li>
            ))}
          </ul>
        </div>
      </div>
      <div className="order-1 flex items-center justify-center px-6 py-12 md:order-2">
        <div className="qm-fade-in w-full max-w-sm space-y-8">
          <div className="space-y-2">
            <h2 className="text-2xl font-semibold tracking-tight">Sign in to QueryMind</h2>
            <p className="text-sm text-muted">Continue with an account you already have.</p>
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
            After signing in you can try the demo database with a few free questions a day, or add your own API key in
            Settings to use it without limits.
          </p>
          <p className="text-xs text-muted">
            <a href="/privacy" className="underline hover:text-fg">
              Privacy
            </a>
          </p>
        </div>
      </div>
    </main>
  )
}
