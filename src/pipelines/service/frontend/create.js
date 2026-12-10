import "./app.js?v=timeout-cancel";
import { editAdImages, generateAd, retryDelay } from "./api.js?v=timeout-cancel";
import { chatTitle, listChats, loadChat, renameChat, saveChat } from "./chats.js?v=timeout-cancel";
import { getPublishDraft, restorePublishDraft, setApiResults } from "./publish.js?v=export-selection-tooltip";
import { describeResultImages } from "./result-images.js";

const MAX_PHOTO_BYTES = 10 * 1024 * 1024;
const MAX_PROMPT_LENGTH = 200;
const PHOTO_TYPES = ["image/jpeg", "image/png"];
const previewMode = new URLSearchParams(location.search).get("preview");
const previewFirstResult = ["first-result", "edit-history", "generating", "editing", "edit-failure", "chat-title"].includes(previewMode);

const form = document.querySelector("#create-form");
const photoInput = document.querySelector("#photo");
const photoDrop = document.querySelector("#photo-drop");
const photoPreview = document.querySelector("#photo-preview");
const photoImage = document.querySelector("#photo-image");
const photoName = document.querySelector("#photo-name");
const photoError = document.querySelector("#photo-error");
const photoHelp = document.querySelector("#photo-help");
const photoHelpToggle = photoHelp.querySelector("summary");
const prompt = document.querySelector("#prompt");
const promptCount = document.querySelector("#prompt-count");
const imagePromptSummary = document.querySelector("#image-prompt-summary");

let photoHelpOpenedByHover = false;
photoHelpToggle.addEventListener("pointerenter", (event) => {
  if (event.pointerType === "mouse" && !photoHelp.open) {
    photoHelpOpenedByHover = true;
    photoHelp.open = true;
  }
});
photoHelp.addEventListener("pointerleave", () => {
  if (photoHelpOpenedByHover) photoHelp.open = false;
  photoHelpOpenedByHover = false;
});
photoHelpToggle.addEventListener("click", (event) => {
  if (photoHelpOpenedByHover) {
    event.preventDefault();
    photoHelpOpenedByHover = false;
  }
});
photoHelp.addEventListener("keydown", (event) => {
  if (event.key !== "Escape" || !photoHelp.open) return;
  photoHelp.open = false;
  photoHelpOpenedByHover = false;
  photoHelpToggle.focus();
});

let selectedPhoto = null;
let savedPhoto = null;
let previewUrl = "";

// 첨부 파일의 개수와 형식, 크기를 검사해 오류 문구를 반환합니다.
function photoValidationMessage(files) {
  if (files.length !== 1) return "사진을 한 장만 첨부해 주세요.";
  const [file] = files;
  if (!PHOTO_TYPES.includes(file.type)) return "JPG 또는 PNG 사진을 선택해 주세요.";
  if (file.size > MAX_PHOTO_BYTES) return "10 MiB 이하의 사진을 선택해 주세요.";
  return "";
}

// 첨부 오류 문구와 입력창의 접근성 상태를 갱신합니다.
function showPhotoError(message) {
  photoError.textContent = message;
  photoInput.setAttribute("aria-invalid", String(Boolean(message)));
}

// 첨부 사진과 미리보기 주소를 정리하고 화면에서 숨깁니다.
function clearPhoto() {
  if (previewUrl) URL.revokeObjectURL(previewUrl);
  previewUrl = "";
  selectedPhoto = null;
  photoImage.removeAttribute("src");
  photoName.textContent = "";
  photoPreview.hidden = true;
}

// 검증한 사진의 미리보기를 표시하고 새 첨부만 저장하도록 예약합니다.
function selectPhoto(files, { restored = false } = {}) {
  const message = photoValidationMessage(files);
  showPhotoError(message);
  if (message) return;

  clearPhoto();
  [selectedPhoto] = files;
  previewUrl = URL.createObjectURL(selectedPhoto);
  photoImage.src = previewUrl;
  photoName.textContent = selectedPhoto.name;
  photoPreview.hidden = false;
  if (restored) savedPhoto = selectedPhoto;
  else scheduleSave();
}

photoInput.addEventListener("change", () => {
  if (photoInput.files.length) selectPhoto(photoInput.files);
  photoInput.value = "";
});

photoDrop.addEventListener("dragover", (event) => {
  event.preventDefault();
  photoDrop.classList.add("is-dragging");
});
photoDrop.addEventListener("dragleave", (event) => {
  if (!photoDrop.contains(event.relatedTarget)) photoDrop.classList.remove("is-dragging");
});
photoDrop.addEventListener("drop", (event) => {
  event.preventDefault();
  photoDrop.classList.remove("is-dragging");
  selectPhoto(event.dataTransfer.files);
});

document.querySelector("#remove-photo").addEventListener("click", () => {
  clearPhoto();
  showPhotoError("");
  photoInput.focus();
  scheduleSave();
});

photoImage.addEventListener("error", () => {
  if (!previewUrl) return;
  clearPhoto();
  showPhotoError("사진을 열 수 없습니다. 다른 사진을 선택해 주세요.");
});

// 프롬프트 글자 수를 표시하고 입력 제한을 적용합니다.
function validatePrompt(field, counter) {
  const length = Array.from(field.value.trim()).length;
  counter.textContent = `${length} / ${MAX_PROMPT_LENGTH}자`;
  counter.classList.toggle("field-error", length > MAX_PROMPT_LENGTH);
  if (!length && field.required) field.setCustomValidity("네일팁 개수와 가격을 입력해 주세요.");
  else if (length > MAX_PROMPT_LENGTH) field.setCustomValidity("200자까지 입력할 수 있습니다.");
  else field.setCustomValidity("");
}

// 매장 정보 입력값을 확인하고 각 필드의 오류 상태를 갱신합니다.
function validateShopFields() {
  for (const name of ["shop", "instagramId", "businessHours", "booking"]) {
    const field = form.elements.namedItem(name);
    field.value = field.value.trim();
    field.setCustomValidity("");
  }

  const account = form.elements.instagramId;
  if (account.value.startsWith("@")) account.setCustomValidity("@를 빼고 계정명을 입력해 주세요.");

  const booking = form.elements.booking;
  if (booking.value && !/^https?:\/\//i.test(booking.value)) {
    booking.setCustomValidity("http:// 또는 https://로 시작하는 예약 링크를 입력해 주세요.");
  }
}

form.addEventListener("input", (event) => {
  if (event.target === prompt) validatePrompt(prompt, promptCount);
  else event.target.setCustomValidity("");
  scheduleSave();
});

form.addEventListener("submit", (event) => {
  event.preventDefault();
  showPhotoError(selectedPhoto ? "" : "네일 사진을 첨부해 주세요.");
  if (!selectedPhoto) {
    photoInput.focus();
    return;
  }
  validateShopFields();
  validatePrompt(prompt, promptCount);
  if (form.reportValidity()) generateImages();
});

const createTitle = document.querySelector("#create-title");
const resultPanel = document.querySelector("#example-results");
const submittedPhoto = document.querySelector("#submitted-photo");
const resultControls = document.querySelector("#result-controls");
const pendingTurn = document.querySelector("#pending-turn");
const pendingEditRequest = document.querySelector("#pending-edit-request");
const pendingEditPrompt = document.querySelector("#pending-edit-prompt");
const pendingTurnStatus = document.querySelector("#pending-turn-status");

function formatEditPrompt(common, items, images) {
  return [common, ...items.filter((item) => item.prompt).map((item) =>
    `${images[item.index].title} · ${item.prompt}`)].filter(Boolean).join("\n");
}

// 수정 요청에 사용한 직전 버전의 사진을 표시합니다.
function renderRequestThumbnails(container, images) {
  const thumbnails = images.filter((image) => image?.image_url).map((image) => {
    const thumbnail = document.createElement("img");
    thumbnail.className = "submitted-thumbnail";
    thumbnail.src = image.image_url;
    thumbnail.alt = `수정 요청 원본 · ${image.title}`;
    return thumbnail;
  });
  container.replaceChildren(...thumbnails);
}

function showPendingTurn(message, prompt = "", images = [], loading = true) {
  pendingEditPrompt.textContent = prompt;
  pendingEditRequest.hidden = !prompt;
  renderRequestThumbnails(pendingEditRequest.querySelector(".submitted-thumbnails"), images);
  pendingTurn.hidden = false;
  pendingTurnStatus.classList.toggle("is-loading", loading);
  pendingTurnStatus.textContent = message;
  pendingTurn.scrollIntoView({ block: "nearest" });
}

function showSubmittedPhoto() {
  const source = previewFirstResult ? "./assets/photo-guide/correct.jpg" : previewUrl;
  if (source) submittedPhoto.src = source;
  else submittedPhoto.removeAttribute("src");
  submittedPhoto.hidden = !source;
}

function showGenerationProgress() {
  showSubmittedPhoto();
  createTitle.hidden = true;
  form.hidden = true;
  resultControls.hidden = true;
  resultPanel.hidden = false;
  resultPanel.focus();
  showPendingTurn("이미지를 생성하고 있습니다…");
}

function editResultMessage(completed, failed, details = []) {
  const summary = completed ? `수정 완료 ${completed}장` : "수정된 이미지가 없습니다";
  return [failed ? `${summary} · 실패 ${failed}장` : summary, ...details].join("\n");
}
const commonPrompt = document.querySelector("#common-edit-prompt");
const commonPromptCount = document.querySelector("#common-edit-count");
const editDialog = document.querySelector("#image-edit-dialog");
const zoomDialog = document.querySelector("#image-zoom-dialog");
const zoomedResultImage = document.querySelector("#zoomed-result-image");
const editForm = document.querySelector("#image-edit-form");
const imagePrompt = document.querySelector("#image-edit-prompt");
const imagePromptCount = document.querySelector("#image-edit-count");
const selectedImagePreview = document.querySelector("#selected-image-preview");
const editImageZoom = document.querySelector("#toggle-edit-image-zoom");
const selectedImageName = document.querySelector("#selected-image-name");
let activeImageIndex;
let imagePrompts = [];
let apiResults;
const resultTimeline = document.querySelector("#result-timeline");

// 개별 이미지 수정 지시를 공통 입력 영역에서 확인할 수 있게 표시합니다.
function renderImagePromptSummary(images = describeResultImages(apiResults)) {
  const items = images.flatMap((image, index) => {
    const prompt = imagePrompts[index];
    if (!prompt) return [];
    const item = document.createElement("li");
    const text = document.createElement("span");
    const title = document.createElement("strong");
    title.textContent = image.title;
    text.append(title, ` - ${prompt}`);
    const remove = document.createElement("button");
    remove.className = "image-prompt-remove";
    remove.type = "button";
    remove.textContent = "×";
    remove.setAttribute("aria-label", `${image.title} 수정 지시 삭제`);
    remove.addEventListener("click", () => {
      imagePrompts[index] = "";
      failedEdits = [];
      renderImagePromptSummary(images);
      commonPrompt.focus();
      scheduleSave();
    });
    item.append(text, remove);
    return [item];
  });
  imagePromptSummary.replaceChildren(...items);
}

// 서버가 반환한 이미지와 해당 이미지의 수정 버튼을 카드로 만듭니다.
function createResultCard(image, index) {
  const card = document.createElement("figure");
  const visual = document.createElement("div");
  visual.className = `image-placeholder ${image.style}`;
  if (image.image_url) {
    const picture = document.createElement("img");
    picture.src = image.image_url;
    picture.alt = image.title;
    visual.append(picture);

    const zoomButton = document.createElement("button");
    zoomButton.type = "button";
    zoomButton.className = "result-image-zoom";
    zoomButton.setAttribute("aria-label", `${image.title} 확대`);
    zoomButton.addEventListener("click", () => {
      zoomedResultImage.src = picture.src;
      zoomedResultImage.alt = picture.alt;
      zoomDialog.showModal();
    });
    zoomButton.append(visual);
    card.append(zoomButton);
  } else if (previewFirstResult) {
    visual.append(document.createElement("i"));
    visual.setAttribute("aria-hidden", "true");
  }
  const label = document.createElement("figcaption");
  label.textContent = image.title;
  if (!image.image_url) card.append(visual);
  card.append(label);
  if (index === undefined) return card;
  const editor = document.createElement("div");
  editor.className = "result-image-edit";
  editor.innerHTML = '<button class="button button-outline" type="button">이 이미지 수정</button>';
  editor.querySelector("button").dataset.imageEdit = index;
  card.append(editor);
  return card;
}

// 현재 회차의 전체 이미지 목록을 카드로 표시합니다.
function createResultGrid(images, isLatest) {
  const grid = document.createElement("div");
  grid.className = isLatest ? "gallery-grid result-grid" : "gallery-grid result-grid result-grid-history";
  grid.append(...images.map((image, index) => createResultCard(image, isLatest ? index : undefined)));
  return grid;
}

// 첫 생성부터 수정 결과를 순서대로 반영해 회차별 전체 이미지 목록을 표시합니다.
function renderResultTimeline(images, latestEditMessage) {
  const turns = apiResults.edit_turns ?? [];
  const latestTurn = turns.at(-1);
  const currentImages = describeResultImages({ results: apiResults.initial_results ?? apiResults.results });
  const timeline = [createResultGrid(currentImages, turns.length === 0)];

  for (const turn of turns) {
    const request = document.createElement("div");
    request.className = "submitted-request";
    const thumbnails = document.createElement("div");
    thumbnails.className = "submitted-thumbnails";
    renderRequestThumbnails(thumbnails, turn.items.map(({ index }) => currentImages[index]));
    const prompt = document.createElement("p");
    prompt.className = "submitted-prompt";
    prompt.textContent = formatEditPrompt(turn.common_prompt, turn.items, images);
    request.append(thumbnails, prompt);

    const completedItems = turn.items.filter((item) => item.image);
    for (const { index, image } of completedItems) {
      currentImages[index] = { ...currentImages[index], ...image };
    }
    const summary = document.createElement("p");
    summary.className = "result-message";
    summary.textContent = turn === latestTurn && latestEditMessage
      ? latestEditMessage : editResultMessage(completedItems.length, turn.items.length - completedItems.length);
    timeline.push(request, createResultGrid(currentImages, turn === latestTurn), summary);
  }
  resultTimeline.replaceChildren(...timeline);
}

// 결과 카드와 내보내기 목록을 갱신하고 결과 화면을 엽니다.
function showResults(latestEditMessage) {
  showSubmittedPhoto();
  const images = describeResultImages(apiResults);
  const turns = apiResults.edit_turns ?? [];
  const originals = apiResults.initial_results
    ? describeResultImages({ results: apiResults.initial_results }).map((image) =>
      ({ ...image, title: `${image.title} · 첫 생성` }))
    : images;
  const revisions = turns.flatMap((turn, index) =>
    turn.items.filter((item) => item.image).map((item) => ({
      ...images[item.index],
      ...item.image,
      title: `${images[item.index].title} · ${index + 1}차 수정`,
    })));
  setApiResults(apiResults, [...originals, ...revisions]);
  renderResultTimeline(images, latestEditMessage);
  pendingTurn.hidden = true;
  resultControls.hidden = false;
  renderImagePromptSummary(images);
  createTitle.hidden = true;
  form.hidden = true;
  resultPanel.hidden = false;
  resultPanel.focus();
}

commonPrompt.addEventListener("input", () => {
  validatePrompt(commonPrompt, commonPromptCount);
  failedEdits = [];
  scheduleSave();
});
imagePrompt.addEventListener("input", () => validatePrompt(imagePrompt, imagePromptCount));

editImageZoom.addEventListener("click", () => {
  const expanded = editImageZoom.getAttribute("aria-pressed") === "true";
  editImageZoom.setAttribute("aria-pressed", String(!expanded));
});

resultTimeline.addEventListener("click", (event) => {
  const button = event.target.closest("[data-image-edit]");
  if (!button) return;
  const card = button.closest("figure");
  const visual = card.querySelector(".image-placeholder");
  activeImageIndex = Number(button.dataset.imageEdit);
  selectedImageName.textContent = card.querySelector("figcaption").textContent;
  selectedImagePreview.replaceChildren(...Array.from(visual.children, (child) => child.cloneNode(true)));
  selectedImagePreview.className = visual.className;
  editImageZoom.disabled = !selectedImagePreview.querySelector("img");
  editImageZoom.setAttribute("aria-pressed", String(!editImageZoom.disabled));
  imagePrompt.value = imagePrompts[activeImageIndex] ?? "";
  validatePrompt(imagePrompt, imagePromptCount);
  editDialog.showModal();
  imagePrompt.focus();
});

document.querySelector("#cancel-image-edit").addEventListener("click", () => editDialog.close());

const batchStatus = document.querySelector("#batch-edit-status");
const applyEdits = document.querySelector("#apply-edits");
let failedEdits = [];
let editing = false;
let editCooldownUntil = 0;

// 개별 수정 지시를 검증해 초안에 반영하고 저장을 예약합니다.
function saveImagePrompt() {
  if (!imagePrompt.reportValidity()) return false;
  imagePrompts[activeImageIndex] = imagePrompt.value.trim();
  failedEdits = [];
  renderImagePromptSummary();
  scheduleSave();
  return true;
}

// 공통 지시를 받을 네일팁과 개별 지시가 있는 이미지를 모읍니다.
function editTargets() {
  const common = commonPrompt.value.trim();
  return (apiResults?.results ?? []).flatMap((image, index) => {
    const image_prompt = imagePrompts[index] ?? "";
    if (!image_prompt && !(common && image.type === "nail_tip")) return [];
    return [{ index, image_id: image.image_id, image_prompt }];
  });
}

// 이미지 수정 진행 상태에 맞춰 조작 버튼과 입력창을 갱신합니다.
function showEditProgress(busy) {
  editing = busy;
  resultPanel.querySelectorAll("button").forEach((button) => { button.disabled = busy; });
  editForm.querySelectorAll("button").forEach((button) => { button.disabled = busy; });
  commonPrompt.disabled = busy;
  imagePrompt.disabled = busy;
}

// 이미지 수정을 요청하고 성공한 결과와 재시도 대상을 각각 반영합니다.
async function submitImageEdits(targets, common, status) {
  if (editing || Date.now() < editCooldownUntil) return false;
  if (!targets.length) {
    status.textContent = "공통 또는 이미지별 수정 프롬프트를 입력해 주세요.";
    return false;
  }
  if (!apiResults?.session_id || targets.some((target) => !target.image_id)) {
    status.textContent = previewFirstResult ? "미리보기에서는 수정 요청을 보내지 않습니다." : "이미지를 다시 생성한 뒤 수정해 주세요.";
    return false;
  }

  failedEdits = [];
  status.textContent = "";
  const currentImages = describeResultImages(apiResults);
  const request = formatEditPrompt(common, targets.map(({ index, image_prompt }) =>
    ({ index, prompt: image_prompt })), currentImages);
  showPendingTurn(`이미지 ${targets.length}장을 수정하고 있습니다…`, request,
    targets.map(({ index }) => currentImages[index]));
  imagePromptSummary.hidden = true;
  showEditProgress(true);
  try {
    const images = targets.map(({ image_id, image_prompt }) => ({ image_id, image_prompt }));
    const response = await editAdImages(apiResults.session_id, common, images);
    apiResults.initial_results = response.initial_results;
    apiResults.edit_turns = response.edit_turns;
    const byId = new Map(targets.map((target) => [target.image_id, target]));
    for (const item of response.results) {
      const target = byId.get(item.image_id);
      if (item.image) {
        apiResults.results[target.index] = item.image;
        imagePrompts[target.index] = "";
      } else failedEdits.push({ target, message: item.error.message });
    }
    const delay = Math.max(0, ...response.results.map((item) => retryDelay(item.error?.retry_after)));
    if (delay) {
      editCooldownUntil = Date.now() + delay;
      setTimeout(() => showEditProgress(false), delay);
    }
    const completed = targets.length - failedEdits.length;
    if (!failedEdits.length) {
      commonPrompt.value = "";
      validatePrompt(commonPrompt, commonPromptCount);
    }
    const message = editResultMessage(completed, failedEdits.length, failedEdits.map(({ target, message }) =>
      `${currentImages[target.index].title} · ${message}`));
    if (completed) {
      showResults(message);
      resultTimeline.lastElementChild.scrollIntoView({ block: "nearest" });
    } else {
      pendingTurnStatus.textContent = message;
    }
    storeDraft();
    return true;
  } catch (error) {
    pendingTurnStatus.textContent = editResultMessage(0, targets.length, [error.message]);
    if (status === batchStatus && (!error.status || [429, 502, 504].includes(error.status))) {
      failedEdits = targets.map((target) => ({ target }));
    }
    if (error.retryDelay) {
      editCooldownUntil = Date.now() + error.retryDelay;
      setTimeout(() => showEditProgress(false), error.retryDelay);
    }
    return false;
  } finally {
    imagePromptSummary.hidden = false;
    pendingTurnStatus.classList.remove("is-loading");
    if (Date.now() >= editCooldownUntil) showEditProgress(false);
  }
}

applyEdits.addEventListener("click", () => {
  if (!commonPrompt.reportValidity()) return;
  const targets = failedEdits.length ? failedEdits.map(({ target }) => target) : editTargets();
  void submitImageEdits(targets, commonPrompt.value.trim(), batchStatus);
});

editForm.addEventListener("submit", (event) => {
  event.preventDefault();
  if (saveImagePrompt()) editDialog.close();
});

editDialog.addEventListener("cancel", (event) => {
  if (editing) event.preventDefault();
});
editDialog.querySelector(".auth-close").addEventListener("click", (event) => {
  if (editing) event.preventDefault();
});

const generationNotice = document.querySelector("#generation-notice");
const generationAction = generationNotice.querySelector("button");
const storageNotice = document.querySelector("#storage-notice");
const fieldNames = ["shop", "instagramId", "businessHours", "booking", "prompt"];
let retryTimer;
let generationRetryUntil = 0;
let replacePhotoAfterError = false;
let saveTimer;
let pendingSave = Promise.resolve();
let chatId = new URLSearchParams(location.search).get("chat");
const sidebarChatList = document.querySelector("#sidebar-chat-list");
const sidebarChatStatus = document.querySelector("#sidebar-chat-status");
const sidebarShop = document.querySelector("#sidebar-shop");
const submittedPrompt = document.querySelector("#submitted-prompt");
const SIDEBAR_CHAT_LIMIT = 5;
let sidebarChats = [];
let submittedFields;

const sidebarToggle = document.querySelector(".workspace-sidebar-toggle");
const sidebarMenu = sidebarToggle.parentElement;
const compactWorkspace = matchMedia("(max-width: 650px)");
let sidebarPinned = false;

// 좁은 화면에서 마우스로 미리 열거나 버튼으로 열린 상태를 유지합니다.
function setSidebarExpanded(expanded) {
  sidebarToggle.setAttribute("aria-expanded", String(expanded));
}

function closeSidebar() {
  sidebarPinned = false;
  setSidebarExpanded(false);
}

sidebarMenu.addEventListener("pointerenter", (event) => {
  if (compactWorkspace.matches && event.pointerType === "mouse") setSidebarExpanded(true);
});
sidebarMenu.addEventListener("pointerleave", (event) => {
  if (event.pointerType === "mouse" && !sidebarPinned && !sidebarMenu.contains(document.activeElement)) {
    setSidebarExpanded(false);
  }
});
sidebarToggle.addEventListener("click", () => {
  sidebarPinned = !sidebarPinned;
  setSidebarExpanded(sidebarPinned);
});
document.addEventListener("click", (event) => {
  if (!sidebarMenu.contains(event.target)) closeSidebar();
});
document.addEventListener("keydown", (event) => {
  if (event.key !== "Escape" || sidebarToggle.getAttribute("aria-expanded") !== "true") return;
  if (sidebarMenu.contains(document.activeElement)) sidebarToggle.focus();
  closeSidebar();
});
compactWorkspace.addEventListener("change", closeSidebar);

// 전송한 매장 정보와 최초 생성 프롬프트를 표시합니다.
function showSubmittedFields(fields) {
  submittedFields = fields;
  for (const item of sidebarShop.querySelectorAll("[data-shop-field]")) {
    item.textContent = fields[item.dataset.shopField]?.trim() || "—";
  }
  submittedPrompt.textContent = fields.prompt ?? "";
  submittedPrompt.hidden = !submittedPrompt.textContent.trim();
  sidebarShop.hidden = false;
}

const renameDialog = document.querySelector("#rename-chat-dialog");
const renameForm = document.querySelector("#rename-chat-form");
const renameInput = renameForm.elements.title;
const renameError = renameForm.querySelector("[role=status]");
const renameSave = renameForm.querySelector('[type="submit"]');
let renameTarget;
let generating = false;
let savingTitle = false;

// 생성 중에는 목록을 다시 그려도 제목 변경 버튼과 저장을 잠급니다.
function setGenerating(busy) {
  generating = busy;
  renameSave.disabled = busy || savingTitle;
  sidebarChatList.querySelectorAll(".chat-title-edit").forEach((button) => {
    button.disabled = busy;
  });
}

document.querySelector("#cancel-chat-rename").addEventListener("click", () => renameDialog.close());

renameForm.addEventListener("submit", async (event) => {
  event.preventDefault();
  if (generating || savingTitle) return;
  const title = renameInput.value.trim();
  if (!title) {
    renameError.textContent = "채팅 제목을 입력해 주세요.";
    return;
  }
  const chat = renameTarget;
  savingTitle = true;
  renameSave.disabled = true;
  renameError.textContent = "";
  try {
    const result = previewMode === "chat-title" ? { title } : await renameChat(chat.id, title);
    chat.title = result.title;
    renderSidebarChats(sidebarChats);
    renameDialog.close();
  } catch (error) {
    renameError.textContent = error.message;
  } finally {
    savingTitle = false;
    renameSave.disabled = generating;
  }
});

// 채팅 목록에서 현재 작업을 표시하고 기존 복원 경로로 연결합니다.
function renderSidebarChats(chats) {
  sidebarChats = chats;
  const items = chats.slice(0, SIDEBAR_CHAT_LIMIT).map((chat) => {
    const item = document.createElement("li");
    const link = document.createElement("a");
    link.href = `./create.html?chat=${encodeURIComponent(chat.id)}`;
    link.textContent = chatTitle(chat);
    if (chat.id === chatId) link.setAttribute("aria-current", "page");
    const rename = document.createElement("button");
    rename.type = "button";
    rename.className = "chat-title-edit";
    rename.disabled = generating;
    rename.setAttribute("aria-label", `${chatTitle(chat)} 이름 바꾸기`);
    rename.innerHTML = `<svg viewBox="0 0 24 24" aria-hidden="true" fill="none" stroke="currentColor"
      stroke-width="2.8" stroke-linecap="round" stroke-linejoin="round">
      <path d="m14.5 5.5 4 4M4 20l4.5-1 11-11a2.8 2.8 0 0 0-4-4l-11 11L4 20Z"/>
    </svg>`;
    rename.addEventListener("click", () => {
      if (generating || savingTitle) return;
      renameTarget = chat;
      renameInput.value = chatTitle(chat);
      renameError.textContent = "";
      renameDialog.showModal();
      renameInput.select();
    });
    item.append(link, rename);
    return item;
  });
  sidebarChatList.replaceChildren(...items);
  sidebarChatStatus.textContent = chats.length ? "" : "채팅 내역이 없습니다.";
}
let hasResults = false;

// 현재 입력으로 이미지 생성을 요청하고 결과나 재시도 안내를 표시합니다.
async function generateImages() {
  if (Date.now() < generationRetryUntil) return;
  const button = form.querySelector('button[type="submit"]');
  if (button.disabled) return;
  clearTimeout(retryTimer);
  generationNotice.hidden = true;
  const body = new FormData(form);
  showSubmittedFields(Object.fromEntries(fieldNames.map((name) => [name, body.get(name)])));
  clearTimeout(saveTimer);
  saveTimer = undefined;
  chatId ??= crypto.randomUUID();
  body.append("session_id", chatId);
  const photo = selectedPhoto;
  body.append("images", photo);
  button.disabled = true;
  setGenerating(true);
  try {
    showGenerationProgress();
    const generation = pendingSave.then(async () => {
      const result = await generateAd(body);
      if (!result.reused) savedPhoto = photo;
      return result;
    });
    pendingSave = generation.catch(() => {});
    const result = await generation;
    if (result.reused) {
      await restoreChat();
      if (!hasResults) throw new Error("생성 결과를 불러오지 못했습니다. 다시 시도해 주세요.");
      return;
    }
    apiResults = result;
    imagePrompts = apiResults.results.map((_, index) => imagePrompts[index] ?? "");
    failedEdits = [];
    batchStatus.textContent = "";
    hasResults = true;
    showResults();
    storeDraft();
  } catch (error) {
    pendingTurn.hidden = true;
    resultPanel.hidden = true;
    createTitle.hidden = false;
    form.hidden = false;
    scheduleSave();
    generationNotice.querySelector("p").textContent = error.message;
    replacePhotoAfterError = error.status === 413;
    generationAction.textContent = replacePhotoAfterError ? "사진 교체" : "다시 시도";
    generationAction.hidden = false;
    generationAction.disabled = Boolean(error.retryDelay);
    generationNotice.hidden = false;
    if (error.retryDelay) {
      generationRetryUntil = Date.now() + error.retryDelay;
      generationAction.textContent = `다시 시도 (${Math.ceil(error.retryDelay / 1000)}초 후)`;
      retryTimer = setTimeout(() => {
        generationAction.disabled = false;
        generationAction.textContent = "다시 시도";
        button.disabled = false;
      }, error.retryDelay);
    }
  } finally {
    setGenerating(false);
    button.disabled = Date.now() < generationRetryUntil;
    button.textContent = "생성하기";
  }
}

generationAction.addEventListener("click", () => {
  if (replacePhotoAfterError) {
    photoInput.click();
    return;
  }
  form.requestSubmit();
});

// 연속 입력이 멈춘 뒤 한 번만 초안을 저장하도록 예약합니다.
function scheduleSave() {
  clearTimeout(saveTimer);
  saveTimer = setTimeout(storeDraft, 300);
}

// 현재 초안의 스냅샷을 만들고 앞선 저장이 끝난 뒤 서버에 보냅니다.
function storeDraft() {
  clearTimeout(saveTimer);
  saveTimer = undefined;
  if (previewFirstResult) return pendingSave;
  const fields = Object.fromEntries(fieldNames.map((name) => [name, form.elements[name].value]));
  if (!chatId && !selectedPhoto && !Object.values(fields).some((value) => value.trim())) return;

  chatId ??= crypto.randomUUID();
  const chat = {
    id: chatId, fields, photo: selectedPhoto, submittedFields,
    commonPrompt: commonPrompt.value, imagePrompts: (apiResults?.results ?? []).flatMap((image, index) =>
      image.type === "nail_tip" ? [imagePrompts[index] ?? ""] : []),
    priceTablePrompt: imagePrompts[(apiResults?.results ?? []).findIndex((image) => image.type === "price_table")] ?? "",
    publishDraft: getPublishDraft(),
  };
  pendingSave = pendingSave.then(async () => {
    try {
      await saveChat(chat, savedPhoto);
      savedPhoto = chat.photo;
      renderSidebarChats([{ id: chat.id, fields }, ...sidebarChats.filter((entry) => entry.id !== chat.id)]);
      const page = new URL(location.href);
      if (!page.searchParams.has("chat")) {
        page.searchParams.set("chat", chat.id);
        history.replaceState(null, "", page);
      }
      storageNotice.textContent = "";
      return true;
    } catch {
      storageNotice.textContent = "채팅을 저장하지 못했습니다.";
      return false;
    }
  });
  return pendingSave;
}

// 저장된 초안과 사진, 생성 결과를 읽어 작업 화면에 복원합니다.
async function restoreChat() {
  try {
    const { chats, chatLimit } = await listChats();
    renderSidebarChats(chats);
    if (!chatId && chats.length >= chatLimit) {
      location.replace("./mypage.html?new");
      return;
    }
    if (!chatId) return;
    if (!chats.some((entry) => entry.id === chatId)) {
      storageNotice.textContent = "이 계정에서 해당 채팅을 찾을 수 없습니다.";
      return;
    }
  } catch {
    sidebarChatStatus.textContent = "채팅 내역을 불러오지 못했습니다.";
    return;
  }

  try {
    const chat = await loadChat(chatId);
    for (const name of fieldNames) form.elements[name].value = chat.fields[name] ?? "";
    if (chat.photo) selectPhoto([chat.photo], { restored: true });
    validatePrompt(prompt, promptCount);
    hasResults = chat.hasResults;
    apiResults = chat.apiResults;
    commonPrompt.value = chat.commonPrompt ?? "";
    validatePrompt(commonPrompt, commonPromptCount);
    let promptIndex = 0;
    imagePrompts = (apiResults?.results ?? []).map((image) =>
      image.type === "price_table" ? (chat.priceTablePrompt ?? "") : (chat.imagePrompts?.[promptIndex++] ?? ""));
    if (chat.submittedFields || hasResults) showSubmittedFields(chat.submittedFields ?? chat.fields);
    if (hasResults) showResults();
    restorePublishDraft(chat.publishDraft ?? { caption: chat.caption });
    storageNotice.textContent = "";
  } catch {
    storageNotice.textContent = "저장한 채팅을 불러오지 못했습니다.";
  }
}

document.addEventListener("chat-draft-change", scheduleSave);
document.addEventListener("click", async (event) => {
  const link = event.target.closest("a[href]");
  if (!link || event.defaultPrevented || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
  event.preventDefault();
  if (saveTimer) storeDraft();
  await pendingSave;
  location.assign(link.href);
});
document.addEventListener("onecut-authenticated", restoreChat);
if (previewFirstResult) {
  const fields = {
    shop: "원컷 네일샵", instagramId: "onecut_nail", businessHours: "화~일 11:00–20:00",
    booking: "https://example.com/booking", prompt: "3세트(팁 15개), 왼쪽부터 39,000원 / 49,000원 / 59,000원",
  };
  showSubmittedFields(fields);
  sidebarChatStatus.textContent = "채팅 내역이 없습니다.";
  if (previewMode === "chat-title") {
    renderSidebarChats([
      { id: "preview-title-1", fields: { shop: "원컷 네일샵" } },
      { id: "preview-title-2", fields: { shop: "모모 네일" } },
    ]);
  }
  apiResults = {
    results: ["correct", "tilted", "cropped", "glare"].map((sample, index) => ({
      image_id: `preview-${sample}`,
      type: index === 0 ? "price_table" : "nail_tip",
      image_url: `./assets/photo-guide/${sample}.jpg`,
    })),
    previewCopy: {
      caption: "원컷 네일샵의 이달의 아트를 소개합니다 💅\n왼쪽부터 39,000원, 49,000원, 59,000원이에요.\n화~일 11:00–20:00 · 예약 문의 @onecut_nail",
      hashtags: "#원컷네일샵 #이달의아트 #네일아트 #네일디자인",
    },
  };
  if (previewMode === "edit-history") {
    const edited = { ...apiResults.results[1], image_id: "preview-edited", image_url: "./assets/photo-guide/correct.jpg" };
    apiResults.initial_results = [...apiResults.results];
    apiResults.results[1] = edited;
    apiResults.edit_turns = [{
      common_prompt: "",
      items: [{ index: 1, prompt: "손톱이 화면 중앙에 오도록 수정해 주세요.", image: edited }],
    }];
    const nextEdit = { ...apiResults.results[2], image_id: "preview-edited-2", image_url: "./assets/photo-guide/tilted.jpg" };
    apiResults.results[2] = nextEdit;
    apiResults.edit_turns.push({
      common_prompt: "",
      items: [{ index: 2, prompt: "네일팁 이미지 2의 구도를 바꿔 주세요.", image: nextEdit }],
    });
  }
  if (previewMode === "generating") {
    showGenerationProgress();
  } else {
    hasResults = true;
    showResults();
    const request = "가격표 · 배경을 밝게 바꿔 주세요.\n네일팁 이미지 1 · 손톱이 화면 중앙에 오도록 수정해 주세요.";
    const previewImages = describeResultImages(apiResults);
    if (previewMode === "editing") {
      showPendingTurn("이미지 2장을 수정하고 있습니다…", request, previewImages.slice(0, 2));
      showEditProgress(true);
    }
    if (previewMode === "edit-failure") {
      showPendingTurn(editResultMessage(0, 1, [
        "가격표 · 매장 이름과 가격은 수정할 수 없습니다. 배경 등 다른 부분만 요청해 주세요.",
      ]), "가격표 · 매장 이름과 가격 글자를 키워 주세요.", previewImages.slice(0, 1), false);
    }
  }
} else {
  void restoreChat();
}
