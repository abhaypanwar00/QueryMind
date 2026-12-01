// What went wrong, in plain words: a short title and what to do next, from an error's message.
export function describeError(message = '') {
  if (/quota|rate limit|resource_exhausted/i.test(message)) {
    return {
      kind: 'busy',
      title: 'The model is busy',
      detail: 'It has used up its requests for the moment. Try again in a minute.',
    }
  }
  if (/too many/i.test(message)) return { kind: 'limit', title: 'A short pause', detail: message }
  if (/cannot reach|failed to fetch|network ?error|load failed/i.test(message)) {
    return {
      kind: 'offline',
      title: 'Lost connection',
      detail: "QueryMind couldn't reach the server. Check your connection, then try again.",
    }
  }
  return { kind: 'other', title: 'Something went wrong', detail: message }
}
