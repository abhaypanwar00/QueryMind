// Copy text to the clipboard. The Clipboard API only exists on secure pages (https or localhost),
// so fall back to the older copy command, which works on plain http too.
export async function copyText(text) {
  try {
    await navigator.clipboard.writeText(text)
    return
  } catch {
    // fall through to the fallback below
  }
  const box = Object.assign(document.createElement('textarea'), { value: text, readOnly: true })
  box.style.position = 'fixed'
  box.style.opacity = '0'
  document.body.append(box)
  box.select()
  const copied = document.execCommand?.('copy')
  box.remove()
  if (!copied) throw new Error('Copy failed')
}
