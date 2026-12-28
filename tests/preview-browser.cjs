// Local fixtures only: no installed NAS, credentials or external requests.
const {createRequire}=require('node:module'),path=require('node:path'),fs=require('node:fs'),http=require('node:http'),assert=require('node:assert/strict');
const {chromium}=createRequire(process.env.PLAYWRIGHT_PACKAGE||path.join(process.env.APPDATA,'npm/node_modules/playwright/package.json'))('playwright');
const root=path.resolve(__dirname,'..');
function pdf(){
 const objects=['<< /Type /Catalog /Pages 2 0 R >>','<< /Type /Pages /Kids [3 0 R 5 0 R] /Count 2 >>'];
 for(const [i,text] of ['First page','Second page'].entries()){
  const id=3+i*2,stream=`BT /F1 18 Tf 30 180 Td (${text}) Tj ET`;
  objects.push(`<< /Type /Page /Parent 2 0 R /MediaBox [0 0 300 240] /Resources << /Font << /F1 7 0 R >> >> /Contents ${id+1} 0 R >>`,`<< /Length ${stream.length} >>\nstream\n${stream}\nendstream`);
 }
 objects.push('<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>');
 let body='%PDF-1.4\n',offsets=[0];objects.forEach((o,i)=>{offsets.push(Buffer.byteLength(body));body+=`${i+1} 0 obj\n${o}\nendobj\n`;});const offset=Buffer.byteLength(body);
 body+=`xref\n0 ${objects.length+1}\n0000000000 65535 f \n`+offsets.slice(1).map(n=>String(n).padStart(10,'0')+' 00000 n \n').join('')+`trailer\n<< /Size ${objects.length+1} /Root 1 0 R >>\nstartxref\n${offset}\n%%EOF`;
 return Buffer.from(body);
}
const fixtures={'note.txt':Buffer.from('<script>window.INJECTED=true</script>\nPrivate text'),'pages.pdf':pdf(),'image.png':Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jRZkAAAAASUVORK5CYII=','base64'),'denied.txt':Buffer.from('forbidden'),'large.txt':Buffer.alloc(2*1024*1024+1,65)};
const files=Object.entries(fixtures).map(([name,data])=>({name,path:name,dir:false,bytes:data.length,modified:1700000000}));
let requests=0; const uploads=[];
const server=http.createServer((req,res)=>{
 const u=new URL(req.url,'http://localhost');res.setHeader('Content-Security-Policy',"default-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'; form-action 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; worker-src 'self' blob:");
 if(u.pathname==='/api/status'){res.setHeader('Content-Type','application/json');return res.end(JSON.stringify({user:{name:'fixture',admin:false},server:'Fixture',time:1700000000,shares:[{slug:'team',title:'Team',mode:'rw',files:5,used:3000,icon:'Folder',color:'blue'}],events:[],jobs:[]}));}
 if(u.pathname==='/api/upload/team'){uploads.push(u.searchParams.get('path'));res.setHeader('Content-Type','application/json');return setTimeout(()=>res.end('{}'),300);}
 if(u.pathname==='/api/files/team'){res.setHeader('Content-Type','application/json');return res.end(JSON.stringify({items:files}));}
 if(u.pathname==='/api/download/team'){requests++;const name=u.searchParams.get('path');const data=fixtures[name];res.statusCode=name==='denied.txt'?403:data?200:404;res.setHeader('Content-Length',data?.length||0);return res.end(data);}
 const file=u.pathname==='/'?path.join(root,'index.html'):path.join(root,'public',u.pathname.replace(/^\/static\//,''));
 if(!file.startsWith(path.join(root,'public')+path.sep)&&u.pathname!=='/'){res.statusCode=404;return res.end();}
 if(!fs.existsSync(file)){res.statusCode=404;return res.end();}
 res.setHeader('Content-Type',file.endsWith('.js')||file.endsWith('.mjs')?'text/javascript':file.endsWith('.css')?'text/css':file.endsWith('.html')?'text/html':'application/octet-stream');res.end(fs.readFileSync(file));
});
(async()=>{
 await new Promise(r=>server.listen(0,'127.0.0.1',r));const origin='http://127.0.0.1:'+server.address().port;
 const browser=await chromium.launch({channel:'chrome',headless:true});
 try{
 const page=await browser.newPage({viewport:{width:390,height:800}}),errors=[];page.on('pageerror',e=>errors.push(e.message));
 await page.route('**/*',route=>new URL(route.request().url()).origin===origin?route.continue():route.abort());
 await page.goto(origin);await page.locator('[data-act="open"][data-id="team"]').click();
 const preview=index=>page.locator('[data-act="preview"][data-id="'+index+'"]');
 await preview(0).click();await page.locator('.file-preview pre').waitFor();assert.match(await page.locator('.file-preview pre').textContent(),/<script>/);assert.equal(await page.evaluate(()=>window.INJECTED),undefined);
 await page.locator('[data-act="close"]').click();assert.equal(await page.evaluate(()=>document.activeElement.dataset.act),'preview');assert.match(await page.locator('.crumb').innerText(),/Папки\s*Team/);
 await preview(1).click();await page.getByText('1 / 2',{exact:true}).waitFor();await page.getByRole('button',{name:'Следующая',exact:true}).click();await page.getByText('2 / 2',{exact:true}).waitFor();
 assert.ok(await page.locator('canvas').evaluate(c=>Array.from(c.getContext('2d').getImageData(0,0,c.width,c.height).data).some((v,i)=>i%4!==3&&v<200)));
 await page.locator('[data-act="close"]').click();await preview(1).click();await page.getByText('2 / 2',{exact:true}).waitFor();await page.keyboard.press('Escape');
 await preview(2).click();await page.waitForFunction(()=>document.querySelector('.file-preview img')?.naturalWidth>0);await page.keyboard.press('Escape');
 await preview(3).click();await page.getByText(/Нет доступа к файлу/).waitFor();await page.keyboard.press('Escape');
 await preview(4).click();await page.getByText(/Файл слишком велик/).waitFor();await page.keyboard.press('Escape');
 // A close event is asynchronous. Reopening must not let the old event abort the new fetch.
 await page.evaluate(()=>{actions.preview(0);modal.close();actions.preview(0);});
 await page.locator('.file-preview pre').waitFor({timeout:5000});
 assert.equal(await page.locator('#modal').evaluate(d=>d.open),true);
 await page.keyboard.press('Escape');
 await page.locator('[data-act=upload]').click();await page.locator('input[type=file]').setInputFiles([{name:'one.txt',mimeType:'text/plain',buffer:Buffer.from('one')},{name:'two.txt',mimeType:'text/plain',buffer:Buffer.from('two')}]);
 const started=page.waitForRequest(r=>r.url().includes('/api/upload/'));await page.locator('#edit button[type=submit]').click();await started;await page.locator('[data-act=close]').click();await page.getByText(/Загружено файлов · 1/).waitFor();assert.deepEqual(uploads,['one.txt']);
 assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1),true);assert.deepEqual(errors,[]);assert.ok(requests>=6);
 console.log('PASS real NAS UI: escaped TXT, rendered PDF pages/resume, image, denied/oversize errors, focus/folder retention, mobile width');
 }finally{await browser.close();await new Promise(r=>server.close(r));}
})().catch(e=>{console.error(e);server.close();process.exitCode=1;});
