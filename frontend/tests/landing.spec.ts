import { test, expect } from '@playwright/test'
import { mkdir } from 'node:fs/promises'
import { resolve } from 'node:path'

test('字符猫持续行走，可暂停，并在进入工作区后释放画布', async ({ page }) => {
  await page.addInitScript(() => {
    const original = CanvasRenderingContext2D.prototype.fillText
    const glyphs = new Set<string>()
    Object.assign(window, { catGlyphs: glyphs })
    CanvasRenderingContext2D.prototype.fillText = function (...args: Parameters<typeof original>) {
      for (const character of args[0]) glyphs.add(character)
      return original.apply(this, args)
    }
  })
  const errors: string[] = []
  page.on('pageerror', (e) => errors.push(e.message))
  await page.goto('/#welcome')
  const canvas = page.locator('.ascii-cat-canvas[data-ready="true"]')
  await expect(canvas).toBeVisible()
  const glyphs = await page.evaluate(() => [
    ...(window as unknown as { catGlyphs: Set<string> }).catGlyphs,
  ])
  expect(glyphs.length).toBeGreaterThan(5)
  expect(glyphs.some((character) => /[A-Z]/.test(character))).toBe(true)
  expect(glyphs.some((character) => /[a-z]/.test(character))).toBe(true)
  expect(
    glyphs.every((character) => character.charCodeAt(0) >= 32 && character.charCodeAt(0) <= 126),
  ).toBe(true)
  const read = () => canvas.evaluate((element: HTMLCanvasElement) => element.toDataURL())
  const first = await read()
  await expect.poll(read).not.toBe(first)
  await page.getByRole('button', { name: '暂停猫咪动画', exact: true }).click()
  const paused = await read()
  await page.waitForTimeout(200)
  expect(await read()).toBe(paused)
  await page.mouse.move(720, 30)
  await expect(page.getByRole('tooltip')).toBeHidden()
  await mkdir(resolve('../../temp/frontend-glass'), { recursive: true })
  await page.screenshot({ path: resolve('../../temp/frontend-glass/ascii-welcome.png') })
  await page.getByRole('button', { name: '快速开始', exact: true }).click()
  await expect(canvas).toBeVisible()
  await page.screenshot({ path: resolve('../../temp/frontend-glass/ascii-start.png') })
  await page.getByRole('button', { name: '使用示例项目', exact: true }).click()
  await expect(page.locator('.ascii-cat-canvas')).toHaveCount(0)
  await expect(page.getByRole('heading', { name: '接口测试示例项目', exact: true })).toBeVisible()
  expect(errors).toEqual([])
})

test('入口页遵循减少动态效果，登录和注册在窄窗口中可操作', async ({ page }) => {
  await page.emulateMedia({ reducedMotion: 'reduce' })
  await page.goto('/#welcome')
  const canvas = page.locator('.ascii-cat-canvas[data-ready="true"]')
  await expect(canvas).toBeVisible()
  const first = await canvas.evaluate((c: HTMLCanvasElement) => c.toDataURL())
  await page.waitForTimeout(200)
  expect(await canvas.evaluate((c: HTMLCanvasElement) => c.toDataURL())).toBe(first)
  await page.getByRole('button', { name: '登录', exact: true }).click()
  await expect(page.getByLabel('邮箱', { exact: true })).toBeVisible()
  await page.screenshot({ path: resolve('../../temp/frontend-glass/ascii-login.png') })
  await page.setViewportSize({ width: 390, height: 844 })
  await page.getByText('注册新账号', { exact: true }).click()
  await expect(page.getByLabel('再次输入密码', { exact: true })).toBeVisible()
  await expect(page.getByRole('button', { name: '完成注册', exact: true })).toBeVisible()
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1)).toBe(
    true,
  )
  await page.screenshot({ path: resolve('../../temp/frontend-glass/ascii-register-mobile.png') })
})
