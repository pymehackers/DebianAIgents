/* A grip straddling the bottom border, with mouse, touch and keyboard control. */

function fInstallTextareaGrip(pTextarea) {
  if (pTextarea.id === "vChatInput" || pTextarea.classList.contains("daig-resizable")) { return; }
  pTextarea.classList.add("daig-resizable");
  pTextarea.rows = Math.max(10, pTextarea.rows);
  const vFrame = document.createElement("div");
  vFrame.className = "textarea-frame";
  pTextarea.before(vFrame);
  vFrame.appendChild(pTextarea);
  const vGrip = document.createElement("button");
  vGrip.type = "button";
  vGrip.className = "textarea-grip";
  vGrip.textContent = "↕";
  vGrip.dataset.i18nTitle = "editor.resizeHeight";
  vGrip.dataset.i18nAriaLabel = "editor.resizeHeight";
  vGrip.title = fTranslate("editor.resizeHeight", "Resize height (drag or use the arrow keys)");
  vGrip.setAttribute("aria-label", vGrip.title);
  if (pTextarea.id) { vGrip.setAttribute("aria-controls", pTextarea.id); }
  vFrame.appendChild(vGrip);
  let dDrag = null;

  function fSetHeight(pHeight) {
    const vMinimum = parseFloat(getComputedStyle(pTextarea).minHeight);
    pTextarea.style.height = Math.max(vMinimum, pHeight) + "px";
  }
  vGrip.addEventListener("pointerdown", function (pEvent) {
    if (pEvent.button !== 0 || pTextarea.disabled) { return; }
    pEvent.preventDefault();
    vGrip.focus({preventScroll: true});
    dDrag = { y: pEvent.clientY, height: pTextarea.getBoundingClientRect().height };
    vGrip.setPointerCapture(pEvent.pointerId);
  });
  vGrip.addEventListener("pointermove", function (pEvent) {
    if (dDrag) { fSetHeight(dDrag.height + pEvent.clientY - dDrag.y); }
  });
  ["pointerup", "pointercancel", "lostpointercapture"].forEach(function (pName) {
    vGrip.addEventListener(pName, function () { dDrag = null; });
  });
  vGrip.addEventListener("keydown", function (pEvent) {
    if (pTextarea.disabled || !["ArrowUp", "ArrowDown", "Home"].includes(pEvent.key)) { return; }
    pEvent.preventDefault();
    const vLine = parseFloat(getComputedStyle(pTextarea).lineHeight);
    const vDelta = (pEvent.key === "ArrowUp" ? -1 : 1) * vLine * (pEvent.shiftKey ? 5 : 1);
    fSetHeight(pEvent.key === "Home" ? 0 : pTextarea.getBoundingClientRect().height + vDelta);
  });
}

function fInstallTextareaGrips(pRoot) {
  if (pRoot.matches && pRoot.matches("textarea")) { fInstallTextareaGrip(pRoot); }
  if (pRoot.querySelectorAll) { pRoot.querySelectorAll("textarea").forEach(fInstallTextareaGrip); }
}

document.addEventListener("DOMContentLoaded", function () {
  fInstallTextareaGrips(document);
  new MutationObserver(function (pMutations) {
    pMutations.forEach(function (pMutation) {
      pMutation.addedNodes.forEach(fInstallTextareaGrips);
    });
  }).observe(document.body, {childList: true, subtree: true});
});
