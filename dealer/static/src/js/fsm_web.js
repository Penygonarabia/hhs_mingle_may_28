/** @odoo-module **/

import { registry } from "@web/core/registry";

/** Marks the page while a Floor Salesman page is open, so fsm_web.scss changes no other app. */
registry.category("services").add("dealer_fsm_web", {
    dependencies: ["action", "menu"],
    start(env, { action, menu }) {
        env.bus.addEventListener("ACTION_MANAGER:UI-UPDATED", () => {
            const id = action.currentController?.action.xml_id || "";
            const ours = id ? id.startsWith("dealer.") : menu.getCurrentApp()?.xmlid === "dealer.menu_dealer_root";
            document.documentElement.classList.toggle("o_fsm_web", ours);
        });
    },
});
