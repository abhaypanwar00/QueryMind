// A fake streamed response: the events are sent as server-sent-event text, split into `chunks`
// pieces at arbitrary points, the way a network delivers them.
export function sseResponse(events, chunks = 3) {
  const text = events.map(([event, data]) => `event: ${event}\ndata: ${JSON.stringify(data)}\n\n`).join('')
  const size = Math.ceil(text.length / chunks)
  const parts = Array.from({ length: chunks }, (_, i) => text.slice(i * size, (i + 1) * size))
  const encoder = new TextEncoder()
  return {
    ok: true,
    status: 200,
    body: {
      getReader() {
        let i = 0
        return {
          read: async () =>
            i < parts.length ? { value: encoder.encode(parts[i++]), done: false } : { value: undefined, done: true },
        }
      },
    },
  }
}

export const json = (body, status = 200) =>
  Promise.resolve({ ok: status < 400, status, json: () => Promise.resolve(body) })
