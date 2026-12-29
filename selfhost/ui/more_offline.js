// the page works again without a network after the first visit: the worker that the server answers at this address keeps it (web.installable)
{ const link = document.querySelector("link[rel=manifest]"); if (link && navigator.serviceWorker) addEventListener("load", () => navigator.serviceWorker.register(link.href.replace(/[^/]*$/, "service-worker.js")).catch(() => {})); }
