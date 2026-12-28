// Runs inside KWin: tells the G502 service which program has focus.
const NAME = "io.github.G502Manager";

function report(method, window) {
    callDBus(NAME, "/", NAME, method, String(window.resourceClass || ""), String(window.caption || ""));
}
function activated(window) {
    if (window && !window.specialWindow) report("WindowActivated", window);
}
workspace.windowList().forEach(w => { if (w.normalWindow) report("WindowSeen", w); });
workspace.windowActivated.connect(activated);
activated(workspace.activeWindow);
