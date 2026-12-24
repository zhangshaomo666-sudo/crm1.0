async (page) => {
  const check = (ok, message) => { if (!ok) throw new Error(message) }
  const near = (value, expected) => Math.abs(value - expected) <= 1
  const menu = label => page.locator('.sidebar').getByRole('button', { name: label, exact: true })
  const api = async (path, user = 'ceo') => {
    const response = await page.request.get(new URL('/api/' + path, page.url()).href, { headers: { 'X-User-Id': user } })
    check(response.ok(), `API ${path}: ${response.status()}`)
    return response.json()
  }
  const waitSidebarWidth = width => page.waitForFunction(expected => Math.abs(document.querySelector('.sidebar').getBoundingClientRect().width - expected) <= 1, width)
  const waitCustomers = async expected => {
    await page.waitForFunction(total => !document.querySelector('.table-loading') && document.querySelector('.customer-table') && document.querySelector('.kpi-number')?.textContent.trim() === `${total}位`, expected)
  }
  const checkActive = async label => {
    check(await menu(label).getAttribute('aria-current') === 'page', `${label} is active`)
    check(await page.locator('.sidebar [aria-current="page"]').count() === 1, 'Exactly one navigation leaf is active')
  }
  const checkBadges = async expected => {
    const entries = [['total', 'total_customers'], ['overdue', 'overdue_count'], ['support', 'need_support_count']]
    for (const [badge, field] of entries) {
      await page.waitForFunction(({ badge, value }) => document.querySelector(`[data-testid="sidebar-count-${badge}"]`)?.textContent.trim() === String(value), { badge, value: expected[field] })
    }
  }
  const checkBreadcrumb = async (...labels) => {
    const text = await page.getByRole('navigation', { name: '面包屑', exact: true }).innerText()
    check(labels.every(label => text.includes(label)), `Breadcrumb includes ${labels.join(' / ')}`)
  }
  await page.setViewportSize({ width: 1440, height: 1000 })
  const account = page.getByRole('combobox', { name: '账号', exact: true })
  await page.waitForFunction(() => document.querySelectorAll('.identity-picker option').length >= 18)
  if (await menu('展开侧边栏').count()) await menu('展开侧边栏').click()
  await account.selectOption('ceo')
  if (await menu('客户目录').getAttribute('aria-expanded') === 'false') await menu('客户目录').click()
  await menu('全部客户').click()
  const scope = await api('dashboard/summary')
  await waitCustomers(scope.total_customers)
  await checkBadges(scope)
  await checkActive('全部客户')
  check(await page.locator('.sidebar').getByRole('heading', { name: '客户档案', exact: true }).count() === 1, 'Customer directory group uses the record label')
  check(await page.locator('.sidebar').getByText('客户管理', { exact: true }).count() === 1, 'Module name appears once in the sidebar')
  check((await page.locator('.sidebar').boundingBox()).width >= 228 && (await page.locator('.sidebar').boundingBox()).width <= 240, 'Expanded sidebar is 228–240px')
  await checkBreadcrumb('客户管理', '客户目录', '全部客户')

  const presets = [
    { label: '逾期未跟进', filters: { overdue: true }, breadcrumb: ['工作台', '逾期未跟进'] },
    { label: '技术支持协同', filters: { need_support: true }, breadcrumb: ['工作台', '技术支持协同'] },
    { label: '代理客户', filters: { customer_type: '代理' }, breadcrumb: ['客户管理', '客户目录', '代理客户'] },
    { label: '项目客户', filters: { customer_type: '项目' }, breadcrumb: ['客户管理', '客户目录', '项目客户'] },
    { label: 'C端客户', filters: { customer_type: 'C端' }, breadcrumb: ['客户管理', '客户目录', 'C端客户'] },
  ]
  for (const preset of presets) {
    const query = new URLSearchParams(preset.filters).toString()
    const expected = await api('customers?' + query + '&limit=20')
    await menu(preset.label).click()
    await waitCustomers(expected.total)
    await checkActive(preset.label)
    await checkBreadcrumb(...preset.breadcrumb)
    await checkBadges(scope)
    check(await page.getByRole('combobox', { name: '筛选阶段', exact: true }).inputValue() === '', `${preset.label} starts without a stage condition`)
    check(await page.getByRole('combobox', { name: '筛选优先级', exact: true }).inputValue() === '', `${preset.label} starts without a priority condition`)
    const stageAndPriority = { ...preset.filters, stage: '方案报价', priority: '高' }
    const candidates = await api('customers?' + new URLSearchParams({ ...stageAndPriority, limit: 1 }))
    check(candidates.items.length === 1, `${preset.label} has a matching proposal fixture`)
    const keyword = candidates.items[0].customer_name
    const secondary = { ...stageAndPriority, keyword }
    const narrowed = await api('customers?' + new URLSearchParams(secondary) + '&limit=20')
    await page.getByRole('combobox', { name: '筛选阶段', exact: true }).selectOption('方案报价')
    await page.getByRole('combobox', { name: '筛选优先级', exact: true }).selectOption('高')
    const searchResponse = page.waitForResponse(response => {
      const { pathname, searchParams } = new URL(response.url())
      return pathname === '/api/customers' && response.ok()
        && Object.entries(secondary).every(([key, value]) => searchParams.get(key) === String(value))
    })
    await page.getByRole('textbox', { name: '搜索客户', exact: true }).fill(keyword)
    check((await (await searchResponse).json()).total === narrowed.total, 'Combined keyword and scope reach the customer API')
    await waitCustomers(narrowed.total)
    await checkActive(preset.label)
    await checkBreadcrumb(...preset.breadcrumb)
    await checkBadges(scope)
    await page.getByRole('button', { name: '重置', exact: true }).click()
    await waitCustomers(expected.total)
    await checkActive(preset.label)
    await checkBreadcrumb(...preset.breadcrumb)
    check(await page.getByRole('textbox', { name: '搜索客户', exact: true }).inputValue() === '', 'Reset clears only the secondary keyword')
    check(await page.getByRole('combobox', { name: '筛选阶段', exact: true }).inputValue() === '', 'Reset clears only the secondary stage')
    check(await page.getByRole('combobox', { name: '筛选优先级', exact: true }).inputValue() === '', 'Reset clears only the secondary priority')
  }
  check(await page.getByRole('tablist').count() === 0, 'Customer type has a single navigation control')
  check(await page.getByRole('button', { name: '仅看逾期', exact: true }).count() === 0 && await page.getByRole('button', { name: '仅看需支持', exact: true }).count() === 0, 'Work scopes have no duplicated toolbar controls')
  check(await menu('商机推进').count() === 0 && await menu('高优先级客户').count() === 0, 'Stage and priority have no duplicated sidebar controls')
  check(await page.locator('.sidebar .nav-group').count() === 3, 'Exactly three navigation groups')
  await menu('C端客户').click()
  await page.getByRole('combobox', { name: '筛选阶段', exact: true }).selectOption('成交')
  await checkActive('C端客户')
  await page.getByRole('button', { name: '重置', exact: true }).click()
  await checkActive('C端客户')
  await menu('全部客户').click()
  await waitCustomers(scope.total_customers)
  await checkActive('全部客户')

  await menu('客户目录').click()
  check(await menu('客户目录').getAttribute('aria-expanded') === 'false', 'Customer directory closes')
  check(!await menu('C端客户').isVisible(), 'Directory children hide with their tree')
  await menu('客户目录').click()
  check(await menu('客户目录').getAttribute('aria-expanded') === 'true' && await menu('C端客户').isVisible(), 'Customer directory reopens')
  await menu('收起侧边栏').click()
  await waitSidebarWidth(60)
  check(near((await page.locator('.sidebar').boundingBox()).width, 60), 'Collapsed sidebar is 60px')
  for (const label of ['数据看板', ...presets.map(item => item.label), '全部客户', '审计日志']) {
    check(await menu(label).isVisible(), `${label} remains accessible in icon mode`)
    check(Boolean(await menu(label).getAttribute('title')), `${label} has a tooltip`)
  }
  await menu('C端客户').click()
  await checkActive('C端客户')
  await menu('逾期未跟进').click()
  await checkActive('逾期未跟进')
  await menu('展开侧边栏').click()
  await waitSidebarWidth(234)
  check(near((await page.locator('.sidebar').boundingBox()).width, 234), 'Expanded sidebar restores its width')
  await menu('数据看板').click()
  await page.locator('[data-testid="owner-performance"] canvas').waitFor()
  await checkActive('数据看板')
  await checkBreadcrumb('工作台', '数据看板')
  await menu('审计日志').click()
  await page.locator('.audit-table tbody tr').first().waitFor()
  await checkActive('审计日志')
  await checkBreadcrumb('系统与合规', '审计日志')

  await account.selectOption('presales')
  const presales = await api('dashboard/summary', 'presales')
  await checkBadges(presales)
  check(await menu('审计日志').count() === 0, 'Audit entry hidden for presales')
  check(await page.locator('.sidebar').getByText('系统与合规', { exact: true }).count() === 0, 'Audit group hidden for presales')
  await account.selectOption('sysadmin')
  await page.locator('.audit-table tbody tr').first().waitFor()
  check(await page.locator('.kpi-grid').count() === 0, 'System administrator has no business data view')
  const adminCounts = await page.locator('[data-testid^="sidebar-count-"]').allTextContents()
  check(adminCounts.every(value => value.trim() === '—' || value.trim() === '--' || value.trim() === ''), 'System administrator does not retain another identity business counts')
  await account.selectOption('sales_a')
  const sales = await api('dashboard/summary', 'sales_a')
  await checkBadges(sales)
  check(await menu('审计日志').count() === 0, 'Restricted account has no stale audit entry')

  await page.setViewportSize({ width: 390, height: 844 })
  await page.getByRole('button', { name: '打开导航', exact: true }).click()
  await waitSidebarWidth(234)
  check(near((await page.locator('.sidebar').boundingBox()).width, 234), 'Mobile navigation opens at full width')
  await menu('项目客户').click()
  const mobileProjects = await api('customers?customer_type=' + encodeURIComponent('项目') + '&limit=20', 'sales_a')
  await waitCustomers(mobileProjects.total)
  await checkActive('项目客户')
  const mobile = await page.evaluate(() => ({ viewport: document.documentElement.clientWidth, content: document.documentElement.scrollWidth, open: document.querySelector('.sidebar')?.classList.contains('mobile-open') }))
  check(!mobile.open && mobile.content <= mobile.viewport, 'Mobile navigation closes after selection without overflow')
  await page.setViewportSize({ width: 1440, height: 1000 })
  await menu('全部客户').click()
  await waitCustomers(sales.total_customers)
  return { leaves: 8, liveCounts: true, filtersAndBreadcrumbs: true, secondaryResetPreservesScope: true, trees: true, collapsedWidth: 60, restoredWidth: 234, roleIsolation: true, mobile }
}
