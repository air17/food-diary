// The file and preview belong to this dialog only. Nothing is stored in browser storage.
const types = ["image/jpeg", "image/png", "image/webp"];
const limit = 12 * 1024 * 1024;

export function openLabel({ modalOpen, box, modal, csrf, review }) {
  modalOpen(`<form id="labelPhoto" class="form"><h2>Продукт по фото</h2>
    <p class="miniText">Сфотографируй название, таблицу пищевой ценности и вес упаковки или порции. Если название не попало в кадр, напиши его ниже.</p>
    <label>Фото этикетки<input type="file" id="labelFile" accept="image/jpeg,image/png,image/webp"></label>
    <button class="quiet labelcamera" type="button" id="labelCameraButton">Снять на камеру</button><input id="labelCamera" type="file" accept="image/jpeg,image/png,image/webp" capture="environment" hidden>
    <div id="labelPreview" hidden><img alt="Выбранная этикетка"><button type="button" class="quiet">Убрать фото</button></div>
    <label>Комментарий · необязательно<textarea name="note" maxlength="1000" placeholder="Например: натуральный йогурт"></textarea></label>
    <p class="miniText">JPEG, PNG или WebP, до 12 МБ. После нажатия фото и комментарий уйдут в Codex. Сам дневник снимок не хранит.</p>
    <p class="errorline" role="alert"></p><div class="actions"><button type="button" class="quiet" data-action="close">Отмена</button><button type="submit" class="primary" disabled>Распознать</button></div></form>`);
  const form = box.querySelector("#labelPhoto"), normal = form.querySelector("#labelFile"),
    camera = form.querySelector("#labelCamera"), preview = form.querySelector("#labelPreview"),
    submit = form.querySelector("button[type=submit]"), err = form.querySelector(".errorline");
  let file = null, reading = null;
  const abort = new AbortController();
  function clear() {
    if (reading?.readyState === FileReader.LOADING) reading.abort();
    reading = null; file = null;
    preview.hidden = true;
    preview.querySelector("img").removeAttribute("src");
    normal.value = camera.value = "";
    submit.disabled = true;
  }
  function choose(input) {
    const picked = input.files[0];
    if (!picked) return;
    clear(); err.textContent = "";
    if (!types.includes(picked.type) || picked.size > limit || picked.size === 0) {
      err.textContent = "Выбери JPEG, PNG или WebP до 12 МБ."; return;
    }
    file = picked;
    const r = new FileReader(); reading = r;
    r.onload = () => {
      if (!form.isConnected || file !== picked) return;
      preview.querySelector("img").src = r.result;
      preview.hidden = false; submit.disabled = false;
    };
    r.onerror = () => { if (file === picked) { clear(); err.textContent = "Не удалось открыть фото."; } };
    r.readAsDataURL(picked);
  }
  normal.onchange = () => choose(normal);
  camera.onchange = () => choose(camera);
  form.querySelector("#labelCameraButton").onclick = () => camera.click();
  preview.querySelector("button").onclick = clear;
  modal.addEventListener("close", () => { abort.abort(); clear(); }, {once: true});
  form.onsubmit = async ev => {
    ev.preventDefault(); ev.stopPropagation();
    if (!file || submit.disabled || !reading?.result) return;
    submit.disabled = true; normal.disabled = camera.disabled = true;
    preview.querySelector("button").disabled = true;
    submit.textContent = "Распознаю…"; err.textContent = "";
    try {
      const res = await fetch("/api/labels/recognize", {
        method: "POST", credentials: "same-origin", signal: abort.signal,
        headers: {"Content-Type": "application/json", "X-CSRF-Token": csrf},
        body: JSON.stringify({mime: file.type, image: reading.result.split(",")[1], note: form.elements.note.value.trim()})
      });
      const draft = await res.json().catch(() => null);
      if (!res.ok) throw Error(draft?.detail || (res.status === 413 ? "Прокси не пропустил большой снимок. Попробуй обрезать фото." : "Не удалось распознать фото. Попробуй ещё раз."));
      if (form.isConnected && modal.open && !abort.signal.aborted) { clear(); review(draft); }
    } catch (e) {
      if (!abort.signal.aborted && form.isConnected) err.textContent = e.message;
    } finally {
      if (form.isConnected) {
        submit.disabled = !file; normal.disabled = camera.disabled = false;
        preview.querySelector("button").disabled = false; submit.textContent = "Распознать";
      }
    }
  };
}
