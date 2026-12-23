import { loadMessages, t } from "/static/js/i18n.js";

await loadMessages("en");

const ICONS = {
  plus: '<path d="M12 5v14M5 12h14"/>',
  grip: '<circle cx="9" cy="5" r="1"/><circle cx="15" cy="5" r="1"/><circle cx="9" cy="12" r="1"/><circle cx="15" cy="12" r="1"/><circle cx="9" cy="19" r="1"/><circle cx="15" cy="19" r="1"/>',
  ellipsis: '<circle cx="5" cy="12" r="1"/><circle cx="12" cy="12" r="1"/><circle cx="19" cy="12" r="1"/>',
  comment: '<path d="M21 11.5a8.5 8.5 0 0 1-12.5 7.5L3 21l2-5.2A8.5 8.5 0 1 1 21 11.5Z"/>',
  up: '<path d="M12 19V5"/><path d="m6 11 6-6 6 6"/>',
  down: '<path d="m6 9 6 6 6-6"/>',
  copy: '<rect x="8" y="8" width="12" height="12" rx="2"/><path d="M16 8V6a2 2 0 0 0-2-2H6a2 2 0 0 0-2 2v8a2 2 0 0 0 2 2h2"/>',
  trash: '<path d="M3 6h18"/><path d="M8 6V4h8v2"/><path d="M19 6l-1 14H6L5 6"/><path d="M10 11v5M14 11v5"/>',
  file: '<path d="M6 3h8l4 4v14H6z"/><path d="M14 3v4h4"/>',
  image: '<rect x="3" y="4" width="18" height="16" rx="2"/><circle cx="8.5" cy="9.5" r="1.5"/><path d="m21 15-5-5L5 20"/>',
  link: '<path d="M10 13a5 5 0 0 0 7.5.5l3-3a5 5 0 0 0-7-7l-1.7 1.7"/><path d="M14 11a5 5 0 0 0-7.5-.5l-3 3a5 5 0 0 0 7 7l1.7-1.7"/>',
  download: '<path d="M12 3v12"/><path d="m7 10 5 5 5-5"/><path d="M5 21h14"/>',
  grid: '<rect x="3" y="3" width="7" height="7" rx="1.5"/><rect x="14" y="3" width="7" height="7" rx="1.5"/><rect x="3" y="14" width="7" height="7" rx="1.5"/><rect x="14" y="14" width="7" height="7" rx="1.5"/>',
  note: '<path d="M6 3h9l3 3v15H6z"/><path d="M9 8h6M9 12h6M9 16h4"/>',
};

function iconSvg(name, size = 16) {
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  svg.setAttribute("width", String(size));
  svg.setAttribute("height", String(size));
  svg.setAttribute("viewBox", "0 0 24 24");
  svg.setAttribute("fill", "none");
  svg.setAttribute("stroke", "currentColor");
  svg.setAttribute("stroke-width", "1.75");
  svg.setAttribute("stroke-linecap", "round");
  svg.setAttribute("stroke-linejoin", "round");
  svg.setAttribute("aria-hidden", "true");
  svg.setAttribute("focusable", "false");
  svg.innerHTML = ICONS[name] || ICONS.grid;
  return svg;
}

function parseJson(value, fallback) {
  try {
    const parsed = JSON.parse(value || "");
    return parsed ?? fallback;
  } catch (error) {
    return fallback;
  }
}

function bindEditor(editor) {
  if (editor.dataset.bound === "true") return;
  editor.dataset.bound = "true";
  const canWrite = editor.dataset.canWrite === "1";
  const appId = editor.dataset.apiApp;
  const csrf = editor.querySelector("[data-block-csrf]")?.value || editor.dataset.csrf || "";
  const containerType = editor.dataset.containerType;
  const containerId = editor.dataset.containerId;
  const basePath = `/blocks/${encodeURIComponent(containerType)}/${encodeURIComponent(containerId)}`;
  const list = editor.querySelector("[data-block-list]");
  const statusNode = editor.querySelector("[data-block-status]");
  const emptyNode = editor.querySelector("[data-block-empty]");
  const slashMenu = editor.querySelector("[data-slash-menu]");
  const picker = editor.querySelector("[data-page-picker]");
  const delay = new Map();
  let dragId = null;
  let slashItem = null;
  let slashIndex = 0;
  let pickerItem = null;

  const announce = (message) => {
    if (statusNode) statusNode.textContent = message;
  };

  const emit = (name, detail = {}) => {
    editor.dispatchEvent(new CustomEvent(name, {
      bubbles: true,
      detail: { appId, containerType, containerId, ...detail },
    }));
  };

  async function request(method, path, body) {
    const response = await fetch(`/api/v1/apps/${appId}${path}`, {
      method,
      headers: {
        "Content-Type": "application/json",
        "X-CSRF-Token": csrf,
      },
      body: body === undefined ? undefined : JSON.stringify(body),
    });
    const payload = await response.json().catch(() => ({}));
    if (!response.ok) {
      throw new Error(payload?.error?.message || t("blocks.request_failed"));
    }
    return payload;
  }

  const blockItems = () => Array.from(list.querySelectorAll(":scope > [data-block-id]"));
  const blockIds = () => blockItems().map((item) => item.dataset.blockId);
  const itemById = (id) => blockItems().find((item) => item.dataset.blockId === id) || null;
  const contentFor = (item) => item.querySelector("[data-block-text]");

  const draftWriting = { current: false };

  function syncEmpty() {
    const hasBlocks = blockItems().length > 0;
    if (emptyNode) emptyNode.hidden = hasBlocks;
    if (hasBlocks) {
      list.querySelector("[data-block-draft]")?.remove();
      return;
    }
    if (!canWrite || list.querySelector("[data-block-draft]")) return;
    const draft = document.createElement("article");
    draft.className = "kb-block kb-block-draft";
    draft.dataset.blockDraft = "";
    draft.setAttribute("role", "listitem");
    const gutter = document.createElement("div");
    gutter.className = "kb-block-gutter";
    const body = document.createElement("div");
    body.className = "kb-block-body";
    const content = document.createElement("div");
    content.className = "kb-block-content";
    content.dataset.blockDraftText = "";
    content.contentEditable = "true";
    content.setAttribute("role", "textbox");
    content.setAttribute("aria-multiline", "true");
    content.setAttribute("aria-label", t("blocks.empty_placeholder"));
    content.dataset.placeholder = t("blocks.empty_placeholder");
    content.dataset.empty = "true";
    body.append(content);
    draft.append(gutter, body);
    list.append(draft);
  }

  function focusContent(item, atEnd = true) {
    const content = contentFor(item);
    if (!content) return;
    content.focus();
    const range = document.createRange();
    range.selectNodeContents(content);
    range.collapse(!atEnd);
    const selection = window.getSelection();
    if (selection) {
      selection.removeAllRanges();
      selection.addRange(range);
    }
  }

  function closeBlockMenus(except = null) {
    for (const menu of list.querySelectorAll(".kb-block-menu")) {
      if (menu !== except) {
        menu.hidden = true;
        menu.parentElement?.querySelector("[data-block-menu]")?.setAttribute("aria-expanded", "false");
      }
    }
  }

  function hideSlash() {
    if (slashMenu) slashMenu.hidden = true;
    for (const node of editor.querySelectorAll(".is-slash-open")) node.classList.remove("is-slash-open");
    if (slashMenu) {
      for (const option of slashMenu.querySelectorAll("[data-slash-type]")) {
        option.setAttribute("aria-selected", "false");
      }
    }
    slashItem = null;
    slashIndex = 0;
  }

  function visibleSlashOptions() {
    if (!slashMenu) return [];
    return Array.from(slashMenu.querySelectorAll("[data-slash-type]")).filter(
      (option) => !option.hidden,
    );
  }

  function selectSlash(index) {
    const options = visibleSlashOptions();
    if (!options.length) {
      slashIndex = 0;
      return;
    }
    slashIndex = (index + options.length) % options.length;
    options.forEach((option, position) => {
      const selected = position === slashIndex;
      option.setAttribute("aria-selected", String(selected));
      option.classList.toggle("is-active", selected);
    });
  }

  function filterSlash(query) {
    if (!slashMenu) return;
    const needle = query.trim().toLowerCase();
    let shown = 0;
    for (const option of slashMenu.querySelectorAll("[data-slash-type]")) {
      const label = (option.dataset.slashLabel || "").toLowerCase();
      const type = (option.dataset.slashType || "").toLowerCase();
      option.hidden = Boolean(needle && !label.includes(needle) && !type.includes(needle));
      if (!option.hidden) shown += 1;
    }
    const empty = slashMenu.querySelector("[data-slash-empty]");
    if (empty) empty.hidden = shown > 0;
    selectSlash(0);
  }

  function positionPopover(node, item) {
    if (!node || !item) return;
    const editorRect = editor.getBoundingClientRect();
    const itemRect = item.getBoundingClientRect();
    const top = itemRect.bottom - editorRect.top + 6;
    const left = Math.max(0, Math.min(itemRect.left - editorRect.left + 36, editor.clientWidth - 260));
    node.style.left = `${left}px`;
    node.style.top = `${top}px`;
  }

  function openSlashFor(item, query) {
    if (!slashMenu || !canWrite) return;
    slashItem = item;
    slashMenu.hidden = false;
    const content = contentFor(item);
    if (content) content.classList.add("is-slash-open");
    positionPopover(slashMenu, item);
    filterSlash(query);
  }

  function hidePicker() {
    if (picker) picker.hidden = true;
    pickerItem = null;
  }

  function openPickerFor(item) {
    if (!picker) return;
    hideSlash();
    pickerItem = item;
    picker.hidden = false;
    const filter = picker.querySelector("[data-page-picker-filter]");
    if (filter) filter.value = "";
    for (const result of picker.querySelectorAll("[data-page-id]")) result.hidden = false;
    positionPopover(picker, item);
    filter?.focus();
  }

  function closePopovers() {
    hideSlash();
    hidePicker();
    closeBlockMenus();
  }

  async function reorderBlocks() {
    if (!blockIds().length) return;
    await request("POST", `${basePath}/reorder`, { block_ids: blockIds() });
  }

  function buttonIcon(name, size = 18) {
    const button = document.createElement("button");
    button.type = "button";
    button.className = "icon-button";
    button.append(iconSvg(name, size));
    return button;
  }

  function contentElement(block) {
    const content = document.createElement("div");
    content.className = `kb-block-content${block.type === "code" ? " kb-code" : ""}`;
    content.dataset.blockText = "";
    content.contentEditable = canWrite ? "true" : "false";
    content.setAttribute("role", "textbox");
    content.setAttribute("aria-multiline", "true");
    content.setAttribute("aria-label", t("blocks.type_label", "{type} block", { type: String(block.type).replace(/_/g, " ") }));
    content.spellcheck = block.type !== "code";
    const placeholders = {
      paragraph: t("blocks.placeholder_paragraph"),
      heading: t("blocks.placeholder_heading"),
      task: t("blocks.placeholder_todo"),
      bulleted_list_item: t("blocks.placeholder_list"),
      numbered_list_item: t("blocks.placeholder_list"),
      quote: t("blocks.placeholder_quote"),
      callout: t("blocks.placeholder_callout"),
      code: t("blocks.placeholder_code"),
    };
    content.dataset.placeholder = placeholders[block.type] || t("blocks.placeholder_default");
    content.textContent = block.text || "";
    content.dataset.empty = block.text ? "false" : "true";
    return content;
  }

  function buildBlockItem(block, display = {}) {
    const properties = block.properties && typeof block.properties === "object" ? block.properties : {};
    const article = document.createElement("article");
    article.className = `kb-block kb-block-${block.type}`;
    if (block.type === "heading") article.classList.add(`kb-heading-${properties.level || 1}`);
    article.dataset.blockId = block.id;
    article.dataset.blockType = block.type;
    article.dataset.blockProperties = JSON.stringify(properties);
    article.dataset.blockDisplay = JSON.stringify(display || {});
    article.setAttribute("role", "listitem");

    const gutter = document.createElement("div");
    gutter.className = "kb-block-gutter";
    if (canWrite) {
      const insert = buttonIcon("plus", 18);
      insert.dataset.blockInsert = block.id;
      insert.setAttribute("aria-label", t("blocks.insert_below"));
      insert.title = t("blocks.insert_below");
      const handle = buttonIcon("grip", 18);
      handle.classList.add("kb-block-handle");
      handle.dataset.blockHandle = block.id;
      handle.draggable = true;
      handle.setAttribute("aria-label", t("blocks.drag"));
      handle.title = t("blocks.drag_title");
      gutter.append(insert, handle);
    }

    const body = document.createElement("div");
    body.className = "kb-block-body";
    if (block.type === "divider") {
      const divider = document.createElement("div");
      divider.className = "kb-divider";
      divider.setAttribute("role", "separator");
      body.append(divider);
    } else if (block.type === "page_link") {
      const linkBox = document.createElement("div");
      linkBox.className = "kb-page-link";
      if (display.missing) {
        linkBox.classList.add("kb-page-link-missing");
        linkBox.dataset.blockLinkMissing = "";
        linkBox.textContent = t("blocks.missing_page");
      } else if (display.url) {
        const anchor = document.createElement("a");
        anchor.href = display.url;
        anchor.textContent = display.title || display.page_id || "";
        linkBox.append(anchor);
      } else {
        linkBox.textContent = properties.page_id || "";
      }
      body.append(linkBox);
    } else if (block.type === "file" || block.type === "image") {
      if (display.missing) {
        const missing = document.createElement("div");
        missing.className = "kb-file-block kb-file-missing";
        missing.dataset.blockFileMissing = "";
        missing.textContent = t("blocks.missing_file");
        body.append(missing);
      } else if (block.type === "image" && display.is_image) {
        const figure = document.createElement("figure");
        figure.className = "kb-image";
        const img = document.createElement("img");
        img.src = display.url || "";
        img.alt = display.filename || t("blocks.image");
        img.loading = "lazy";
        const caption = document.createElement("figcaption");
        const anchor = document.createElement("a");
        anchor.href = display.url || "";
        anchor.dataset.blockFileLink = "";
        anchor.textContent = display.filename || t("blocks.download");
        caption.append(anchor);
        figure.append(img, caption);
        body.append(figure);
      } else {
        const fileBox = document.createElement("div");
        fileBox.className = "kb-file-block";
        const name = document.createElement("span");
        name.dataset.blockFileName = "";
        name.textContent = display.filename || properties.file_id || "";
        const anchor = document.createElement("a");
        anchor.href = display.url || `/api/v1/apps/${appId}/files/${properties.file_id || ""}`;
        anchor.dataset.blockFileLink = "";
        anchor.textContent = t("blocks.download");
        fileBox.append(name, anchor);
        body.append(fileBox);
      }
    } else {
      if (block.type === "task") {
        const checkbox = document.createElement("input");
        checkbox.type = "checkbox";
        checkbox.className = "kb-todo";
        checkbox.dataset.blockTask = "";
        checkbox.checked = Boolean(properties.checked);
        checkbox.disabled = !canWrite;
        checkbox.setAttribute("aria-label", t("blocks.todo_done"));
        body.append(checkbox);
      } else if (block.type === "bulleted_list_item") {
        const marker = document.createElement("span");
        marker.className = "kb-list-marker";
        marker.setAttribute("aria-hidden", "true");
        marker.textContent = "•";
        body.append(marker);
      } else if (block.type === "numbered_list_item") {
        const marker = document.createElement("span");
        marker.className = "kb-list-marker";
        marker.setAttribute("aria-hidden", "true");
        marker.textContent = "1.";
        body.append(marker);
      }
      body.append(contentElement(block));
    }

    const aside = document.createElement("div");
    aside.className = "kb-block-aside";
    if (editor.dataset.blockComments === "1") {
      const comment = buttonIcon("comment", 18);
      comment.classList.add("block-comment-button");
      comment.dataset.blockComment = block.id;
      comment.setAttribute("aria-label", t("blocks.comment_button"));
      comment.title = t("blocks.comment_button");
      comment.setAttribute("aria-expanded", "false");
      aside.append(comment);
    }
    if (canWrite) {
      const menuButton = buttonIcon("ellipsis", 18);
      menuButton.dataset.blockMenu = "";
      menuButton.setAttribute("aria-label", t("blocks.actions"));
      menuButton.setAttribute("aria-haspopup", "menu");
      menuButton.setAttribute("aria-expanded", "false");
      menuButton.title = t("blocks.actions");
      const menu = document.createElement("div");
      menu.className = "kb-block-menu";
      menu.setAttribute("role", "menu");
      menu.hidden = true;
      const turn = document.createElement("details");
      turn.className = "kb-block-submenu";
      const turnSummary = document.createElement("summary");
      turnSummary.append(iconSvg("layers", 14));
      const turnLabel = document.createElement("span");
      turnLabel.textContent = t("blocks.turn_into");
      turnSummary.append(turnLabel);
      const turnMenu = document.createElement("div");
      turnMenu.className = "kb-block-submenu-menu";
      const turnOptions = [
        ["paragraph", {}, t("blocks.paragraph")],
        ["heading", { level: 1 }, `${t("blocks.heading")} 1`],
        ["heading", { level: 2 }, `${t("blocks.heading")} 2`],
        ["heading", { level: 3 }, `${t("blocks.heading")} 3`],
        ["bulleted_list_item", {}, t("blocks.bulleted")],
        ["numbered_list_item", {}, t("blocks.numbered")],
        ["task", { checked: false }, t("blocks.todo")],
        ["quote", {}, t("blocks.quote")],
        ["code", { language: "" }, t("blocks.code")],
        ["callout", {}, t("blocks.callout")],
        ["divider", {}, t("blocks.divider")],
      ];
      for (const [type, props, label] of turnOptions) {
        const option = document.createElement("button");
        option.type = "button";
        option.setAttribute("role", "menuitem");
        option.dataset.blockTurnType = type;
        option.dataset.turnProperties = JSON.stringify(props);
        option.textContent = label;
        turnMenu.append(option);
      }
      turn.append(turnSummary, turnMenu);
      menu.append(turn);
      for (const [action, iconName, label] of [
        ["up", "up", t("blocks.move_up_item")],
        ["down", "down", t("blocks.move_down_item")],
        ["duplicate", "copy", t("blocks.duplicate_item")],
        ["delete", "trash", t("blocks.delete_item")],
      ]) {
        const button = document.createElement("button");
        button.type = "button";
        button.setAttribute("role", "menuitem");
        button.dataset.blockAction = action;
        button.append(iconSvg(iconName, 14));
        const span = document.createElement("span");
        span.textContent = label;
        button.append(span);
        menu.append(button);
      }
      aside.append(menuButton, menu);
    }

    article.append(gutter, body, aside);
    return article;
  }

  function replaceItem(item, block, display = {}) {
    const next = buildBlockItem(block, display);
    item.replaceWith(next);
    syncEmpty();
    emit("blocks:updated", { block, element: next });
    return next;
  }

  async function saveText(item) {
    if (!canWrite) return;
    const content = contentFor(item);
    if (!content) return;
    try {
      const payload = await request("PATCH", `/blocks/item/${item.dataset.blockId}`, {
        text: content.innerText,
      });
      if (payload?.data?.block) {
        item.dataset.blockProperties = JSON.stringify(payload.data.block.properties || {});
        emit("blocks:updated", { block: payload.data.block, element: item });
      }
    } catch (error) {
      announce(error.message);
    }
  }

  function scheduleSave(item) {
    if (!canWrite) return;
    const id = item.dataset.blockId;
    window.clearTimeout(delay.get(id));
    delay.set(id, window.setTimeout(() => saveText(item), 500));
  }

  function flushSave(item) {
    if (!canWrite) return;
    const id = item.dataset.blockId;
    if (!delay.has(id)) return;
    window.clearTimeout(delay.get(id));
    delay.delete(id);
    saveText(item);
  }

  async function moveItem(item, direction) {
    const sibling = direction === "up" ? item.previousElementSibling : item.nextElementSibling;
    if (!sibling) return;
    if (direction === "up") list.insertBefore(item, sibling);
    else list.insertBefore(sibling, item);
    try {
      await reorderBlocks();
      emit("blocks:reordered", { blockIds: blockIds() });
      announce(t("blocks.reordered"));
      focusContent(item);
    } catch (error) {
      if (direction === "up") list.insertBefore(sibling, item);
      else list.insertBefore(item, sibling);
      announce(error.message);
    }
  }

  async function createBlock(payload, afterItem = null, display = {}) {
    const created = await request("POST", basePath, payload);
    const block = created.data.block;
    const element = buildBlockItem(block, display);
    if (afterItem && afterItem.parentElement === list) {
      list.insertBefore(element, afterItem.nextSibling);
    } else {
      list.append(element);
    }
    syncEmpty();
    try {
      await reorderBlocks();
    } catch (error) {
      announce(error.message);
    }
    if (contentFor(element)) focusContent(element);
    else element.querySelector("[data-block-file-link], [data-block-page-link] a, [data-block-menu]")?.focus();
    emit("blocks:created", { block, element });
    return element;
  }

  async function deleteItem(item) {
    const blockId = item.dataset.blockId;
    const block = { id: blockId, type: item.dataset.blockType };
    await request("DELETE", `/blocks/item/${blockId}`);
    item.remove();
    syncEmpty();
    emit("blocks:deleted", { block });
    announce(t("blocks.deleted"));
  }

  async function duplicateItem(item) {
    const type = item.dataset.blockType;
    const properties = parseJson(item.dataset.blockProperties, {});
    const display = parseJson(item.dataset.blockDisplay, {});
    const content = contentFor(item);
    const text = content ? content.innerText : "";
    await createBlock({ type, text, properties }, item, display);
    announce(t("blocks.duplicated"));
  }

  async function applySlash(item, option) {
    const type = option.dataset.slashType;
    const level = Number(option.dataset.slashLevel || 0);
    hideSlash();
    if (type === "page_link") {
      openPickerFor(item);
      return;
    }
    if (type === "file" || type === "image") {
      uploadIntoItem(item, type);
      return;
    }
    let properties = {};
    if (type === "heading") properties = { level: level || 1 };
    if (type === "task") properties = { checked: false };
    try {
      const payload = await request("PATCH", `/blocks/item/${item.dataset.blockId}`, {
        type,
        text: "",
        properties,
      });
      const next = replaceItem(item, payload.data.block, {});
      if (type === "divider") {
        await createBlock({ type: "paragraph", text: "", properties: {} }, next);
      } else {
        focusContent(next);
      }
      announce(t("blocks.updated"));
    } catch (error) {
      announce(error.message);
    }
  }

  function uploadIntoItem(item, type) {
    const input = document.createElement("input");
    input.type = "file";
    input.accept = type === "image" ? "image/*" : "";
    input.hidden = true;
    editor.append(input);
    input.addEventListener("change", async () => {
      const file = input.files?.[0];
      input.remove();
      if (!file) return;
      announce(t("blocks.uploading"));
      try {
        const data = new FormData();
        data.append("file", file);
        const upload = await fetch(`/api/v1/apps/${appId}/files`, {
          method: "POST",
          headers: { "X-CSRF-Token": csrf },
          body: data,
        });
        const uploaded = await upload.json().catch(() => ({}));
        if (!upload.ok) throw new Error(uploaded?.error?.message || t("blocks.upload_failed"));
        const fileRecord = uploaded.data.file;
        const payload = await request("PATCH", `/blocks/item/${item.dataset.blockId}`, {
          type,
          text: "",
          properties: { file_id: fileRecord.id },
        });
        const display = {
          missing: false,
          file_id: fileRecord.id,
          filename: fileRecord.filename,
          is_image: String(fileRecord.content_type || "").startsWith("image/"),
          url: `/api/v1/apps/${appId}/files/${fileRecord.id}`,
        };
        replaceItem(item, payload.data.block, display);
        announce(t("blocks.file_added"));
      } catch (error) {
        announce(error.message);
      }
    });
    input.click();
  }

  async function applyPageLink(option) {
    if (!pickerItem) return;
    const item = pickerItem;
    const pageId = option.dataset.pageId;
    const display = {
      missing: false,
      page_id: pageId,
      title: option.dataset.pageTitle || "",
      url: option.dataset.pageUrl || "",
    };
    hidePicker();
    try {
      const payload = await request("PATCH", `/blocks/item/${item.dataset.blockId}`, {
        type: "page_link",
        text: "",
        properties: { page_id: pageId },
      });
      replaceItem(item, payload.data.block, display);
      announce(t("blocks.page_link_added"));
    } catch (error) {
      announce(error.message);
    }
  }

  const markdownShortcuts = new Map([
    ["#", { type: "heading", properties: { level: 1 } }],
    ["##", { type: "heading", properties: { level: 2 } }],
    ["###", { type: "heading", properties: { level: 3 } }],
    ["-", { type: "bulleted_list_item", properties: {} }],
    ["*", { type: "bulleted_list_item", properties: {} }],
    ["1.", { type: "numbered_list_item", properties: {} }],
    ["[ ]", { type: "task", properties: { checked: false } }],
    ["[x]", { type: "task", properties: { checked: true } }],
    [">", { type: "quote", properties: {} }],
  ]);

  async function applyMarkdown(item, shortcut) {
    try {
      const payload = await request("PATCH", `/blocks/item/${item.dataset.blockId}`, {
        type: shortcut.type,
        text: "",
        properties: shortcut.properties,
      });
      const next = replaceItem(item, payload.data.block, {});
      focusContent(next);
      announce(t("blocks.updated"));
    } catch (error) {
      announce(error.message);
    }
  }

  async function handleEnter(item, content, event) {
    event.preventDefault();
    const type = item.dataset.blockType;
    if (type === "code") {
      document.execCommand("insertLineBreak");
      return;
    }
    const text = content.innerText;
    if (!text.trim() && ["bulleted_list_item", "numbered_list_item", "task"].includes(type)) {
      try {
        const payload = await request("PATCH", `/blocks/item/${item.dataset.blockId}`, {
          type: "paragraph",
          text: "",
          properties: {},
        });
        const next = replaceItem(item, payload.data.block, {});
        focusContent(next);
      } catch (error) {
        announce(error.message);
      }
      return;
    }
    const nextType = ["bulleted_list_item", "numbered_list_item", "task"].includes(type)
      ? type
      : "paragraph";
    const properties = nextType === "task" ? { checked: false } : {};
    try {
      await createBlock({ type: nextType, text: "", properties }, item, {});
      announce(t("blocks.saved"));
    } catch (error) {
      announce(error.message);
    }
  }

  async function handleBlockAction(item, action) {
    closeBlockMenus();
    try {
      if (action === "up" || action === "down") {
        await moveItem(item, action);
      } else if (action === "duplicate") {
        await duplicateItem(item);
      } else if (action === "delete") {
        await deleteItem(item);
      }
    } catch (error) {
      announce(error.message);
    }
  }

  editor.addEventListener("click", async (event) => {
    const item = event.target.closest("[data-block-id]");
    const commentButton = event.target.closest("[data-block-comment]");
    if (commentButton) {
      event.preventDefault();
      editor.dispatchEvent(
        new CustomEvent("blocks:comment", {
          bubbles: true,
          detail: { blockId: commentButton.dataset.blockComment, button: commentButton },
        }),
      );
      return;
    }
    if (!canWrite) return;
    if (event.target.closest("[data-block-add]")) {
      try {
        await createBlock({ type: "paragraph", text: "", properties: {} });
        announce(t("blocks.saved"));
      } catch (error) {
        announce(error.message);
      }
      return;
    }
    if (event.target.closest("[data-slash-type]")) {
      const option = event.target.closest("[data-slash-type]");
      if (slashItem) applySlash(slashItem, option);
      return;
    }
    if (event.target.closest("[data-page-id]")) {
      applyPageLink(event.target.closest("[data-page-id]"));
      return;
    }
    if (event.target.closest("[data-page-picker-cancel]")) {
      hidePicker();
      if (slashItem) focusContent(slashItem);
      return;
    }
    if (!item) return;
    try {
      if (event.target.closest("[data-block-insert]")) {
        const next = await createBlock({ type: "paragraph", text: "", properties: {} }, item, {});
        openSlashFor(next, "");
        announce(t("blocks.saved"));
      } else if (event.target.closest("[data-block-turn-type]")) {
        const turn = event.target.closest("[data-block-turn-type]");
        if (!item) return;
        let properties = {};
        try {
          properties = JSON.parse(turn.dataset.turnProperties || "{}");
        } catch (error) {
          properties = {};
        }
        const payload = await request("PATCH", `/blocks/item/${item.dataset.blockId}`, {
          type: turn.dataset.blockTurnType,
          properties,
        });
        const next = replaceItem(item, payload.data.block, parseJson(item.dataset.blockDisplay, {}));
        closeBlockMenus();
        focusContent(next);
        announce(t("blocks.updated"));
      } else if (event.target.closest("[data-block-menu]")) {
        const button = event.target.closest("[data-block-menu]");
        const menu = button.parentElement.querySelector(".kb-block-menu");
        const open = !menu.hidden;
        closeBlockMenus(menu);
        menu.hidden = open;
        button.setAttribute("aria-expanded", String(!open));
      } else if (event.target.closest("[data-block-action]")) {
        await handleBlockAction(item, event.target.closest("[data-block-action]").dataset.blockAction);
      }
    } catch (error) {
      announce(error.message);
    }
  });

  editor.addEventListener("change", async (event) => {
    if (!canWrite) return;
    const item = event.target.closest("[data-block-id]");
    if (!item) return;
    if (event.target.matches("[data-block-task]")) {
      try {
        const payload = await request("PATCH", `/blocks/item/${item.dataset.blockId}`, {
          properties: { checked: event.target.checked },
        });
        item.dataset.blockProperties = JSON.stringify(payload.data.block.properties || {});
        emit("blocks:task-toggled", {
          block: payload.data.block,
          element: item,
          checked: event.target.checked,
        });
        announce(t("blocks.saved"));
      } catch (error) {
        announce(error.message);
      }
    }
  });

  editor.addEventListener("input", (event) => {
    const draftText = event.target.closest?.("[data-block-draft-text]");
    if (draftText) {
      const raw = draftText.innerText || "";
      draftText.dataset.empty = raw.length ? "false" : "true";
      if (!canWrite || draftWriting.current || !raw.trim()) return;
      draftWriting.current = true;
      const slash = raw.startsWith("/");
      if (slash) {
        draftText.textContent = "";
        draftText.dataset.empty = "true";
        draftText.classList.add("is-slash-open");
      }
      (async () => {
        try {
          const element = await createBlock(
            { type: "paragraph", text: slash ? "" : raw, properties: {} },
            null,
            {},
          );
          if (slash) openSlashFor(element, raw.slice(1));
          else focusContent(element);
          announce(t("blocks.saved"));
        } catch (error) {
          announce(error.message);
        } finally {
          draftWriting.current = false;
        }
      })();
      return;
    }
    const content = event.target.closest?.("[data-block-text]");
    if (!content) return;
    const item = content.closest("[data-block-id]");
    if (!item) return;
    const text = content.innerText;
    if (canWrite && slashItem === item && content.classList.contains("is-slash-open")) {
      const query = text.startsWith("/") ? text.slice(1) : text;
      content.textContent = "";
      content.dataset.empty = "true";
      filterSlash(query);
      return;
    }
    content.dataset.empty = text.length ? "false" : "true";
    if (canWrite && text.startsWith("/")) {
      content.textContent = "";
      content.dataset.empty = "true";
      openSlashFor(item, text.slice(1));
      scheduleSave(item);
    } else {
      content.classList.remove("is-slash-open");
      if (slashItem === item) hideSlash();
      scheduleSave(item);
    }
  });

  editor.addEventListener("blur", (event) => {
    const content = event.target.closest?.("[data-block-text]");
    if (!content) return;
    const item = content.closest("[data-block-id]");
    if (item) flushSave(item);
  }, true);

  editor.addEventListener("keydown", async (event) => {
    const draftText = event.target.closest?.("[data-block-draft-text]");
    if (draftText && canWrite) {
      if (event.key === "Enter" && !event.shiftKey && !event.isComposing) {
        event.preventDefault();
        if (draftWriting.current) return;
        draftWriting.current = true;
        try {
          await createBlock({ type: "paragraph", text: "", properties: {} }, null, {});
          announce(t("blocks.saved"));
        } catch (error) {
          announce(error.message);
        } finally {
          draftWriting.current = false;
        }
      }
      return;
    }
    const content = event.target.closest?.("[data-block-text]");
    if (!content) return;
    const item = content.closest("[data-block-id]");
    if (!item || !canWrite) return;
    if (event.key === "Backspace" && !slashMenu?.contains?.(event.target)) {
      const selection = window.getSelection();
      const atStart = selection?.isCollapsed && selection.anchorOffset === 0;
      if (atStart) {
        const text = content.innerText;
        const previous = item.previousElementSibling;
        if (!text && previous?.dataset.blockId && contentFor(previous)) {
          event.preventDefault();
          try {
            await deleteItem(item);
            focusContent(previous);
          } catch (error) {
            announce(error.message);
          }
          return;
        }
        if (text && previous?.dataset.blockId && contentFor(previous)) {
          event.preventDefault();
          const previousContent = contentFor(previous);
          const merged = `${previousContent.innerText}${text}`;
          try {
            await request("PATCH", `/blocks/item/${previous.dataset.blockId}`, { text: merged });
            await request("DELETE", `/blocks/item/${item.dataset.blockId}`);
            previousContent.innerText = merged;
            previousContent.dataset.empty = merged ? "false" : "true";
            item.remove();
            syncEmpty();
            focusContent(previous);
            announce(t("blocks.saved"));
          } catch (error) {
            announce(error.message);
          }
          return;
        }
      }
    }
    if (event.altKey && ["ArrowUp", "ArrowDown"].includes(event.key)) {
      event.preventDefault();
      await moveItem(item, event.key === "ArrowUp" ? "up" : "down");
      return;
    }
    if (slashMenu && !slashMenu.hidden && slashItem === item) {
      if (event.key === "ArrowDown") {
        event.preventDefault();
        selectSlash(slashIndex + 1);
        return;
      }
      if (event.key === "ArrowUp") {
        event.preventDefault();
        selectSlash(slashIndex - 1);
        return;
      }
      if (event.key === "Enter") {
        event.preventDefault();
        const options = visibleSlashOptions();
        if (options[slashIndex]) applySlash(item, options[slashIndex]);
        return;
      }
      if (event.key === "Escape") {
        event.preventDefault();
        hideSlash();
        return;
      }
    }
    if (event.key === " " && !event.shiftKey && !event.isComposing) {
      const shortcut = markdownShortcuts.get(content.innerText.trim());
      if (shortcut) {
        event.preventDefault();
        await applyMarkdown(item, shortcut);
        return;
      }
    }
    if (event.key === "Enter" && !event.shiftKey && !event.isComposing) {
      await handleEnter(item, content, event);
    }
  });

  if (slashMenu) {
    slashMenu.addEventListener("mousedown", (event) => event.preventDefault());
  }
  if (picker) {
    picker.addEventListener("keydown", (event) => {
      if (event.key === "Escape") {
        event.preventDefault();
        const item = pickerItem;
        hidePicker();
        if (item) focusContent(item);
      }
    });
    picker.addEventListener("input", (event) => {
      if (!event.target.matches("[data-page-picker-filter]")) return;
      const query = event.target.value.trim().toLowerCase();
      for (const result of picker.querySelectorAll("[data-page-id]")) {
        result.hidden = Boolean(query) && !(result.dataset.pageTitle || "").toLowerCase().includes(query);
      }
    });
  }

  list.addEventListener("dragstart", (event) => {
    if (!canWrite || !event.target.closest("[data-block-handle]")) return;
    const handle = event.target.closest("[data-block-handle]");
    const item = handle.closest("[data-block-id]");
    if (!item) return;
    dragId = item.dataset.blockId;
    item.classList.add("is-dragging");
    event.dataTransfer.effectAllowed = "move";
    event.dataTransfer?.setData("text/plain", dragId);
  });
  list.addEventListener("dragover", (event) => {
    if (!dragId) return;
    const target = event.target.closest("[data-block-id]");
    if (!target) return;
    event.preventDefault();
    event.dataTransfer.dropEffect = "move";
    for (const item of blockItems()) {
      item.classList.remove("is-drop-before", "is-drop-after");
    }
    const rect = target.getBoundingClientRect();
    target.classList.add(event.clientY > rect.top + rect.height / 2 ? "is-drop-after" : "is-drop-before");
  });
  list.addEventListener("drop", async (event) => {
    if (!dragId) return;
    const target = event.target.closest("[data-block-id]");
    if (!target) return;
    event.preventDefault();
    const dragging = itemById(dragId);
    if (!dragging) return;
    const rect = target.getBoundingClientRect();
    const after = event.clientY > rect.top + rect.height / 2;
    if (dragging === target) {
      dragging.classList.remove("is-dragging");
      return;
    }
    list.insertBefore(dragging, after ? target.nextSibling : target);
    dragId = null;
    for (const item of blockItems()) item.classList.remove("is-dragging", "is-drop-before", "is-drop-after");
    try {
      await reorderBlocks();
      focusContent(dragging);
      announce(t("blocks.reordered"));
    } catch (error) {
      announce(error.message);
    }
  });
  list.addEventListener("dragend", () => {
    dragId = null;
    for (const item of blockItems()) item.classList.remove("is-dragging", "is-drop-before", "is-drop-after");
  });

  document.addEventListener("click", (event) => {
    if (!editor.contains(event.target)) {
      closePopovers();
      return;
    }
    if (!event.target.closest("[data-block-menu]") && !event.target.closest(".kb-block-menu")) {
      closeBlockMenus();
    }
    if (slashMenu && !slashMenu.hidden && !event.target.closest("[data-slash-menu]") && !event.target.closest("[data-block-text]")) {
      hideSlash();
    }
    if (picker && !picker.hidden && !event.target.closest("[data-page-picker]") && !event.target.closest("[data-slash-menu]")) {
      hidePicker();
    }
  });

  syncEmpty();
}

export function initBlockEditors(root = document) {
  for (const editor of root.querySelectorAll("[data-block-editor]")) bindEditor(editor);
}

document.addEventListener("DOMContentLoaded", () => initBlockEditors());
