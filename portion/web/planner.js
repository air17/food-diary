// The only action that writes actual intake is the separate "Записать" confirmation.
import {clockSnapshot} from "./diary-clock.js";

export function makePlanner({api,h,fmt,nt,unit,units,labels,goal,goalLine,goalTone,shortDate,longDate,
  field,quantityField,portionFields,portionSummary,initialQuantity,validQuantity,readQuantity,formend,modalOpen,box,modal,shell,btn,key,active,toast}) {
  let view, advice, request="", revision=0, mutation=null, adviceFlight=null, lastDay, sequence=0;
  const path = day => "/api/planner/" + encodeURIComponent(day);
  const ks = Object.keys(labels);
  const valid = (day, token) => active() && lastDay === day && token === sequence && day === clockSnapshot().day;
  const at = (id) => view.items.find(i => i.id === id);
  const qname = n => h(fmt(n.quantity))+" "+units[n.unit];
  async function load() {
    const token=++sequence, day=clockSnapshot().day;
    if(day!==lastDay) { advice=null; request=""; revision++; lastDay=day; }
    if(mutation) await mutation.catch(()=>{});
    const next=await api(path(day));
    if(valid(day,token)) {view=next; draw();}
  }
  function metrics() {
    if(!view) return "";
    return ks.map(k=>{
      const g=goal(view.projected,k);
      return '<div class="plan-metric goal-surface '+goalTone(g)+'"><div class="between"><span>'+labels[k]+'</span><small>'+unit(k)+'</small></div>'+
        '<p><span>'+h(nt(view.actual,k))+'</span> <span aria-label="после добавления">→</span> <strong>'+h(nt(view.projected,k))+'</strong></p>'+goalLine(view.projected,k,g)+'</div>';
    }).join("");
  }
  // Nutrients in catalog and plan snapshots are expressed at base_qty, not at the selected portion.
  function readings(food, quantity, keys=ks, approximate=false) {
    const scale=quantity/food.base_qty;
    return '<span class="plan-readings">'+keys.map(k=>{
      const v=food.nutrients[k], unknown=v==null;
      const reading=unknown?'Нет данных':((approximate || food.estimated?.includes(k))?'≈':'')+fmt(v*scale)+' '+unit(k);
      return '<span class="plan-reading" data-nutrient="'+k+'"><span>'+labels[k]+'</span><b'+(unknown?' class="plan-unknown"':'')+'>'+h(reading)+'</b></span>';
    }).join("")+'</span>';
  }
  function adviceArea() {
    if(!advice) return "";
    return '<p class="plan-why">'+h(advice.message)+'</p>'+advice.options.map((i,n)=>'<article class="plan-row"><div class="plan-row-head"><strong>'+h(i.name)+'</strong><span>'+fmt(i.base_qty)+' '+units[i.unit]+'</span></div>'+
      readings(i,i.base_qty,ks,true)+'<div class="plan-controls">'+btn("plan-suggest","В план","btn",'data-index="'+n+'"')+'</div></article>').join("");
  }
  function portionDetail(form, food) {
    // All listeners are scoped to this form. A serving shortcut dispatches input just like typing.
    const out=form.querySelector(".plan-portion-detail");
    const redraw=()=>{
      const quantity=validQuantity(form.elements.quantity.value.trim().replace(",","."));
      const model=food || {
        base_qty:Number(form.elements.basis.value),
        nutrients:Object.fromEntries(ks.map(k=>[k,form.elements[k].value===""?null:Number(form.elements[k].value)])),
      };
      out.innerHTML=quantity!=null && model.base_qty>0?
        readings(model,quantity,form.querySelector(".portion-preview")?ks.filter(k=>k!=="kcal"):ks,!food):"";
    };
    form.addEventListener("input",redraw);
    redraw();
  }
  const preview='<div class="plan-portion-detail"></div>';
  function draw(){
    shell('<div class="heading"><div><h1>План на сегодня</h1><p class="date">'+h(longDate(view.day))+'</p></div></div>'+
      '<div class="plan-layout"><section class="card plan-balance"><header><p class="eyebrow">Прогноз на день</p><h2>Съедено → с планом</h2></header><div id="plan-metrics">'+metrics()+'</div>'+
      (view.actual.reference && view.actual.reference.completeness!=="final" ? '<small>День записан не полностью.</small>':'')+'</section>'+
      '<div class="stack"><section class="card plan-list"><div class="between"><h2>В плане</h2><span class="badge">'+view.items.length+'</span></div>'+
      (!view.items.length?'<p class="miniText">Примерь порцию. Итоги дневника не изменятся.</p>':'')+
      view.items.map(i=>'<article class="plan-row" data-plan-item="'+h(i.id)+'"><div class="plan-row-head"><strong>'+h(i.name)+'</strong><span>'+qname(i)+'</span></div>'+
      readings(i,i.quantity)+'<div class="plan-controls">'+
      btn("plan-resize","Порция","quiet") +btn("plan-drop","Убрать","quiet")+btn("plan-consume","Съедено","btn")+'</div></article>').join("")+
      '<div class="actions">'+btn("plan-catalog","Из каталога","primary")+btn("plan-custom","Своё блюдо","btn")+'</div></section>'+
      '<section class="card"><form id="plan-advice" class="form"><div><p class="eyebrow">Идеи для меню</p><h2>Что можно съесть?</h2></div><label>Пожелания<textarea name="question" maxlength="1000" placeholder="Например: лёгкий ужин с рыбой">'+h(request)+'</textarea></label><div><button class="btn" type="submit" '+(adviceFlight?'disabled':'')+'>'+(adviceFlight?'Codex подбирает…':'Спросить Codex')+'</button></div><p class="errorline" role="alert"></p></form><div id="plan-options" aria-live="polite">'+adviceArea()+'</div></section></div></div>');
  }
  function custom(i=null){
    const basis=i?.base_qty ?? 100;
    modalOpen('<form class="form" id="plan-custom-form" data-id="'+key()+'"><h2>Гипотетическое блюдо</h2>'+
      field("name","Название",i?.name??"","text",'required maxlength="180"')+
      '<div class="grid">'+field("basis","Показатели за",basis,"number",'min="0.001" step="any" max="999999" required')+
      '<label>Единица<select name="unit">'+Object.entries(units).map(([k,l])=>'<option value="'+k+'" '+(k===(i?.unit??"g")?'selected':'')+'>'+l+'</option>').join("")+'</select></label></div>'+
      '<div class="grid">'+ks.map(k=>field(k,labels[k]+", "+unit(k),i?.nutrients?.[k]??"","number",'min="0" step="any" max="999999" placeholder="Неизвестно"')).join("")+'</div>'+
      field("quantity","Количество в плане",basis,"text",'data-replace-amount inputmode="decimal" required')+
      preview+'<small>Значения для своего блюда будут отмечены как приблизительные.</small>'+formend("Добавить в план")+'</form>');
    portionDetail(box.querySelector("form"),null);
  }
  async function search(input) {
    const results=input.parentNode.querySelector("#plan-foods"), q=input.value;
    const r=await api("/api/foods?scope=active&limit=25&q="+encodeURIComponent(q));
    if(!input.isConnected||input.value!==q) return;
    results.innerHTML=r.items.map(f=>btn("plan-food",'<span class="portion-picker-name">'+h(f.name)+'<small class="miniText">'+portionSummary(f)+'</small>'+readings(f,initialQuantity(f),ks.filter(k=>k!=="kcal"))+'</span>',"historyrow between",'data-id="'+h(f.id)+'"')).join("")||'<p class="miniText">Ничего не найдено.</p>';
  }
  async function mutate(url,method,body) {
    if(mutation)return;
    const day=view.day,token=sequence;
    if(day!==clockSnapshot().day){modal.close();return load();}
    // Keep a global in-flight gate; on navigation load waits for this write.
    mutation=api(path(day)+url,method,body);
    try {
      const result=await mutation;
      revision++; advice=null;
      if(valid(day,token)) {view=result; if(modal.open)modal.close();draw();}
    } finally {mutation=null;}
  }
  async function action(b) {
    const a=b.dataset.action,i=at(b.closest("[data-plan-item]")?.dataset.planItem);
    if(!active()||!view||view.day!==clockSnapshot().day){if(modal.open)modal.close();return load();}
    if(a==="plan-catalog"){
      modalOpen('<div class="form"><h2>Блюдо из каталога</h2><input id="plan-search" type="search" aria-label="Найти блюдо" placeholder="Название или синоним"><div id="plan-foods" class="list"></div>'+btn("close","Закрыть","quiet")+'</div>');
      const input=box.querySelector("#plan-search");
      let debounce;
      input.oninput=()=>{clearTimeout(debounce);debounce=setTimeout(()=>search(input).catch(e=>toast(e.message)),160);};
      return search(input);
    }
    if(a==="plan-food"){
      const before=box.querySelector("#plan-search"), f=await api("/api/food/"+encodeURIComponent(b.dataset.id));
      if(!before?.isConnected||!modal.open||!active())return;
      modalOpen('<form class="form" id="plan-food-form" data-food="'+h(f.id)+'" data-id="'+key()+'"><h2>'+h(f.name)+'</h2>'+portionFields(f)+preview+formend("Добавить в план")+'</form>');
      portionDetail(box.querySelector("form"),f);
    }
    if(a==="plan-custom")custom();
    if(a==="plan-suggest"&&advice)custom(advice.options[Number(b.dataset.index)]);
    if(a==="plan-resize"&&i){modalOpen('<form class="form" id="plan-size-form" data-id="'+h(i.id)+'"><h2>'+h(i.name)+'</h2>'+quantityField(i.unit,i.quantity)+preview+formend("Изменить порцию")+'</form>');
      portionDetail(box.querySelector("form"),i);
    }
    if(a==="plan-drop"&&i)return mutate("/items/"+i.id,"DELETE");
    if(a==="plan-consume"&&i)modalOpen('<form class="form" id="plan-eaten" data-qty="'+h(i.quantity)+'" data-id="'+h(i.id)+'"><h2>Записать в дневник?</h2><p>'+h(i.name)+' · '+qname(i)+'</p>'+readings(i,i.quantity)+'<small>Порция перейдёт из плана в съеденное.'+(!i.food_id?' Для блюда будет сохранена карточка.':'')+'</small>'+formend("Записать")+'</form>');
  }
  async function submit(form) {
    const f=new FormData(form);
    if(!active()||view?.day!==clockSnapshot().day){if(modal.open)modal.close();return load();}
    if(form.id==="plan-food-form")return mutate("/items","POST",{id:form.dataset.id,food_id:form.dataset.food,quantity:readQuantity(form)});
    if(form.id==="plan-custom-form"){
      const nu=Object.fromEntries(ks.map(k=>[k,f.get(k)===""?null:Number(f.get(k))]));
      return mutate("/items","POST",{id:form.dataset.id,quantity:readQuantity(form),custom:{name:f.get("name"),base_qty:Number(f.get("basis")),unit:f.get("unit"),nutrients:nu}});
    }
    if(form.id==="plan-size-form")return mutate("/items/"+form.dataset.id,"PUT",{quantity:readQuantity(form)});
    if(form.id==="plan-eaten")return mutate("/items/"+form.dataset.id+"/consume","POST",{instant:clockSnapshot().instant,expected_quantity:Number(form.dataset.qty)});
    if(form.id==="plan-advice"){
      if(adviceFlight)return;
      const day=view.day,rev=revision;request=f.get("question");
      adviceFlight=api(path(day)+"/advice","POST",{question:request});const button=form.querySelector("button");
      button.disabled=true;button.textContent="Codex подбирает…";form.querySelector(".errorline").textContent="";
      try {
        const result=await adviceFlight;
        if(day===clockSnapshot().day&&rev===revision){advice=result;if(active()&&document.querySelector("#plan-options"))document.querySelector("#plan-options").innerHTML=adviceArea();}
      } catch(e){if(active())toast(e.message); else throw e;}
      finally {adviceFlight=null;const current=document.querySelector("#plan-advice button");if(current){current.disabled=false;current.textContent="Спросить Codex";}}
    }
  }
  function clock(){
    if(!active())return;
    if(view && view.day!==clockSnapshot().day){if(modal.open)modal.close();return load().catch(e=>toast(e.message));}
    const area=document.querySelector("#plan-metrics");if(area)area.innerHTML=metrics();
  }
  return {load,action,submit,clock,remember(text){request=text;}};
}
