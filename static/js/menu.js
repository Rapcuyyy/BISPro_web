// Menu hamburger untuk layar kecil.
(function () {
  const nav = document.querySelector(".site-nav");
  const toggle = nav && nav.querySelector(".menu-toggle");
  if (!toggle) return;

  const menu = document.getElementById(toggle.getAttribute("aria-controls"));
  const mobile = window.matchMedia("(max-width: 720px)");

  function setOpen(open, { focusToggle = false } = {}) {
    nav.classList.toggle("is-open", open);
    toggle.setAttribute("aria-expanded", String(open));
    // preventScroll: header-nya sticky, jadi focus() biasa bisa membuat halaman ikut scroll.
    if (focusToggle) toggle.focus({ preventScroll: true });
  }

  // Fokus tetap di tombol saat menu dibuka; link berikutnya dicapai dengan Tab.
  toggle.addEventListener("click", () => {
    setOpen(toggle.getAttribute("aria-expanded") !== "true");
  });

  // Tutup setelah memilih link, menekan Escape, klik di luar menu, atau layar melebar.
  menu.addEventListener("click", (e) => {
    if (e.target.closest("a")) setOpen(false);
  });
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape" && nav.classList.contains("is-open")) setOpen(false, { focusToggle: true });
  });
  document.addEventListener("click", (e) => {
    if (nav.classList.contains("is-open") && !nav.contains(e.target)) setOpen(false);
  });
  mobile.addEventListener("change", (e) => {
    if (!e.matches) setOpen(false);
  });
})();
