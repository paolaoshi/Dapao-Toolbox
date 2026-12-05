import { app } from "../../scripts/app.js";

function button(label, action) {
    const b = document.createElement("button");
    b.type = "button";
    b.textContent = label;
    b.onclick = action;
    return b;
}

function openOptions(node, catalog, stack) {
    const saved = node.widgets.find(w => w.name === "selection");
    const count = node.widgets.find(w => w.name === "count");
    const selected = JSON.parse(saved.value || "{}");
    const dialog = document.createElement("dialog");
    dialog.className = "dapao-photo-dialog";
    const css = document.createElement("style");
    css.textContent = `
    .dapao-photo-dialog{box-sizing:border-box;width:min(760px,92vw);max-height:84vh;overflow:auto;background:#182129;color:#e5edf2;border:1px solid #506273;border-radius:12px;padding:0;font:15px system-ui;color-scheme:dark}
    .dapao-photo-dialog::backdrop{background:#05080bb0}
    .dapao-photo-dialog header,.dapao-photo-dialog footer{position:sticky;background:#202e38;padding:14px 20px;z-index:1}
    .dapao-photo-dialog header{top:0}.dapao-photo-dialog footer{bottom:0;display:flex;justify-content:flex-end;gap:10px}
    .dapao-photo-dialog fieldset{margin:12px 20px;border:1px solid #43525d;border-radius:8px;padding:8px}
    .dapao-photo-dialog legend{font-weight:650;padding:0 6px}.dapao-photo-dialog label{display:inline-flex;align-items:center;gap:4px;margin:4px 6px;cursor:pointer}
    .dapao-photo-dialog label:has(input:checked){color:#83d8ff}
    .dapao-photo-dialog button,.dapao-photo-dialog select{background:#344958;color:#f0f5f8;border:1px solid #637885;border-radius:5px;padding:5px 11px}
    .dapao-photo-dialog small{color:#bdccd6;font-weight:400}`;
    const header = document.createElement("header");
    header.textContent = "拍摄选项 · 留空的栏目由 AI 搭配";
    dialog.append(css, header);

    const refs = (node.properties.photoReferenceIds || []).map(id => node.graph?.getNodeById(id));
    const makeSelect = (label, values, current) => {
        const wrap = document.createElement("label");
        const select = document.createElement("select");
        for (const [value, text] of values) select.add(new Option(text, value));
        select.value = String(current);
        wrap.append(label, select);
        return [wrap, select];
    };
    const settings = document.createElement("fieldset");
    const [countLabel, photos] = makeSelect("出图张数", Array.from({length:13}, (_, i) => [i, i ? String(i) : "自动覆盖所选项"]), count.value);
    let refSelect;
    if (refs.length && refs.every(Boolean)) {
        const activeCount = refs.filter(n => n.mode === 0).length;
        const labels = Array.from({length:refs.length + 1}, (_, i) =>
            [i, i === 0 ? "纯文字" : i === 1 ? "仅主图" : "主图 + " + (i - 1) + " 张辅助图"]);
        const [label, select] = makeSelect("参考图数量", labels, activeCount);
        settings.append(label);
        refSelect = select;
    }
    settings.append(countLabel);
    dialog.append(settings);
    const directions = [];
    for (const {id, label} of node.properties.photoOutputRoutes || []) {
        const target = node.graph?.getNodeById(id);
        if (!target) continue;
        const input = document.createElement("input");
        input.type = "checkbox";
        input.checked = target.mode === 0;
        directions.push({target, input, label});
    }
    const apply = button("应用", () => {
        saved.value = JSON.stringify(selected);
        count.value = Number(photos.value);
        if (refSelect) {
            const active = Number(refSelect.value);
            refs.forEach((n,i) => { n.mode = i < active ? 0 : 4; });
            const gate = node.graph?.getNodeById(node.properties.photoAuxGate);
            const toggle = gate?.widgets?.find(w => w.name === "value");
            if (toggle) toggle.value = active > 1;
        }
        for (const {target, input} of directions) target.mode = input.checked ? 0 : 2;
        node.graph?.change();
        node.setDirtyCanvas(true,true);
        dialog.close();
    });
    if (directions.length) {
        const field = document.createElement("fieldset");
        const title = document.createElement("legend");
        title.textContent = "最终出图方向 · 至少选一项";
        field.append(title);
        const update = () => { apply.disabled = !directions.some(item => item.input.checked); };
        for (const {input, label} of directions) {
            const wrap = document.createElement("label");
            wrap.append(input, label);
            input.onchange = update;
            field.append(wrap);
        }
        update();
        dialog.append(field);
    }
    for (const [key, values] of Object.entries(catalog)) {
        const field = document.createElement("fieldset");
        const title = document.createElement("legend");
        const hint = document.createElement("small");
        hint.textContent = stack.includes(key) ? "  ·  可叠加" : "  ·  多选分张";
        title.append(key, hint);
        field.append(title);
        for (const value of values) {
            const input = document.createElement("input");
            input.type = "checkbox";
            input.className = "photo-attribute";
            input.checked = selected[key]?.includes(value) || false;
            input.onchange = () => {
                const list = new Set(selected[key] || []);
                if (input.checked) list.add(value);
                else list.delete(value);
                if (list.size) selected[key] = [...list];
                else delete selected[key];
            };
            const label = document.createElement("label");
            label.append(input, value);
            field.append(label);
        }
        dialog.append(field);
    }
    const footer = document.createElement("footer");
    footer.append(button("全部自动", () => {
        for (const key of Object.keys(selected)) delete selected[key];
        dialog.querySelectorAll(".photo-attribute").forEach(box => { box.checked = false; });
    }), button("取消", () => dialog.close()), apply);
    dialog.append(footer);
    dialog.addEventListener("close", () => dialog.remove(), {once:true});
    document.body.append(dialog);
    dialog.showModal();
}

app.registerExtension({
    name: "Dapao.PortraitPhotoOptions",
    async beforeRegisterNodeDef(type, data) {
        if (data.name !== "DapaoPortraitPhotoOptions") return;
        const serialize = type.prototype.onSerialize;
        type.prototype.onSerialize = function(record) {
            serialize?.call(this, record);
            record.widgets_values = ["selection", "count"].map(name => this.widgets.find(w => w.name === name).value);
        };
        const original = type.prototype.onNodeCreated;
        type.prototype.onNodeCreated = function(...args) {
            const result = original?.apply(this, args);
            const schema = data.input.required.selection[1];
            const saved = this.widgets.find(w => w.name === "selection");
            this.widgets.find(w => w.name === "count").label = "出图张数 · 0 为自动";
            saved.type = "hidden";
            saved.computeSize = () => [0, -4];
            this.addWidget("button", "参考图数量与拍摄多选…", null, () => openOptions(this, schema.photo_catalog, schema.photo_stack), {serialize:false});
            this.addWidget("button", "无限画布 ↗", null, () => window.open("https://paopao.dapaoai.com/", "_blank", "noopener,noreferrer"), {serialize:false});
            return result;
        };
    },
});
