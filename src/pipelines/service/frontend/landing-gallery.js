// 각 예시 카드의 이미지 슬라이드를 개별적으로 이동합니다.
const AUTO_ADVANCE_MS = 1700;
const reducedMotion = window.matchMedia("(prefers-reduced-motion: reduce)");

for (const card of document.querySelectorAll(".landing-gallery-card")) {
  const slides = card.querySelector(".landing-gallery-slides");
  const moveSlide = (step) => {
    const width = slides.clientWidth;
    const current = Math.round(slides.scrollLeft / width);
    const count = slides.children.length;
    const next = (current + step + count) % count;
    slides.scrollTo({ left: next * width });
  };

  let mouseOver = false;
  const advance = () => {
    if (mouseOver || document.hidden || reducedMotion.matches) return;
    moveSlide(1);
  };
  let timer = window.setInterval(advance, AUTO_ADVANCE_MS);
  const restartTimer = () => {
    window.clearInterval(timer);
    timer = window.setInterval(advance, AUTO_ADVANCE_MS);
  };

  card.addEventListener("pointerenter", (event) => {
    if (event.pointerType === "mouse") mouseOver = true;
  });
  card.addEventListener("pointerleave", (event) => {
    if (event.pointerType !== "mouse") return;
    mouseOver = false;
    restartTimer();
  });

  for (const button of card.querySelectorAll("[data-gallery-step]")) {
    button.addEventListener("click", () => {
      moveSlide(Number(button.dataset.galleryStep));
      restartTimer();
    });
  }
}
