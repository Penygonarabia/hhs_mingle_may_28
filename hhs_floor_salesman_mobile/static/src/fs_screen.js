/** @odoo-module **/

import { Component, reactive, useState } from "@odoo/owl";
import { _t } from "@web/core/l10n/translation";
import { browser } from "@web/core/browser/browser";
import { registry } from "@web/core/registry";
import { useService } from "@web/core/utils/hooks";
import { patch } from "@web/core/utils/patch";
import { ActivityMenu } from "@mail/core/web/activity_menu";
import { FsBar } from "./fs_kanban";

const ROOT = "dealer.menu_dealer_root";
const LOYALTY = "dealer.action_fsm_loyalty_mob";
// the salesman's own pages; the back office pages of the same app keep their design
const MAIN = ["dealer.action_dealer_sales_mobile", "dealer.action_dealer_status_mobile"];
const MORE = [LOYALTY, "dealer.action_fsm_loyalty_audit_pivot_mob", "dealer.action_dealer_salestarget_mobile"];

// the clock at the top opens these records in Odoo's plain list: on a phone, in the views of these pages
const PAGE_OF = {
    "dsales.showroom.sales": MAIN[0],
    "dsales.shop.status": MAIN[1],
};
// names for the sheets that Odoo opens without one; the styles show them at the top
const SHEETS = {
    filters: _t("Filter and group"),
    messages: _t("Messages"),
    activities: _t("Activities"),
    date: _t("Date and time"),
    choose: _t("Choose"),
};
const SHEET = ".o_hhs_fs .o-dropdown--menu, .o_hhs_fs .o_popover";
const PICKED = ".o_hhs_fs :is(.o_field_datetime, .o_field_date, .o_field_many2one) input";
const SHEET_HEAD = 62; // px, as in fs_screen.scss

/** The sheet whose name row was touched, or false. That row is drawn by the sheet itself. */
function sheetHead(ev, y) {
    const sheet = ev.target;
    return sheet instanceof Element && sheet.matches(SHEET) && getComputedStyle(sheet).position === "fixed"
        && getComputedStyle(sheet, "::before").position === "sticky" && y - sheet.getBoundingClientRect().top < SHEET_HEAD;
}

/** As a tap beside it: Odoo's own way to close a drop-down or the calendar. */
function tapBeside() {
    document.body.dispatchEvent(new PointerEvent("pointerdown", { bubbles: true }));
    document.body.click();
}

/** Whether the page being loaded belongs to the salesman's app: from its address, else the user's home page. */
function startsHere(menu, homeActionId) {
    const hash = new URLSearchParams(browser.location.hash.slice(1));
    const all = menu.getAll();
    const menuId = Number(hash.get("menu_id"));
    const actionId = Number(hash.get("action")) || (!menuId && homeActionId);
    const target = all.find((m) => (menuId ? m.id === menuId : m.actionID === actionId));
    const app = target || actionId ? target && all.find((m) => m.id === target.appID) : menu.getApps()[0];
    return app?.xmlid === ROOT;
}

function endOutline() {
    document.body.classList.remove("o_hhs_fs_start");
    document.querySelector(".o_hhs_fs_outline")?.remove();
}

/** Marks the page while one of the salesman's pages is open; the styles hang on that mark. */
export const fsScreenService = {
    dependencies: ["action", "menu", "user", "localization"],
    start(env, { action, menu, user }) {
        for (const [name, title] of Object.entries(SHEETS)) {
            document.documentElement.style.setProperty(`--hhs-fs-${name}`, JSON.stringify(title.toString()));
        }
        const state = reactive({ more: false, languages: null });
        // the loading screen, see webclient_templates.xml: kept until the first page is there
        if (!env.isSmall || !startsHere(menu, user.home_action_id)) {
            endOutline();
        }
        env.bus.addEventListener("ACTION_MANAGER:UI-UPDATED", () => {
            endOutline();
            const current = action.currentController?.action;
            const id = current?.xml_id;
            state.more = MORE.includes(id);
            // a popup opened straight from a link has no page behind it, and maybe no app yet
            const app = menu.getCurrentApp()?.xmlid || menu.getApps()[0]?.xmlid;
            const fromClock = !id && env.isSmall && app === ROOT && current?.res_model in PAGE_OF;
            const mine = current ? state.more || MAIN.includes(id) || fromClock : app === ROOT;
            state.languages = null;
            document.body.classList.toggle("o_hhs_fs", mine);
            document.body.classList.toggle("o_hhs_fs_loyalty", id === LOYALTY);
            if (mine && env.isSmall) {
                // the theme's side menu starts open on a phone and covers the page; \u2630 opens it
                document.querySelector(".nav-wrapper-bits")?.classList.remove("toggle-show");
            }
        });
        // a tap beside the open side menu only closes it; what lies under the shade is not pressed
        document.addEventListener("click", (ev) => {
            const nav = env.isSmall && document.querySelector(".o_hhs_fs .nav-wrapper-bits.toggle-show");
            if (nav && !ev.target.closest(".nav-wrapper-bits, .sidebar-toggle-bits, .o-overlay-container, .modal")) {
                ev.preventDefault();
                ev.stopPropagation();
                nav.classList.remove("toggle-show");
            }
            // the globe: its own list of languages, shown as a sheet
            const globe = env.isSmall && ev.target.closest(".o_hhs_fs #language_select_div");
            if (globe) {
                state.languages = [...globe.querySelectorAll("option")].filter((o) => o.value !== "0")
                    .map((o) => ({ code: o.value, name: o.text }));
            }
            if (env.isSmall && sheetHead(ev, ev.clientY)) {
                ev.stopPropagation();
                tapBeside();
            }
        }, { capture: true });
        // pulling the sheet down by its name row closes it too
        let pull = false;
        // a date and a product choice open their own sheet: the phone's keyboard would cover it
        document.addEventListener("pointerdown", (ev) => {
            if (env.isSmall && ev.target instanceof Element && ev.target.matches(PICKED)) {
                ev.target.inputMode = "none";
            }
        }, { capture: true, passive: true });
        document.addEventListener("touchstart", (ev) => {
            const y = ev.touches[0].clientY;
            pull = env.isSmall && sheetHead(ev, y) && y;
        }, { passive: true });
        document.addEventListener("touchend", (ev) => {
            if (pull !== false && ev.changedTouches[0].clientY - pull > 40) {
                tapBeside();
            }
            pull = false;
        }, { passive: true });
        return state;
    },
};
registry.category("services").add("hhs_fs_screen", fsScreenService);

patch(ActivityMenu.prototype, {
    async openActivityGroup(group) {
        this.fsViews = null;
        if (this.env.isSmall && group.model in PAGE_OF && document.body.classList.contains("o_hhs_fs")) {
            const { views } = await this.action.loadAction(PAGE_OF[group.model]);
            this.fsViews = views.filter(([, type]) => type !== "search");
        }
        return super.openActivityGroup(...arguments);
    },
    availableViews() {
        return this.fsViews || super.availableViews(...arguments);
    },
});

/** The bottom bar on the pages under More, which are Odoo's own list and pivot. */
class FsMoreBar extends Component {
    static template = "hhs_floor_salesman_mobile.MoreBar";
    static components = { FsBar };
    static props = {};

    setup() {
        this.screen = useState(useService("hhs_fs_screen"));
    }
}
registry.category("main_components").add("hhs_fs_more_bar", { Component: FsMoreBar });

/** The languages of the globe at the top. A choice is passed on to that list, which switches as it always did. */
class FsLanguages extends Component {
    static template = "hhs_floor_salesman_mobile.Languages";
    static props = {};

    setup() {
        this.screen = useState(useService("hhs_fs_screen"));
        this.current = useService("user").context.lang;
    }
    close() {
        this.screen.languages = null;
    }
    pick(code) {
        this.close();
        const list = document.querySelector("#language_selector");
        if (list && code !== this.current) {
            list.value = code;
            list.dispatchEvent(new Event("change", { bubbles: true }));
        }
    }
}
registry.category("main_components").add("hhs_fs_languages", { Component: FsLanguages });
