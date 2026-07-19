type CopyTextOptions = {
  clipboardWrite?: (value: string) => Promise<void>
  legacyCopy?: (value: string) => boolean
  timeoutMs?: number
}

export async function copyText(
  value: string,
  options: CopyTextOptions = {},
): Promise<void> {
  const clipboardWrite =
    options.clipboardWrite ?? navigator.clipboard?.writeText?.bind(navigator.clipboard)
  const legacyCopy = options.legacyCopy ?? copyWithSelection

  if (clipboardWrite) {
    let timeoutId: ReturnType<typeof setTimeout> | undefined
    try {
      await Promise.race([
        clipboardWrite(value),
        new Promise<never>((_, reject) => {
          timeoutId = setTimeout(
            () => reject(new Error('clipboard timeout')),
            options.timeoutMs ?? 1200,
          )
        }),
      ])
      return
    } catch {
      // Continue to the user-triggered, local selection fallback.
    } finally {
      if (timeoutId !== undefined) clearTimeout(timeoutId)
    }
  }

  if (!legacyCopy(value)) throw new Error('无法复制 Trace ID')
}

function copyWithSelection(value: string): boolean {
  const textarea = document.createElement('textarea')
  textarea.value = value
  textarea.setAttribute('readonly', '')
  textarea.style.position = 'fixed'
  textarea.style.opacity = '0'
  document.body.appendChild(textarea)
  textarea.select()
  try {
    return document.execCommand('copy')
  } finally {
    textarea.remove()
  }
}
