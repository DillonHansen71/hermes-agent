import { expect, test } from '@playwright/test'

import { composer, recordWebSockets, send, webappLaunchLink, withWebapp } from './harness'

test('renders the label of a sent PDF attachment', async ({}, testInfo) => {
  await withWebapp('sent-pdf-label', async (sandbox, provider, browser) => {
    const page = await browser.newPage({ viewport: { width: 1100, height: 800 } })
    const ws = recordWebSockets(page)
    const fileName = 'research-summary.pdf'
    provider.script('PDF-label', [{ text: ['The attachment arrived.'] }])

    await page.goto(webappLaunchLink(sandbox))
    const editor = composer(page)
    await expect(editor).toBeVisible()
    await editor.click()
    await page.evaluate(name => {
      const clipboardData = new DataTransfer()
      clipboardData.items.add(new File(['%PDF-1.4\n%%EOF\n'], name, { type: 'application/pdf' }))
      document.body.dispatchEvent(new ClipboardEvent('paste', { clipboardData, bubbles: true, cancelable: true }))
    }, fileName)

    const composerAttachments = page.locator('[data-slot="composer-attachments"]:visible')
    await expect(composerAttachments).toContainText(fileName)
    await send(page, 'PDF-label Please review this file.', 'Enter', ws)
    const thread = page.locator('[data-slot="aui_thread-viewport"]:visible')
    await expect(thread).toContainText('The attachment arrived.')

    const attachments = thread.locator('[data-slot="aui_user-message-attachments"]').last()
    const chip = attachments.locator('[data-slot="aui_directive-chip"]').first()
    await expect(chip).toContainText(fileName)
    await expect(chip).toHaveAttribute('title', new RegExp(`${fileName.replace('.', '\\.')}$`))
    await attachments.screenshot({ path: testInfo.outputPath('sent-file.png') })

    if (process.env.HERMES_ATTACHMENT_TEST_CODE === 'main') {
      await expect(chip).toContainText('/')
    } else {
      await expect(chip).not.toContainText('/')
    }
  })
})
