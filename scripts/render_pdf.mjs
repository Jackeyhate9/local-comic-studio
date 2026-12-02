// Render only frozen local PNG pages, never arbitrary HTML, URLs, or user text.
import fs from 'node:fs';
import path from 'node:path';
import { createRequire } from 'node:module';
const require=createRequire(import.meta.url);
const {chromium}=require('@playwright/test');
const manifest=path.resolve(process.argv[2]);
const root=path.dirname(manifest);
const data=JSON.parse(fs.readFileSync(manifest,'utf8'));
if(!Array.isArray(data.pages)||data.pages.length<1||data.pages.length>10)throw Error('PDF page limit');
let totalBytes=0;
const pages=data.pages.map(p=>{
 const file=path.resolve(root,p.filename);
 if(path.dirname(file)!==root||!/^page-\d+\.png$/.test(path.basename(file)))throw Error('Invalid page path');
 totalBytes+=fs.statSync(file).size;if(totalBytes>128*1024*1024)throw Error('PDF page images exceed 128 MiB; reduce DPI or page count');
 if(!Number.isFinite(p.width_mm)||!Number.isFinite(p.height_mm)||p.width_mm<100||p.width_mm>500||p.height_mm<100||p.height_mm>4000)throw Error('Invalid paper');
 return {...p,url:'data:image/png;base64,'+fs.readFileSync(file).toString('base64')};
});
const browser=await chromium.launch({channel:'msedge',headless:true,args:['--disable-gpu']});
// An abruptly terminated API must not leave this private browser running forever.
const owner=process.ppid;
const watchdog=setInterval(async()=>{try{process.kill(owner,0);}catch{await browser.close().catch(()=>{});process.exit(1);}},1000);
const deadline=setTimeout(async()=>{await browser.close().catch(()=>{});process.exit(1);},85000);
try{
 const page=await browser.newPage();await page.route('**/*',route=>route.abort());
 const {width_mm:w,height_mm:h}=pages[0];
 await page.setContent(`<style>${pages.map((p,i)=>`@page sheet${i}{size:${p.width_mm}mm ${p.height_mm}mm;margin:0}`).join('')}html,body{margin:0;padding:0}section{break-after:page;overflow:hidden}section:last-child{break-after:auto}img{display:block;width:100%;height:100%}*{print-color-adjust:exact;-webkit-print-color-adjust:exact}</style>`+pages.map((p,i)=>`<section style="page:sheet${i};width:${p.width_mm}mm;height:${p.height_mm}mm"><img src="${p.url}"></section>`).join(''));
 await page.locator('img').evaluateAll(async images=>{await Promise.all(images.map(im=>im.decode()));});
 await page.pdf({path:path.join(root,'comic.pdf.tmp'),preferCSSPageSize:true,printBackground:true,displayHeaderFooter:false,margin:{top:0,bottom:0,left:0,right:0},timeout:60000});
 console.log(JSON.stringify({pages:pages.length}));
}finally{clearInterval(watchdog);clearTimeout(deadline);await browser.close();}
