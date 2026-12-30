// Deliberately no Cache Storage, IndexedDB, background sync or queued requests.
// The inlined fallback below is public and contains no diary information.
const offline = `<!doctype html><html lang="ru"><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<meta name="theme-color" content="#183c31"><title>Порция · Нет связи</title>
<style>body{margin:0;min-height:100vh;min-height:100dvh;display:grid;place-items:center;background:#f6f7f1;color:#172f29;font:1rem/1.5 system-ui}main{max-width:23rem;padding:2rem}small{color:#425d50}h1{font-size:1.75rem}a{display:inline-block;background:#183c31;color:white;border-radius:1rem;padding:.7rem 1rem;text-decoration:none}a:focus-visible{outline:3px solid #6c873b}</style>
<main><small>Порция</small><h1>Нет связи с дневником</h1><p>Для просмотра и добавления записей нужен интернет.</p><a href="/">Попробовать снова</a></main></html>`;
self.addEventListener("activate", (event) => event.waitUntil(self.clients.claim()));
self.addEventListener("fetch", (event) => {
  const request = event.request;
  if (request.method !== "GET" || request.mode !== "navigate" ||
      request.url !== new URL("/", self.location.origin).href) return;
  event.respondWith(fetch(request, {cache: "no-store"}).catch(() => new Response(offline, {
    status: 503,
    headers: {
      "Content-Type": "text/html; charset=utf-8",
      "Cache-Control": "no-store",
      "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; frame-ancestors 'none'; form-action 'none'; base-uri 'none'",
      "X-Content-Type-Options": "nosniff",
      "Referrer-Policy": "no-referrer"
    }
  })));
});

// The push provider receives an empty wake signal, not meals, goals or even reminder IDs.
self.addEventListener("push", event=>event.waitUntil((async()=>{
  let id;
  try {
    const r=await fetch("/api/reminders/current",{credentials:"same-origin",cache:"no-store"});
    if(r.ok) id=(await r.json()).id;
    if(r.status===401 || (r.ok && !id))return;
  }catch{ /* Generic notification remains useful when the private server is offline. */ }
  await self.registration.showNotification("Порция",{
    body:"Время записать еду.",icon:"/pwa/icon-192.png",tag:"portion-meal-reminder",
    data:{id:id || "current"},actions:[{action:"snooze",title:"Отложить на 30 минут"}],
  });
})()));
self.addEventListener("notificationclick", event=>event.waitUntil((async()=>{
  const id=event.notification.data?.id || "current";event.notification.close();
  if(id!=="current" && !/^[\w-]{32}$/.test(id))return;
  if(event.action==="snooze") {
    try{
      let which=id;
      if(which==="current") which=(await (await fetch("/api/reminders/current",{cache:"no-store"})).json()).id;
      if(!which)throw Error();
      const session=await (await fetch("/api/session",{credentials:"same-origin",cache:"no-store"})).json();
      if(!session.csrf)throw Error();
      const r=await fetch("/api/reminders/"+which+"/snooze",{method:"POST",credentials:"same-origin",
        headers:{"X-CSRF-Token":session.csrf},cache:"no-store"});
      if(!r.ok)throw Error();
      return;
    }catch{
      await self.registration.showNotification("Не удалось отложить",{
        body:"Открой дневник и повтори при подключении к сети.",data:{id},tag:"portion-snooze-error"
      });return;
    }
  }
  // Existing window may contain an unsaved draft; never navigate it away.
  const windows=await self.clients.matchAll({type:"window",includeUncontrolled:true});
  for(const client of windows)if(new URL(client.url).origin===self.location.origin){
    await client.focus();client.postMessage({type:"portion-reminder",id});return;
  }
  await self.clients.openWindow("/#reminder="+encodeURIComponent(id));
})()));
