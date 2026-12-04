/* 2.0.28: згортання для Photoshop UXP без details/summary. */
function initCollapsibles(doc) {
  doc.querySelectorAll("[data-collapse-target]").forEach(button => {
    const body = doc.getElementById(button.getAttribute("data-collapse-target"));
    if (!body || button.getAttribute("data-collapse-bound") === "1") return;
    button.setAttribute("data-collapse-bound", "1");
    const label = button.textContent.replace(/\s*[+−]\s*$/, "").trim();
    function setOpen(open) {
      body.style.display = open ? "block" : "none";
      button.setAttribute("aria-expanded", open ? "true" : "false");
      button.textContent = label + (open ? " −" : " +");
    }
    setOpen(button.getAttribute("aria-expanded") === "true");
    button.addEventListener("click", () => {
      setOpen(button.getAttribute("aria-expanded") !== "true");
    });
  });
}
module.exports = {initCollapsibles};
