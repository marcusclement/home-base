<%*
// Home Base startup hook. The note itself is built by the homebase app:
// https://github.com/marcusclement/home-base
// Runs `homebase render --sync` (Templater user function "homebase_render"):
//   - on startup
//   - when the date changes while Obsidian stays open
//   - when every box of a counter (e.g. whole food meals) is checked, to add a spare box
// and saves your edits a moment after you change the note (HOMEBASE_RENDER_MODE=save).

const NOTE = "Home Base.md";

const run = async (quiet = false) => {
    try {
        const out = await tp.user.homebase_render();
        const warnings = out.split("\n").filter(l => l.startsWith("warning:"));
        if (warnings.length) new Notice(`🏠 Home Base updated with ${warnings.length} warning(s)`);
        else if (!quiet) new Notice("🏠 Home Base updated");
    } catch (e) {
        console.error("Home Base render failed", e);
        new Notice(`🏠 Home Base render failed: ${e.message}`, 15000);
    }
    window.homebaseLastDay = new Date().toDateString();
};

await run();

// Obsidian often stays open overnight: check every 15 minutes for a new day.
if (window.homebaseTimer) clearInterval(window.homebaseTimer);
window.homebaseTimer = setInterval(() => {
    if (new Date().toDateString() !== window.homebaseLastDay) run();
}, 15 * 60 * 1000);

// After you edit the note: save the edits (so the web app sees them) without rewriting
// the note. If every box of a counter is checked, re-render instead to add a spare box.
if (window.homebaseModifyRef) app.vault.offref(window.homebaseModifyRef);
let pending = null;
window.homebaseModifyRef = app.vault.on("modify", (file) => {
    if (file.path !== NOTE) return;
    clearTimeout(pending);
    pending = setTimeout(async () => {
        const text = await app.vault.read(file);
        const boxes = {};
        for (const m of text.matchAll(/- \[([ xX])\] .*%%hb-count:(\w+)%%/g)) {
            (boxes[m[2]] ??= []).push(m[1] !== " ");
        }
        const full = Object.values(boxes).some(b => b.length && b.every(Boolean));
        if (full) await run(true);
        else await tp.user.homebase_render({ HOMEBASE_RENDER_MODE: "save" }).catch(e => console.error("Home Base save failed", e));
    }, 1500);
});

tR = "";
%>
