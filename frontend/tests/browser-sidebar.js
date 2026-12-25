async (page) => {
  const check = (ok, message) => { if (!ok) throw new Error(message) }
  const sidebar = page.getByRole('navigation', { name: '主导航', exact: true })
  const tabs = page.getByRole('tablist', { name: '客户管理视图' })
  const tab = name => tabs.getByRole('tab', { name, exact: true })
  const account = page.getByRole('combobox', { name: '账号', exact: true })
  const api = async (filters, user = 'ceo') => {
    const response = await page.request.get(new URL('/api/customers?' + new URLSearchParams(filters), page.url()).href, { headers: { 'X-User-Id': user } })
    check(response.ok(), `Customer API returned ${response.status()}`)
    return response.json()
  }
  const waitCustomers = total => page.waitForFunction(expected => document.querySelector('.kpi-number')?.textContent.trim() === `${expected}位`
    && !document.querySelector('.table-loading'), total)
  await page.setViewportSize({ width: 1440, height: 900 })
  await account.selectOption('ceo')
  await tab('客户列表').click()
  const all = await api({ limit: 1 })
  await waitCustomers(all.total)
  check((await sidebar.getByRole('button').allTextContents()).map(text => text.trim()).join() === '客户管理', 'Sidebar contains one module entry')
  check(await tab('客户列表').getAttribute('aria-selected') === 'true', 'Customer list is selected')
  const options = [
    ['客户类型', 'customer_type', '项目'], ['筛选阶段', 'stage', '方案报价'],
    ['筛选优先级', 'priority', '高'], ['筛选负责人', 'owner_id', 'sales_a'], ['筛选部门', 'department_id', 'sales'],
  ]
  const toggles = [['逾期未跟进', 'overdue'], ['需技术支持', 'need_support']]
  for (const [name, field, value] of options) {
    await page.getByRole('combobox', { name, exact: true }).selectOption(value)
    await waitCustomers((await api({ [field]: value })).total)
    await page.getByRole('button', { name: '重置', exact: true }).click()
    await waitCustomers(all.total)
  }
  for (const [name, field] of toggles) {
    await page.getByRole('checkbox', { name, exact: true }).check()
    await waitCustomers((await api({ [field]: true })).total)
    await page.getByRole('button', { name: '重置', exact: true }).click()
    await waitCustomers(all.total)
  }
  await page.getByRole('combobox', { name: '客户类型', exact: true }).selectOption('项目')
  await page.getByRole('combobox', { name: '筛选阶段', exact: true }).selectOption('方案报价')
  await page.getByRole('checkbox', { name: '需技术支持', exact: true }).check()
  await waitCustomers((await api({ customer_type: '项目', stage: '方案报价', need_support: true })).total)
  await page.getByRole('button', { name: '重置', exact: true }).click()
  await waitCustomers(all.total)
  await tab('客户列表').press('ArrowRight')
  await page.locator('[data-testid="owner-performance"] canvas').waitFor()
  check(await tab('数据看板').getAttribute('aria-selected') === 'true', 'Keyboard navigation opens the dashboard')
  await tab('审计日志').click()
  await page.locator('.audit-table tbody tr').first().waitFor()
  await account.selectOption('sysadmin')
  await page.locator('.audit-table tbody tr').first().waitFor()
  check(await tabs.getByRole('tab').count() === 1 && await tab('审计日志').getAttribute('aria-selected') === 'true', 'System administrators only see audit')
  check(await page.locator('.kpi-grid').count() === 0, 'System administrators see no customer totals')
  await account.selectOption('sales_a')
  const sales = await api({ limit: 1 }, 'sales_a')
  await waitCustomers(sales.total)
  check(await tab('审计日志').count() === 0, 'Audit tab is hidden for sales')
  await page.setViewportSize({ width: 390, height: 844 })
  await page.getByRole('button', { name: '打开导航', exact: true }).click()
  await sidebar.getByRole('button', { name: '客户管理', exact: true }).click()
  check(await sidebar.isHidden(), 'Mobile sidebar closes after navigation')
  check(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), 'Mobile layout stays within viewport')
  await page.setViewportSize({ width: 1440, height: 900 })
  return { singleModule: true, scopes: true, reset: true, tabs: true, identityIsolation: true, mobile: true }
}
