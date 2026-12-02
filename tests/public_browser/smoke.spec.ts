import {test,expect} from '@playwright/test';
test('information-only public install renders without a model',async({page,request})=>{
 const h=await request.get('http://127.0.0.1:18765/api/health');expect((await h.json()).information_only).toBeTruthy();
 await page.goto('/');await expect(page.getByText('LOCAL COMIC',{exact:false}).first()).toBeVisible();
 await expect(page.getByRole('button',{name:'项目首页',exact:true})).toBeVisible();
});
