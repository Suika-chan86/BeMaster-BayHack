// Included only in the generated copy. No access to the practice app or its storage.
(() => {
  if (window.parent === window) return;
  const view = new URLSearchParams(location.search).get("view");
  window.addEventListener("load", () => {
    if (view === "fingers") {
      const controls = document.getElementById("duetFoot");
      const target = controls?.hidden ? document.getElementById("duetScene") : controls;
      target?.scrollIntoView({ block: "end", behavior: "instant" });
      return;
    }
    const index = ["assembly", "exploded", "grip"].indexOf(view);
    if (index >= 0) document.querySelectorAll(".views button")[index]?.click();
  });
  window.addEventListener("keydown", (event) => {
    if (
      event.key === "Escape" &&
      !event.defaultPrevented &&
      !document.querySelector("dialog[open]")
    ) {
      window.parent.postMessage("bemaster:close", location.origin);
    }
  });
})();
