"use strict";
window.NasPreview = (() => {
  const positions = new Map();
  let active;
  const kind = name => /\.(txt|md|csv|json|log|yaml|yml|xml)$/i.test(name) ? "text" : /\.(png|jpe?g|webp|gif)$/i.test(name) ? "image" : /\.pdf$/i.test(name) ? "pdf" : null;
  function close() { active?.(); active = null; }
  async function bounded(response, limit) {
    if (!response.ok) throw Error(response.status === 401 || response.status === 403 ? "Нет доступа к файлу. Войдите заново или проверьте права." : "Не удалось загрузить файл.");
    if (Number(response.headers.get("content-length")) > limit) { await response.body?.cancel(); throw Error("Файл слишком велик для предпросмотра. Скачайте его."); }
    const reader=response.body.getReader(), parts=[]; let size=0;
    try { while (true) { const {value,done}=await reader.read(); if(done) break; size+=value.length; if(size>limit) { await reader.cancel(); throw Error("Файл слишком велик для предпросмотра. Скачайте его."); } parts.push(value); } }
    finally { reader.releaseLock(); }
    const result=new Uint8Array(size);let offset=0;for(const part of parts){result.set(part,offset);offset+=part.length;}return result;
  }
  function show(host, {name,url,key}) {
    close();
    const controller=new AbortController();let closed=false,blob,pdf,task,renderTask,page=1;
    const saved=positions.get(key)||{page:1,scroll:0};
    const status=document.createElement("p");status.setAttribute("role","status");status.textContent="Читаю файл…";
    const content=document.createElement("div");content.className="file-preview";content.tabIndex=0;content.setAttribute("aria-label","Содержимое файла");
    host.append(status,content);
    active=()=>{closed=true;controller.abort();renderTask?.cancel();task?.destroy();positions.set(key,{page,scroll:content.scrollTop});if(positions.size>100)positions.delete(positions.keys().next().value);if(blob)URL.revokeObjectURL(blob);};
    (async()=>{
      const type=kind(name);if(!type)throw Error("Предпросмотр этого формата недоступен. Используйте скачивание.");
      const target=new URL(url,location.href);if(target.origin!==location.origin||!target.pathname.startsWith("/api/download/"))throw Error("Недопустимый адрес файла.");
      const limit=type==="text"?2*1024*1024:20*1024*1024;
      const data=await bounded(await fetch(target,{credentials:"same-origin",signal:controller.signal}),limit);
      if(closed)return;
      if(type==="text"){
        const encoding=data[0]===255&&data[1]===254?"utf-16le":data[0]===254&&data[1]===255?"utf-16be":"utf-8";
        const pre=document.createElement("pre");pre.textContent=new TextDecoder(encoding,{fatal:true}).decode(data);content.append(pre);content.scrollTop=saved.scroll;status.textContent="Текст файла · только чтение";
      }else if(type==="image"){
        const signature=String.fromCharCode(...data.slice(0,12));
        const mime=data[0]===137&&signature.slice(1,4)==="PNG"?"image/png":data[0]===255&&data[1]===216?"image/jpeg":signature.startsWith("GIF8")?"image/gif":signature.startsWith("RIFF")&&signature.slice(8,12)==="WEBP"?"image/webp":null;
        if(!mime)throw Error("Содержимое не соответствует изображению.");
        blob=URL.createObjectURL(new Blob([data],{type:mime}));const img=document.createElement("img");img.alt=name;img.src=blob;
        img.onerror=()=>{if(!closed)status.textContent="Повреждённое или неподдерживаемое изображение.";};content.append(img);status.textContent="Изображение · только чтение";
      }else{
        if(new TextDecoder().decode(data.slice(0,5))!=="%PDF-")throw Error("Содержимое не соответствует PDF.");
        const lib=await import("/static/vendor/pdfjs/build/pdf.mjs");if(closed)return;
        lib.GlobalWorkerOptions.workerSrc="/static/vendor/pdfjs/build/pdf.worker.mjs";
        const assets="/static/vendor/pdfjs/";
        task=lib.getDocument({data,isEvalSupported:false,enableXfa:false,cMapUrl:assets+"cmaps/",cMapPacked:true,standardFontDataUrl:assets+"standard_fonts/",wasmUrl:assets+"wasm/",iccUrl:assets+"iccs/"});
        pdf=await task.promise;if(closed){await pdf.destroy();return;}
        const controls=document.createElement("div");controls.className="tools";
        const previous=document.createElement("button"),next=document.createElement("button"),label=document.createElement("span"),canvas=document.createElement("canvas");
        previous.textContent="Предыдущая";next.textContent="Следующая";previous.type=next.type="button";
        controls.append(previous,label,next);host.insertBefore(controls,content);content.append(canvas);
        async function draw(number){
          previous.disabled=next.disabled=true;page=number;
          try{const p=await pdf.getPage(page);if(closed)return;const raw=p.getViewport({scale:1}),scale=Math.min(2,1200/raw.width,Math.sqrt(8e6/(raw.width*raw.height)));
            const viewport=p.getViewport({scale});canvas.width=Math.ceil(viewport.width);canvas.height=Math.ceil(viewport.height);
            renderTask=p.render({canvasContext:canvas.getContext("2d"),viewport});await renderTask.promise;if(closed)return;
            label.textContent=`${page} / ${pdf.numPages}`;status.textContent="PDF · сценарии и формы не выполняются";content.scrollTop=0;
          }catch(e){if(!closed)status.textContent="Не удалось показать страницу PDF.";}
          finally{if(!closed){previous.disabled=page<=1;next.disabled=page>=pdf.numPages;}}
        }
        previous.onclick=()=>draw(page-1);next.onclick=()=>draw(page+1);await draw(Math.min(Math.max(1,saved.page),pdf.numPages));
      }
    })().catch(error=>{if(!closed)status.textContent=error instanceof TypeError?"Не удалось прочитать файл. Для TXT нужна кодировка UTF-8 или UTF-16; проверьте соединение и повторите.":error.message;});
  }
  return {show,close,kind};
})();
