async (page) => {
  const check = (value, message) => { if (!value) throw new Error(message) }
  await page.setViewportSize({ width: 1440, height: 1000 })
  const account = page.getByRole('combobox', { name: '账号', exact: true })
  const response = await page.request.get(new URL('/api/dashboard/summary?board=opportunity', page.url()).href, { headers: { 'X-User-Id': 'sales_a' } })
  const expected = await response.json()
  const pattern = '**/api/dashboard/summary*'
  await page.reload()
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
    await Promise.race([started, new Promise((_, reject) => setTimeout(() => reject(Error('CEO request did not start')), 10000))])
    await account.selectOption('sales_a')
    const immediate = await page.locator('.kpi-number').first().textContent()
    check(immediate.trim() === '—位' || immediate.trim() === `${expected.total_customers}位`, 'Previous account count cleared immediately')
    await page.waitForFunction(data => ['total_customers', 'overdue_count', 'need_support_count'].every((field, index) =>
      document.querySelectorAll('.kpi-number')[index]?.textContent.trim() === `${data[field]}位`), expected)
    releaseHeld()
    await finished
    await page.evaluate(() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve))))
    check((await page.locator('.kpi-number').first().textContent()).trim() === `${expected.total_customers}位`, 'Late response cannot replace current account count')
    return { delayedResponseIsolation: true, accountCounts: expected.total_customers }
  } finally {
    releaseHeld()
    await page.unroute(pattern, handler)
  }
}
