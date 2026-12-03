// project-nav.js
// Injects the sub-navigation shared by all Project sub-pages. The Story page
// is the entry point (ADR 0019).

(function () {
  // ADR 0019: Story is the entry point; then results; then the evidence and
  // process pages. "Reproduce Paper Result" is linked from About, not here.
  const SUB_LINKS = [
    { href: "project-story.html", label: "Story" },
    { group: "Results" },
    { href: "project-results.html", label: "Interim results" },
    { href: "project-trip-tool.html", label: "Trip tool" },
    { group: "Evidence & process" },
    { href: "project.html", label: "Proposal" },
    { href: "project-background.html", label: "Background" },
    { href: "project-methods.html", label: "Methods" },
    { href: "project-data.html", label: "Data" },
    { href: "project-progress.html", label: "Progress" },
    { href: "project-prototype.html", label: "Prototype" },
    { href: "project-pod-clinic.html", label: "Pod clinic" },
  ];

  function currentPage() {
    const path = window.location.pathname.split("/").pop();
    return path === "" ? "index.html" : path;
  }

  function build() {
    const current = currentPage();
    const wrap = document.createElement("nav");
    wrap.className = "sub-nav";
    wrap.setAttribute("aria-label", "Project sections");

    const inner = document.createElement("div");
    inner.className = "sub-nav__inner";

    SUB_LINKS.forEach(({ href, label, group }) => {
      if (group) {
        const g = document.createElement("span");
        g.className = "sub-nav__group";
        g.textContent = group;
        inner.appendChild(g);
        return;
      }
      const a = document.createElement("a");
      a.href = href;
      a.textContent = label;
      if (href === current) {
        a.className = "active";
        a.setAttribute("aria-current", "page");
      }
      inner.appendChild(a);
    });

    wrap.appendChild(inner);
    return wrap;
  }

  function mount() {
    const slot = document.getElementById("project-subnav");
    if (slot) slot.replaceWith(build());
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", mount);
  } else {
    mount();
  }
})();
