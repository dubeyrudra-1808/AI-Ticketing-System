import { expect, test } from '@playwright/test'

// Needs a running app in demo mode: docker compose up --build
async function enterAs(page, name) {
  await page.goto('/login')
  await page.getByRole('button', { name: `Enter as ${name}` }).click()
}

const logOut = (page) => page.getByRole('button', { name: 'Log out' }).click()

test('a ticket goes from customer to agent and back', async ({ page }) => {
  // Words the local model never saw keep its confidence low, so the ticket waits for a review.
  const title = `Zorbix lantern flumes ${Date.now()}`
  const reply = 'Please turn the lantern off and on again.'
  const note = 'Third lantern this week, tell the hardware team.'

  await enterAs(page, 'customer')
  await page.getByRole('link', { name: 'New ticket' }).click()
  await page.getByLabel('Title').fill(title)
  await page.getByLabel('Description').fill('Quuxy flumes glimmer wobbly after zorbixing.')
  await page.getByRole('button', { name: 'File ticket' }).click()
  await expect(page.getByRole('heading', { name: title })).toBeVisible()
  const ticketUrl = new URL(page.url()).pathname
  await logOut(page)

  await enterAs(page, 'agent')
  await page.getByRole('link', { name: 'Tickets', exact: true }).click()
  await page.getByRole('link', { name: 'Unassigned' }).click()
  await page.getByRole('searchbox', { name: 'Search title, text or number' }).fill(title)
  await page.getByRole('button', { name: 'Search' }).click()
  await page.getByRole('link', { name: title }).click()

  // The review form appears by itself when the background triage is done.
  const confirm = page.getByRole('button', { name: 'Confirm the AI' })
  await expect(confirm).toBeVisible()
  await page.getByRole('button', { name: 'Assign to me' }).click()
  await expect(page.getByRole('button', { name: 'Assign to me' })).toBeHidden()
  await confirm.click()
  await expect(page.getByText('a person agreed with the AI')).toBeVisible()

  await page.getByRole('radio', { name: 'Internal note' }).check()
  await page.getByRole('textbox', { name: 'Internal note' }).fill(note)
  await page.getByRole('button', { name: 'Save internal note' }).click()
  const conversation = page.getByRole('region', { name: 'Conversation' })
  await expect(conversation.getByText(note)).toBeVisible()

  await page.getByRole('radio', { name: 'Reply to customer' }).check()
  await page.getByRole('textbox', { name: 'Reply to customer' }).fill(reply)
  await page.getByRole('button', { name: 'Send reply' }).click()
  await expect(conversation.getByText(reply)).toBeVisible()

  await page.getByRole('button', { name: 'Resolve ticket' }).click()
  await expect(page.getByRole('button', { name: 'Reopen ticket' })).toBeVisible()
  await logOut(page)

  await enterAs(page, 'customer')
  await expect(page.getByRole('heading', { name: 'My tickets' })).toBeVisible()
  await page.goto(ticketUrl)
  await expect(page.getByText('This ticket is resolved.')).toBeVisible()
  await expect(conversation.getByText(reply)).toBeVisible()
  await expect(page.getByText(note)).toHaveCount(0)
  await expect(page.getByText('Internal note')).toHaveCount(0)
})
