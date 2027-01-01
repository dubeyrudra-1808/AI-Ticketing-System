import assert from 'node:assert/strict'
import { test } from 'node:test'
import { duration, withoutDraftNotes } from './format.js'

test('withoutDraftNotes removes what only the agent should see', () => {
  const draft = '[Draft: reuses the answer from ticket [#12]. Check that it fits before you send it.]\n\nHello, we saw this before [#12]:\n\nRestart it [#12][#9]. [Draft stays]'
  assert.equal(withoutDraftNotes(draft), 'Hello, we saw this before:\n\nRestart it. [Draft stays]')
  // The agent had already typed something when the draft arrived.
  assert.equal(withoutDraftNotes('Hi!\n\n[Draft: no similar ticket.]\n\nHello'), 'Hi!\n\nHello')
  assert.equal(withoutDraftNotes('See item [3] and #12.'), 'See item [3] and #12.')
})

test('duration shows the two largest units', () => {
  const minute = 60_000
  assert.equal(duration(9 * minute), '9m')
  assert.equal(duration(134 * minute), '2h 14m')
  assert.equal(duration(76 * 60 * minute), '3d 4h')
})
