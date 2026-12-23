async (page) => {
  const check = (value, message) => { if (!value) throw new Error(message) }
  await page.setViewportSize({ width: 1440, height: 1000 })
  const account = page.getByRole('combobox', { name: '账号', exact: true })
  const response = await page.request.get(new URL('/api/dashboard/summary', page.url()).href, { headers: { 'X-User-Id': 'sales_a' } })
  const expected = await response.json()
  const pattern = '**/api/dashboard/summary'
  let signalHeld, releaseHeld, signalFinished, held = false
  const started = new Promise(resolve => { signalHeld = resolve })
  const release = new Promise(resolve => { releaseHeld = resolve })
  const finished = new Promise(resolve => { signalFinished = resolve })
  const handler = async route => {
    if (held || route.request().headers()['x-user-id'] !== 'ceo') return route.continue()
    held = true
    try {
      const realResponse = await route.fetch()
      signalHeld()
      await release
      await route.fulfill({ response: realResponse })
    } catch { signalHeld() }
    finally { signalFinished() }
  }
  try {
    await account.selectOption('sales_a')
    await page.route(pattern, handler)
    await account.selectOption('ceo')
    await started
    await account.selectOption('sales_a')
    const immediate = await page.getByTestId('sidebar-count-total').textContent()
    check(immediate.trim() === '—' || immediate.trim() === String(expected.total_customers), 'Previous account count cleared immediately')
    await page.waitForFunction(data => ['total', 'overdue', 'support'].every((badge, index) => {
      const field = ['total_customers', 'overdue_count', 'need_support_count'][index]
      return document.querySelector(`[data-testid="sidebar-count-${badge}"]`)?.textContent.trim() === String(data[field])
    }), expected)
    releaseHeld()
    await finished
    await page.evaluate(() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve))))
    check((await page.getByTestId('sidebar-count-total').textContent()).trim() === String(expected.total_customers), 'Late response cannot replace current account count')
    return { delayedResponseIsolation: true, accountCounts: expected.total_customers }
  } finally {
    releaseHeld()
    await page.unroute(pattern, handler)
  }
}
