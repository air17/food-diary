import assert from "node:assert/strict";
import fs from "node:fs";
import vm from "node:vm";
const events={},seen=[],messages=[],id="a".repeat(32);
let offline=false,revoked=false;
const self={location:{origin:"https://food.test"},addEventListener:(name,fn)=>events[name]=fn,
  registration:{showNotification:(title,opts)=>messages.push([title,opts])},
  clients:{matchAll:async()=>[],openWindow:async url=>seen.push(url)}};
const fetch=async (url,opt={})=>{
  seen.push([url,opt]);if(offline)throw Error();
  return {ok:!revoked,status:revoked?401:200,json:async()=>url.endsWith("session")?{csrf:"test"}:{id}};
};
vm.runInNewContext(fs.readFileSync("portion/web/pwa/worker.js","utf8"),{self,fetch,URL,encodeURIComponent});
async function fire(name,body={}){let done;events[name]({...body,waitUntil:p=>done=p});await done;}
await fire("push");assert.equal(messages[0][1].data.id,id);
assert.equal(messages[0][1].actions[0].action,"snooze");
const notification={data:{id},close(){}};
await fire("notificationclick",{notification,action:"snooze"});
assert.equal(seen.at(-1)[0],"/api/reminders/"+id+"/snooze");
assert.equal(seen.at(-1)[1].headers["X-CSRF-Token"],"test");
await fire("notificationclick",{notification,action:""});assert.equal(seen.at(-1),"/#reminder="+id);
offline=true;await fire("notificationclick",{notification,action:"snooze"});
assert.equal(messages.at(-1)[0],"Не удалось отложить");
offline=false;revoked=true;const count=messages.length;await fire("push");assert.equal(messages.length,count);
