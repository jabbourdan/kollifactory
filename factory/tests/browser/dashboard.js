// The dashboard in a real browser: every view in both themes and at phone width, with checks for
// console errors, sideways scrolling, escaping of untrusted text and keyboard-only use.
//
//   node dashboard.js <base url> <folder for screenshots> '<json: {"ready","human","live","legacy"} job ids>'
//
// Needs puppeteer (npm install -g puppeteer, then NODE_PATH=$(npm root -g)). factory/tests/test_browser.py
// builds a project with jobs in every state and runs this against it; it is skipped without puppeteer.
const fs = require('fs')
const puppeteer = require('puppeteer')
const [base, out, ids] = [process.argv[2], process.argv[3], JSON.parse(process.argv[4])]
const only = process.argv[5]
const sleep = (ms) => new Promise((r) => setTimeout(r, ms))
const MAC_CHROME = '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome'
const chrome = process.env.CHROME || (fs.existsSync(MAC_CHROME) ? MAC_CHROME : undefined)

;(async () => {
  const browser = await puppeteer.launch({ headless: true, executablePath: chrome, args: ['--no-sandbox'] })
  const problems = []
  async function page(name, url, size, steps) {
    if (only && !name.includes(only)) return
    const p = await browser.newPage()
    await p.setViewport({ width: size[0], height: size[1], deviceScaleFactor: 1 })
    p.on('console', (m) => { if (m.type() === 'error' && !/EventSource|ERR_INCOMPLETE|Failed to load resource/.test(m.text())) problems.push(`${name}: console ${m.text()}`) })
    p.on('pageerror', (e) => problems.push(`${name}: pageerror ${e.message}`))
    p.on('dialog', async (d) => { problems.push(`${name}: a dialog opened: ${d.message()}`); await d.dismiss() })
    await p.goto(base + url, { waitUntil: 'domcontentloaded' })
    await p.waitForSelector('.card, .blank, .list', { timeout: 15000 })
    if (url.includes('job=')) { await p.waitForSelector('.open .drawer'); await sleep(450) }
    if (steps) await steps(p)
    await sleep(700)
    const wide = await p.evaluate(() => document.documentElement.scrollWidth - window.innerWidth)
    if (size[0] < 500 && wide > 1) problems.push(`${name}: the page scrolls sideways by ${wide}px at ${size[0]}px`)
    await p.screenshot({ path: `${out}/${name}.png` })
    await p.close()
  }
  const J1 = ids.ready, J2 = ids.human, LIVE = ids.live
  await page('01-board-dark', '/?theme=dark&layout=board', [1600, 1000])
  await page('02-board-light', '/?theme=light&layout=board', [1600, 1000])
  await page('03-list-light', '/?theme=light&layout=list', [1600, 1000])
  await page('04-timeline', `/?theme=dark&job=${J1}`, [1600, 1000], (p) => p.waitForSelector('.tl'))
  await page('05-decision', `/?theme=light&job=${J2}&file=decision.md`, [1600, 1000], (p) => p.waitForSelector('.md .verdict'))
  await page('06-live-output', `/?theme=dark&job=${LIVE}&file=round-1/builder-1.jsonl`, [1600, 1000], (p) => p.waitForSelector('.out .say'))
  await page('07-feedback-form', `/?theme=light&job=${J2}`, [1600, 1000], async (p) => {
    await p.waitForSelector('[data-act="feedback"]'); await p.click('[data-act="feedback"]'); await p.waitForSelector('#act-field')
    await p.type('#act-field', 'Keep the history to the last 20 entries.')
  })
  await page('08-refusal', `/?theme=light&job=${LIVE}`, [1600, 1000], async (p) => {
    await p.waitForSelector('[data-act="budget"]')
    const r = await p.evaluate(async (id) => (await fetch(`api/jobs/${id}/feedback`, { method: 'POST', headers: { 'Content-Type': 'application/json', 'X-Kollifactory': '1' }, body: '{"text":"x"}' })).json(), LIVE)
    await p.evaluate((r) => { const el = document.getElementById('d-msg'); el.textContent = r.message; el.className = 'act-msg err' }, r)
  })
  await page('09-xss', `/?theme=light&job=${J1}&file=issue.md`, [1600, 1000], async (p) => {
    await p.waitForSelector('.md blockquote')
    const text = await p.$eval('#d-doc', (el) => el.textContent)
    if (!text.includes("<script>alert('xss')</script>")) problems.push('09-xss: the script tag is not shown as text')
    if (await p.$('#d-doc script')) problems.push('09-xss: a script element was created from ticket text')
  })
  await page('10-legacy', `/?theme=dark&job=${ids.legacy}`, [1600, 1000], async (p) => {
    await p.waitForSelector('[data-file="@timeline"]')
    const label = await p.$eval('[data-file="@timeline"]', (el) => el.textContent)
    if (!label.includes('none recorded')) problems.push('10-legacy: the job does not say that no timeline was recorded')
    await p.click('[data-file="@timeline"]'); await p.waitForSelector('.note')
  })
  await page('11-phone-board', '/?theme=dark', [390, 844])
  await page('12-phone-drawer', `/?theme=light&job=${J2}`, [390, 844], (p) => p.waitForSelector('.tl'))
  await page('13-phone-form', `/?theme=dark&job=${J2}`, [390, 844], async (p) => {
    await p.waitForSelector('[data-act="reject"]'); await p.click('[data-act="reject"]'); await p.waitForSelector('#act-field')
  })
  // Keyboard only: reach a job, open it, give feedback, close.
  if (!only || 'keyboard'.includes(only)) {
    const p = await browser.newPage()
    await p.setViewport({ width: 1400, height: 900 })
    await p.goto(base + '/?theme=light', { waitUntil: 'domcontentloaded' })
    await p.waitForSelector('.card')
    const focusOn = async (sel, max = 80) => {
      for (let i = 0; i < max; i++) {
        await p.keyboard.press('Tab')
        if (await p.evaluate((s) => !!document.activeElement?.matches(s), sel)) return true
      }
      return false
    }
    if (!await focusOn(`[data-job="${J2}"]`)) problems.push('keyboard: Tab never reaches the job card')
    await p.keyboard.press('Enter')
    await p.waitForSelector('.open .drawer')
    await sleep(450)
    await p.waitForSelector('[data-act="feedback"]')
    if (!await focusOn('[data-act="feedback"]')) problems.push('keyboard: Tab never reaches Give feedback')
    const ring = await p.evaluate(() => getComputedStyle(document.activeElement).outlineStyle)
    if (ring === 'none') problems.push('keyboard: the focused button has no visible focus ring')
    await p.keyboard.press('Enter')
    await p.waitForSelector('#act-field')
    if (!await p.evaluate(() => document.activeElement?.id === 'act-field')) problems.push('keyboard: the feedback box is not focused when it opens')
    await p.keyboard.type('Checked with the keyboard only.')
    await p.screenshot({ path: `${out}/14-keyboard.png` })
    await p.keyboard.press('Escape')
    if (await p.$('#act-field')) problems.push('keyboard: Escape does not cancel the form')
    await p.keyboard.press('Escape')
    await sleep(400)
    if (await p.evaluate(() => document.body.classList.contains('open'))) problems.push('keyboard: Escape does not close the job')
    await p.close()
  }
  console.log(problems.length ? 'PROBLEMS\n' + problems.join('\n') : 'no problems found')
  await browser.close()
  process.exit(problems.length ? 1 : 0)
})().catch((e) => { console.error('FAILED', e.message); process.exit(1) })
