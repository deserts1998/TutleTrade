import {test,expect} from '@playwright/test'
import {mkdir} from 'node:fs/promises'
import {join} from 'node:path'

test('isolated synthetic analyzer, filters, drill, export and workers',async({page})=>{
 await page.setViewportSize({width:1440,height:1100})
 const capture=async(name:string)=>{
  const dir=process.env.TUTLE_ANALYZER_SHOTS
  if(dir){await mkdir(dir,{recursive:true});await page.screenshot({path:join(dir,name+'.png'),animations:'disabled'})}
 }
 const response=await page.request.post('/api/test-only/analyzer')
 expect(response.ok()).toBeTruthy()
 await page.goto('/#research')
 await page.getByRole('button',{name:'交易收益分布分析器'}).click()
 await expect(page.getByRole('img',{name:/收益直方图/})).toBeVisible()
 await capture('distribution')
 await page.getByRole('button',{name:/^\[3,5\)/}).click()
 await expect(page.getByRole('heading',{name:/原始交易 · \[3,5\)/})).toBeVisible()
 const download=page.waitForEvent('download')
 await page.getByText('导出原始样本').click()
 expect((await download).suggestedFilename()).toContain('交易样本')
 await page.getByText('对比 B 组').click()
 await page.getByLabel('退出顺序').last().selectOption('20')
 await page.getByText('应用 B 组条件').click()
 await expect(page.getByText(/筛选 20 · 有效 20/)).toBeVisible()
 await page.getByText('关闭对比').click()
 await page.getByRole('tab',{name:'交易优势'}).click()
 await expect(page.getByText('金额盈亏比')).toBeVisible()
 await page.getByRole('tab',{name:'凯利分析'}).click()
 await expect(page.getByRole('img',{name:/初始风险比例/})).toBeVisible()
 await capture('kelly')
 await page.getByRole('tab',{name:'蒙特卡洛'}).click()
 await page.getByText('运行模拟').click()
 await expect(page.getByRole('img',{name:/资金路径分位带/})).toBeVisible({timeout:30000})
 await capture('simulation')
 await page.getByRole('tab',{name:'可靠性研究'}).click()
 await page.getByText('运行 Bootstrap').click()
 await expect(page.getByRole('img',{name:/经典凯利 · Bootstrap/})).toBeVisible({timeout:30000})
 await capture('reliability')
})
