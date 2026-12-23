/* Mobile navigation (Icon Rail + Dock):
   ≤900px the nav is a persistent bottom dock; the strip's burger opens the
   full "all pages" grid sheet over it and the backdrop / close button /
   Escape / choosing a page closes it. On desktop these controls are hidden. */
(function () {
  var burger = document.getElementById("nav-burger");
  var backdrop = document.getElementById("nav-backdrop");
  var closeBtn = document.getElementById("nav-sheet-close");
  var nav = document.getElementById("masthead-nav");

  // Pages with no destinations (login/connect) shouldn't show a burger or an
  // empty bottom dock.
  if (nav && !nav.querySelector("a")) {
    if (burger) burger.style.display = "none";
    nav.style.display = "none";
  }

  function setOpen(open) {
    document.body.classList.toggle("nav-open", open);
    if (burger) burger.setAttribute("aria-expanded", open ? "true" : "false");
  }

  if (burger) {
    burger.addEventListener("click", function () {
      setOpen(!document.body.classList.contains("nav-open"));
    });
  }
  if (backdrop) backdrop.addEventListener("click", function () { setOpen(false); });
  if (closeBtn) closeBtn.addEventListener("click", function () {
    setOpen(false);
    if (burger) burger.focus();
  });
  if (nav) {
    nav.querySelectorAll("a").forEach(function (a) {
      a.addEventListener("click", function () { setOpen(false); });
    });
  }
  document.addEventListener("keydown", function (e) {
    if (e.key === "Escape" && document.body.classList.contains("nav-open")) setOpen(false);
  });
  window.addEventListener("resize", function () {
    if (window.innerWidth > 900 && document.body.classList.contains("nav-open")) setOpen(false);
  });
})();
