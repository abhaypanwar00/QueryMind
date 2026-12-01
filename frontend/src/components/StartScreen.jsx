import Icon from './Icon.jsx'
import { databaseDetail } from './Sidebar.jsx'

const CARDS = 4

function Card({ icon, children, onClick }) {
  return (
    <button
      type="button"
      onClick={onClick}
      className="flex items-start gap-3 rounded-xl border border-line bg-surface px-4 py-3 text-left text-sm text-muted transition-colors hover:border-faint hover:bg-sunken hover:text-fg"
    >
      <Icon name={icon} className="mt-0.5 size-4 shrink-0 text-faint" />
      <span>{children}</span>
    </button>
  )
}

// A new chat: a greeting in the middle of the screen, the question box under it, and example
// questions to start from (or, for a database without examples, ways to get to know it).
export default function StartScreen({ database, demo, composer, notices, onAsk, onShowSchema, onShowNotes }) {
  const examples = database?.examples.slice(0, CARDS) ?? []
  return (
    <div className="mx-auto flex min-h-full w-full max-w-2xl flex-col justify-center px-4 py-10 md:px-0">
      <div className="mb-8 text-center">
        <span className="mx-auto mb-4 grid size-11 place-items-center rounded-2xl bg-accent/10 text-accent">
          <Icon name="sparkle" className="size-5" />
        </span>
        <h1 className="text-2xl font-semibold tracking-tight md:text-3xl">
          {database ? `What would you like to know about ${database.name}?` : 'What would you like to know?'}
        </h1>
        {database && (
          <p className="mx-auto mt-2 max-w-xl text-sm text-muted">
            {database.description ? `${database.description.trim().replace(/\.$/, '')} · ` : ''}
            {databaseDetail(database, demo)}
          </p>
        )}
      </div>

      <div className="space-y-2">
        {composer}
        {notices}
      </div>

      <div className="mt-8 grid gap-3 sm:grid-cols-2">
        {!database
          ? null
          : examples.length > 0
          ? examples.map((example) => (
              <Card key={example} icon="chat" onClick={() => onAsk(example)}>
                {example}
              </Card>
            ))
          : [
              <Card key="schema" icon="table" onClick={onShowSchema}>
                <span className="block font-medium text-fg">Look at the tables</span>
                See what this database holds and how its tables connect.
              </Card>,
              onShowNotes && (
                <Card key="notes" icon="edit" onClick={onShowNotes}>
                  <span className="block font-medium text-fg">Write notes</span>
                  Explain your columns and terms, so answers use your words.
                </Card>
              ),
            ]}
      </div>
    </div>
  )
}
