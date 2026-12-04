import { request } from "./api.js";

const dialog = document.createElement("dialog");
dialog.className = "auth-dialog";
dialog.setAttribute("aria-labelledby", "auth-title");
dialog.innerHTML = `
  <form method="dialog">
    <button class="auth-close" type="submit" aria-label="닫기">×</button>
  </form>
  <h2 id="auth-title" tabindex="-1"></h2>
  <form class="auth-email">
    <div class="auth-email" id="auth-email-field">
      <label for="auth-email">이메일</label>
      <input id="auth-email" type="email" autocomplete="email" aria-describedby="auth-email-error" required>
      <p id="auth-email-error" class="auth-email-error" role="status"></p>
    </div>
    <div class="auth-email" id="auth-password-field">
      <label for="auth-password">비밀번호</label>
        <div class="auth-password-input">
          <input id="auth-password" type="password" required>
          <button class="auth-password-toggle" type="button" aria-controls="auth-password" aria-pressed="false">
            <svg viewBox="0 0 24 24" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round">
              <path d="M2 12s3.6-6 10-6 10 6 10 6-3.6 6-10 6S2 12 2 12Z"/>
              <circle cx="12" cy="12" r="2.5"/>
              <path class="auth-eye-slash" d="m4 4 16 16"/>
            </svg>
          </button>
        </div>
      <div class="auth-email" id="auth-confirm-field" hidden>
        <label for="auth-password-confirm">비밀번호 확인</label>
        <div class="auth-password-input">
          <input id="auth-password-confirm" type="password" autocomplete="new-password" placeholder="비밀번호를 다시 한 번 입력해주세요" aria-describedby="auth-password-match" disabled>
          <button class="auth-password-toggle" type="button" aria-controls="auth-password-confirm" aria-pressed="false">
            <svg viewBox="0 0 24 24" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round">
              <path d="M2 12s3.6-6 10-6 10 6 10 6-3.6 6-10 6S2 12 2 12Z"/>
              <circle cx="12" cy="12" r="2.5"/>
              <path class="auth-eye-slash" d="m4 4 16 16"/>
            </svg>
          </button>
        </div>
        <p id="auth-password-match" class="auth-password-match" role="status"></p>
      </div>
    </div>
    <div class="auth-email" id="auth-verification" hidden>
      <label for="auth-code">인증 코드</label>
      <input id="auth-code" type="text" inputmode="numeric" autocomplete="one-time-code"
             pattern="[0-9]{6,10}" maxlength="10" aria-describedby="auth-code-status" disabled>
      <p id="auth-code-status" class="auth-code-status" role="status"></p>
      <button class="button button-outline" id="auth-resend" type="button">코드 다시 받기</button>
    </div>
    <button class="button button-primary button-brand auth-action" type="submit">인증 코드 받기</button>
  </form>
  <button class="button button-plain" id="auth-switch" type="button"></button>
  <p class="auth-status" role="status"></p>
`;
document.body.append(dialog);

const title = dialog.querySelector("#auth-title");
const form = dialog.querySelector(".auth-email");
const email = dialog.querySelector("#auth-email");
const passwordField = dialog.querySelector("#auth-password-field");
const password = dialog.querySelector("#auth-password");
const confirmation = dialog.querySelector("#auth-password-confirm");
const confirmationField = dialog.querySelector("#auth-confirm-field");
const passwordMatch = dialog.querySelector("#auth-password-match");
const emailError = dialog.querySelector("#auth-email-error");
const emailField = dialog.querySelector("#auth-email-field");
const passwordToggles = dialog.querySelectorAll(".auth-password-toggle");
const code = dialog.querySelector("#auth-code");
const codeStatus = dialog.querySelector("#auth-code-status");
const verification = dialog.querySelector("#auth-verification");
const status = dialog.querySelector(".auth-status");
const submit = dialog.querySelector(".auth-action");
const switchMode = dialog.querySelector("#auth-switch");
const resend = dialog.querySelector("#auth-resend");
const previewLoginError = document.body.classList.contains("landing-page")
  && new URLSearchParams(location.search).get("preview") === "login-error";
let signup;
let signupStep;
let continueToCreate;

// 로그인 또는 회원가입 모드로 인증 팝업을 초기화하고 엽니다.
export function showAuth(mode = "로그인", create = false) {
  if (dialog.open || submit.disabled) return;
  signup = mode === "회원가입";
  continueToCreate = create;
  title.textContent = mode;
  switchMode.textContent = signup ? "이미 계정이 있으신가요? 로그인" : "계정이 없으신가요? 회원가입";
  form.reset();
  emailError.textContent = "";
  codeStatus.textContent = "";
  passwordToggles.forEach((button) => setPasswordVisibility(button, false));
  updatePasswordMatch();
  email.readOnly = false;
  setSignupStep("email");
  password.autocomplete = signup ? "new-password" : "current-password";
  password.minLength = signup ? 8 : 0;
  submit.textContent = signup ? "가입 인증 코드 받기" : "로그인";
  status.textContent = "";
  dialog.showModal();
  (signup ? title : email).focus();
}

// 현재 단계에서 사용할 입력만 폼 검증 대상으로 둡니다.
function setSignupStep(step) {
  signupStep = step;
  const verifying = signup && step === "code";
  const settingPassword = signup && step === "password";
  email.readOnly = signup && step !== "email";
  email.placeholder = signup && step === "email" ? "nail@example.com" : "";
  emailField.hidden = email.disabled = switchMode.hidden = settingPassword;
  passwordField.hidden = signup && !settingPassword;
  password.disabled = passwordField.hidden;
  password.placeholder = settingPassword ? "8자리 이상 입력해 주세요" : "";
  confirmationField.hidden = confirmation.disabled = !settingPassword;
  passwordToggles.forEach((button) => { button.hidden = !settingPassword; });
  confirmation.required = settingPassword;
  code.disabled = !verifying;
  code.required = verifying;
  verification.hidden = !verifying;
}

// 입력별로 비밀번호 가림을 전환하고 버튼의 현재 상태를 알립니다.
function setPasswordVisibility(button, visible) {
  const input = document.getElementById(button.getAttribute("aria-controls"));
  const label = input === confirmation ? "비밀번호 확인" : "비밀번호";
  input.type = visible ? "text" : "password";
  button.setAttribute("aria-pressed", String(visible));
  button.setAttribute("aria-label", `${label} ${visible ? "숨기기" : "보기"}`);
}

passwordToggles.forEach((button) => {
  button.addEventListener("click", () => setPasswordVisibility(button, button.getAttribute("aria-pressed") !== "true"));
});

// 비밀번호 확인 입력값이 있을 때 두 값의 일치 여부를 표시합니다.
function updatePasswordMatch() {
  const matches = password.value === confirmation.value;
  passwordMatch.textContent = confirmation.value ? (matches ? "비밀번호가 일치합니다." : "비밀번호가 일치하지 않습니다.") : "";
  passwordMatch.classList.toggle("matches", matches);
  confirmation.setAttribute("aria-invalid", String(Boolean(confirmation.value) && !matches));
}

email.addEventListener("input", () => { emailError.textContent = ""; });
password.addEventListener("input", updatePasswordMatch);
confirmation.addEventListener("input", updatePasswordMatch);

// 이메일로 인증 코드를 보내고 코드 입력 단계로 전환합니다.
async function sendSignupCode() {
  await request("/api/auth/signup", "POST", { email: email.value });
  setSignupStep("code");
  code.value = "";
  submit.textContent = "인증하기";
  codeStatus.textContent = "이메일로 받은 인증 코드를 입력해 주세요.";
  code.focus();
}

// 인증을 마친 뒤 두 비밀번호를 입력받습니다.
async function verifySignupCode() {
  await request("/api/auth/verify", "POST", { email: email.value, code: code.value });
  setSignupStep("password");
  submit.textContent = "가입 완료";
  status.textContent = "";
  title.focus();
}

// 인증 요청 중 중복 입력을 막고 오류를 팝업에 표시합니다.
async function runAuth(action) {
  submit.disabled = true;
  resend.disabled = true;
  switchMode.disabled = true;
  emailError.textContent = "";
  codeStatus.textContent = "";
  status.textContent = "";
  try {
    await action();
  } catch (error) {
    const signupNotices = { email: emailError, code: codeStatus };
    const notice = (signup && signupNotices[signupStep]) || status;
    notice.textContent = error.message;
  } finally {
    submit.disabled = false;
    resend.disabled = false;
    switchMode.disabled = false;
  }
}

form.addEventListener("submit", (event) => {
  event.preventDefault();
  void runAuth(async () => {
    if (!signup) {
      await request("/api/auth/login", "POST", { email: email.value, password: password.value });
      password.value = "";
    } else {
      if (signupStep === "email") return sendSignupCode();
      if (signupStep === "code") return verifySignupCode();
      if (password.value !== confirmation.value) {
        confirmation.focus();
        return;
      }
      await request("/api/auth/signup/password", "POST", { password: password.value });
      password.value = confirmation.value = "";
    }
    dialog.close();
    if (continueToCreate) location.assign("./create.html");
    else if (document.body.classList.contains("landing-page")) location.assign("./mypage.html");
    else document.dispatchEvent(new Event("onecut-authenticated"));
  });
});
dialog.addEventListener("close", () => {
  password.value = confirmation.value = "";
});
switchMode.addEventListener("click", () => {
  const address = email.value;
  dialog.close();
  showAuth(signup ? "로그인" : "회원가입", continueToCreate);
  email.value = address;
});
resend.addEventListener("click", () => void runAuth(async () => {
  await request("/api/auth/resend", "POST", { email: email.value });
  codeStatus.textContent = "새 인증 코드를 이메일로 보냈습니다.";
  code.value = "";
  code.focus();
}));

document.addEventListener("click", async (event) => {
  const trigger = event.target.closest("[data-auth], [data-auth-create]");
  if (!trigger || event.defaultPrevented) return;
  event.preventDefault();
  if (!trigger.hasAttribute("data-auth-create")) {
    showAuth(trigger.dataset.auth);
    return;
  }
  try {
    await request("/api/auth/session", "GET");
    location.assign("./create.html");
  } catch (error) {
    showAuth("로그인", true);
    if (error.status !== 401) status.textContent = error.message;
  }
});

document.addEventListener("onecut-auth-required", () => showAuth());
// 인증 성공 후 방문자 메뉴 대신 계정 메뉴를 표시합니다.
function updateAccountActions() {
  document.querySelectorAll("[data-guest]").forEach((node) => { node.hidden = true; });
  document.querySelectorAll("[data-account]").forEach((node) => { node.hidden = false; });
}
document.addEventListener("onecut-authenticated", updateAccountActions);
if (previewLoginError) {
  showAuth();
  email.value = "nail@example.com";
  status.textContent = "이메일 또는 비밀번호를 확인해 주세요.";
} else if (document.querySelector("[data-guest]")) {
  void request("/api/auth/session", "GET").then(updateAccountActions, () => {});
}

const logoutButton = document.querySelector("[data-logout]");
logoutButton?.addEventListener("click", async () => {
  const notice = document.querySelector("[data-logout-status]");
  notice.textContent = "";
  logoutButton.disabled = true;
  try {
    await request("/api/auth/logout", "POST");
    location.replace("./");
  } catch (error) {
    notice.textContent = error.message;
    logoutButton.disabled = false;
  }
});

// 좁은 화면에서 계정 메뉴의 열림 상태를 관리합니다.
const menuToggle = document.querySelector(".landing-menu-toggle");
const accountMenu = document.querySelector("#landing-account");
if (menuToggle && accountMenu) {
  const compactHeader = matchMedia("(max-width: 780px)");

  function closeAccountMenu() {
    menuToggle.setAttribute("aria-expanded", "false");
  }

  menuToggle.addEventListener("click", () => {
    const expanded = menuToggle.getAttribute("aria-expanded") === "true";
    menuToggle.setAttribute("aria-expanded", String(!expanded));
  });

  document.addEventListener("click", (event) => {
    if (!menuToggle.contains(event.target) && !accountMenu.contains(event.target)) closeAccountMenu();
  });

  document.addEventListener("keydown", (event) => {
    if (event.key === "Escape" && !dialog.open && menuToggle.getAttribute("aria-expanded") === "true") {
      closeAccountMenu();
      menuToggle.focus();
    }
  });

  compactHeader.addEventListener("change", closeAccountMenu);
}
