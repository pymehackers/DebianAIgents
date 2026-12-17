/* Independent, lazy per-agent mail form. Secrets are write-only. */

let vAgentMailSequence = 0;
let vAgentMailLoaded = "";

function fResetAgentMail() {
  vAgentMailSequence += 1;
  vAgentMailLoaded = "";
  document.getElementById("vAgentMailFields").disabled = true;
  document.getElementById("vAgentMailStatus").textContent = "";
  document.querySelectorAll('[data-mail-field$="_password"]').forEach(function (pInput) { pInput.value = ""; });
}

function fUpdateAgentMailControls() {
  const vEnabled = document.getElementById("vAgentMailEnabled").checked;
  const vExternal = document.getElementById("vAgentMailMode").value === "external";
  document.getElementById("vAgentMailMode").disabled = !vEnabled;
  document.getElementById("vAgentMailSystem").hidden = vExternal;
  document.getElementById("vAgentMailExternal").hidden = !vExternal;
  ["smtp", "imap"].forEach(function (pProtocol) {
    const vSwitch = document.querySelector('[data-mail-field="' + pProtocol + '_enabled"]');
    vSwitch.disabled = !vEnabled || !vExternal;
    document.querySelector('[data-mail-protocol="' + pProtocol + '"]').disabled = !vEnabled || !vExternal || !vSwitch.checked;
  });
}

async function fLoadAgentMail() {
  if (!dCurrentAgent || vAgentMailLoaded === dCurrentAgent.id) { return; }
  const vId = dCurrentAgent.id;
  const vSequence = ++vAgentMailSequence;
  const vStatus = document.getElementById("vAgentMailStatus");
  vStatus.textContent = fTranslate("agentMail.loading", "Loading email settings…");
  try {
    const dResult = await fCallApi("/agents/" + encodeURIComponent(vId) + "/mail");
    if (vSequence !== vAgentMailSequence || !dCurrentAgent || dCurrentAgent.id !== vId) { return; }
    const dSettings = dResult.settings;
    document.getElementById("vAgentMailEnabled").checked = dSettings.enabled;
    document.getElementById("vAgentMailMode").value = dSettings.mode;
    document.getElementById("vAgentMailAddress").textContent = dResult.system_address;
    document.querySelectorAll("[data-mail-field]").forEach(function (pInput) {
      const vName = pInput.dataset.mailField;
      if (pInput.type === "checkbox") { pInput.checked = Boolean(dSettings[vName]); }
      else { pInput.value = dSettings[vName] === undefined ? "" : dSettings[vName]; }
    });
    ["smtp", "imap"].forEach(function (pProtocol) {
      document.getElementById("vAgentMail_" + pProtocol + "_passwordHint").textContent = dSettings[pProtocol + "_password_set"]
        ? fTranslate("agentMail.passwordStored", "A password is stored. Leave empty to keep it. Enter it again when changing the server or username.")
        : fTranslate("agentMail.passwordMissing", "No password stored.");
    });
    document.getElementById("vAgentMailFields").disabled = false;
    vAgentMailLoaded = vId;
    vStatus.textContent = "";
    fUpdateAgentMailControls();
  } catch (vError) {
    if (vSequence === vAgentMailSequence) { vStatus.textContent = vError.message; }
  }
}

async function fSaveAgentMail() {
  if (!dCurrentAgent || vAgentMailLoaded !== dCurrentAgent.id) { return; }
  const vInvalid = Array.from(document.querySelectorAll("#vAgentMailFields input")).find(function (pInput) { return !pInput.checkValidity(); });
  if (vInvalid) { vInvalid.reportValidity(); return; }
  const vId = dCurrentAgent.id;
  const vSequence = vAgentMailSequence;
  const vSave = document.getElementById("vAgentMailSave");
  if (vSave.disabled) { return; }
  const dSettings = {enabled: document.getElementById("vAgentMailEnabled").checked,
                     mode: document.getElementById("vAgentMailMode").value};
  document.querySelectorAll("[data-mail-field]").forEach(function (pInput) {
    dSettings[pInput.dataset.mailField] = pInput.type === "checkbox" ? pInput.checked
      : (pInput.type === "number" ? Number(pInput.value) : pInput.value);
  });
  vSave.disabled = true;
  try {
    await fCallApi("/agents/" + encodeURIComponent(vId) + "/mail", "PUT", dSettings);
    if (vSequence !== vAgentMailSequence || !dCurrentAgent || dCurrentAgent.id !== vId) { return; }
    vAgentMailLoaded = "";
    await fLoadAgentMail();
    fShowNotice(fTranslate("common.saved", "Settings saved"), "ok");
  } catch (vError) {
    if (vSequence === vAgentMailSequence) { fShowError(vError); }
  } finally {
    vSave.disabled = false;
  }
}

document.addEventListener("DOMContentLoaded", function () {
  ["vAgentMailEnabled", "vAgentMailMode"].forEach(function (pId) { document.getElementById(pId).addEventListener("change", fUpdateAgentMailControls); });
  document.querySelectorAll('[data-mail-field$="_enabled"]').forEach(function (pInput) { pInput.addEventListener("change", fUpdateAgentMailControls); });
  document.getElementById("vAgentMailSave").addEventListener("click", fSaveAgentMail);
  document.getElementById("vAgentMailDiscard").addEventListener("click", function () { fResetAgentMail(); fLoadAgentMail(); });
});
