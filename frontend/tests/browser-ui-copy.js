async (page) => {
  const check = (ok, message) => { if (!ok) throw new Error(message) }
  await page.waitForFunction(() => document.title === '智能客户管理系统')

  const account = page.getByRole('combobox', { name: '账号', exact: true })
  await account.waitFor()
  await page.waitForFunction(() => document.querySelectorAll('.identity-picker option').length > 0)
  const optionText = await account.locator('option').allTextContents()
  const expected = ['总负责人 · 晟总', '总负责人 · 郭总', 'AI综合专家', 'AI专家 · 岑', 'AI专家 · 庞', 'AI专家 · 张', 'AI专家 · 马']
  check(optionText.join() === expected.join(), 'Account options follow role and name order')
  check(optionText.every(text => !/[（(]演示[）)]/.test(text)), 'Account options hide legacy suffixes')
  check(await page.locator('.identity-picker > span').count() === 0, 'Account picker has no helper label')
  check(await page.locator('.scope-pill, .workspace-footer, .kpi-caption, .footer-timezone, .timezone-note').count() === 0, 'Explanatory captions removed')

  await account.selectOption('sales_a')
  await page.getByRole('tab', { name: '客户列表', exact: true }).click()
  const ownerButton = page.getByRole('button', { name: '负责人', exact: true })
  await ownerButton.click()
  const ownerLabels = expected.filter(label => label !== 'AI综合专家')
  const owners = await page.getByRole('group', { name: '负责人选项' }).locator('label').allTextContents()
  check(owners.join() === ownerLabels.join(), 'Owner filters keep the shared order and owner permissions')
  await ownerButton.press('Escape')
  await page.locator('.customer-table tbody tr').first().waitFor()
  await page.locator('.customer-table tbody tr').first().click()
  const drawer = page.locator('.crm-drawer')
  await drawer.waitFor()
  check(!/[（(]演示[）)]/.test(await drawer.innerText()), 'Drawer account names are production formatted')
  await page.getByRole('button', { name: '关闭客户详情', exact: true }).click()

  await page.getByRole('tab', { name: '数据看板', exact: true }).click()
  const performance = page.locator('[data-testid="growth-trends"]')
  await performance.locator('canvas').waitFor()
  await page.waitForFunction(() => Number(document.querySelector('[data-testid="growth-trends"]')?.dataset.periods) > 0)
  check(await page.getByRole('heading', { name: '员工成长趋势' }).isVisible(), 'Dashboard growth chart rendered')

  await account.selectOption('ceo')
  await page.getByRole('tab', { name: '客户列表', exact: true }).click()
  await page.locator('.customer-table tbody tr').first().waitFor()
  await page.getByRole('button', { name: '新建客户', exact: true }).click()
  const form = page.getByRole('dialog', { name: '新建客户', exact: true })
  const ownerOptions = await form.locator('select[id$="-owner"] option').allTextContents()
  check(ownerOptions.join() === ownerLabels.join(), 'Creation owner options use the same labels')
  await form.locator('input[id$="-support"]').check()
  const supportOptions = await form.locator('select[id$="-assignee"] option').allTextContents()
  check(supportOptions.slice(1).join() === 'AI综合专家', 'Support options use the canonical title')
  await form.getByRole('button', { name: '关闭新建客户', exact: true }).click()

  await page.getByRole('tab', { name: '审计日志', exact: true }).click()
  await page.locator('.audit-table tbody tr').first().waitFor()
  const auditActors = await page.locator('.audit-table tbody tr td:nth-child(2)').allTextContents()
  check(auditActors.every(text => !/[（(]演示[）)]/.test(text)), 'Audit actor labels are production formatted')
  return { title: true, accountSwitching: true, captionsRemoved: true, namesFormatted: true, formOptions: true }
}
