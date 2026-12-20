const pose = document.querySelector<HTMLImageElement>("#pose");
const controls = document.querySelector<HTMLFieldSetElement>("#poses");
if (controls && pose) {
  controls.hidden = false;
  const views = controls.querySelectorAll<HTMLButtonElement>("button[data-view]");
  for (const view of views) {
    view.addEventListener("click", () => {
      pose.src = `./media/${view.dataset.view}.webp`;
      pose.alt = `BeMaster 手部外骨骼 · ${view.textContent}示意图`;
      for (const option of views) option.setAttribute("aria-pressed", String(view === option));
    });
  }
}

const dialog = document.querySelector<HTMLDialogElement>("#model");
if (import.meta.env.VITE_EXHIBIT === "1" && dialog && typeof dialog.showModal === "function") {
  // The frame has an opaque origin. Accept only a close request from the open exhibit.
  window.addEventListener("message", (event) => {
    const source = dialog.querySelector("iframe")?.contentWindow;
    if (
      source &&
      event.source === source &&
      event.origin === "null" &&
      event.data === "bemaster:close"
    ) {
      dialog.close();
    }
  });
  for (const trigger of document.querySelectorAll<HTMLButtonElement>("[data-exhibit]")) {
    trigger.hidden = false;
    trigger.addEventListener("click", () => {
      const frame = document.createElement("iframe");
      frame.title = "BeMaster 手部外骨骼 · 结构与逐指演示";
      frame.setAttribute("sandbox", "allow-scripts");
      frame.allow = "camera 'none'; microphone 'none'";
      const view =
        trigger.dataset.exhibit === "fingers"
          ? "fingers"
          : controls?.querySelector<HTMLElement>('[aria-pressed="true"]')?.dataset.view;
      const loading = dialog.querySelector<HTMLElement>('[role="status"]');
      if (loading) {
        loading.hidden = false;
        frame.addEventListener(
          "load",
          () => {
            loading.hidden = true;
          },
          { once: true },
        );
      }
      frame.src = `./model/index.html?view=${view ?? "holding"}`;
      dialog.append(frame);
      dialog.showModal();
      window.dispatchEvent(new Event("bemaster:demo"));
    });
  }
  dialog.querySelector("button")?.addEventListener("click", () => dialog.close());
  dialog.addEventListener("click", (event) => {
    if (event.target === dialog) dialog.close();
  });
  dialog.addEventListener("close", () => dialog.querySelector("iframe")?.remove());
  window.addEventListener("pagehide", () => dialog.close());
}

const lesson = document.getElementById("try-score");
if (lesson) {
  const mount = () => {
    // The HTML includes the notes and a direct practice link even if the player can't load.
    import("./Lesson").then(({ mountLesson }) => mountLesson(lesson)).catch(() => {});
  };
  if ("IntersectionObserver" in window) {
    const observer = new IntersectionObserver(
      ([entry]) => {
        if (entry?.isIntersecting) {
          observer.disconnect();
          mount();
        }
      },
      { rootMargin: "120px" },
    );
    observer.observe(lesson);
  } else mount();
}
