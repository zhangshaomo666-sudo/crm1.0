async (page) => {
  const check = (ok, message) => { if (!ok) throw new Error(message) }
  const near = (value, expected) => Math.abs(value - expected) <= 1
  await page.setViewportSize({ width: 1440, height: 1000 })
  const account = page.getByRole('combobox', { name: '账号', exact: true })
  await page.waitForFunction(() => document.querySelectorAll('.identity-picker option').length >= 18)
  await account.selectOption('ceo')
  await page.getByRole('button', { name: '全部客户', exact: true }).click()
  const reset = page.getByRole('button', { name: '重置', exact: true })
  if (await reset.isEnabled()) await reset.click()
  await page.locator('.customer-table tbody tr').first().waitFor()
  await page.waitForFunction(() => !document.querySelector('.table-loading') && !document.querySelector('[aria-label="客户概览"][aria-busy="true"]'))

  const desktop = await page.evaluate(() => {
    const size = selector => document.querySelector(selector).getBoundingClientRect()
    const visible = element => element.getBoundingClientRect().width > 0 && element.getBoundingClientRect().height > 0
    const style = selector => getComputedStyle(document.querySelector(selector))
    const cards = [...document.querySelectorAll('.kpi-card')].map(element => {
      const rectangle = element.getBoundingClientRect()
      return { width: rectangle.width, height: rectangle.height, top: rectangle.top }
    })
    const surfaces = [...document.querySelectorAll('.filter-panel, .kpi-grid, .kpi-card, .data-panel')]
    return {
      sidebar: size('.sidebar').width,
      topbar: size('.topbar').height,
      canvas: getComputedStyle(document.body).backgroundColor,
      brand: getComputedStyle(document.documentElement).getPropertyValue('--brand').trim().toLowerCase(),
      cards,
      metricIcons: document.querySelectorAll('.kpi-card .kpi-icon').length,
      rows: [...document.querySelectorAll('.customer-table tbody tr')].map(element => element.getBoundingClientRect().height),
      controls: [...document.querySelectorAll('.filter-row .search-field, .filter-row select, .filter-row button')].filter(visible).map(element => ({ label: element.getAttribute('aria-label') || element.textContent.trim(), height: element.getBoundingClientRect().height })).filter(entry => entry.label !== '清空搜索'),
      headerSize: style('.customer-table th').fontSize,
      bodySize: style('.customer-table td').fontSize,
      numeric: [...document.querySelectorAll('.customer-table .amount-cell, .customer-table .date-cell, .customer-table .next-date')].every(element => getComputedStyle(element).fontVariantNumeric.includes('tabular-nums')),
      amountsRight: style('.customer-table .amount-cell').textAlign === 'right',
      datesRight: style('.customer-table .date-cell').textAlign === 'right',
      primary: [...document.querySelectorAll('main .btn-primary')].filter(visible).map(element => element.textContent.trim()),
      surfaces: surfaces.map(element => ({ radius: parseFloat(getComputedStyle(element).borderTopLeftRadius), shadow: getComputedStyle(element).boxShadow })),
      gradients: [...document.querySelectorAll('body *')].filter(visible).filter(element => getComputedStyle(element).backgroundImage.includes('gradient(')).length,
      backdrop: [...document.querySelectorAll('body *')].filter(visible).filter(element => !['none', ''].includes(getComputedStyle(element).backdropFilter)).length,
      viewport: document.documentElement.clientWidth,
      content: document.documentElement.scrollWidth,
    }
  })
  check(desktop.sidebar >= 228 && desktop.sidebar <= 240, 'Sidebar width is 228–240px')
  check(near(desktop.topbar, 52), 'Topbar height is 52px')
  check(desktop.brand === '#1d4ed8', 'Business blue token is defined')
  check(desktop.cards.length === 4 && desktop.cards.every(card => near(card.top, desktop.cards[0].top) && near(card.width, desktop.cards[0].width) && card.height <= 90), 'KPI is a compact equal-width metric strip')
  check(desktop.metricIcons === 0, 'KPI has no decorative icon blocks')
  check(desktop.rows.length > 0 && desktop.rows.every(height => height >= 42 && height <= 45), 'Customer rows are 42–44px')
  check(desktop.controls.length >= 6 && desktop.controls.every(control => control.height >= 32 && control.height <= 34), `Filter controls are 32–34px: ${JSON.stringify(desktop.controls)}`)
  check(desktop.headerSize === '12px' && desktop.bodySize === '14px', 'Table has 12px headers and 14px body text')
  check(desktop.numeric && desktop.amountsRight && desktop.datesRight, 'Numeric columns use tabular figures and right alignment')
  check(desktop.primary.length === 1 && desktop.primary[0] === '新建客户', 'Only the create action is a solid primary button')
  check(desktop.surfaces.every(surface => surface.radius <= 8 && surface.shadow === 'none'), 'Surfaces use restrained radii and borders')
  check(desktop.gradients === 0 && desktop.backdrop === 0, 'No gradient or glass decoration')
  check(desktop.content <= desktop.viewport, 'Desktop document does not overflow horizontally')
  check(await page.getByRole('tablist').count() === 0, 'Customer types appear only in the sidebar')
  check(await page.getByRole('button', { name: '仅看逾期', exact: true }).count() === 0 && await page.getByRole('button', { name: '仅看需支持', exact: true }).count() === 0, 'Scope buttons are not repeated in the toolbar')
  check(await page.locator('.sidebar').getByText('快捷视图', { exact: true }).count() === 0 && await page.getByRole('button', { name: '商机推进', exact: true }).count() === 0, 'Stage and priority are not repeated in the sidebar')
  const desktopWidths = []
  for (const width of [1280, 1440]) {
    await page.setViewportSize({ width, height: 1000 })
    const layout = await page.evaluate(() => {
      const toolbar = document.querySelector('.filter-row')
      const tableScroll = document.querySelector('.customer-workspace .table-scroll')
      const controls = [...toolbar.querySelectorAll('.search-field, .select-wrap select, .reset-button, .toolbar-actions .btn')].map(element => {
        const box = element.getBoundingClientRect()
        return { label: element.getAttribute('aria-label') || element.textContent.trim(), left: box.left, right: box.right, top: box.top, bottom: box.bottom, height: box.height }
      })
      return {
        viewport: document.documentElement.clientWidth, content: document.documentElement.scrollWidth,
        toolbarWidth: toolbar.clientWidth, toolbarScroll: toolbar.scrollWidth,
        tableWidth: tableScroll.clientWidth, tableScroll: tableScroll.scrollWidth,
        columnCount: document.querySelectorAll('.customer-table th').length,
        controls,
      }
    })
    check(layout.content <= layout.viewport, `${width}px document fits viewport`)
    check(layout.toolbarScroll <= layout.toolbarWidth + 1, `${width}px toolbar has no horizontal overflow`)
    check(layout.tableScroll <= layout.tableWidth + 1, `${width}px table has no horizontal overflow`)
    check(layout.columnCount === 10, `${width}px retains every customer table column`)
    check(layout.controls.length === 6 && layout.controls.every(control => Math.abs(control.top - layout.controls[0].top) <= 1 && control.left >= 0 && control.right <= width && control.height >= 32 && control.height <= 34), `${width}px has six aligned visible toolbar controls: ${JSON.stringify(layout.controls)}`)
    check(layout.controls.some(control => control.label.includes('导出 CSV')) && layout.controls.some(control => control.label.includes('新建客户')), `${width}px exposes both export and create actions`)
    desktopWidths.push({ width, tableWidth: layout.tableWidth, toolbarWidth: layout.toolbarWidth, singleRow: true, noOverflow: true })
  }

  await page.locator('.customer-table tbody tr').first().click()
  await page.locator('.crm-drawer .profile-grid').waitFor()
  const drawer = await page.evaluate(() => {
    const profile = getComputedStyle(document.querySelector('.profile-grid'))
    const mask = getComputedStyle(document.querySelector('.crm-drawer-mask'))
    const surfaces = [...document.querySelectorAll('.crm-drawer .quick-followup, .crm-drawer .remark-block, .crm-drawer .support-callout, .crm-drawer .assignment-section')]
    return {
      columns: profile.gridTemplateColumns.split(/\s+/).length,
      backdrop: mask.backdropFilter,
      radii: surfaces.map(element => parseFloat(getComputedStyle(element).borderTopLeftRadius)),
    }
  })
  check(drawer.columns === 2, 'Customer profile uses two columns')
  check(drawer.backdrop === 'none' && drawer.radii.every(radius => radius <= 8), 'Drawer has no glass backdrop or oversized containers')
  await page.getByRole('button', { name: '关闭客户详情', exact: true }).click()

  await page.getByRole('button', { name: '数据看板', exact: true }).click()
  await page.locator('[data-testid="stage-funnel"] canvas').waitFor()
  await page.locator('[data-testid="owner-performance"] canvas').waitFor()
  await page.getByRole('button', { name: '审计日志', exact: true }).click()
  await page.locator('.audit-table tbody tr').first().waitFor()
  const audit = await page.locator('.audit-table').evaluate(element => ({ header: getComputedStyle(element.querySelector('th')).fontSize, body: getComputedStyle(element.querySelector('td')).fontSize }))
  check(audit.header === '12px' && audit.body === '14px', 'Audit table uses the same text hierarchy')

  await page.setViewportSize({ width: 390, height: 844 })
  await page.getByRole('button', { name: '打开导航', exact: true }).click()
  await page.getByRole('button', { name: '数据看板', exact: true }).click()
  await page.locator('[data-testid="owner-performance"] canvas').waitFor()
  const mobile = await page.evaluate(() => ({ viewport: document.documentElement.clientWidth, content: document.documentElement.scrollWidth, topbar: document.querySelector('.topbar').getBoundingClientRect().height }))
  check(mobile.content <= mobile.viewport && near(mobile.topbar, 52), 'Mobile charts and topbar fit the viewport')
  await page.getByRole('button', { name: '打开导航', exact: true }).click()
  await page.getByRole('button', { name: '全部客户', exact: true }).click()
  await page.locator('.customer-table tbody tr').first().waitFor()
  check(await page.evaluate(() => document.documentElement.scrollWidth <= document.documentElement.clientWidth), 'Mobile customer list scrolls inside its table container')
  await page.setViewportSize({ width: 1440, height: 1000 })
  return { desktop: { sidebar: desktop.sidebar, topbar: desktop.topbar, rowHeight: desktop.rows[0], kpiHeight: desktop.cards[0].height }, desktopWidths, tokens: true, compactToolbar: true, noDecorativeEffects: true, numericAlignment: true, drawer: true, charts: true, audit: true, mobile }
}
