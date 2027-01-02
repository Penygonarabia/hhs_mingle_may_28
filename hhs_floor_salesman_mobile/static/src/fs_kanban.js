/** @odoo-module **/

import { Component, onMounted, useEffect, useRef, useState } from "@odoo/owl";
import { serializeDateTime } from "@web/core/l10n/dates";
import { _t } from "@web/core/l10n/translation";
import { registry } from "@web/core/registry";
import { useService } from "@web/core/utils/hooks";
import { kanbanView } from "@web/views/kanban/kanban_view";
import { KanbanController } from "@web/views/kanban/kanban_controller";
import { listView } from "@web/views/list/list_view";
import { ListController } from "@web/views/list/list_controller";

const { DateTime } = luxon;

const SALES = "dsales.showroom.sales";
const ROOT = "dealer.menu_dealer_root";
// icon: the lines of a 24 x 24 drawing, in the style of the plus on the New button
const MAIN = [
    { xmlid: "dealer.menu_dealer_sales_mobile", icon: "M2.5 3.5h2.6l2.5 11.6h10.3l2.3-8.3H5.8M9 19.5h.01M16.8 19.5h.01", label: _t("Sales") },
    { xmlid: "dealer.menu_dealer_status_mobile", icon: "M4.6 4h14.8l2.1 5.2a2.4 2.4 0 0 1-4.75.3 2.4 2.4 0 0 1-4.75 0 2.4 2.4 0 0 1-4.75 0A2.4 2.4 0 0 1 2.5 9.2zM4.5 12v8.5h15V12M9.5 20.5v-5.3h5v5.3", label: _t("Shop status") },
];

// the last figures of the day, shown at once when the list opens again while the new ones are read
let lastToday = {};

/** Showroom, and for sales today's figures and the status buttons, above the cards. */
export class FsHead extends Component {
    static template = "hhs_floor_salesman_mobile.Head";
    static props = { list: Object, resModel: String };

    setup() {
        this.orm = useService("orm");
        this.isSales = this.props.resModel === SALES;
        const day = DateTime.local().toISODate();
        this.today = useState(lastToday.day === day ? { ...lastToday } : { sales: "–", qty: "–", points: "–" });
        this.states = [
            { value: false, label: _t("All") },
            { value: "draft", label: _t("Draft") },
            { value: "submitted", label: _t("Submitted") },
            { value: "approved", label: _t("Approved") },
            { value: "rejected", label: _t("Rejected") },
        ];
        // after the cards are on screen, so it never delays them
        onMounted(() => this.isSales && this.loadToday());
        // five buttons are wider than a small phone: keep the chosen one in view
        const chips = useRef("chips");
        useEffect(() => {
            chips.el?.querySelector(".active")?.scrollIntoView({ block: "nearest", inline: "center" });
        }, () => [this.activeState]);
    }
    get showroom() {
        return this.props.list.records[0]?.data.dealer_showroom_id?.[1];
    }
    async loadToday() {
        const start = DateTime.local().startOf("day");
        const { records } = await this.orm.silent.webSearchRead(SALES, [
            ["user_id", "=", this.env.services.user.userId],
            ["date_time", ">=", serializeDateTime(start)],
            ["date_time", "<", serializeDateTime(start.plus({ days: 1 }))],
        ], {
            specification: { state: {}, total_qty: {}, line_ids: { fields: { fsm_loyalty_points: {} } } },
        });
        // as in the loyalty statement, a sale or a return gives or takes points only once it is approved
        const lines = records.filter((r) => r.state === "approved").flatMap((r) => r.line_ids);
        lastToday = {
            day: start.toISODate(),
            sales: records.length,
            qty: records.reduce((sum, r) => sum + r.total_qty, 0),
            points: lines.reduce((sum, l) => sum + l.fsm_loyalty_points, 0),
        };
        Object.assign(this.today, lastToday);
    }

    // The status buttons are ordinary search filters, so they survive opening a card and coming back.
    get activeItems() {
        const { query, searchItems } = this.env.searchModel;
        return query.map((q) => searchItems[q.searchItemId]).filter((item) => item.hhsState);
    }
    get activeState() {
        return this.activeItems[0]?.hhsState || false;
    }
    pick({ value, label }) {
        const model = this.env.searchModel;
        if (value === this.activeState) {
            return;
        }
        const old = this.activeItems.map((item) => item.groupId);
        if (value) {
            // one search instead of two: take the old filter out before adding the new one
            model.query = model.query.filter((q) => !old.includes(model.searchItems[q.searchItemId].groupId));
            model.createNewFilters([{
                description: label.toString(),
                domain: `[("state", "=", "${value}")]`,
                hhsState: value,
            }]);
        } else {
            old.forEach((groupId) => model.deactivateGroup(groupId));
        }
    }
}

const newLabel = (resModel) => (resModel === SALES ? _t("New sale") : _t("New update"));

/** The Sales / Shop status / More bar, at the thumb. New is beside the page name. */
export class FsBar extends Component {
    static template = "hhs_floor_salesman_mobile.Bar";
    static props = { resModel: { type: String, optional: true } };

    setup() {
        this.menus = useService("menu");
        this.state = useState({ more: false });
        // only the menus this person may open
        const all = this.menus.getAll();
        const root = all.find((menu) => menu.xmlid === ROOT);
        const mine = root ? root.children.map((id) => this.menus.getMenu(id)) : [];
        this.tabs = MAIN.map((tab) => ({ ...tab, menu: mine.find((m) => m.xmlid === tab.xmlid) }))
            .filter((tab) => tab.menu);
        this.others = mine.filter((m) => m.actionID && !MAIN.some((tab) => tab.xmlid === m.xmlid));
        this.current = this.props.resModel && MAIN[this.props.resModel === SALES ? 0 : 1].xmlid;
    }
    open(menu) {
        this.state.more = false;
        // the clock opens a shorter list of the same records: from there the button goes to all of them
        if (menu.xmlid !== this.current || this.env.services.action.currentController?.action.id !== menu.actionID) {
            this.menus.selectMenu(menu);
        }
    }
}

export class FsKanbanController extends KanbanController {
    static template = "hhs_floor_salesman_mobile.KanbanView";
    static components = { ...KanbanController.components, FsHead, FsBar };
    get newLabel() {
        return newLabel(this.props.resModel);
    }
}

/** The same head and bottom bar on the List view. */
export class FsListController extends ListController {
    static template = "hhs_floor_salesman_mobile.ListView";
    static components = { ...ListController.components, FsHead, FsBar };
    get newLabel() {
        return newLabel(this.props.resModel);
    }
}

registry.category("views").add("hhs_fs_kanban", { ...kanbanView, Controller: FsKanbanController });
registry.category("views").add("hhs_fs_list", { ...listView, Controller: FsListController });
