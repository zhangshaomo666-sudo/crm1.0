async (page) => {
  const check = (ok, message) => { if (!ok) throw new Error(message) }
  const near = (value, expected) => Math.abs(value - expected) <= 1
  await page.setViewportSize({ width: 1440, height: 1000 })
  const account = page.getByRole('combobox', { name: '账号', exact: true })
  await page.waitForFunction(() => document.querySelectorAll('.identity-picker option').length === 7)
  await account.selectOption('ceo')
  await page.getByRole('tab', { name: '客户列表', exact: true }).click()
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
    const surfaces = [...document.querySelectorAll('.kpi-grid, .customer-workspace')]
    return {
      sidebar: size('.sidebar').width,
      topbar: size('.topbar').height,
      canvas: getComputedStyle(document.body).backgroundColor,
      sidebarSurface: style('.sidebar').backgroundColor,
      topbarSurface: style('.topbar').backgroundColor,
      headingSurface: style('.customer-table th').backgroundColor,
      panelBorder: style('.customer-workspace').borderTopColor,
      accountBorder: style('.topbar-actions').borderTopColor,
      accountRadius: parseFloat(style('.topbar-actions').borderTopLeftRadius),
      primaryBackground: style('.toolbar-actions .btn-primary').backgroundColor,
      moduleButton: { background: style('.sidebar-module').backgroundColor, color: style('.sidebar-module').color },
      logo: (() => { const image = document.querySelector('.sidebar-brand img'); return { loaded: image.complete && image.naturalWidth > 0, displayRatio: image.width / image.height, nativeRatio: image.naturalWidth / image.naturalHeight, source: image.currentSrc } })(),
      brand: getComputedStyle(document.documentElement).getPropertyValue('--brand').trim().toLowerCase(),
      cards,
      metricIcons: document.querySelectorAll('.kpi-card .kpi-icon').length,
      rows: [...document.querySelectorAll('.customer-table tbody tr')].map(element => element.getBoundingClientRect().height),
      controls: [...document.querySelectorAll('.toolbar-filters .search-field, .toolbar-filters select, .toolbar-filters button, .toolbar-actions button')].filter(visible).map(element => ({ label: element.getAttribute('aria-label') || element.textContent.trim(), height: element.getBoundingClientRect().height })).filter(entry => entry.label !== '清空搜索'),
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
  check(desktop.brand === '#6a1b9a' && desktop.primaryBackground === 'rgb(106, 27, 154)', 'Primary action uses TsingWin purple')
  check(desktop.canvas === 'rgb(246, 244, 250)' && desktop.headingSurface === 'rgb(250, 248, 252)', 'Canvas and table heading use the TsingWin surface colors')
  check(desktop.sidebarSurface === 'rgb(255, 255, 255)' && desktop.topbarSurface === 'rgb(255, 255, 255)', 'Sidebar and top bar use white surfaces')
  check(desktop.panelBorder === 'rgb(234, 230, 242)' && desktop.accountBorder === 'rgb(226, 220, 235)' && desktop.accountRadius > 16, 'Panels and account capsule use the TsingWin borders')
  check(desktop.moduleButton.background === 'rgb(106, 27, 154)' && desktop.moduleButton.color === 'rgb(255, 255, 255)', 'Single module uses the solid purple selected state')
  check(desktop.logo.loaded && desktop.logo.source.includes('tsingwin-logo') && Math.abs(desktop.logo.displayRatio - desktop.logo.nativeRatio) < 0.15, 'Official logo loads and retains its aspect ratio')
  check(await page.locator('link[rel="icon"]').getAttribute('href') === '/favicon.png', 'Page references the derived PNG favicon')
  const favicon = await page.request.get(new URL('/favicon.png', page.url()).href)
  check(favicon.ok() && favicon.headers()['content-type'].includes('image/png'), 'Derived favicon is served as PNG')
  check(desktop.cards.length === 5 && desktop.cards.every(card => near(card.top, desktop.cards[0].top) && card.height <= 90)
    && desktop.cards[3].width > desktop.cards[0].width && near(desktop.cards[3].width, desktop.cards[4].width), 'KPI is a compact single row with more space for both amounts')
  check(desktop.metricIcons === 0, 'KPI has no decorative icon blocks')
  check(desktop.rows.length > 0 && desktop.rows.every(height => height >= 42)
    && desktop.rows.some(height => height <= 45), 'Ordinary rows stay compact and longer content can wrap')
  check(desktop.controls.length >= 6 && desktop.controls.every(control => control.height >= 32 && control.height <= 34), `Filter controls are 32–34px: ${JSON.stringify(desktop.controls)}`)
  check(desktop.headerSize === '12px' && desktop.bodySize === '14px', 'Table has 12px headers and 14px body text')
  check(desktop.numeric && desktop.amountsRight && desktop.datesRight, 'Numeric columns use tabular figures and right alignment')
  check(desktop.primary.length === 1 && desktop.primary[0] === '新建客户', 'Only the create action is a solid primary button')
  check(desktop.surfaces.every(surface => surface.radius >= 8 && surface.radius <= 10 && surface.shadow === 'none'), 'Panel corners are 8–10px without shadows')
  check(desktop.gradients === 0 && desktop.backdrop === 0, 'No gradient or glass decoration')
  check(desktop.content <= desktop.viewport, 'Desktop document does not overflow horizontally')
  check(await page.getByRole('navigation', { name: '主导航' }).getByRole('button').count() === 1, 'Sidebar shows only the customer module')
  check(await page.getByRole('tablist', { name: '客户管理视图' }).getByRole('tab').count() === 3, 'Management, dashboard and audit tabs share the workspace header')
  const desktopWidths = []
  for (const width of [1280, 1440, 1920]) {
    await page.setViewportSize({ width, height: 1000 })
    const layout = await page.evaluate(() => {
      const toolbar = document.querySelector('.toolbar-filters')
      const tableScroll = document.querySelector('.customer-workspace .table-scroll')
      const controls = [...toolbar.querySelectorAll('.search-field, .select-wrap select, .multi-trigger, .reset-button, .filter-toggle'), ...document.querySelectorAll('.toolbar-actions .btn')].map(element => {
        const box = element.getBoundingClientRect()
        return { label: element.getAttribute('aria-label') || element.textContent.trim(), left: box.left, right: box.right, top: box.top, bottom: box.bottom, height: box.height }
      })
      return {
        viewport: document.documentElement.clientWidth, content: document.documentElement.scrollWidth,
        toolbarWidth: toolbar.clientWidth, toolbarScroll: toolbar.scrollWidth,
        tableWidth: tableScroll.clientWidth, tableScroll: tableScroll.scrollWidth,
        columnCount: document.querySelectorAll('.customer-table th').length,
        clippedCells: [...document.querySelectorAll('.customer-table td')].filter(cell => cell.scrollWidth > cell.clientWidth + 1).length,
        controls,
      }
    })
    check(layout.content <= layout.viewport, `${width}px document fits viewport`)
    check(layout.toolbarScroll <= layout.toolbarWidth + 1, `${width}px toolbar has no horizontal overflow`)
    check(layout.tableScroll <= layout.tableWidth + 1, `${width}px table has no horizontal overflow`)
    check(layout.columnCount === 11, `${width}px retains every customer table column`)
    check(layout.clippedCells === 0, `${width}px table cells fit their text and badges`)
    check(layout.controls.length === 12 && layout.controls.every(control => control.left >= 0 && control.right <= width && control.height >= 32 && control.height <= 34), `${width}px has all filter and action controls visible: ${JSON.stringify(layout.controls)}`)
    check(layout.controls.some(control => control.label.includes('导出 CSV')) && layout.controls.some(control => control.label.includes('新建客户')), `${width}px exposes both export and create actions`)
    desktopWidths.push({ width, tableWidth: layout.tableWidth, toolbarWidth: layout.toolbarWidth, noOverflow: true })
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

  const summaryURL = '**/api/dashboard/summary*'
  await page.route(summaryURL, async route => {
    const response = await route.fetch()
    const summary = await response.json()
    await route.fulfill({ response, json: {
      ...summary, estimated_amount_total: '149999999999998.50', closed_amount_total: '67999999999999.32',
      received_amount_total: '17509999894949.18', pending_amount_total: '50490000105050.14',
    } })
  })
  await page.getByRole('tab', { name: '数据看板', exact: true }).click()
  await page.locator('[data-testid="stage-distribution"] canvas').waitFor()
  await page.locator('[data-testid="growth-trends"] canvas').waitFor()
  await page.waitForFunction(() => ['stage-distribution', 'growth-trends'].every(testId => {
    const canvas = document.querySelector(`[data-testid="${testId}"] canvas`)
    if (!canvas) return false
    const sample = document.createElement('canvas')
    sample.width = canvas.width
    sample.height = canvas.height
    const context = sample.getContext('2d', { willReadFrequently: true })
    context.drawImage(canvas, 0, 0)
    const pixels = context.getImageData(0, 0, sample.width, sample.height).data
    for (let i = 0; i < pixels.length; i += 4) {
      if (pixels[i] === 106 && pixels[i + 1] === 27 && pixels[i + 2] === 154 && pixels[i + 3] === 255) return true
    }
    return false
  }))
  const amounts = page.getByRole('region', { name: '金额概览' })
  check(JSON.stringify(await amounts.locator('.kpi-label').allTextContents()) === JSON.stringify([
    '预计成交金额', '已成交金额', '已回款金额', '待回款金额',
  ]), 'Dashboard shows four financial KPIs in order')
  for (const width of [1280, 1440, 1920]) {
    await page.setViewportSize({ width, height: 1000 })
    await page.getByText('149,999,999,999,998.50', { exact: true }).waitFor()
    check(await amounts.locator('.kpi-card').evaluateAll(cards => {
      const top = cards[0].getBoundingClientRect().top
      return cards.every(card => {
        const number = card.querySelector('.kpi-number')
        const value = card.querySelector('.kpi-value').getBoundingClientRect()
        const unit = card.querySelector('.kpi-unit').getBoundingClientRect()
        const rect = number.getBoundingClientRect()
        return card.getBoundingClientRect().top === top && value.right < unit.left && unit.right <= rect.right + 1
          && number.scrollWidth <= number.clientWidth + 1 && unit.top < value.bottom && unit.bottom > value.top
      })
    }), `${width}px four dashboard cards fit complete values and units on a single row`)
  }
  await page.unroute(summaryURL)
  const scopes = [
    ['ceo', '当前可见：总负责人｜统计范围：全公司全部客户（含商机推进中、FDE交付、搁置全部 7 个阶段）', '统计范围：全公司人员签约与回款趋势'],
    ['sales_a', '当前可见：AI专家｜统计范围：全公司三板块共享名录阶段分布（注：顶部金额指标与下方成长趋势仅统计本人负责客户）', '统计范围：本人负责客户签约与回款趋势'],
    ['generalist', '当前可见：AI综合专家｜统计范围：全公司已签约、FDE交付（正在交付/交付完成）及已签转搁置客户（不含未签约商机）', '统计范围：全公司已签约、FDE交付及已签转搁置客户的签约与回款趋势'],
  ]
  for (const [id, stage, trend] of scopes) {
    await account.selectOption(id)
    await page.getByText(stage, { exact: true }).waitFor()
    await page.getByText(trend, { exact: true }).waitFor()
  }
  await account.selectOption('ceo')
  await page.getByRole('tab', { name: '审计日志', exact: true }).click()
  await page.locator('.audit-table tbody tr').first().waitFor()
  const audit = await page.locator('.audit-table').evaluate(element => ({ header: getComputedStyle(element.querySelector('th')).fontSize, body: getComputedStyle(element.querySelector('td')).fontSize }))
  check(audit.header === '12px' && audit.body === '14px', 'Audit table uses the same text hierarchy')
  await page.setViewportSize({ width: 1280, height: 1000 })
  check(await page.locator('.audit-panel .table-scroll').evaluate(element => element.scrollWidth <= element.clientWidth + 1), 'Audit columns fit at 1280px')

  await page.setViewportSize({ width: 390, height: 844 })
  await page.getByRole('tab', { name: '数据看板', exact: true }).click()
  await page.locator('[data-testid="growth-trends"] canvas').waitFor()
  const mobile = await page.evaluate(() => ({ viewport: document.documentElement.clientWidth, content: document.documentElement.scrollWidth, topbar: document.querySelector('.topbar').getBoundingClientRect().height }))
  check(mobile.content <= mobile.viewport && near(mobile.topbar, 52), 'Mobile charts and topbar fit the viewport')
  await page.getByRole('tab', { name: '客户列表', exact: true }).click()
  await page.locator('.customer-table tbody tr').first().waitFor()
  check(await page.evaluate(() => document.documentElement.scrollWidth <= document.documentElement.clientWidth), 'Mobile customer list scrolls inside its table container')
  await page.setViewportSize({ width: 1440, height: 1000 })
  return { desktop: { sidebar: desktop.sidebar, topbar: desktop.topbar, rowHeight: desktop.rows[0], kpiHeight: desktop.cards[0].height }, desktopWidths, tokens: true, compactToolbar: true, noDecorativeEffects: true, numericAlignment: true, drawer: true, charts: true, roleCaptions: scopes.length, largeAmounts: true, audit: true, mobile }
}
