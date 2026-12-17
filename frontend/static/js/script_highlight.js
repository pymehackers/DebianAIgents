/* Prism supplies tokens; DOM text nodes preserve script bytes and escape HTML. */

function fHighlightScript(pElement, pName, pContent) {
  const vLanguage = /\.(sh|bash)$/i.test(pName) ? "bash"
    : (/\.py$/i.test(pName) ? "python" : "");
  pElement.replaceChildren();
  pElement.dataset.language = vLanguage;
  if (!vLanguage || typeof Prism === "undefined") {
    pElement.textContent = pContent;
    return;
  }
  function fAppend(pParent, pToken) {
    if (typeof pToken === "string") {
      pParent.appendChild(document.createTextNode(pToken));
    } else if (Array.isArray(pToken)) {
      pToken.forEach(function (pChild) { fAppend(pParent, pChild); });
    } else {
      const vSpan = document.createElement("span");
      vSpan.className = "token " + pToken.type;
      fAppend(vSpan, pToken.content);
      pParent.appendChild(vSpan);
    }
  }
  fAppend(pElement, Prism.tokenize(pContent, Prism.languages[vLanguage]));
}
