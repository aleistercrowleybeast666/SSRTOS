/* Run against an already verified, unpacked R1 kit. No board or compiler. */
const assert = require('node:assert/strict'), fs = require('node:fs'), path = require('node:path');
const {chromium}=require('playwright-core');
const {pathToFileURL,fileURLToPath}=require('node:url');
const base=path.resolve(process.argv[2] || 'dist'), data=JSON.parse(fs.readFileSync(path.join(base,'PORTABLE.json'),'utf8'));
assert.equal(data.schema, 'ssrtos-portable-v1');
assert.equal(Object.keys(data.applications).length, 15);
(async()=>{
 const browser=await chromium.launch({channel:'msedge',headless:true,args:['--disable-gpu']});
 try{
  const page=await browser.newPage({viewport:{width:1390,height:985},colorScheme:'light',offline:true});
  const errors=[],refs=new Set(),samples={};
  page.on('pageerror',e=>errors.push(e.message));
  page.on('request',r=>{if (!r.url().startsWith('file:'))errors.push(r.url())});
  await page.goto(pathToFileURL(path.join(base,'START.html')).href);
  assert.equal(await page.locator('#mode').innerText(),'Protected');
  assert.deepEqual(await page.locator('.matrix td').allInnerTexts(),[42,1,3,3,34,1,6,4].map(String));
  await page.locator('summary').first().click();
  for (const [key,r] of Object.entries(data.applications)){
    const [chip,project]=key.split('/');
    await page.selectOption('#chip',chip);
    await page.selectOption('#project',project);
    assert.equal(await page.textContent('#mode'),r.mode);
    assert.equal(await page.textContent('#folder'),r.path.replaceAll('/','\\'));
    assert.equal(await page.textContent('#flash'),r.flash.toLocaleString('en-US')+' B');
    assert.equal(await page.textContent('#ram'),r.ram.toLocaleString('en-US')+' B');
    assert.equal(await page.textContent('#expected'),'预期 '+r.expected_qemu);
    const cmd=await page.textContent('#cmd');
    assert.deepEqual(cmd.split('\n'),['. .\\SSRTOS-'+data.version+'-windows-x64\\scripts\\env.ps1',
      "$p = '.\\"+r.path.replaceAll('/','\\')+"'",'ss doctor','ss build $p','ss verify $p',
      'ss test $p','ss verify $p --simulation']);
    samples[key]=cmd;
    for (const ref of await page.locator('a[href],img[src]').evaluateAll(xs=>xs.map(x=>x.href||x.src)))refs.add(ref);
    assert(await page.isVisible('#trace'));
    const target = project==='minimal' ? 'MINIMAL' : project==='pipeline' ? 'PIPELINE' : chip.slice(5,9);
    assert((await page.getAttribute('#trace','href')).endsWith('/'+target+'.md'));
  }
  for(const ref of refs){
    const file=fileURLToPath(ref);
    assert(file.startsWith(base+path.sep)&&fs.existsSync(file),file);
    const fragment=new URL(ref).hash;
    if(fragment)assert(fs.readFileSync(file,'utf8').includes('id="'+fragment.slice(1)+'"'),ref);
  }
  await page.selectOption('#chip','STM32G474RCT6');
  await page.selectOption('#project','records');
  await page.emulateMedia({colorScheme:'dark'});
  for(const width of [320,360,390,440,580,640,790,930,940,1024,1280,1680]){
    await page.setViewportSize({width,height:890});
    const spill=await page.evaluate(()=>Array.from(document.querySelectorAll('body,.card,.box,nav,p,table,pre,.resource,div,main,details[open]')).filter(e=>e.clientWidth&&e.scrollWidth>e.clientWidth+1).map(e=>[e.tagName,e.className,e.scrollWidth,e.clientWidth]));
    assert.deepEqual(spill,[],'spill at '+width+JSON.stringify(spill));
  }
  assert.deepEqual(errors,[]);
  console.log('PASS',Object.keys(samples).length,'selections,',refs.size,'relative links, matrix totals, local-only assets, 12 widths');
 }finally{await browser.close()}
})().catch(e=>{console.error(e);process.exitCode=1})
