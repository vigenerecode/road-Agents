import { afterEach, describe, expect, it } from 'vitest'

import { cn } from './utils'

describe('cn', () => {
  it('merges conflicting Tailwind classes', () => {
    expect(cn('px-2', 'px-4', false)).toBe('px-4')
  })

})

describe('test setup', () => {
  afterEach(() => {
    document.body.replaceChildren()
  })

  it('loads the shared DOM matcher', () => {
    const element = document.createElement('div')
    document.body.append(element)

    expect(element).toBeInTheDocument()
  })
})
