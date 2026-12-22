/* Mobile navigation drawer (G):
   ≤900px the masthead is an off-canvas panel; the strip's burger opens it and
   the backdrop / Escape closes it. On desktop these controls are hidden. */
(function () {
  var burger = document.getElementById("nav-burger");
  var backdrop = document.getElementById("nav-backdrop");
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
  document.addEventListener("keydown", function (e) {
    if (e.key === "Escape" && document.body.classList.contains("nav-open")) setOpen(false);
  });
})();
