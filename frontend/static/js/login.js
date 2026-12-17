/* The login form.
 *
 * Enter moves from the email to the password, and Enter on the password
 * submits. That is what a browser does by default with a two-field form - but
 * only the submitting half - so the first half is worth adding: tabbing with
 * Enter is what fingers do on a login screen.
 */

function fBuildFlagImage(pLanguageCode) {
  const vImg = document.createElement("img");
  vImg.className = "login-language-flag";
  vImg.src = "/static/img/flags/" + encodeURIComponent(pLanguageCode) + ".svg";
  vImg.width = 18;
  vImg.height = 13;
  vImg.alt = "";
  vImg.setAttribute("aria-hidden", "true");
  return vImg;
}

function fBuildChevronIcon() {
  const cSvgNamespace = "http://www.w3.org/2000/svg";
  const vSvg = document.createElementNS(cSvgNamespace, "svg");
  vSvg.setAttribute("class", "login-language-arrow");
  vSvg.setAttribute("viewBox", "0 0 10 10");
  vSvg.setAttribute("width", "10");
  vSvg.setAttribute("height", "10");
  vSvg.setAttribute("aria-hidden", "true");
  vSvg.setAttribute("focusable", "false");

  const vPath = document.createElementNS(cSvgNamespace, "path");
  vPath.setAttribute("d", "M2 3.5L5 6.5L8 3.5");
  vPath.setAttribute("fill", "none");
  vPath.setAttribute("stroke", "currentColor");
  vPath.setAttribute("stroke-width", "1.5");
  vPath.setAttribute("stroke-linecap", "round");
  vPath.setAttribute("stroke-linejoin", "round");
  vSvg.appendChild(vPath);
  return vSvg;
}

function fUpgradeLoginLanguagePicker(pSelect) {
  const lCodes = Array.from(pSelect.options).map(function (pOption) {
    return pOption.value;
  });
  if (!lCodes.length) { return; }

  const vPicker = document.createElement("div");
  vPicker.className = "login-language-picker";
  vPicker.id = "vLoginLanguagePicker";

  const vButton = document.createElement("button");
  vButton.type = "button";
  vButton.className = "login-language login-language-button";
  vButton.id = "vLoginLanguageButton";
  vButton.setAttribute("aria-haspopup", "listbox");
  vButton.setAttribute("aria-expanded", "false");

  const vCurrentFlag = fBuildFlagImage(pSelect.value || fGetLanguage());
  const vCurrentCode = document.createElement("span");
  vCurrentCode.className = "login-language-code";
  vCurrentCode.textContent = pSelect.value || fGetLanguage();
  vButton.appendChild(vCurrentFlag);
  vButton.appendChild(vCurrentCode);
  vButton.appendChild(fBuildChevronIcon());

  const vMenu = document.createElement("ul");
  vMenu.className = "login-language-menu";
  vMenu.id = "vLoginLanguageMenu";
  vMenu.setAttribute("role", "listbox");
  vMenu.hidden = true;

  function fSyncSelected(pCode) {
    vCurrentFlag.src = "/static/img/flags/" + encodeURIComponent(pCode) + ".svg";
    vCurrentCode.textContent = pCode;
    vMenu.querySelectorAll(".login-language-option").forEach(function (pItem) {
      const vActive = pItem.getAttribute("data-value") === pCode;
      pItem.setAttribute("aria-selected", vActive ? "true" : "false");
    });
  }

  function fSetMenuOpen(pOpen) {
    vMenu.hidden = !pOpen;
    vButton.setAttribute("aria-expanded", pOpen ? "true" : "false");
    if (pOpen) {
      const vSelected = vMenu.querySelector('[aria-selected="true"]');
      if (vSelected && typeof vSelected.scrollIntoView === "function") {
        vSelected.scrollIntoView({ block: "nearest" });
      }
    }
  }

  function fChooseLanguage(pCode) {
    if (lCodes.indexOf(pCode) === -1) { return; }
    pSelect.value = pCode;
    fSyncSelected(pCode);
    fSetMenuOpen(false);
    fSetLanguage(pCode);
  }

  lCodes.forEach(function (pCode) {
    const vItem = document.createElement("li");
    vItem.className = "login-language-option";
    vItem.setAttribute("role", "option");
    vItem.setAttribute("data-value", pCode);
    vItem.tabIndex = -1;
    vItem.appendChild(fBuildFlagImage(pCode));
    const vText = document.createElement("span");
    vText.className = "login-language-code";
    vText.textContent = pCode;
    vItem.appendChild(vText);
    vItem.addEventListener("click", function () {
      fChooseLanguage(pCode);
      vButton.focus();
    });
    vMenu.appendChild(vItem);
  });

  fSyncSelected(pSelect.value || fGetLanguage());

  vButton.addEventListener("click", function () {
    fSetMenuOpen(vMenu.hidden);
  });

  vButton.addEventListener("keydown", function (pEvent) {
    const vCurrentIndex = lCodes.indexOf(pSelect.value);
    if (pEvent.key === "ArrowDown" || pEvent.key === "ArrowUp") {
      pEvent.preventDefault();
      if (vMenu.hidden) {
        fSetMenuOpen(true);
      } else {
        const vDelta = pEvent.key === "ArrowDown" ? 1 : -1;
        const vNextIndex = (vCurrentIndex + vDelta + lCodes.length) % lCodes.length;
        fChooseLanguage(lCodes[vNextIndex]);
      }
    } else if (pEvent.key === "Escape" && !vMenu.hidden) {
      pEvent.preventDefault();
      fSetMenuOpen(false);
    }
  });

  document.addEventListener("click", function (pEvent) {
    if (!vMenu.hidden && !vPicker.contains(pEvent.target)) {
      fSetMenuOpen(false);
    }
  });

  document.addEventListener("keydown", function (pEvent) {
    if (pEvent.key === "Escape" && !vMenu.hidden) {
      fSetMenuOpen(false);
    }
  });

  pSelect.addEventListener("change", function () {
    fSyncSelected(pSelect.value);
  });

  pSelect.hidden = true;
  vPicker.appendChild(vButton);
  vPicker.appendChild(vMenu);
  pSelect.parentNode.insertBefore(vPicker, pSelect.nextSibling);
}

document.addEventListener("DOMContentLoaded", function () {
  /* Reaching the login page means there is no session, so the sidebar's cached
   * agent list has no business surviving into the next one. This is the one
   * page every way out of the application passes through - logging out, a
   * session expiring, an API call answering 401 - so clearing it here covers
   * all of them. */
  fClearSidebarCache();

  /* The language picker, so somebody who does not read the installed default
   * can log in without being told which field is which. */
  const vLanguageInput = document.getElementById("vLoginLanguageInput");
  if (vLanguageInput) {
    vLanguageInput.value = fGetLanguage();
    vLanguageInput.addEventListener("change", function (pEvent) {
      fSetLanguage(pEvent.target.value);
    });
    fUpgradeLoginLanguagePicker(vLanguageInput);
  }

  const vEmailInput = document.getElementById("vEmailInput");
  const vPasswordInput = document.getElementById("vPasswordInput");
  const vForm = document.getElementById("vLoginForm");
  if (!vEmailInput || !vPasswordInput || !vForm) { return; }

  vEmailInput.addEventListener("keydown", function (pEvent) {
    if (pEvent.key !== "Enter") { return; }
    /* Without this the form submits with an empty password and comes back
     * with "that does not match", which is a confusing way to learn that you
     * skipped a field. */
    pEvent.preventDefault();
    vPasswordInput.focus();
  });

  vPasswordInput.addEventListener("keydown", function (pEvent) {
    if (pEvent.key !== "Enter") { return; }
    pEvent.preventDefault();
    vForm.requestSubmit();
  });
});
