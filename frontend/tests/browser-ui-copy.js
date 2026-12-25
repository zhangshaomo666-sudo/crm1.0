async (page) => {
  const check = (ok, message) => { if (!ok) throw new Error(message) }
  check(await page.title() === '客户管理系统', 'Production page title')

  const account = page.getByRole('combobox', { name: '账号', exact: true })
  await account.waitFor()
  await page.waitForFunction(() => document.querySelectorAll('.identity-picker option').length > 0)
  const accountIds = await account.locator('option').evaluateAll(options => options.map(option => option.value).sort())
  check(accountIds.join() === 'ceo,marketing,presales,sales_a,sales_b,sales_director,sysadmin', 'Exactly seven active accounts')
  const optionText = await account.locator('option').allTextContents()
  check(optionText.every(text => !/[（(]演示[）)]/.test(text)), 'Account options hide legacy suffixes')
  check(await page.locator('.identity-picker > span').count() === 0, 'Account picker has no helper label')
  check(await page.locator('.scope-pill, .workspace-footer, .kpi-caption, .footer-timezone, .timezone-note').count() === 0, 'Explanatory captions removed')

  await account.selectOption('sales_a')
  await page.getByRole('tab', { name: '客户列表', exact: true }).click()
  const owners = await page.getByRole('combobox', { name: '筛选负责人' }).locator('option').evaluateAll(options =>
    options.map(option => option.value).filter(Boolean).sort())
  check(owners.join() === 'ceo,marketing,sales_a,sales_b,sales_director', 'Owner filters show business owners only')
  await page.locator('.customer-table tbody tr').first().waitFor()
  await page.locator('.customer-table tbody tr').first().click()
  const drawer = page.locator('.crm-drawer')
  await drawer.waitFor()
  check(!/[（(]演示[）)]/.test(await drawer.innerText()), 'Drawer account names are production formatted')
  await page.getByRole('button', { name: '关闭客户详情', exact: true }).click()

  await page.getByRole('tab', { name: '数据看板', exact: true }).click()
  const performance = page.locator('[data-testid="owner-performance"]')
  await performance.locator('canvas').waitFor()
  check((await performance.getAttribute('aria-label'))?.includes('负责人'), 'Dashboard performance chart rendered')

  await account.selectOption('ceo')
  await page.getByRole('tab', { name: '客户列表', exact: true }).click()
  await page.locator('.customer-table tbody tr').first().waitFor()
  await page.getByRole('button', { name: '新建客户', exact: true }).click()
  const form = page.getByRole('dialog', { name: '新建客户', exact: true })
  const ownerOptions = await form.locator('select[id$="-owner"] option').allTextContents()
  check(ownerOptions.length > 0 && ownerOptions.every(text => !/[（(]演示[）)]/.test(text)), 'Owner options are production formatted')
  await form.locator('input[id$="-support"]').check()
  const supportOptions = await form.locator('select[id$="-assignee"] option').allTextContents()
  check(supportOptions.length > 0 && supportOptions.every(text => !/[（(]演示[）)]/.test(text)), 'Support options are production formatted')
  await form.getByRole('button', { name: '关闭新建客户', exact: true }).click()

  await page.getByRole('tab', { name: '审计日志', exact: true }).click()
  await page.locator('.audit-table tbody tr').first().waitFor()
  const auditActors = await page.locator('.audit-table tbody tr td:nth-child(2)').allTextContents()
  check(auditActors.every(text => !/[（(]演示[）)]/.test(text)), 'Audit actor labels are production formatted')
  return { title: true, accountSwitching: true, captionsRemoved: true, namesFormatted: true, formOptions: true }
}
