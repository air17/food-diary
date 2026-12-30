import {deviceZone} from "./diary-clock.js";

// No third-party SDK, tracking or automatic permission prompts.
const supported = () => window.isSecureContext && "PushManager" in window &&
  "Notification" in window && "serviceWorker" in navigator;
const ready = async () => {
  const reg = await navigator.serviceWorker.getRegistration("/");
  if (!reg) throw Error("Служба уведомлений ещё не готова. Обнови страницу.");
  return await Promise.race([navigator.serviceWorker.ready,
    new Promise((_,no)=>setTimeout(()=>no(Error("Служба уведомлений не ответила.")),8000))]);
};
function keyBytes(s) {
  return Uint8Array.from(atob(s.replace(/-/g,"+").replace(/_/g,"/")), c=>c.charCodeAt(0));
}
export function reminderUI(api, toast, openDiary) {
  const path = "/api/reminders";
  function banner(id) {
    if (!/^[\w-]{32}$/.test(id||"")) return;
    document.querySelector("#reminder-banner")?.remove();
    const el = document.createElement("section");
    el.id="reminder-banner"; el.className="card reminder-banner";
    el.innerHTML='<strong>Напоминание о записи еды</strong><button class="btn" type="button">Отложить на 30 минут</button><button type="button" class="quiet" aria-label="Закрыть напоминание">Закрыть</button>';
    document.querySelector("#root").before(el);
    const [later,close]=el.querySelectorAll("button");
    close.onclick=()=>el.remove();
    later.onclick=async()=>{later.disabled=true; try{
      await api(path+"/"+id+"/snooze","POST"); el.remove(); toast("Отложено на 30 минут.");
    }catch(e){later.disabled=false;toast(e.message)}};
  }
  async function opened(id) {
    if (id==="current") id=(await api(path+"/current")).id;
    await openDiary();
    banner(id);
  }
  navigator.serviceWorker?.addEventListener("message",e=>{
    if (e.data?.type==="portion-reminder") opened(e.data.id).catch(e=>toast(e.message));
  });
  async function activate() {
    const m=/^#reminder=(current|[\w-]{32})$/.exec(location.hash);
    if(m){history.replaceState(null,"","/");await opened(m[1]);}
  }
  async function syncZone() {
    if(!supported())return;
    const reg=await navigator.serviceWorker.getRegistration("/");
    const sub=await reg?.pushManager.getSubscription();
    if(!sub)return;
    const state=await api(path);
    if(state.enabled && state.zone!==deviceZone())await api(path+"/zone","POST",{zone:deviceZone()});
  }
  async function settings(host) {
    if(!host)return;
    host.innerHTML='<h2>Напоминания записать еду</h2><p class="small">Только на этом устройстве. Названия блюд и показатели в уведомлениях не показываются.</p><div class="reminder-body"></div><p role="status" aria-live="polite" class="small"></p>';
    const body=host.querySelector(".reminder-body"),status=host.querySelector('[role="status"]');
    if(!supported()){status.textContent="Push недоступен. На iPhone открой приложение с экрана «Домой». Нужен браузер с поддержкой уведомлений и HTTPS.";return;}
    let state,existing,busy=false;
    try{state=await api(path); existing=await (await ready()).pushManager.getSubscription();}
    catch(e){status.textContent=e.message;return}
    const times=state.times.slice();
    function draw() {
      const active=state.enabled && !!existing && Notification.permission==="granted";
      body.replaceChildren();
      const p=document.createElement("p");p.className="muted small";
      p.textContent=active?"Включены · местное время устройства":"Выключены на этом устройстве";
      body.append(p);
      const group=document.createElement("div");group.className="spaced";body.append(group);
      function button(parent,title,fn,cls="btn"){
        const b=document.createElement("button");b.type="button";b.className=cls;b.textContent=title;b.onclick=async()=>{
          if(busy)return; busy=true;
          for(const btn of body.querySelectorAll("button"))btn.disabled=true;
          try{await fn()}catch(e){status.textContent=e.message||"Не удалось сохранить настройки."}
          finally{busy=false;draw()}
        };parent.append(b);return b;
      }
      times.forEach((v,i)=>{
        const row=document.createElement("div"),input=document.createElement("input");row.className="row";
        input.type="time";input.required=true;input.setAttribute("aria-label","Время напоминания "+(i+1));input.value=v;
        input.oninput=()=>times[i]=input.value;row.append(input);
        if(times.length>1)button(row,"Убрать",()=>{times.splice(i,1)},"quiet");
        group.append(row);
      });
      if(times.length<6)button(group,"Добавить время",()=>times.push(""));
      const actions=document.createElement("div");actions.className="row";body.append(actions);
      if(Notification.permission==="denied") status.textContent="Уведомления заблокированы. Разреши их для этого сайта в настройках браузера.";
      button(actions,active?"Сохранить время":"Включить уведомления",async()=>{
        if(times.some(v=>!/^([01]\d|2[0-3]):[0-5]\d$/.test(v))||new Set(times).size!==times.length)
          throw Error("Укажи разные часы и минуты для каждого напоминания.");
        const permission=Notification.permission==="default"?await Notification.requestPermission():Notification.permission;
        if(permission!=="granted")throw Error("Для получения напоминаний нужно разрешить уведомления в браузере.");
        const manager=(await ready()).pushManager;
        let sub=await manager.getSubscription();
        if(sub?.options?.applicationServerKey && String(Array.from(new Uint8Array(sub.options.applicationServerKey)))!==String(Array.from(keyBytes(state.key)))) {
          await sub.unsubscribe();sub=null;
        }
        const fresh=!sub;
        sub ||= await manager.subscribe({userVisibleOnly:true,applicationServerKey:keyBytes(state.key)});
        try{await api(path,"PUT",{times:times.slice(),zone:deviceZone(),endpoint:sub.endpoint});}
        catch(e){if(fresh)await sub.unsubscribe().catch(()=>{});throw e}
        existing=sub;state.enabled=true;status.textContent="Настройки сохранены.";
      },"primary").disabled=Notification.permission==="denied";
      if(active)button(actions,"Проверить",async()=>{
        await api(path+"/test","POST");status.textContent="Проверочное уведомление поставлено в очередь.";
      });
      if(state.enabled || existing)button(actions,"Выключить",async()=>{
        await api(path,"DELETE");state.enabled=false;await existing?.unsubscribe();existing=null; status.textContent="Напоминания выключены.";
      },"quiet");
    }
    draw();
  }
  return {settings,activate,syncZone};
}
