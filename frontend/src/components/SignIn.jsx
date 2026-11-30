// Shown when sign-in is on and nobody is signed in.
export default function SignIn({ providers, failed }) {
  return (
    <main className="flex min-h-dvh items-center justify-center px-4">
      <div className="w-full max-w-sm space-y-6">
        <div className="space-y-2">
          <h1 className="text-2xl font-semibold tracking-tight">QueryMind</h1>
          <p className="text-muted">
            Ask questions about your data in plain English. QueryMind writes the SQL, checks it, and
            explains the answer.
          </p>
        </div>
        {failed && (
          <p role="alert" className="text-sm text-danger">
            Sign-in did not complete. Please try again.
          </p>
        )}
        <div className="space-y-2">
          {providers.map((provider) => (
            <a
              key={provider.id}
              href={provider.login_url}
              className="block rounded-lg border border-line px-4 py-2.5 text-center text-sm font-medium hover:border-faint"
            >
              Continue with {provider.label}
            </a>
          ))}
        </div>
        <p className="text-xs text-muted">
          After signing in you can try the demo database with a few free questions a day, or add your
          own API key in Settings to use it without limits.
        </p>
        <p className="text-xs text-muted">
          <a href="/privacy" className="underline hover:text-fg">
            Privacy
          </a>
        </p>
      </div>
    </main>
  )
}
