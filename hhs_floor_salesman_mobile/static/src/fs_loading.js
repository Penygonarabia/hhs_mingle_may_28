/** @odoo-module **/

import { markup } from "@odoo/owl";
import { browser } from "@web/core/browser/browser";
import { _t } from "@web/core/l10n/translation";
import { registry } from "@web/core/registry";

const REPORTS = ["dealer.action_fsm_loyalty_mob", "dealer.action_fsm_loyalty_audit_pivot_mob"];
// the salesman's own menus; the back office menus of the same app are not read ahead
const MENUS = [
    "dealer.menu_dealer_sales_mobile",
    "dealer.menu_dealer_status_mobile",
    "dealer.menu_dealer_salestarget_mobile",
    "dealer.menu_fsm_loyalty_audit_Wiz_mob",
    "dealer.menu_fsm_loyalty_analysis_mob",
];
const SHOW_AFTER = 120; // ms: a quick answer shows no bar at all
const HIDE_AFTER = 80; // ms: one bar for requests that follow each other, not one each
const GIVE_UP = 60000; // ms: never a bar that stays for good

/** The bar under the top bar: on from a tap until the page it opens, or the answer, is on screen. */
export const fsLoadingService = {
    dependencies: ["action", "menu", "view", "user", "localization"],
    start(env, { action, menu, view, user }) {
        // drawn here and not by a component: while a page is being built, a component would wait its turn
        const bar = document.createElement("div");
        bar.className = "o_hhs_fs_progress";
        bar.setAttribute("role", "progressbar");
        bar.setAttribute("aria-label", _t("Loading"));
        bar.hidden = true;
        document.body.append(bar);
        const running = new Set();
        let opening = null;
        let quiet = false;
        let timer = null;
        let limit = null;

        const isBusy = () => running.size > 0 || opening !== null;
        function show() {
            bar.hidden = false;
            browser.clearTimeout(limit);
            limit = browser.setTimeout(() => {
                running.clear();
                opening = null;
                hide();
            }, GIVE_UP);
        }
        function hide() {
            if (!isBusy()) {
                bar.hidden = true;
                browser.clearTimeout(limit);
            }
        }
        // the last answer is drawn in the next frames: the bar goes once it is on screen, and never much later
        function hideWhenDrawn() {
            requestAnimationFrame(() => requestAnimationFrame(hide));
            timer = browser.setTimeout(hide, 300);
        }
        function update() {
            browser.clearTimeout(timer);
            if (isBusy() === bar.hidden) {
                timer = isBusy() ? browser.setTimeout(show, SHOW_AFTER) : browser.setTimeout(hideWhenDrawn, HIDE_AFTER);
            }
        }
        env.bus.addEventListener("RPC:REQUEST", ({ detail }) => {
            if (!detail.settings.silent && !quiet) {
                running.add(detail.data.id);
                if (running.size === 1) {
                    update();
                }
            }
        });
        env.bus.addEventListener("RPC:RESPONSE", ({ detail }) => {
            if (running.delete(detail.data.id) && !running.size) {
                update();
            }
        });

        // a page is drawn a moment after its last answer: the bar stays until it is there
        const doAction = action.doAction;
        action.doAction = async (...args) => {
            const mine = (opening = {});
            update();
            try {
                return await doAction(...args);
            } finally {
                if (opening === mine) {
                    opening = null;
                    update();
                }
            }
        };

        // A refresh loads a page by its number only, and the dates chosen for a loyalty report were
        // lost: it came back with every entry. Odoo still has the page as it was opened: use that.
        const loadState = action.loadState;
        action.loadState = async (...args) => {
            action.loadState = loadState;
            const hash = new URLSearchParams(browser.location.hash.slice(1));
            let last = {};
            try {
                last = JSON.parse(browser.sessionStorage.getItem("current_action")) || {};
            } catch {
                // not readable: as if there were none
            }
            const same = last.id === Number(hash.get("action")) && REPORTS.includes(last.xml_id);
            if (same && Array.isArray(last.domain) && last.domain.length) {
                last.help = last.help && markup(last.help);
                await action.doAction(last, { clearBreadcrumbs: true, viewType: hash.get("view_type") || undefined });
                return true;
            }
            return loadState(...args);
        };

        /** Reads a page's description into Odoo's own cache, so that opening it has only its records to fetch. */
        async function readAhead(request) {
            // the request leaves before the first wait, so only this one is without a bar
            const silently = (call) => {
                quiet = true;
                try {
                    return call();
                } finally {
                    quiet = false;
                }
            };
            const page = await silently(() => action.loadAction(request));
            if (page.type === "ir.actions.act_window") {
                // the reports are opened by their popup's button, and that answer names the language too
                const context = REPORTS.includes(request) ? { lang: user.context.lang } : page.context;
                await silently(() => view.loadViews(
                    { context, resModel: page.res_model, views: page.views },
                    {
                        actionId: page.id,
                        loadActionMenus: page.target !== "new",
                        loadIrFilters: page.views.some(([, type]) => type === "search"),
                    }
                ));
            }
        }
        const mine = menu.getAll().filter((m) => MENUS.includes(m.xmlid) && m.actionID);
        if (env.isSmall && mine.length) {
            const start = () => {
                if (!document.body.classList.contains("o_hhs_fs")) {
                    return;
                }
                env.bus.removeEventListener("ACTION_MANAGER:UI-UPDATED", start);
                // after the first page is on screen, one at a time: it never slows that page
                browser.setTimeout(async () => {
                    const reports = mine.some((m) => m.xmlid.includes("loyalty")) ? REPORTS : [];
                    try {
                        for (const request of [...mine.map((m) => m.actionID), ...reports]) {
                            await readAhead(request);
                        }
                    } catch {
                        // no connection: each page reads its own description when it opens, as before
                    }
                }, 600);
            };
            env.bus.addEventListener("ACTION_MANAGER:UI-UPDATED", start);
        }
    },
};
registry.category("services").add("hhs_fs_loading", fsLoadingService);
