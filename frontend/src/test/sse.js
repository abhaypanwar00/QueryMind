// A fake streamed response: the events are sent as server-sent-event text, split into `chunks`
// pieces at arbitrary points, the way a network delivers them. A ['wait', promise] entry holds the
// stream there until the promise settles (to look at the page between two events).
export function sseResponse(events, chunks = 3) {
  const encoder = new TextEncoder()
  const parts = []
  let pending = []
  const flush = () => {
    const text = pending.map(([event, data]) => `event: ${event}\ndata: ${JSON.stringify(data)}\n\n`).join('')
    const size = Math.ceil(text.length / chunks)
    for (let i = 0; i < chunks && text; i++) parts.push(text.slice(i * size, (i + 1) * size))
    pending = []
  }
  for (const entry of events) {
    if (entry[0] === 'wait') {
      flush()
      parts.push(entry[1])
    } else pending.push(entry)
  }
  flush()
  return {
    ok: true,
    status: 200,
    body: {
      getReader() {
        let i = 0
        const read = async () => {
          if (i >= parts.length) return { value: undefined, done: true }
          const part = parts[i++]
          if (typeof part !== 'string') {
            await part
            return read()
          }
          return { value: encoder.encode(part), done: false }
        }
        return { read }
      },
    },
  }
}

export const json = (body, status = 200) =>
  Promise.resolve({ ok: status < 400, status, json: () => Promise.resolve(body) })
