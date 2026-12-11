const el = (id) => document.getElementById(id);
const state = { rows: [], scope: "all", selected: null, detail: null, sequence: 0 };
const labels = { all: "全部 Skill", workspace: "工作区", global: "全局" };
const mediaLabels = { image: "图片", audio: "音频", video: "视频", text: "文本" };
const dialog = el("skill-dialog");
const form = el("dialog-form");
let dialogAction;
let dialogBusy = false;
let uploadTarget;
let noticeTimer;

function node(tag, className, text) {
  const element = document.createElement(tag);
  if (className) element.className = className;
  if (text !== undefined) element.textContent = text;
  return element;
}

function action(text, theme, handler) {
  const button = node("button", `button ${theme}`, text);
  button.type = "button";
  button.addEventListener("click", handler);
  return button;
}

function announce(text, error = false) {
  const message = el("message");
  message.hidden = false;
  message.classList.toggle("error", error);
  message.textContent = text;
  clearTimeout(noticeTimer);
  if (!error) noticeTimer = setTimeout(() => { message.hidden = true; }, 4500);
}

async function request(url, { method = "GET", body } = {}) {
  const headers = {};
  if (method !== "GET") headers["X-MiniAgent-Web"] = "1";
  if (body && !(body instanceof FormData)) {
    headers["Content-Type"] = "application/json";
    body = JSON.stringify(body);
  }
  const response = await fetch(url, { method, headers, body, cache: "no-store" });
  if (!response.ok) {
    const data = await response.json().catch(() => ({}));
    const reason = Array.isArray(data.detail) ? data.detail.map((entry) => entry.msg).join("。") : data.detail;
    throw new Error(reason || `请求失败（HTTP ${response.status}）。`);
  }
  return response.status === 204 ? null : response.json();
}

const key = (skill) => `${skill.scope}:${skill.name}`;
const skillUrl = (skill) => `/api/skills/${skill.scope}/${encodeURIComponent(skill.name)}`;
const assetUrl = (skill, asset) => `${skillUrl(skill)}/asset?${new URLSearchParams({ asset: asset.name })}`;

function scopeBadge(scope) {
  return node("span", `pill ${scope}`, labels[scope]);
}

function visibleRows() {
  const query = el("search").value.trim().toLocaleLowerCase();
  return state.rows.filter((skill) => (state.scope === "all" || state.scope === skill.scope)
    && [skill.name, skill.description, ...skill.match].some((text) => text.toLocaleLowerCase().includes(query)));
}

function markSelection() {
  for (const button of el("skills").querySelectorAll("button")) {
    if (button.dataset.key === state.selected) button.setAttribute("aria-current", "true");
    else button.removeAttribute("aria-current");
  }
}

function renderList(rows) {
  const list = el("skills");
  list.replaceChildren();
  if (!rows.length) list.append(node("p", "empty", el("search").value.trim() ? "没有找到符合条件的 Skill。" : "此范围内还没有 Skill。"));
  for (const skill of rows) {
    const button = node("button", "skill-row");
    button.type = "button";
    button.dataset.key = key(skill);
    const bar = node("div", "bar");
    bar.append(node("span", "skill-name", skill.name), scopeBadge(skill.scope));
    button.append(bar, node("p", "", skill.description));
    button.addEventListener("click", () => selectSkill(skill));
    list.append(button);
  }
  markSelection();
}

function updateScope() {
  for (const button of el("scopes").querySelectorAll("button")) {
    button.setAttribute("aria-pressed", String(button.dataset.scope === state.scope));
    button.querySelector("span").textContent = button.dataset.scope === "all" ? state.rows.length
      : state.rows.filter((skill) => skill.scope === button.dataset.scope).length;
  }
  el("catalog-title").textContent = labels[state.scope];
}

async function loadCatalog(preferred = state.selected) {
  const refresh = el("refresh");
  refresh.disabled = true;
  try {
    const library = await request("/api/library");
    state.rows = library.skills.sort((a, b) => a.name.localeCompare(b.name) || b.scope.localeCompare(a.scope));
    const workspace = el("workspace-name");
    workspace.textContent = library.workspace.replace(/[\\/]+$/, "").split(/[\\/]/).at(-1) || library.workspace;
    workspace.title = library.workspace;
    updateScope();
    const rows = visibleRows();
    renderList(rows);
    const next = rows.find((skill) => key(skill) === preferred)
      || (!preferred && rows.find((skill) => skill.name === "screenshot-review")) || rows[0];
    await selectSkill(next);
  } catch (error) {
    if (!state.rows.length) {
      el("skills").replaceChildren(node("p", "empty", "无法读取目录。可以点击刷新重试。"));
      el("detail").setAttribute("aria-busy", "false");
      el("detail").replaceChildren(node("p", "empty", "Skill 库暂时无法访问。"));
    }
    announce(error.message, true);
  } finally {
    refresh.disabled = false;
  }
}

async function selectSkill(skill) {
  const sequence = ++state.sequence;
  state.selected = skill ? key(skill) : null;
  state.detail = null;
  markSelection();
  const detail = el("detail");
  detail.setAttribute("aria-busy", String(Boolean(skill)));
  detail.replaceChildren(node("p", "empty", skill ? "正在读取 Skill 详情…" : "选择一个 Skill 查看指令和素材。"));
  if (!skill) return;
  try {
    const value = await request(skillUrl(skill));
    if (sequence !== state.sequence) return;
    state.detail = value;
    renderDetail(value);
  } catch (error) {
    if (sequence !== state.sequence) return;
    detail.replaceChildren(node("p", "empty", error.message));
  } finally {
    if (sequence === state.sequence) detail.setAttribute("aria-busy", "false");
  }
}

function showVisibleRows() {
  const rows = visibleRows();
  renderList(rows);
  if (!rows.some((skill) => key(skill) === state.selected)) selectSkill(rows[0]);
}

function block(title) {
  const section = node("section", "detail-block");
  section.append(node("h3", "", title));
  return section;
}

function renderDetail(skill) {
  const header = node("header", "detail-header");
  const title = node("div");
  title.append(scopeBadge(skill.scope), node("h2", "", skill.name), node("p", "", skill.description));
  const commands = node("div", "actions");
  commands.append(action("编辑", "small", () => openEditor(skill)),
    action("删除", "quiet danger small", () => confirmDelete(`删除 ${skill.name} 及其附件？`, skillUrl(skill), null)));
  header.append(title, commands);

  const instructions = block("Skill 指令");
  instructions.append(node("pre", "", skill.body));
  const matches = block("匹配短语");
  const keywords = node("div", "keywords");
  if (!skill.match.length) keywords.append(node("p", "hint", "未配置匹配短语。可用 Skill 名称显式选择。"));
  for (const phrase of skill.match) keywords.append(node("span", "keyword", phrase));
  matches.append(keywords);

  const attachments = node("section", "detail-block");
  const bar = node("div", "bar");
  bar.append(node("h3", "", `自带素材 (${skill.assets.length})`), action("添加素材", "small", () => {
    uploadTarget = skill;
    el("asset-files").click();
  }));
  attachments.append(bar);
  if (skill.assets.length) {
    const assets = node("div", "assets");
    for (const item of skill.assets) assets.append(assetCard(skill, item));
    attachments.append(assets);
  } else {
    attachments.append(node("p", "hint", "可添加图片、音频、视频和文本。再次上传同名文件可替换。"));
  }
  el("detail").replaceChildren(header, instructions, matches, attachments);
}

function assetCard(skill, asset) {
  const kind = asset.mime.split("/")[0];
  const url = assetUrl(skill, asset);
  const card = node("article", "asset");
  const caption = node("div", "asset-caption");
  const size = asset.size < 1024 ? `${asset.size} B` : `${(asset.size / 1024).toFixed(1)} KB`;
  caption.append(node("strong", "", asset.name), node("span", "asset-meta", `${mediaLabels[kind]} · ${size}`));
  card.append(caption);
  if (kind === "text") {
    const preview = node("details", "asset-text");
    const text = node("pre", "", "正在读取…");
    preview.append(node("summary", "", "预览文本"), text);
    preview.addEventListener("toggle", async () => {
      try {
        const response = await fetch(url);
        if (!response.ok) throw new Error();
        text.textContent = await response.text();
      } catch {
        text.textContent = "无法读取文本。";
      }
    }, { once: true });
    card.append(preview);
  } else {
    const preview = node(kind === "image" ? "img" : kind);
    if (kind === "image") preview.alt = asset.name;
    else {
      preview.controls = true;
      preview.preload = "metadata";
      preview.setAttribute("aria-label", asset.name);
      if (kind === "video") preview.playsInline = true;
    }
    preview.addEventListener("error", () => preview.replaceWith(node("p", "empty", "浏览器无法预览此文件。")));
    preview.src = url;
    card.append(preview);
  }
  const commands = node("div", "asset-actions");
  const download = node("a", "button quiet small", "下载");
  download.href = url;
  download.download = asset.name.split("/").at(-1);
  const remove = action("移除", "quiet danger small", () => confirmDelete(`移除附件 ${asset.name}？`, url, key(skill)));
  remove.setAttribute("aria-label", `移除 ${asset.name}`);
  commands.append(download, remove);
  card.append(commands);
  return card;
}

function prepareDialog(title, submit, verb, destructive = false) {
  el("dialog-title").textContent = title;
  el("dialog-fields").replaceChildren();
  el("dialog-error").hidden = true;
  el("dialog-submit").textContent = verb;
  el("dialog-submit").className = `button ${destructive ? "destructive" : "primary"}`;
  dialogAction = submit;
}

function insertFields(template) {
  el("dialog-fields").append(el(template).content.cloneNode(true));
}

function selectSavingScope() {
  insertFields("scope-field");
  form.elements.namedItem("scope").value = state.scope === "global" ? "global" : "workspace";
}

function openEditor(skill) {
  prepareDialog(skill ? "编辑 Skill" : "新建 Skill", async (values) => {
    const body = { description: values.get("description").trim(), body: values.get("body"),
      match: values.get("match").split(/\r?\n/).map((item) => item.trim()).filter(Boolean) };
    const saved = skill ? await request(skillUrl(skill), { method: "PUT", body })
      : await request(`/api/skills/${values.get("scope")}`, { method: "POST", body: { ...body, name: values.get("name").trim() } });
    return { preferred: key(saved), show: !skill, notice: skill ? "已保存修改。" : "已新建 Skill。" };
  }, "保存");
  if (!skill) selectSavingScope();
  insertFields("skill-fields");
  if (skill) {
    for (const field of ["name", "description", "body", "match"]) {
      form.elements.namedItem(field).value = field === "match" ? skill.match.join("\n") : skill[field];
    }
    form.elements.namedItem("name").readOnly = true;
  }
  dialog.showModal();
}

function openImport() {
  prepareDialog("导入 SKILL.md", async (values) => {
    const body = new FormData();
    body.append("markdown", values.get("markdown"));
    for (const file of form.elements.namedItem("assets").files) body.append("assets", file);
    const saved = await request(`/api/import/${values.get("scope")}`, { method: "POST", body });
    return { preferred: key(saved), show: true, notice: "已导入 Skill。" };
  }, "导入");
  selectSavingScope();
  insertFields("import-fields");
  dialog.showModal();
}

function confirmDelete(question, url, preferred) {
  prepareDialog("确认删除", async () => {
    await request(url, { method: "DELETE" });
    return { preferred, notice: preferred ? "已移除素材。" : "已删除 Skill。" };
  }, "删除", true);
  el("dialog-fields").append(node("p", "", question));
  dialog.showModal();
  el("dialog-cancel").focus();
}

async function uploadFiles(event) {
  const files = Array.from(event.target.files);
  const skill = uploadTarget;
  event.target.value = "";
  if (!files.length || !skill) return;
  const body = new FormData();
  for (const file of files) body.append("assets", file);
  try {
    await request(`${skillUrl(skill)}/asset`, { method: "POST", body });
    announce("已保存素材。同名文件已替换。");
    if (state.selected === key(skill)) await selectSkill(skill);
  } catch (error) {
    announce(error.message, true);
  }
}

form.addEventListener("submit", async (event) => {
  event.preventDefault();
  if (dialogBusy) return;
  dialogBusy = true;
  const buttons = [el("dialog-submit"), el("dialog-close"), el("dialog-cancel")];
  for (const button of buttons) button.disabled = true;
  el("dialog-error").hidden = true;
  try {
    const result = await dialogAction(new FormData(form));
    dialog.close();
    announce(result.notice);
    if (result.show) {
      el("search").value = "";
      if (state.scope !== "all") state.scope = result.preferred.split(":")[0];
    }
    await loadCatalog(result.preferred);
  } catch (error) {
    const message = el("dialog-error");
    message.hidden = false;
    message.textContent = error.message;
  } finally {
    dialogBusy = false;
    for (const button of buttons) button.disabled = false;
  }
});

dialog.addEventListener("cancel", (event) => { if (dialogBusy) event.preventDefault(); });
el("dialog-cancel").addEventListener("click", () => dialog.close());
el("dialog-close").addEventListener("click", () => dialog.close());
el("open-create").addEventListener("click", () => openEditor());
el("open-import").addEventListener("click", openImport);
el("asset-files").addEventListener("change", uploadFiles);
el("refresh").addEventListener("click", () => loadCatalog());
el("search").addEventListener("input", showVisibleRows);
el("scopes").addEventListener("click", (event) => {
  const button = event.target.closest("button[data-scope]");
  if (!button) return;
  state.scope = button.dataset.scope;
  updateScope();
  showVisibleRows();
});
loadCatalog();
