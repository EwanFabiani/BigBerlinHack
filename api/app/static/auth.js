// Shared logic for login.html and signup.html.
if (getToken()) location.replace("dashboard.html");

document.querySelectorAll("[data-toggle]").forEach((btn) => {
  btn.addEventListener("click", () => {
    const input = btn.parentElement.querySelector("input");
    const show = input.type === "password";
    input.type = show ? "text" : "password";
    btn.textContent = show ? "Hide" : "Show";
  });
});

function setupAuthForm({ path, validate, errorText }) {
  const form = document.getElementById("form");
  const errEl = document.getElementById("err");
  form.querySelector("input").focus();
  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    const data = Object.fromEntries(new FormData(form));
    errEl.textContent = validate(data);
    if (errEl.textContent) return;
    await busy(e.submitter || form.querySelector("[type=submit]"), async () => {
      try {
        const r = await api("POST", path, { body: data });
        setToken(r.access_token);
        location.href = "dashboard.html";
      } catch (err) {
        errEl.textContent = errorText(err);
      }
    });
  });
}
